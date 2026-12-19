"""
Week 2 smoke test against a RUNNING dev server. Standard library only, so it
works the same on Windows, macOS and Linux.

    python manage.py runserver          # terminal 1
    python scripts/smoke_week2.py        # terminal 2

Options:
    --base-url http://127.0.0.1:8000
    --username alice  --password "FlowGuard!2026"

Exit code 0 means every check passed.
"""

import argparse
import base64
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
        return err.code, json.loads(err.read() or b"{}")


def decode_payload(token):
    payload = token.split(".")[1]
    payload += "=" * (-len(payload) % 4)
    return json.loads(base64.urlsafe_b64decode(payload))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--username", default="alice")
    parser.add_argument("--password", default="FlowGuard!2026")
    args = parser.parse_args()
    base = args.base_url.rstrip("/")
    failures = 0

    def check(label, ok, detail=""):
        nonlocal failures
        failures += not ok
        print(f"[{'PASS' if ok else 'FAIL'}] {label}" + (f"  ({detail})" if detail else ""))

    status, body = call("POST", f"{base}/api/auth/token/",
                        {"username": args.username, "password": args.password})
    check("TC01 login with valid credentials -> 200 + access + refresh",
          status == 200 and {"access", "refresh"} <= set(body), f"HTTP {status}")
    if status != 200:
        print("Cannot continue without a token. Is the server running and seed_demo applied?")
        return 1
    access, refresh = body["access"], body["refresh"]

    status, _ = call("POST", f"{base}/api/auth/token/",
                     {"username": args.username, "password": "definitely-wrong"})
    check("TC02 login with wrong password -> 401", status == 401, f"HTTP {status}")

    status, _ = call("GET", f"{base}/api/me/")
    check("TC03 /api/me/ without token -> 401", status == 401, f"HTTP {status}")

    status, me = call("GET", f"{base}/api/me/", token=access)
    check("/api/me/ with token -> 200", status == 200, f"HTTP {status}")
    print("       profile:", json.dumps(me))

    claims = decode_payload(access)
    lifetime = claims["exp"] - claims["iat"]
    check("access token lifetime is 900 s (15 min)", lifetime == 900, f"{lifetime} s")

    status, body = call("POST", f"{base}/api/auth/token/refresh/", {"refresh": refresh})
    check("refresh -> new access token", status == 200 and "access" in body, f"HTTP {status}")

    status, _ = call("GET", f"{base}/api/me/", token=refresh)
    check("refresh token rejected as access token -> 401", status == 401, f"HTTP {status}")

    header, payload, signature = access.split(".")
    forged = dict(claims, user_id="1")
    forged_payload = base64.urlsafe_b64encode(
        json.dumps(forged, separators=(",", ":")).encode()
    ).decode().rstrip("=")
    status, _ = call("GET", f"{base}/api/me/", token=f"{header}.{forged_payload}.{signature}")
    check("forged token (user_id rewritten) -> 401", status == 401, f"HTTP {status}")

    print()
    print("All checks passed." if not failures else f"{failures} check(s) FAILED.")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
