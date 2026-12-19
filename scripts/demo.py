"""
FlowGuard demonstration (Week 12; SDLC report 3.4 and 6.2): the whole story in
one run against a running server, one PASS/FAIL line per claim.

    docker compose up -d --build           # or: python manage.py runserver
    python scripts/demo.py                 # about 15 seconds
    python scripts/demo.py --pause         # waits for Enter between acts, for presenting

Acts: 1 logging in; 2 leave approval and who may act; 3 a manager's own
request; 4 expense routing; 5 who sees what; 6 the audit trail; 7 tampering.

Act 7 plays someone with database access: it edits, re-hashes and deletes
audit rows directly in SQL, asks the server to verify, and puts every row back
exactly. It also shows the two things the chain cannot catch (report 4.4).
It reaches PostgreSQL through psql, by default inside the database container
(`docker compose exec db psql`, as the superuser, because the database port
is not published). For a local server:
    PGPASSWORD=... python scripts/demo.py --psql "psql -h localhost -U flowguard -d flowguard"
--no-tamper skips act 7 (no database access, or SQLite). Never point act 7 at
real data: it rewrites rows, and a crash halfway would leave them changed.

The demo password comes from --password, else DEMO_PASSWORD (.env is read),
else seed_demo's development password. Exit status 0 when every check passed.
"""

import argparse
import hashlib
import json
import os
import shlex
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TABLE = "audit_auditentry"
DEV_PASSWORD = "FlowGuard!2026"  # seed_demo's password when DEBUG is on and DEMO_PASSWORD is empty


class Demo:
    def __init__(self, args):
        self.api = args.base_url.rstrip("/") + "/api/"
        self.password, self.pause, self.psql = args.password, args.pause, shlex.split(args.psql)
        self.tokens, self.passed, self.failed = {}, 0, []

    # --- HTTP --------------------------------------------------------------------------

    def call(self, method, path, body=None, user=None, retry=True):
        """(status, JSON body). Waits once when the login limit answers 429, and logs
        in again once when a token has expired (access tokens last 15 minutes)."""
        url = path if path.startswith("http") else self.api + path
        request = urllib.request.Request(url, method=method, data=None if body is None else json.dumps(body).encode(),
                                         headers={"Content-Type": "application/json"})
        if user:
            request.add_header("Authorization", f"Bearer {self.tokens[user]}")
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.status, json.loads(response.read() or b"null")
        except urllib.error.HTTPError as error:
            if retry and error.code == 429:
                wait = int(error.headers.get("Retry-After") or 60)
                print(f"       (login limit: 10 a minute; waiting {wait} s)")
                time.sleep(wait)
                return self.call(method, path, body, user, retry=False)
            if retry and error.code == 401 and user:
                self.login(user)
                return self.call(method, path, body, user, retry=False)
            return error.code, json.loads(error.read() or b"null")

    def login(self, user):
        status, body = self.call("POST", "auth/token/", {"username": user, "password": self.password})
        if status != 200:
            sys.exit(f"Login as {user} failed (HTTP {status}): {body}. Is the server running and seeded, "
                     "and is the password right (--password or DEMO_PASSWORD)?")
        self.tokens[user] = body["access"]
        return body

    def create(self, user, workflow, title, amount=None):
        body = {"workflow": workflow, "title": title, **({"amount": amount} if amount else {})}
        status, created = self.call("POST", "requests/", body, user)
        self.check(f"{user} creates {title!r} -> 201 DRAFT", (status, created.get("current_state")) == (201, "DRAFT"),
                   f"HTTP {status}")
        return created["id"]

    def step(self, label, user, rid, transition, wanted, comment=""):
        """One transition, checked. wanted: (HTTP status, the new state or the refusal's code)."""
        status, body = self.call("POST", f"requests/{rid}/transition/",
                                 {"transition": transition, "comment": comment}, user)
        got = (status, body.get("current_state") or body.get("code"))
        self.check(f"{label} -> {shown(wanted)}", got == wanted, f"got {shown(got)}")

    def every(self, path, user):
        """All results of a paginated list, following `next`."""
        results, url = [], path
        while url:
            _, page = self.call("GET", url, user=user)
            results += page["results"]
            url = page["next"]
        return results

    def verify(self):
        return self.call("GET", "audit/verify/", user="admin")[1]

    # --- output -----------------------------------------------------------------------

    def act(self, title):
        if self.pause and self.passed + len(self.failed):
            input("       (Enter for the next act) ")
        print(f"\n== {title} ==")

    def check(self, label, ok, detail=""):
        print(f"[{'PASS' if ok else 'FAIL'}] {label}" + (f"  ({detail})" if detail else ""))
        if ok:
            self.passed += 1
        else:
            self.failed.append(label)

    # --- database access for act 7 ----------------------------------------------------

    def sql(self, statement, **values):
        """Run SQL through psql, in one transaction (-1: a restore that fails halfway
        changes nothing). Values travel as psql variables (:'name' in the
        statement), so psql quotes them and no row content is pasted into SQL."""
        command = [*self.psql, "-v", "ON_ERROR_STOP=1", "-1qtA", *(f"-v{k}={v}" for k, v in values.items()), "-f-"]
        result = subprocess.run(command, input=statement, cwd=ROOT, capture_output=True, text=True,
                                encoding="utf-8", check=False)
        if result.returncode:
            raise RuntimeError(f"{shlex.join(self.psql)} failed: {result.stderr.strip()}")
        return result.stdout.strip()

    def saved(self, sequence):
        return self.sql(f"SELECT row_to_json(t) FROM {TABLE} t WHERE sequence = {int(sequence)}")

    def put_back(self, row):
        """Replace the entry with its saved columns, exactly as they were."""
        self.sql(f"DELETE FROM {TABLE} WHERE sequence = (:'row'::json->>'sequence')::int; "
                 f"INSERT INTO {TABLE} SELECT * FROM json_populate_record(NULL::{TABLE}, :'row')", row=row)

    def attack(self, label, statement, row, wanted, **values):
        """Tamper, ask the server to verify, put the row back whatever happened."""
        try:
            self.sql(statement, **values)
            result = self.verify()
            self.check(f"{label} -> reported at #{wanted[0]}, {wanted[1]}",
                       (result.get("broken_at"), result.get("error")) == wanted, result.get("detail"))
        finally:
            self.put_back(row)

    # --- the story --------------------------------------------------------------------

    def run(self, tamper):
        start = time.monotonic()
        self.act("Act 1: logging in (FR1, NFR2)")
        tokens = self.login("alice")
        self.check("TC01 alice logs in -> access and refresh tokens", {"access", "refresh"} <= tokens.keys())
        status, _ = self.call("POST", "auth/token/", {"username": "alice", "password": "wrong-password"})
        self.check("TC02 a wrong password -> 401", status == 401, f"HTTP {status}")
        status, _ = self.call("GET", "me/")
        self.check("TC03 no token -> 401", status == 401, f"HTTP {status}")
        for user in ("bob", "dave", "grace", "admin"):
            self.login(user)
        me = self.call("GET", "me/", user="bob")[1]
        print(f"[INFO] bob: team {me['team']['name']}, roles {', '.join(me['roles'])}")

        workflows = {w["name"]: w["id"] for w in self.every("workflows/?page_size=100", "alice")}
        leave, expense = workflows["Leave approval"], workflows["Expense approval"]

        self.act("Act 2: a leave request, and who may act on it (FR4-FR6, TC04-TC08)")
        rid = self.create("alice", leave, "Leave 2-3 March")
        self.step("TC04 alice submits her draft", "alice", rid, "submit", (200, "PENDING"))
        self.step("TC05 alice approves her own request", "alice", rid, "approve", (403, "role_not_permitted"))
        self.step("TC07 dave, Sales manager, approves Engineering's request", "dave", rid, "approve", (404, None))
        offered = self.call("GET", f"requests/{rid}/", user="bob")[1]["available_transitions"]
        self.check("bob, Engineering manager, is offered approve and reject", offered == ["approve", "reject"],
                   str(offered))
        self.step("TC06 bob approves", "bob", rid, "approve", (200, "APPROVED"), "Enjoy")
        self.step("TC08 bob approves it again", "bob", rid, "approve", (400, "invalid_transition"))

        self.act("Act 3: a manager's own request goes to ADMIN (one manager per team)")
        own = self.create("bob", leave, "Leave 9 March")
        self.step("bob submits", "bob", own, "submit", (200, "PENDING"))
        self.step("bob approves his own request (it now needs ADMIN)", "bob", own, "approve",
                  (403, "role_not_permitted"))
        self.step("admin approves it", "admin", own, "approve", (200, "APPROVED"))

        self.act("Act 4: expense routing on the amount (FR7, report 3.4, TC09, TC10)")
        small = self.create("alice", expense, "Team lunch", "30000.00")
        self.step("alice submits it", "alice", small, "submit", (200, "PENDING_MANAGER"))
        self.step("TC09 bob approves 30,000 (limit 50,000)", "bob", small, "approve", (200, "APPROVED"))
        big = self.create("alice", expense, "Conference trip", "85000.00")
        self.step("alice submits it", "alice", big, "submit", (200, "PENDING_MANAGER"))
        self.step("TC10 bob approves 85,000", "bob", big, "approve", (200, "PENDING_FINANCE"))
        self.step("bob approves the finance step too", "bob", big, "approve", (403, "role_not_permitted"))
        self.step("grace, FINANCE, approves", "grace", big, "approve", (200, "APPROVED"), "Within budget")
        history = self.call("GET", f"requests/{big}/history/", user="alice")[1]
        steps = [(h["actor"]["username"], h["from_state"], h["to_state"]) for h in history]
        self.check("FR12 its history: alice, bob, grace", steps == [
            ("alice", "DRAFT", "PENDING_MANAGER"), ("bob", "PENDING_MANAGER", "PENDING_FINANCE"),
            ("grace", "PENDING_FINANCE", "APPROVED")], str(steps))

        self.act("Act 5: who sees what (FR11, TC15)")
        mine = self.every("requests/?page_size=100", "alice")
        self.check("TC15 alice's list holds only her own requests", {r["created_by"]["username"] for r in mine}
                   == {"alice"}, f"{len(mine)} requests")
        daves = {r["id"] for r in self.every("requests/?page_size=100", "dave")}
        self.check("dave's list holds none of Engineering's requests", not daves & {rid, small, big})
        approved = self.every("requests/?status=APPROVED&page_size=100", "alice")
        self.check("alice filters on ?status=APPROVED", approved and {r["current_state"] for r in approved}
                   == {"APPROVED"}, f"{len(approved)} requests")

        self.act("Act 6: the audit trail (FR8-FR10, TC11, TC12, TC17)")
        target = self.create("alice", leave, "Leave 16 March")
        count = self.call("GET", "audit/?page_size=1", user="admin")[1]["count"]
        self.step("alice submits it", "alice", target, "submit", (200, "PENDING"))
        after = self.call("GET", "audit/?page_size=1", user="admin")[1]["count"]
        self.check("TC11 one transition adds exactly one audit entry", after == count + 1, f"{count} -> {after}")
        anchor = self.verify()
        self.check("TC12 the chain verifies", anchor.get("valid") is True,
                   f"{anchor.get('checked')} entries, last hash {str(anchor.get('last_hash'))[:16]}...")
        changes = {m: self.call(m, "audit/1/", {}, "admin")[0] for m in ("PATCH", "PUT", "DELETE")}
        self.check("TC17 audit entries cannot be changed or deleted through the API", set(changes.values()) == {405},
                   str(changes))
        status = self.call("GET", "audit/", user="alice")[0]
        self.check("only ADMIN reads the trail: alice -> 403", status == 403, f"HTTP {status}")

        self.act("Act 7: tampering with the database directly (TC13, TC14)")
        if not tamper:
            print("[SKIP] --no-tamper")
        elif anchor.get("valid"):
            self.tamper(target, anchor)
        else:
            self.check("the chain is intact before tampering", False, "not tampering with a broken chain")

        total = self.passed + len(self.failed)
        print(f"\n{self.passed} of {total} checks passed in {time.monotonic() - start:.1f} s.")
        for label in self.failed:
            print(f"  FAILED: {label}")
        return 0 if not self.failed else 1

    def tamper(self, rid, anchor):
        k = int(self.sql(f"SELECT sequence FROM {TABLE} WHERE action = 'request.created' AND entity_id = '{rid}'"))
        newest = anchor["checked"]
        print(f"[INFO] target: entry #{k}, alice's request.created for 'Leave 16 March'; "
              f"anchor written down: last hash {anchor['last_hash'][:16]}... of #{newest}")
        entry, row = self.call("GET", f"audit/{k}/", user="admin")[1], self.saved(k)
        forged = {**entry["payload"], "title": "Leave 1-31 March"}
        edit = f"UPDATE {TABLE} SET payload = :'payload', hash = :'hash' WHERE sequence = {k}"
        self.attack(f"TC13 edit entry #{k}'s title in SQL", edit, row, (k, "hash_mismatch"),
                    payload=json.dumps(forged), hash=entry["hash"])
        self.attack(f"edit #{k} AND re-hash it with the published formula", edit, row, (k + 1, "prev_hash_mismatch"),
                    payload=json.dumps(forged), hash=entry_hash({**entry, "payload": forged}))
        self.attack(f"TC14 delete entry #{k} in SQL", f"DELETE FROM {TABLE} WHERE sequence = {k}", row,
                    (k + 1, "sequence_gap"))

        print("[INFO] what the chain cannot see (report 4.4):")
        last = self.saved(newest)
        try:
            self.sql(f"DELETE FROM {TABLE} WHERE sequence = {newest}")
            result = self.verify()
            print(f"[INFO]   delete the NEWEST entry #{newest} -> valid: {result.get('valid')}. Only the anchor "
                  f"shows it: last hash now {str(result.get('last_hash'))[:16]}...")
        finally:
            self.put_back(last)
        state = self.sql(f"SELECT current_state_id FROM workflows_request WHERE id = {rid}")
        try:
            self.sql("UPDATE workflows_request r SET current_state_id = s.id FROM workflows_state s "
                     f"WHERE r.id = {rid} AND s.workflow_id = r.workflow_id AND s.name = 'APPROVED'")
            seen = self.call("GET", f"requests/{rid}/", user="alice")[1]["current_state"]
            print(f"[INFO]   set the request itself to {seen} in SQL -> valid: {self.verify().get('valid')}. "
                  "The chain protects the log, not the business tables.")
        finally:
            self.sql(f"UPDATE workflows_request SET current_state_id = {int(state)} WHERE id = {rid}")
        result = self.verify()
        self.check("every row put back: valid, same last hash as the anchor",
                   result.get("valid") is True and result.get("last_hash") == anchor["last_hash"])


def shown(pair):
    return " ".join(str(part) for part in pair if part)  # (404, None) -> "404"


def entry_hash(entry):
    """The published formula (report 4.4, audit.services.entry_hash), from an entry as the API shows it."""
    timestamp = datetime.fromisoformat(entry["timestamp"]).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    fields = [entry["prev_hash"], entry["sequence"], (entry["actor"] or {}).get("id"), entry["action"],
              entry["entity_type"], entry["entity_id"], entry["payload"], timestamp]
    return hashlib.sha256(json.dumps(fields, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def main(argv=None):
    try:  # .env for DEMO_PASSWORD and POSTGRES_DB, read without changing this process's environment
        from dotenv import dotenv_values

        env = {**dotenv_values(ROOT / ".env"), **os.environ}
    except ImportError:  # only the standard library is needed on the host
        env = os.environ
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--password", default=env.get("DEMO_PASSWORD") or DEV_PASSWORD)
    parser.add_argument("--psql", default="docker compose exec -T db psql -U postgres -d "
                        + (env.get("POSTGRES_DB") or "flowguard"))
    parser.add_argument("--no-tamper", action="store_true", help="skip act 7 (no database access)")
    parser.add_argument("--pause", action="store_true", help="wait for Enter between acts")
    args = parser.parse_args(argv)
    return Demo(args).run(tamper=not args.no_tamper)


if __name__ == "__main__":
    sys.exit(main())
