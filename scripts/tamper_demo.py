"""
Day 6 tamper demonstration against a RUNNING dev server (after `seed_demo`).

    python manage.py runserver            # terminal 1
    python scripts/tamper_demo.py         # terminal 2, same folder and settings

It plays the attacker: it edits and deletes audit rows DIRECTLY in the
database with SQL, bypassing Django, then asks the server's verification
endpoint what it sees. Every change is put back afterwards, so the chain ends
exactly as it started (the last check proves it).

It opens the database through the project's settings, so run it from the
project folder with the same environment as the server (.env: the same
POSTGRES_* variables, or DATABASE=sqlite and SQLITE_PATH).
It refuses to run unless DEBUG is on: never point it at real data.
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from django.db import connection  # noqa: E402

from audit.models import AuditEntry  # noqa: E402
from audit.services import entry_hash  # noqa: E402

TABLE = AuditEntry._meta.db_table


def call(method, url, body=None, token=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read() or b"{}")


def sql(statement, *params):
    with connection.cursor() as cursor:
        cursor.execute(statement, params)
        return cursor.fetchall() if cursor.description else None


def row(sequence):
    """The entry's raw columns, exactly as stored, to put back afterwards."""
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT * FROM {TABLE} WHERE sequence = %s", [sequence])
        columns = [c[0] for c in cursor.description]
        values = cursor.fetchone()
    return {c: json.dumps(v) if isinstance(v, dict) else v for c, v in zip(columns, values, strict=True)}


def put_back(saved):
    sql(f"DELETE FROM {TABLE} WHERE sequence = %s", saved["sequence"])
    columns, marks = ", ".join(saved), ", ".join(["%s"] * len(saved))
    sql(f"INSERT INTO {TABLE} ({columns}) VALUES ({marks})", *saved.values())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--password", default="FlowGuard!2026")
    args = parser.parse_args()
    if not settings.DEBUG:
        print("Refusing to run: DEBUG is off. This script edits the database behind Django's back.")
        return 2
    api = args.base_url.rstrip("/") + "/api"
    failures = 0

    def check(label, ok, detail=""):
        nonlocal failures
        failures += not ok
        print(f"[{'PASS' if ok else 'FAIL'}] {label}" + (f"  ({detail})" if detail else ""))

    token = {}
    for user in ("admin", "alice", "bob"):
        status, body = call("POST", f"{api}/auth/token/", {"username": user, "password": args.password})
        if status != 200:
            print(f"Login as {user} failed (HTTP {status}). Run seed_demo, or wait a minute (throttle).")
            return 1
        token[user] = body["access"]

    def verify():
        return call("GET", f"{api}/audit/verify/", token=token["admin"])[1]

    def show(result):
        if result.get("valid"):
            return f"valid, {result['checked']} entries"
        return f"broken at #{result.get('broken_at')}: {result.get('error')}, {result.get('detail')}"

    start = verify()
    check("the chain verifies before we touch it (TC12)", start.get("valid") is True, show(start))
    if not start.get("valid"):
        print("The chain is already broken; not tampering with it further.")
        return 1

    # Fresh activity, so the target entry has entries after it.
    _, workflows = call("GET", f"{api}/workflows/", token=token["alice"])
    leave = next(w for w in workflows["results"] if w["name"] == "Leave approval")  # paginated (Day 9)
    body = {"workflow": leave["id"], "title": "Leave 2-3 Feb"}
    _, created = call("POST", f"{api}/requests/", body, token["alice"])
    rid = created["id"]
    call("POST", f"{api}/requests/{rid}/transition/", {"transition": "submit"}, token["alice"])
    call("POST", f"{api}/requests/{rid}/transition/", {"transition": "approve"}, token["bob"])
    k = AuditEntry.objects.get(action="request.created", entity_id=str(rid)).sequence
    anchor = verify()
    print(f"\nTarget: entry #{k}, alice's request.created. "
          f"Anchor written down: last_hash {anchor['last_hash'][:16]}...\n")

    original = row(k)
    try:
        sql(f"UPDATE {TABLE} SET payload = %s WHERE sequence = %s", '{"title": "Leave 2-28 Feb"}', k)
        result = verify()
        check(f"edit entry #{k}'s payload in SQL -> reported at #{k} (TC13)",
              (result.get("broken_at"), result.get("error")) == (k, "hash_mismatch"), show(result))
    finally:
        put_back(original)
    result = verify()
    check("put back -> valid again", result.get("valid") is True, show(result))

    try:
        forged = AuditEntry.objects.get(sequence=k)
        forged.payload = {"title": "Leave 2-28 Feb"}
        sql(f"UPDATE {TABLE} SET payload = %s, hash = %s WHERE sequence = %s",
            json.dumps(forged.payload), entry_hash(forged), k)
        result = verify()
        check(f"edit AND re-hash entry #{k} -> reported at #{k + 1}, which still points at the old hash",
              (result.get("broken_at"), result.get("error")) == (k + 1, "prev_hash_mismatch"), show(result))
    finally:
        put_back(original)

    try:
        sql(f"DELETE FROM {TABLE} WHERE sequence = %s", k)
        result = verify()
        check(f"delete entry #{k} -> reported at #{k + 1} (TC14)",
              (result.get("broken_at"), result.get("error")) == (k + 1, "sequence_gap"), show(result))
    finally:
        put_back(original)
    result = verify()
    check("put back -> valid again", result.get("valid") is True, show(result))

    status, _ = call("GET", f"{api}/audit/verify/", token=token["alice"])
    check("alice asks to verify -> 403", status == 403, f"HTTP {status}")

    print("\nWhat the chain cannot see (report 4.4, 8.1):")
    newest = row(anchor["checked"])
    try:
        sql(f"DELETE FROM {TABLE} WHERE sequence = %s", newest["sequence"])
        result = verify()
        print(f"[INFO] delete the NEWEST entry #{newest['sequence']} -> {show(result)}. Not detected; "
              f"only the anchor shows it (last_hash now {str(result.get('last_hash'))[:16]}...).")
    finally:
        put_back(newest)
    state = sql("SELECT current_state_id FROM workflows_request WHERE id = %s", rid)[0][0]
    try:
        sql("UPDATE workflows_request SET current_state_id = "
            "(SELECT id FROM workflows_state WHERE workflow_id = %s AND name = 'REJECTED') WHERE id = %s",
            leave["id"], rid)
        _, detail = call("GET", f"{api}/requests/{rid}/", token=token["alice"])
        result = verify()
        print(f"[INFO] set request {rid} to {detail.get('current_state')} in SQL -> chain {show(result)}. "
              "The chain protects the log, not the business tables.")
    finally:
        sql("UPDATE workflows_request SET current_state_id = %s WHERE id = %s", state, rid)

    end = verify()
    check("everything put back: same entries, same last hash as the anchor",
          end.get("valid") is True and end.get("last_hash") == anchor["last_hash"], show(end))

    print()
    print("All checks passed." if not failures else f"{failures} check(s) FAILED.")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
