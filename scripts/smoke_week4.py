"""
Week 4 smoke test against a RUNNING dev server (after `seed_demo`).
Standard library only; works on Windows, macOS and Linux.

    python manage.py runserver          # terminal 1
    python scripts/smoke_week4.py        # terminal 2

Walks one leave request through submit and approve, and checks that the
wrong roles get 403 and invisible requests get 404. It also SHOWS (without
failing) the two gaps that Week 5 closes: cross-team approval and self-approval.
"""

import argparse
import json
import sys
import urllib.error
import urllib.request


def call(method, url, body=None, token=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None, method=method)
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
    for user in ("alice", "bob", "carol", "dave", "frank"):
        status, body = call("POST", f"{api}/auth/token/", {"username": user, "password": args.password})
        if status != 200:
            print(f"Login as {user} failed (HTTP {status}). Run seed_demo, or wait a minute (login throttle).")
            return 1
        token[user] = body["access"]

    def act(user, rid, name):
        return call("POST", f"{api}/requests/{rid}/transition/", {"transition": name}, token[user])

    _, workflows = call("GET", f"{api}/workflows/", token=token["alice"])
    leave = next(w for w in workflows["results"] if w["name"] == "Leave approval")  # paginated (Week 10)

    status, req = call("POST", f"{api}/requests/", {"workflow": leave["id"], "title": "Leave 2-3 Jan",
                                                    "data": {"days": 2}}, token["alice"])
    check("alice creates a leave request -> 201, DRAFT, can 'submit'",
          status == 201 and req["current_state"] == "DRAFT" and req["available_transitions"] == ["submit"],
          f"HTTP {status}, id {req.get('id')}")
    rid = req["id"]

    status, _ = call("GET", f"{api}/requests/{rid}/", token=token["carol"])
    check("carol (other employee) cannot see it -> 404", status == 404, f"HTTP {status}")

    status, body = act("bob", rid, "approve")
    check("bob approves a DRAFT (skips submit) -> 400", status == 400, f"HTTP {status}: {body.get('detail')}")

    status, body = act("alice", rid, "submit")
    check("alice submits -> 200, PENDING", status == 200 and body["current_state"] == "PENDING", f"HTTP {status}")

    status, body = act("alice", rid, "approve")
    check("alice (EMPLOYEE) approves -> 403", status == 403, f"HTTP {status}: {body.get('detail')}")

    status, body = act("frank", rid, "approve")
    check("frank (FINANCE) approves leave -> 403", status == 403, f"HTTP {status}")

    status, body = call("GET", f"{api}/requests/{rid}/", token=token["bob"])
    check("bob sees available_transitions ['approve', 'reject']",
          body.get("available_transitions") == ["approve", "reject"], str(body.get("available_transitions")))

    status, body = act("bob", rid, "approve")
    check("bob (MANAGER, same team) approves -> 200, APPROVED, final",
          status == 200 and body["current_state"] == "APPROVED" and body["is_final"], f"HTTP {status}")

    status, body = act("bob", rid, "approve")
    check("approve again -> 400 invalid_transition", status == 400 and body.get("code") == "invalid_transition",
          f"HTTP {status}")

    status, _ = call("PATCH", f"{api}/requests/{rid}/", {"current_state": "DRAFT"}, token["bob"])
    check("PATCH current_state directly -> 405", status == 405, f"HTTP {status}")

    # Known gaps, closed in Week 5. Shown, not counted as failures.
    _, other = call("POST", f"{api}/requests/", {"workflow": leave["id"], "title": "Gap demo"}, token["alice"])
    act("alice", other["id"], "submit")
    status, _ = act("dave", other["id"], "approve")
    print(f"[GAP ] dave (Sales manager) approves alice's Engineering request -> HTTP {status}"
          " (Week 5 makes this 404)")
    _, own = call("POST", f"{api}/requests/", {"workflow": leave["id"], "title": "bob's own"}, token["bob"])
    act("bob", own["id"], "submit")
    status, _ = act("bob", own["id"], "approve")
    print(f"[GAP ] bob approves his own request -> HTTP {status} (Week 5 makes this 403)")

    print()
    print("All checks passed." if not failures else f"{failures} check(s) FAILED.")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
