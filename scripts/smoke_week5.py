"""
Week 5 smoke test against a RUNNING dev server (after `seed_demo`).
Standard library only; works on Windows, macOS and Linux.

    python manage.py runserver          # terminal 1
    python scripts/smoke_week5.py        # terminal 2

Checks the object-level rules (team scope, drafts belong to their creator,
no self-approval) and the request history endpoint. It also SHOWS, without
failing, who may approve a manager's own request (ADMIN, since Week 6).
"""

import argparse
import json
import sys
import urllib.error
import urllib.request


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
            print(f"Login as {user} failed (HTTP {status}). Run seed_demo, or wait a minute (throttle).")
            return 1
        token[user] = body["access"]

    def get(user, path):
        return call("GET", f"{api}{path}", token=token[user])

    def act(user, rid, name, comment=None):
        body = {"transition": name, **({"comment": comment} if comment is not None else {})}
        return call("POST", f"{api}/requests/{rid}/transition/", body, token[user])

    def create(user, title):
        _, workflows = get(user, "/workflows/")
        leave = next(w for w in workflows["results"] if w["name"] == "Leave approval")  # paginated (Week 10)
        _, body = call("POST", f"{api}/requests/", {"workflow": leave["id"], "title": title}, token[user])
        return body["id"]

    rid = create("alice", "Leave 5-6 Jan")

    def refused(status, body):
        return status == 403 and body.get("code") == "not_permitted_on_request"

    status, body = act("bob", rid, "submit")
    check("bob submits alice's draft -> 403 not_permitted_on_request",
          refused(status, body), f"HTTP {status}: {body.get('detail')}")

    status, body = act("alice", rid, "submit", "Family visit")
    check("alice submits with a comment -> 200, PENDING",
          status == 200 and body["current_state"] == "PENDING", f"HTTP {status}")

    for label, path in (("detail", f"/requests/{rid}/"), ("history", f"/requests/{rid}/history/")):
        status, _ = get("dave", path)
        check(f"dave (Sales manager) GET {label} of alice's request -> 404", status == 404, f"HTTP {status}")
    status, _ = act("dave", rid, "approve")
    check("dave approves alice's request -> 404 (TC07, cross-team blocked)", status == 404, f"HTTP {status}")

    status, body = get("bob", f"/requests/{rid}/")
    check("bob (Engineering manager) is offered ['approve', 'reject']",
          body.get("available_transitions") == ["approve", "reject"], str(body.get("available_transitions")))

    status, body = act("bob", rid, "approve", "Enjoy")
    check("bob approves -> 200, APPROVED",
          status == 200 and body["current_state"] == "APPROVED", f"HTTP {status}")

    status, history = get("alice", f"/requests/{rid}/history/")
    rows = [(h["transition"], h["actor"]["username"], h["from_state"], h["to_state"], h["comment"])
            for h in history] if status == 200 else history
    check("alice reads the history: submit then approve, with comments",
          rows == [("submit", "alice", "DRAFT", "PENDING", "Family visit"),
                   ("approve", "bob", "PENDING", "APPROVED", "Enjoy")], str(rows))

    status, _ = get("frank", f"/requests/{rid}/history/")
    check("frank (FINANCE, sees all teams) reads it -> 200", status == 200, f"HTTP {status}")

    status, _ = get("carol", f"/requests/{rid}/history/")
    check("carol (other employee) reads it -> 404", status == 404, f"HTTP {status}")

    status, _ = call("POST", f"{api}/requests/{rid}/history/", {}, token["bob"])
    check("POST to history -> 405 (read-only)", status == 405, f"HTTP {status}")

    own = create("bob", "bob's own leave")
    act("bob", own, "submit")
    status, body = get("bob", f"/requests/{own}/")
    check("bob is offered nothing on their own pending request",
          body.get("available_transitions") == [], str(body.get("available_transitions")))
    status, body = act("bob", own, "approve")
    # Week 6: a manager's own request goes to ADMIN, so the role check refuses first.
    check("bob approves their own request -> 403",
          status == 403, f"HTTP {status}: {body.get('detail')}")

    sales = create("carol", "carol's leave")
    act("carol", sales, "submit")
    status, body = act("dave", sales, "approve")
    check("dave approves carol's request (own team) -> 200", status == 200, f"HTTP {status}")

    # Week 5 gap, closed in Week 6 (ADMIN approves; see smoke_week6.py). Shown, not counted.
    status_dave, _ = act("dave", own, "approve")
    status_frank, _ = act("frank", own, "approve")
    print(f"[INFO] bob's own request: dave -> HTTP {status_dave}, frank -> HTTP {status_frank};"
          " since Week 6 ADMIN approves it.")

    print()
    print("All checks passed." if not failures else f"{failures} check(s) FAILED.")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
