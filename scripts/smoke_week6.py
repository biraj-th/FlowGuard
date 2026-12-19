"""
Week 6 smoke test against a RUNNING dev server (after `seed_demo`).
Standard library only; works on Windows, macOS and Linux.

    python manage.py runserver          # terminal 1
    python scripts/smoke_week6.py        # terminal 2

Checks that every action writes a chained audit entry, that only ADMIN can
read the trail and nobody can change it through the API, and that a
manager's own request is approved by ADMIN. It also recomputes every hash
HERE, independently of the server, from what GET /api/audit/ returns.
"""

import argparse
import hashlib
import json
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime

GENESIS = "0" * 64


def call(method, url, body=None, token=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as err:
        raw = err.read()
        try:
            return err.code, json.loads(raw or b"{}")
        except json.JSONDecodeError:
            return err.code, {"raw": raw[:200].decode(errors="replace")}


def recompute(entry) -> str:
    """The report's formula (4.4), as audit.services.entry_hash computes it."""
    ts = datetime.fromisoformat(entry["timestamp"]).astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    actor_id = entry["actor"]["id"] if entry["actor"] else None
    fields = [entry["prev_hash"], entry["sequence"], actor_id, entry["action"], entry["entity_type"],
              entry["entity_id"], entry["payload"], ts]
    return hashlib.sha256(json.dumps(fields, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--password", default="FlowGuard!2026")
    args = parser.parse_args()
    api = args.base_url.rstrip("/") + "/api"
    failures = 0

    def check(label, ok, detail=""):
        nonlocal failures
        failures += not ok
        print(f"[{'PASS' if ok else 'FAIL'}] {label}" + (f"  ({detail})" if detail else ""))

    token = {}
    for user in ("admin", "alice", "bob", "dave", "frank"):
        status, body = call("POST", f"{api}/auth/token/", {"username": user, "password": args.password})
        if status != 200:
            print(f"Login as {user} failed (HTTP {status}). Run seed_demo, or wait a minute (throttle).")
            return 1
        token[user] = body["access"]

    def audit():
        """The whole chain, page by page (paginated since Week 10)."""
        entries, url = [], f"{api}/audit/?page_size=100"
        while url:
            page = call("GET", url, token=token["admin"])[1]
            entries, url = entries + page["results"], page["next"]
        return entries

    def act(user, rid, name, comment=None):
        body = {"transition": name, **({"comment": comment} if comment is not None else {})}
        return call("POST", f"{api}/requests/{rid}/transition/", body, token[user])

    _, workflows = call("GET", f"{api}/workflows/", token=token["alice"])
    leave = next(w for w in workflows["results"] if w["name"] == "Leave approval")  # paginated (Week 10)

    def create(user, title):
        _, body = call("POST", f"{api}/requests/", {"workflow": leave["id"], "title": title}, token[user])
        return body["id"]

    before = len(audit())
    rid = create("alice", "Leave 9-10 Jan")
    act("alice", rid, "submit", "Wedding")
    act("bob", rid, "approve", "Congratulations")
    entries = audit()
    new = [(e["action"], (e["actor"] or {}).get("username")) for e in entries[before:]]
    check("create, submit, approve -> 3 new entries, each by the right person",
          new == [("request.created", "alice"), ("request.transitioned", "alice"),
                  ("request.transitioned", "bob")], str(new))
    approve = entries[-1]["payload"]
    check("approve entry records acting role and team at that moment",
          approve.get("acting_roles") == ["MANAGER"] and approve.get("actor_team") == "Engineering",
          f"{approve.get('acting_roles')}, {approve.get('actor_team')}")

    first = entries[0]  # since Week 7, seed_demo's roles come first (on older databases its workflow)
    check("entry 1 (made by seed_demo) starts from the genesis hash, system actor",
          first["prev_hash"] == GENESIS and first["actor"] is None and first["action"].endswith(".created"),
          f"#{first['sequence']} {first['action']}")

    links = all(e["prev_hash"] == p["hash"] for p, e in zip(entries, entries[1:], strict=False))
    sequence = [e["sequence"] for e in entries] == list(range(1, len(entries) + 1))
    check(f"all {len(entries)} entries numbered 1..n and each points at the one before",
          links and sequence)
    bad = [e["sequence"] for e in entries if recompute(e) != e["hash"]]
    check("every hash recomputed HERE, outside the server, matches", not bad, f"mismatches: {bad}")

    for user in ("alice", "bob", "frank"):
        status, _ = call("GET", f"{api}/audit/", token=token[user])
        check(f"{user} reads the audit trail -> 403", status == 403, f"HTTP {status}")
    status, _ = call("GET", f"{api}/audit/")
    check("no token -> 401", status == 401, f"HTTP {status}")

    last_seq = entries[-1]["sequence"]
    detail = f"{api}/audit/{last_seq}/"
    status, body = call("GET", detail, token=token["admin"])
    check(f"GET /api/audit/{last_seq}/ -> that entry",
          status == 200 and body.get("hash") == entries[-1]["hash"], f"HTTP {status}")
    for method in ("PUT", "PATCH", "DELETE"):
        status, _ = call(method, detail, {"payload": {}}, token["admin"])
        check(f"admin {method} an audit entry -> 405 (TC17)", status == 405, f"HTTP {status}")
    status, _ = call("POST", f"{api}/audit/", {"action": "forged"}, token["admin"])
    check("admin POST a new audit entry -> 405", status == 405, f"HTTP {status}")
    check("the trail is unchanged after those attempts", audit()[-1] == entries[-1])

    own = create("bob", "bob's own leave")
    act("bob", own, "submit")
    status, body = act("bob", own, "approve")
    check("bob approves their own request -> 403, needs ADMIN",
          status == 403 and "ADMIN" in body.get("detail", ""), f"HTTP {status}: {body.get('detail')}")
    status, _ = act("dave", own, "approve")
    check("dave (other team's manager) -> 404", status == 404, f"HTTP {status}")
    _, body = call("GET", f"{api}/requests/{own}/", token=token["admin"])
    check("admin is offered ['approve', 'reject'] on bob's request",
          body.get("available_transitions") == ["approve", "reject"], str(body.get("available_transitions")))
    status, body = act("admin", own, "approve", "Approved for the team lead")
    check("admin approves a manager's own request -> 200, APPROVED",
          status == 200 and body.get("current_state") == "APPROVED", f"HTTP {status}")
    entry = audit()[-1]
    check("that approval is audited as ADMIN acting as ADMIN",
          entry["actor"]["username"] == "admin" and entry["payload"]["acting_roles"] == ["ADMIN"],
          f"{entry['actor']['username']}, {entry['payload']['acting_roles']}")

    print()
    print("All checks passed." if not failures else f"{failures} check(s) FAILED.")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
