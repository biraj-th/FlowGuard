# FlowGuard Week 2 bug and error log

Every error, failure or surprise during Week 2, with the real output, the root cause and the fix. Nothing here is invented. Where something was reproduced on purpose, or found by breaking the code on purpose, it is labelled as such.

## Summary

| ID | Type | Where | Status |
|---|---|---|---|
| BUG-01 | Error hit during build | My end-to-end test commands | Fixed |
| BUG-02 | Unexpected behaviour | Login throttle | Explained; design weakness logged for Week 11 |
| BUG-03 | Test-isolation bug | Test suite, throttle counter | Prevented with a fixture; confirmed by breaking it on purpose |
| TRAP-01 | Reproduced on purpose | Custom user model after first migrate | Avoided in FlowGuard |
| TRAP-02 | Found in generated code | Hard-coded `SECRET_KEY` from `startproject` | Fixed |
| LATENT-01 | Found by mutation check | `MeView` crashes with 500 if made public | Left as is, reason below |
| LATENT-02 | Found in review | Self-approval possible (bob) | Must fix in Week 5 |
| LATENT-03 | Found in testing | JWT `user_id` claim is a string | Documented |
| LATENT-04 | Found by `check --deploy` | 4 HTTPS settings unset | Must fix in Week 11 |

**Honest note on the application code:** the Week 2 application code never crashed during the build, and all 26 tests passed on their first run. A suite that has never failed proves little, so three deliberate code-breaking checks (mutations) were run to make sure the tests can fail. See BUG-03 and LATENT-01.

---

## A. Errors hit during the build

### BUG-01: Broken test command produced fake "security works" results

**When:** Step 9, first attempt at the live end-to-end checks (`/api/me/`, token decode, forged token).

**What happened:** the checks printed 401 responses that looked like the API correctly rejecting bad tokens. They were actually caused by my test command sending **no token at all**.

**Real output:**

```
  File "<string>", line 1
    import json;print(json.load(open('login.json'.replace('.json','.json')) if False else json.loads(open('login.json').read().split('\nHTTP')[0])['access'])
                     ^
SyntaxError: '(' was never closed
### 4. /api/me/ with the access token
{"detail":"Authorization header must contain two space-delimited values","code":"bad_authorization_header"}
HTTP 401

### 5. Decode the access token payload
IndexError: list index out of range

### 8. Tampered token (payload user_id changed 2 -> 1, signature kept)
ValueError: not enough values to unpack (expected 3, got 1)
{"detail":"Authorization header must contain two space-delimited values","code":"bad_authorization_header"}
HTTP 401
```

**Root cause:**

1. A hand-written Python one-liner inside a bash `$(...)` had an unbalanced parenthesis, so it raised `SyntaxError`.
2. Bash captured the empty output, so `$ACCESS` was an empty string, and the script kept going because nothing stopped it on error.
3. The header became `Authorization: Bearer ` (nothing after "Bearer"). simplejwt splits the header on spaces, finds one part instead of two, and returns `bad_authorization_header` with 401.

**Why it matters:** a 401 is exactly what a security test hopes to see. A broken test harness that always produces 401 makes every "should be rejected" test pass for the wrong reason. Test 8 (forged token) "passed" without ever sending a forged token.

**Fix:**

- Rewrote the checks as a script file with `set -u`, quoted heredocs for the Python parts, and JSON parsed from stdin instead of from a hand-sliced file. Re-run results were correct (`/api/me/` 200, forged token 401 with `Token is invalid`).
- Then wrote `scripts/smoke_week2.py` (standard library only), which **stops if login does not return a token** before running any "should fail" check.

**Lesson:** before asserting that something is rejected, assert that the precondition held (you really had a valid token). Every negative test needs a positive control.

---

### BUG-02: Login throttle blocked at attempt 4 instead of attempt 11

**When:** Step 9, live throttle check: 12 rapid wrong-password logins as `dave`, with the limit set to 10 per minute.

**Expected:** attempts 1 to 10 return 401, attempts 11 and 12 return 429.

**Real output:**

```
attempt 1 -> HTTP 401
attempt 2 -> HTTP 401
attempt 3 -> HTTP 401
attempt 4 -> HTTP 429
...
attempt 12 -> HTTP 429
{"detail":"Request was throttled. Expected available in 30 seconds."}
```

**Root cause:** DRF's `ScopedRateThrottle` counts **every request** to the `login` scope from the same IP in a sliding 60-second window, whatever the outcome and whichever username is used. Earlier checks in the same minute had already made 7 login calls from 127.0.0.1 (2 in the first curl checks, 1 in the end-to-end script, 3 latency measurements, 1 for the deactivation check). 7 + 3 = 10, so the 4th attempt was the 11th request.

**Is it a bug?** Not in the code: the throttle did what it is built to do. The bug was in my expectation. The automated test `test_login_is_throttled_after_ten_attempts_per_minute`, which starts with an empty counter, confirms exactly 10 allowed and the 11th refused.

**But it exposes real design weaknesses** (carried to the Week 11 checklist):

- Counting successful logins per IP means one office behind NAT shares 10 logins per minute.
- Behind Docker or nginx, every client appears as the proxy's IP unless DRF's `NUM_PROXIES` is set, so one attacker locks out every user.
- Counters live in `LocMemCache`, which is per process. With several Gunicorn workers, the effective limit is several times higher and inconsistent.

**Fix:** no code change for Week 2. Logged in the walkthrough review (item 6). The test suite clears the cache around every test (BUG-03).

---

### BUG-03: Throttle counter leaks between tests

**Type:** test-isolation bug. It was predicted from BUG-02 and prevented before the suite was first run, then **confirmed by deliberately removing the fix** (mutation C).

**Cause:** the throttle stores counters in Django's cache. The test database is rolled back after each test, but **the cache is not**. Logins made by one test count against the next test's limit.

**Real output with the fixture removed:**

```
WARNING  django.request:log.py:293 Too Many Requests: /api/auth/token/
FAILED tests/test_auth.py::test_tampered_token_is_rejected - KeyError: 'access'
FAILED tests/test_auth.py::test_token_stops_working_when_user_is_deactivated
FAILED tests/test_auth.py::test_login_is_throttled_after_ten_attempts_per_minute
3 failed, 23 passed in 7.19s
```

Note how misleading the first failure is: `KeyError: 'access'` looks like a token bug, but the real cause is that login returned 429 with no tokens.

**Fix (in place):** `tests/conftest.py`

```python
@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()
    yield
    cache.clear()
```

**Lesson:** anything that keeps state outside the database (cache, files, module-level variables) is not reset by pytest-django's rollback. You must reset it yourself.

---

## B. Traps reproduced or found on purpose

### TRAP-01: Switching to a custom user model after the first migrate

**Status:** reproduced deliberately in a throwaway project at `/tmp/trap`, which was deleted afterwards. FlowGuard itself never hit this, because `AUTH_USER_MODEL` was set before the first `migrate`.

**Steps:** `startproject`, then `migrate` (creates tables pointing at `auth.User`), then add `accounts.User(AbstractUser)` and `AUTH_USER_MODEL = "accounts.User"`, then `makemigrations`, then `migrate`.

**Real output:**

```
  File ".../django/db/migrations/loader.py", line 327, in check_consistent_history
    raise InconsistentMigrationHistory(
django.db.migrations.exceptions.InconsistentMigrationHistory: Migration admin.0001_initial is applied before its dependency accounts.0001_initial on database 'default'.
```

**Cause:** `admin.0001_initial` creates `django_admin_log` with a foreign key to the user model. Once the custom user exists, that migration depends on `accounts.0001_initial`, but the database already records it as applied, so the history contradicts the dependency graph.

**Fix if it ever happens:** on a dev SQLite database, delete `db.sqlite3` and migrate again. On a database with real users, there is no simple fix: it takes a hand-written migration. Prevention is the only good fix.

---

### TRAP-02: `startproject` writes a real secret key into `settings.py`

**Status:** found in generated code before anything was committed.

**What it looked like:**

```python
SECRET_KEY = "django-insecure-7mg2rq=+*=a$*93!@!a7&3u8h5i-!24n5%y_m(bdqo)74k*6#q"
DEBUG = True
```

(That key was discarded and is not used anywhere.)

**Risk:** committing `settings.py` publishes the key in git history permanently. With it, anyone can forge sessions, password-reset links and, with this project's settings, JWTs for any user.

**Fix:** the key comes from `DJANGO_SECRET_KEY` in `.env`. `.env` is git-ignored. With DEBUG off and no key, Django refuses to start. Verified:

```
django.core.exceptions.ImproperlyConfigured: DJANGO_SECRET_KEY is not set. Copy .env.example to .env and set it, or set DJANGO_DEBUG=True for local development.
```

---

## C. Latent issues (not failing this week, will matter later)

### LATENT-01: `/api/me/` returns 500 if the view is ever made public

**Found by:** mutation B (default permission switched to `AllowAny` on purpose).

**Real output:**

```
accounts.models.User.DoesNotExist: User matching query does not exist.
FAILED tests/test_auth.py::test_tc03_protected_endpoint_without_token_returns_401
```

**Cause:** `MeView.get_object()` runs `User.objects.get(pk=self.request.user.pk)`. For an anonymous caller `pk` is `None`, so the query finds nothing and raises, which becomes a 500.

**Decision:** not changed. The view sets `IsAuthenticated` explicitly and the global default is also `IsAuthenticated`, so the path cannot be reached unless both are removed. A loud 500 on that misconfiguration is better than quietly returning an empty profile. If you disagree, the fix is a one-line `if not request.user.is_authenticated: raise NotAuthenticated`.

### LATENT-02: A manager can approve their own request

**Found by:** design review of the seed data. bob and dave hold EMPLOYEE **and** MANAGER in their own teams. The SDLC report's rule ("manager acts only on own team's requests") allows bob to approve bob's own request.

**Fix due:** Week 5. Add `actor != request.created_by` to the object-level check, plus a test for it.

### LATENT-03: The JWT `user_id` claim is a string

**Found in:** the decoded token, `"user_id": "2"`. simplejwt 5.5 writes the claim as a string. Any client (or test) that compares it with an integer will fail. No action now; keep it in mind for the Week 12 demo client.

### LATENT-04: Four HTTPS deployment warnings

**Found by:** `DJANGO_DEBUG=False python manage.py check --deploy`:

```
security.W004  SECURE_HSTS_SECONDS not set
security.W008  SECURE_SSL_REDIRECT not True
security.W012  SESSION_COOKIE_SECURE not True
security.W016  CSRF_COOKIE_SECURE not True
```

**Fix due:** Week 11, once it is clear where TLS is terminated. Setting HSTS too early can lock browsers out of the site.

---

## D. Windows pitfalls to expect (NOT reproduced in this build)

The build ran on Linux. These are well-known problems on Windows, which your machine runs. They are listed so you recognise them, **not** because they happened here.

| Symptom | Cause | Fix |
|---|---|---|
| `Activate.ps1 cannot be loaded because running scripts is disabled` | PowerShell execution policy | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once |
| `py -3.12` says no such Python | 3.12 not installed | Install Python 3.12 from python.org, or use Python 3.13 (Django 5.2 supports it) |
| `curl -X POST ...` fails with a parameter error | In Windows PowerShell 5.1 `curl` means `Invoke-WebRequest` | Use `curl.exe`, `Invoke-RestMethod`, or `scripts\smoke_week2.py` |
| `Error: That port is already in use.` | Something else is on port 8000 | `python manage.py runserver 8001` and pass `--base-url http://127.0.0.1:8001` to the smoke script |
| Login returns 429 while testing by hand | BUG-02: 10 logins per minute per IP | Wait 60 s, or set `LOGIN_THROTTLE_RATE=100/min` in `.env` for local testing |
