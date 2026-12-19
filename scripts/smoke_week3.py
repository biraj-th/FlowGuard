"""
Week 3 smoke test against a RUNNING dev server (after `seed_demo`).
Standard library only; works on Windows, macOS and Linux.

    python manage.py runserver          # terminal 1
    python scripts/smoke_week3.py        # terminal 2

It logs in as admin and as alice (demo password by default), then checks
that the admin can define a workflow through the API and alice cannot.
The workflow it creates is called "Half-day leave (smoke <timestamp>)", so
the script can be re-run without clashing with earlier runs.
"""

import argparse
import copy
import json
import sys
import time
import urllib.error
import urllib.request

LEAVE = {
    "description": "Half-day leave, defined by the Week 3 smoke script.",
    "is_active": True,
    "states": [
        {"name": "DRAFT", "is_initial": True},
        {"name": "PENDING"},
        {"name": "APPROVED", "is_final": True},
        {"name": "REJECTED", "is_final": True},
    ],
    "transitions": [
        {"name": "submit", "from_state": "DRAFT", "to_state": "PENDING", "allowed_roles": ["EMPLOYEE"]},
        {"name": "approve", "from_state": "PENDING", "to_state": "APPROVED", "allowed_roles": ["MANAGER"]},
        {"name": "reject", "from_state": "PENDING", "to_state": "REJECTED", "allowed_roles": ["MANAGER"]},
    ],
}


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
    base = args.base_url.rstrip("/")
    url = f"{base}/api/workflows/"
    failures = 0

    def check(label, ok, detail=""):
        nonlocal failures
        failures += not ok
        print(f"[{'PASS' if ok else 'FAIL'}] {label}" + (f"  ({detail})" if detail else ""))

    tokens = {}
    for user in ("admin", "alice"):
        status, body = call("POST", f"{base}/api/auth/token/", {"username": user, "password": args.password})
        if status != 200:
            print(f"Login as {user} failed (HTTP {status}). Did you run seed_demo? Stopping.")
            return 1
        tokens[user] = body["access"]

    status, body = call("GET", url, token=tokens["alice"])
    names = [w["name"] for w in body["results"]] if status == 200 else []  # paginated since Week 10
    check("alice can list workflows and sees the seeded 'Leave approval'",
          status == 200 and "Leave approval" in names, f"HTTP {status}, {names}")

    name = f"Half-day leave (smoke {int(time.time())})"
    definition = dict(copy.deepcopy(LEAVE), name=name)

    status, _ = call("POST", url, definition, token=tokens["alice"])
    check("alice (EMPLOYEE) cannot create a workflow -> 403", status == 403, f"HTTP {status}")

    broken = copy.deepcopy(definition)
    broken["states"][0]["is_initial"] = False
    broken["transitions"][1]["allowed_roles"] = ["BOSS"]
    status, body = call("POST", url, broken, token=tokens["admin"])
    check("admin posts a broken definition -> 400 listing every problem", status == 400, f"HTTP {status}")
    for problem in body.get("definition", []):
        print("       -", problem)

    status, body = call("POST", url, definition, token=tokens["admin"])
    check("admin defines a new leave workflow -> 201", status == 201, f"HTTP {status}")
    if status == 201:
        print("       created:", json.dumps({k: body[k] for k in ("id", "name")}))
        print("       states:", [s["name"] for s in body["states"]])
        print("       transitions:", [f"{t['from_state']} --{t['name']}--> {t['to_state']} {t['allowed_roles']}"
                                     for t in body["transitions"]])
        status2, detail = call("GET", f"{url}{body['id']}/", token=tokens["alice"])
        check("alice reads it back, identical to what admin posted", status2 == 200 and detail == body,
              f"HTTP {status2}")
        status3, _ = call("PATCH", f"{url}{body['id']}/", {"is_active": False}, token=tokens["admin"])
        check("PATCH is not allowed, even for admin -> 405", status3 == 405, f"HTTP {status3}")

    status, body = call("POST", url, definition, token=tokens["admin"])
    check("same name again -> 400", status == 400, f"HTTP {status}: {body.get('name')}")

    print()
    print("All checks passed." if not failures else f"{failures} check(s) FAILED.")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
