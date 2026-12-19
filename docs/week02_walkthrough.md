# FlowGuard Week 2 walkthrough: setup, custom User, Team, Role, JWT login

**Done when (from the plan):** a user can log in and get a token.

**Status: done and verified.** `alice` logs in at `POST /api/auth/token/`, gets an access token (15 min) and a refresh token (1 day), and `GET /api/me/` returns her team and roles. 26 automated tests pass. A smoke script against the live server passes 8 of 8 checks. As a clean-room check, the delivered folder was copied into an empty directory and rebuilt from scratch following this document: `makemigrations --check` found no missing migrations, 26 tests passed, and the smoke script passed.

This document covers every step in order, so you can rebuild Week 2 from an empty folder and check each claim yourself. All outputs quoted here were captured during the real build on 13 Dec 2026. Nothing below is invented.

---

## Contents

1. [Decisions made before writing code](#1-decisions-made-before-writing-code)
2. [Final folder structure](#2-final-folder-structure)
3. [Step 1: virtual environment and dependencies](#step-1-virtual-environment-and-dependencies)
4. [Step 2: scaffold the project and the accounts app](#step-2-scaffold-the-project-and-the-accounts-app)
5. [Step 3: settings](#step-3-settings-configsettingspy)
6. [Step 4: models (Team, Role, User)](#step-4-models-accountsmodelspy)
7. [Step 5: admin site](#step-5-admin-site-accountsadminpy)
8. [Step 6: serializer, views, URLs](#step-6-serializer-views-urls)
9. [Step 7: seed_demo command](#step-7-the-seed_demo-command)
10. [Step 8: migrations](#step-8-migrations)
11. [Step 9: end-to-end login test on the live server](#step-9-end-to-end-login-test-on-the-live-server)
12. [Step 10: automated tests](#step-10-automated-tests)
13. [Step 11: proving the tests are not fake (mutation checks)](#step-11-proving-the-tests-are-not-fake-mutation-checks)
14. [Step 12: deployment check and committing](#step-12-deployment-check-and-committing)
15. [How to verify Week 2 yourself in 10 minutes](#how-to-verify-week-2-yourself-in-10-minutes)
16. [Where this design will fail (tech-lead review)](#where-this-design-will-fail-tech-lead-review)
17. [What Week 3 builds on](#what-week-3-builds-on)

---

## 1. Decisions made before writing code

| Decision | Choice | Why |
|---|---|---|
| Python | 3.12.3 | The SDLC report names 3.12. |
| Django | **5.2.20 (LTS)**, not 6.1 | The report says "Django 5". 5.2 is the long-term-support line, patched until April 2028, so it outlives the project. Django 6.1.4 is the newest release, but nothing in this project needs it. |
| DRF | 3.18.3 | Latest; supports Django 5.2. |
| JWT library | djangorestframework-simplejwt 5.5.1 | Named in the report; latest release. |
| Env loading | python-dotenv 1.2.4 | Reads `.env` for local dev. Real env vars win, so Docker (Week 11) can override. |
| Tests | pytest 9.2.0 + pytest-django 4.14.0 | Named in the report. |
| Database | SQLite | The report switches to PostgreSQL in Week 10. See the review section for why that is risky. |
| Build order | Custom user model **before** the first `migrate` | Top risk in the report's risk register. Step 8 reproduces what happens if you get this wrong. |

### Deviations from the SDLC report (deliberate)

1. **`Role.name` is a validated free-text code, not a fixed choices list.** The report lists roles as `(EMPLOYEE, MANAGER, FINANCE, ADMIN)`. Hard-coding those as Django `choices` would mean a new workflow that needs, say, an `HR_PARTNER` role requires a code change and a migration. That breaks NFR6 ("adding a new workflow requires no code change"). So the name is any `UPPER_SNAKE_CASE` code, and the four built-in names live in a `RoleName` constants class.
2. **Login is rate-limited** (10 attempts per minute per IP). Not in the report. Without it, `/api/auth/token/` allows unlimited password guessing. It has its own problems (see the review section and BUG-02).
3. **A cross-platform smoke script** (`scripts/smoke_week2.py`) was added so you can check the live server on Windows without bash or curl quoting problems.
4. **Tests are split** into `tests/test_auth.py` (HTTP and tokens) and `tests/test_accounts.py` (models and seed command). The report only names `test_auth.py`.

---

## 2. Final folder structure

```
FlowGuard/
├── .env.example            # template for .env (committed)
├── .gitignore              # keeps .env, db.sqlite3, .venv out of git
├── manage.py
├── pytest.ini              # points pytest at config.settings and tests/
├── requirements.txt        # pinned versions
├── config/                 # project package: settings, root URLs, WSGI/ASGI
│   ├── settings.py
│   ├── urls.py
│   ├── asgi.py
│   └── wsgi.py
├── accounts/               # identity app: Team, Role, User, JWT login, /api/me/
│   ├── models.py
│   ├── admin.py
│   ├── serializers.py
│   ├── views.py
│   ├── urls.py
│   ├── migrations/0001_initial.py
│   └── management/commands/seed_demo.py
├── tests/
│   ├── conftest.py         # shared fixtures
│   ├── test_auth.py        # 14 tests
│   └── test_accounts.py    # 12 tests (5 are one parametrised test)
├── scripts/
│   └── smoke_week2.py       # checks a running server
└── docs/
    ├── week02_walkthrough.md # this file
    └── week02_bugs.md        # every error hit, cause and fix
```

The report's structure (`config/`, `accounts/`, `workflows/`, `audit/`, `tests/`) is followed. `workflows/` and `audit/` arrive in Weeks 3 and 6.

Not delivered (you create them locally): `.venv/`, `.env`, `db.sqlite3`. They are machine-specific or secret.

---

## Step 1: virtual environment and dependencies

A virtual environment keeps this project's packages separate from every other Python project on your machine.

**Windows (PowerShell)**, which is what your computer runs:

```powershell
cd path\to\FlowGuard
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
# If PowerShell refuses to run the script, once per user:
#   Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
python -m pip install --upgrade pip
pip install -r requirements.txt
```

**macOS / Linux:**

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

What got installed (`pip freeze` after install):

```
asgiref==3.13.0
Django==5.2.20
djangorestframework==3.18.3
djangorestframework_simplejwt==5.5.1
PyJWT==2.15.1
pytest==9.2.0
pytest-django==4.14.0
python-dotenv==1.2.4
sqlparse==0.6.1
```

**Why pin exact versions:** `Django>=5` this week and `Django>=5` in three months can install different code. Pinning makes "works on my machine" mean the same thing on every machine.

---

## Step 2: scaffold the project and the accounts app

```bash
django-admin startproject config .
python manage.py startapp accounts
```

- The trailing `.` matters. Without it Django creates `config/config/settings.py`, one extra folder level that every later path has to account for.
- The project package is called `config` (as in the report) rather than `flowguard`, so it is obvious that the folder holds configuration, not business logic.
- `accounts/tests.py` was deleted, because all tests live in the top-level `tests/` folder.

**Trap spotted here:** `startproject` writes a real-looking `SECRET_KEY = "django-insecure-..."` straight into `settings.py`. If that file is committed, the key is public forever (git history keeps it). Step 3 removes it.

---

## Step 3: settings (`config/settings.py`)

Open the file alongside this section. What changed from Django's default, and why:

### 3.1 Secrets come from the environment

```python
load_dotenv(BASE_DIR / ".env", override=False)
DEBUG = env_bool("DJANGO_DEBUG", default=False)
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = "django-insecure-dev-only-change-me"
    else:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY is not set. ...")
```

- **DEBUG defaults to False.** If someone forgets to set it in production, the safe value applies. The opposite default is how debug pages full of settings and stack traces end up public.
- **No key + DEBUG off = refuse to start.** Verified in step 12: it raises `ImproperlyConfigured`.
- The dev fallback key exists only so a fresh clone runs with `DJANGO_DEBUG=True`. It can never be used with DEBUG off.

Create your `.env`:

```powershell
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(50))"
# paste the output after DJANGO_SECRET_KEY= in .env
```

### 3.2 Apps

`rest_framework`, `rest_framework_simplejwt` and `accounts` are added to `INSTALLED_APPS`.

### 3.3 The custom user model

```python
AUTH_USER_MODEL = "accounts.User"
```

This line must exist **before the first `migrate`**. Django's built-in tables (`admin`, `auth`) hold foreign keys to the user table. If they are created pointing at `auth.User`, switching later breaks the migration history. Step 8 shows the exact error.

### 3.4 Password hashing (NFR1)

```python
PASSWORD_HASHERS = ["django.contrib.auth.hashers.PBKDF2PasswordHasher"]
```

PBKDF2-SHA256 is Django's default anyway. It is listed explicitly so a reviewer can see the choice. Django 5.2 runs **1,000,000 iterations**. Stored hashes look like `pbkdf2_sha256$1000000$<salt>$<hash>`, and each password gets its own random salt.

### 3.5 DRF: JWT only, deny by default (NFR2)

```python
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": ("rest_framework.permissions.IsAuthenticated",),
    "DEFAULT_THROTTLE_RATES": {"login": os.environ.get("LOGIN_THROTTLE_RATE", "10/min")},
}
```

- **Deny by default.** Every new endpoint added in Weeks 3 to 10 requires a valid token unless someone deliberately opens it. The login view is open because simplejwt sets `permission_classes = ()` on it.
- **Session authentication is left out on purpose.** With it, the API would accept both cookies and tokens, and cookie requests bring CSRF rules with them. One auth path is easier to reason about. The cost is that the DRF browsable API cannot log you in; use Swagger (Week 10) or the smoke script.

### 3.6 Simple JWT (NFR1)

```python
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=15),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=1),
    "ROTATE_REFRESH_TOKENS": False,
    "AUTH_HEADER_TYPES": ("Bearer",),
    "UPDATE_LAST_LOGIN": False,
    "SIGNING_KEY": os.environ.get("JWT_SIGNING_KEY") or SECRET_KEY,
    "ALGORITHM": "HS256",
}
```

- Access token: 15 minutes, as NFR1 requires. Verified: `exp - iat = 900`.
- Refresh token: 1 day. Used only to get new access tokens.
- `UPDATE_LAST_LOGIN` is off. Turning it on adds a database write to every login, and simplejwt's docs warn that this makes the login endpoint easier to abuse.
- `JWT_SIGNING_KEY` lets you sign tokens with a key that is not `SECRET_KEY`. See the review section for why that matters.

---

## Step 4: models (`accounts/models.py`)

```
Team 1 ──< User >──< Role
   (SET NULL)    (many-to-many)
```

### Team

```python
class Team(models.Model):
    name = models.CharField(max_length=100, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)
```

### Role

```python
class Role(models.Model):
    name = models.CharField(max_length=50, unique=True, validators=[role_code_validator])
    description = models.CharField(max_length=255, blank=True)
```

- `role_code_validator` accepts `^[A-Z][A-Z0-9_]*$`, so `MANAGER` and `HR_PARTNER` pass while `manager`, `Manager`, `1ADMIN` and `HR PARTNER` are rejected. Tested.
- Why a model and not a Django `Group`: groups bundle model permissions (`add_user`, `change_team` and so on). A FlowGuard role is a business concept that Week 3's `Transition.allowed_roles` points at directly. A separate model makes that link explicit.
- `RoleName.EMPLOYEE` etc. are constants. Code should use them instead of typing `"MANAGER"` by hand, where a typo fails silently.

### User

```python
class User(AbstractUser):
    team = models.ForeignKey(Team, on_delete=models.SET_NULL, null=True, blank=True,
                             related_name="members")
    roles = models.ManyToManyField(Role, blank=True, related_name="users")

    def role_names(self) -> set[str]: ...
    def has_role(self, *names: str) -> bool: ...
```

- **Extends `AbstractUser`**, so it keeps username, password, email, `is_active`, `is_staff`, `is_superuser` and Django's admin integration.
- **`team` uses `SET_NULL`**: deleting a team keeps its members (tested). Approval history must survive re-organisations.
- **`roles` is many-to-many**, because the report says a user may hold several roles (a finance manager holds both MANAGER and FINANCE).
- **`has_role("MANAGER", "FINANCE")`** means "holds at least one of these". Week 4's permission checks will call it.

---

## Step 5: admin site (`accounts/admin.py`)

This covers FR2: the admin creates teams and roles and assigns users to them.

- `UserAdmin` extends Django's stock user admin and adds a **FlowGuard** section with `team` and `roles` to both the edit and the add form. `roles` uses a two-box picker (`filter_horizontal`).
- The user list shows team, roles, active and staff, and filters by team and role. `prefetch_related("roles")` and `list_select_related` keep it at a fixed number of queries no matter how many users are listed.
- `TeamAdmin` shows a member count, computed in the same query with `annotate(Count("members"))`.

Verified with Django's test client as the `admin` user. Every page returned 200, and the user change form contains both fields:

```
200 /admin/
200 /admin/accounts/user/
200 /admin/accounts/team/
200 /admin/accounts/role/
200 /admin/accounts/user/3/change/
200 /admin/accounts/user/add/
team field present: True | roles field present: True
```

---

## Step 6: serializer, views, URLs

### Endpoints delivered in Week 2

| Method | URL | Auth | Returns |
|---|---|---|---|
| POST | `/api/auth/token/` | none (rate-limited) | `{"access", "refresh"}` or 401 |
| POST | `/api/auth/token/refresh/` | refresh token in body | `{"access"}` |
| GET | `/api/me/` | Bearer access token | id, username, email, names, team, roles |
| GET | `/admin/` | Django session (is_staff) | admin site |

### `accounts/serializers.py`

`MeSerializer` returns `team` as `{"id", "name"}` and `roles` as a sorted list of names. Every field is read-only, and the password hash is never included (tested).

### `accounts/views.py`

- `LoginView` subclasses simplejwt's `TokenObtainPairView` and only adds `ScopedRateThrottle` with scope `login`.
- `MeView` re-reads the user with `select_related("team").prefetch_related("roles")`. That is 2 queries instead of 1 plus 1 per relation.

### URLs

`config/urls.py` mounts `admin/` and includes `accounts.urls` under `api/`.

---

## Step 7: the seed_demo command

`python manage.py seed_demo` creates demo data. The report requires it to be safely repeatable, so it uses `get_or_create` throughout.

| User | Team | Roles | Django admin access |
|---|---|---|---|
| admin | none | ADMIN | yes (is_staff + is_superuser) |
| alice | Engineering | EMPLOYEE | no |
| bob | Engineering | EMPLOYEE, MANAGER | no |
| carol | Sales | EMPLOYEE | no |
| dave | Sales | EMPLOYEE, MANAGER | no |
| frank | Finance | EMPLOYEE, FINANCE | no |

Password rules:

- `--password X`, or the `DEMO_PASSWORD` env var, or, **only when DEBUG is on**, the dev password `FlowGuard!2026`.
- With DEBUG off and no password given, the command refuses to run (tested). A deployment should never contain users with a password printed in a README.
- Passwords are set **only when a user is created**. Re-running never resets a password someone changed. Team and roles **are** re-synced every run.

Real output, run twice:

```
seed_demo: created 4 roles, 3 teams, 6 users (existing rows left in place).
Demo users use the dev password 'FlowGuard!2026'. Never run this against a real deployment.
seed_demo: created 0 roles, 0 teams, 0 users (existing rows left in place).
```

State after seeding (the hash prefix proves PBKDF2 with 1,000,000 iterations):

```
admin  team=None roles=['ADMIN'] staff=True hash=pbkdf2_sha256$1000000$...
alice  team=Engineering roles=['EMPLOYEE'] staff=False hash=pbkdf2_sha256$1000000$...
bob    team=Engineering roles=['EMPLOYEE', 'MANAGER'] staff=False hash=pbkdf2_sha256$1000000$...
carol  team=Sales roles=['EMPLOYEE'] staff=False hash=pbkdf2_sha256$1000000$...
dave   team=Sales roles=['EMPLOYEE', 'MANAGER'] staff=False hash=pbkdf2_sha256$1000000$...
frank  team=Finance roles=['EMPLOYEE', 'FINANCE'] staff=False hash=pbkdf2_sha256$1000000$...
```

---

## Step 8: migrations

Order used: `check`, then `makemigrations accounts`, then `migrate`.

```
$ python manage.py check
System check identified no issues (0 silenced).

$ python manage.py makemigrations accounts
Migrations for 'accounts':
  accounts/migrations/0001_initial.py
    + Create model Role
    + Create model Team
    + Create model User

$ python manage.py migrate
  ...
  Applying auth.0012_alter_user_first_name_max_length... OK
  Applying accounts.0001_initial... OK
  Applying admin.0001_initial... OK
  ...
```

Note the order: `accounts.0001_initial` is applied **before** `admin.0001_initial`, because the admin log table has a foreign key to our user table.

### What happens if you migrate before creating the custom user

This was reproduced on purpose in a throwaway project (not FlowGuard) so you can recognise it. Run `migrate` with Django's default user, then add `AUTH_USER_MODEL = "accounts.User"` and migrate again:

```
django.db.migrations.exceptions.InconsistentMigrationHistory:
Migration admin.0001_initial is applied before its dependency accounts.0001_initial on database 'default'.
```

On a fresh SQLite database the fix is to delete `db.sqlite3` and migrate again. On a database holding real users there is no clean fix: you are in a hand-written data migration. That is why this rule comes first. Recorded as TRAP-01 in `week02_bugs.md`.

---

## Step 9: end-to-end login test on the live server

```bash
python manage.py runserver 127.0.0.1:8000
```

Real responses captured with curl:

```
### 1. Login with valid credentials (TC01)
{"refresh":"eyJhbGciOi...","access":"eyJhbGciOi..."}
HTTP 200

### 2. Login with wrong password (TC02)
{"detail":"No active account found with the given credentials"}
HTTP 401

### 3. /api/me/ without a token (TC03)
{"detail":"Authentication credentials were not provided."}
HTTP 401

### 4. /api/me/ with the access token
{"id":2,"username":"alice","email":"alice@flowguard.local","first_name":"","last_name":"",
 "team":{"id":1,"name":"Engineering"},"roles":["EMPLOYEE"]}
HTTP 200

### 5. Decoded access-token payload
{ "token_type": "access", "exp": 1797168734, "iat": 1797167834,
  "jti": "20d9e6586c0749b6897bade0a6fb94c8", "user_id": "2" }
lifetime seconds = 900

### 6. Refresh -> new access token
HTTP 200

### 7. Garbage token
{"detail":"Given token not valid for any token type", ... "message":"Token is invalid"}
HTTP 401

### 8. Forged token (user_id rewritten to 1, original signature kept)
... "message":"Token is invalid"
HTTP 401

### 9. Refresh token used as an access token
... "message":"Token has wrong type"
HTTP 401

### 10. Missing "Bearer " prefix
{"detail":"Authentication credentials were not provided."}
HTTP 401

### 11. Login latency (PBKDF2, 1,000,000 iterations)
login 200 in 0.209707s
login 200 in 0.203582s
login 200 in 0.202259s

### 12. Deactivated user with a still-valid token
before deactivation: HTTP 200
after deactivation:  {"detail":"User is inactive","code":"user_inactive"}  HTTP 401
```

What these prove:

- **Test 5:** the JWT payload is only base64, so anyone can read it. It is signed, not encrypted. Never put secrets in claims. Also, `user_id` is the **string** `"2"`, not the number 2. That is how simplejwt 5.5 writes it, and client code that expects a number will break.
- **Test 8:** changing the payload breaks the HMAC signature, so you cannot become user 1 by editing a token.
- **Test 12:** simplejwt loads the user from the database on every request and rejects inactive users. Deactivating someone cuts them off immediately, even though their token has not expired. (Read the review section for what this means for the "stateless JWT" claim.)

### Throttle check

Twelve rapid wrong-password attempts were sent. The throttle returned **429 from attempt 4**, not attempt 11, because the counter also included the 7 earlier logins from the same IP in that minute, successful ones included. This is BUG-02 in `week02_bugs.md`. The automated test confirms that with a clean counter exactly 10 attempts are allowed and the 11th gets 429.

### Cross-platform smoke script

`scripts/smoke_week2.py` repeats the key checks with only the standard library, so it runs the same on Windows. Real output:

```
[PASS] TC01 login with valid credentials -> 200 + access + refresh  (HTTP 200)
[PASS] TC02 login with wrong password -> 401  (HTTP 401)
[PASS] TC03 /api/me/ without token -> 401  (HTTP 401)
[PASS] /api/me/ with token -> 200  (HTTP 200)
       profile: {"id": 2, "username": "alice", ..., "team": {"id": 1, "name": "Engineering"}, "roles": ["EMPLOYEE"]}
[PASS] access token lifetime is 900 s (15 min)  (900 s)
[PASS] refresh -> new access token  (HTTP 200)
[PASS] refresh token rejected as access token -> 401  (HTTP 401)
[PASS] forged token (user_id rewritten) -> 401  (HTTP 401)

All checks passed.
```

---

## Step 10: automated tests

```bash
python -m pytest
```

```
platform linux -- Python 3.12.3, pytest-9.2.0, pluggy-1.7.0
django: version: 5.2.20, settings: config.settings (from ini)
collected 26 items

tests/test_accounts.py ............                                      [ 46%]
tests/test_auth.py ..............                                        [100%]

============================== 26 passed in 9.96s ==============================
```

### What each test proves

`tests/test_auth.py`

| Test | Report ref | Proves |
|---|---|---|
| `test_tc01_login_with_valid_credentials_returns_both_tokens` | TC01, FR1 | 200 with exactly `access` + `refresh` |
| `test_tc02_login_with_wrong_password_returns_401` | TC02, FR1 | 401, no token leaked |
| `test_login_with_unknown_user_returns_same_401_as_wrong_password` | FR1 | Unknown and wrong-password responses are identical, so usernames cannot be discovered |
| `test_inactive_user_cannot_log_in` | | Deactivated accounts cannot get tokens |
| `test_tc03_protected_endpoint_without_token_returns_401` | TC03, NFR2 | Deny by default |
| `test_me_returns_profile_team_and_roles` | | Correct team and roles; no password field |
| `test_me_is_read_only` | | PATCH returns 405, so users cannot rename themselves |
| `test_access_token_lifetime_is_15_minutes` | NFR1 | `exp - iat == 900` |
| `test_refresh_returns_new_access_token` | FR1 | Refresh works, and the new token is accepted |
| `test_refresh_token_cannot_be_used_as_access_token` | | Token type is enforced |
| `test_tampered_token_is_rejected` | | Signature is enforced |
| `test_expired_access_token_is_rejected` | NFR1 | Expiry is enforced |
| `test_token_stops_working_when_user_is_deactivated` | | Deactivation takes effect immediately |
| `test_login_is_throttled_after_ten_attempts_per_minute` | | 11th attempt returns 429, even with the right password |

`tests/test_accounts.py`

| Test | Proves |
|---|---|
| `test_project_uses_the_custom_user_model` | `get_user_model()` is `accounts.User` |
| `test_password_is_stored_as_salted_pbkdf2_hash` | NFR1: PBKDF2, plaintext absent, same password gives a different hash (salt) |
| `test_user_can_hold_several_roles` | Multi-role and `has_role` any-of logic |
| `test_deleting_a_team_keeps_its_members` | `SET_NULL` behaviour |
| `test_role_name_must_be_upper_snake_case` (x5) | Validator rejects bad role codes |
| `test_custom_role_names_are_allowed_without_code_changes` | `HR_PARTNER` is accepted (NFR6 reasoning) |
| `test_seed_demo_is_idempotent` | Second run creates nothing; bob's team and roles are correct |
| `test_seed_demo_refuses_default_password_when_debug_is_off` | No well-known passwords outside dev |

### Fixture you must understand: `_clear_cache`

`tests/conftest.py` has an **autouse** fixture that clears the cache before and after every test. The login throttle keeps its counters in the cache. Without the fixture, every login in one test counts against the next test's limit, and unrelated tests start failing with 429. Step 11 proves this by removing the fixture.

---

## Step 11: proving the tests are not fake (mutation checks)

All 26 tests passed on the first run. That is a warning sign as much as good news: a test that has never failed may not be testing anything. So, in a throwaway copy, the code was broken on purpose to check that the tests notice.

| Mutation | Result | Meaning |
|---|---|---|
| A. Access lifetime 15 → 60 min | `1 failed, 25 passed`: `test_access_token_lifetime_is_15_minutes` | NFR1 is really guarded |
| B. Deny-by-default replaced with `AllowAny` | `1 failed`: `test_tc03_...` failed with `User.DoesNotExist` | NFR2 is guarded. It also exposed a latent crash: see LATENT-01 in the bugs file |
| C. `_clear_cache` autouse removed | `3 failed`: tampered-token, deactivation and throttle tests got 429s | The fixture is load-bearing, not decoration |

---

## Step 12: deployment check and committing

### `check --deploy` with DEBUG off

```
?: (security.W004) You have not set a value for the SECURE_HSTS_SECONDS setting. ...
?: (security.W008) Your SECURE_SSL_REDIRECT setting is not set to True. ...
?: (security.W012) SESSION_COOKIE_SECURE is not set to True. ...
?: (security.W016) ... you have not set CSRF_COOKIE_SECURE to True. ...
System check identified 4 issues (0 silenced).
```

All four are HTTPS settings. They are left open on purpose until Week 11 (Docker), because setting HSTS before you know how TLS is terminated can lock browsers out of the site. **They must be closed in Week 11.**

### Missing secret key with DEBUG off

```
django.core.exceptions.ImproperlyConfigured: DJANGO_SECRET_KEY is not set. Copy .env.example to .env and set it, or set DJANGO_DEBUG=True for local development.
```

The guard works.

### Commit (you run this; nothing was committed for you)

The report asks for a commit at the end of each week. Run this yourself so the history is yours:

```bash
git init
git add .
git status            # check: .env, db.sqlite3 and .venv must NOT be listed
git commit -m "Week 2: project setup, custom User/Team/Role, JWT login"
```

---

## How to verify Week 2 yourself in 10 minutes

On Windows, in PowerShell from the `FlowGuard` folder:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(50))"   # put this in .env
python manage.py migrate
python manage.py seed_demo
python -m pytest                    # expect: 26 passed
python manage.py runserver          # leave running
```

In a second PowerShell window (activate the venv again):

```powershell
python scripts\smoke_week2.py        # expect: All checks passed.

# Or by hand:
$login = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/auth/token/ `
  -ContentType 'application/json' -Body '{"username":"alice","password":"FlowGuard!2026"}'
Invoke-RestMethod -Uri http://127.0.0.1:8000/api/me/ -Headers @{ Authorization = "Bearer $($login.access)" }
```

Then open http://127.0.0.1:8000/admin/, log in as `admin` / `FlowGuard!2026`, open user **bob** and confirm the FlowGuard section shows team Engineering and roles EMPLOYEE + MANAGER.

Note: in Windows PowerShell 5.1, `curl` is an alias for `Invoke-WebRequest` and does not accept curl's flags. Use `curl.exe` or the commands above.

### Check your understanding

1. Why does `accounts.0001_initial` run before `admin.0001_initial`?
2. If you base64-decode an access token, what can you read, and why can't you change it?
3. Why does deactivating a user kill their token immediately, and what does that cost per request?
4. Why is `Role.name` not a `choices` field?
5. Why does `test_login_is_throttled_after_ten_attempts_per_minute` pass alone but break other tests without `_clear_cache`?

---

## Where this design will fail (tech-lead review)

Ordered by how badly each will hurt later. None of these block Week 2's done-when, but several will bite in Weeks 4 to 11 if ignored.

### 1. Self-approval is already possible in the data model (hits Week 5)

`bob` is EMPLOYEE **and** MANAGER in Engineering. The report's rule is "a manager can act only on their own team's requests". bob's own request is from his own team, so by that rule **bob can approve his own leave**. Nothing in the report forbids it. Week 5 must add `actor != request.created_by` as an explicit rule, with a test. This is the most likely real security hole in the whole project.

### 2. "Stateless JWT" is not stateless here

Section 4.6 of the report justifies JWT as "stateless". In practice simplejwt does a database lookup on **every** request to load the user and check `is_active` (test 12 above proves it). So you pay a DB hit per request, as sessions would, **and** you still cannot revoke a stolen refresh token: it stays valid for 24 hours, and there is no logout endpoint. The strongest argument against this design: Django sessions give instant revocation, mature CSRF protection and less code, for a single-backend system with one demo client. JWT is defensible only on the "multiple clients" argument. If you keep it, add simplejwt's `token_blacklist` app with `ROTATE_REFRESH_TOKENS` and `BLACKLIST_AFTER_ROTATION` before Week 11, or be ready to say so in the viva.

### 3. Three permission systems in one user table

`User` carries Django `is_staff`/`is_superuser`, Django `groups`/`user_permissions` (inherited, unused), **and** FlowGuard `roles`. The admin site trusts `is_staff`; the API (from Week 4) will trust the ADMIN role. They can drift: a user with ADMIN role but `is_staff=False` will see `/api/audit/` but not `/admin/`, and the reverse. Decide in Week 4 and write it down: the ADMIN role is the API's source of truth, and `is_staff` controls the admin site only. Do not sync them with signals; that hides the rule.

### 4. One team per user

`team` is a single foreign key. A manager who runs two teams, or anyone in a matrix organisation, cannot be modelled. Week 5's rule "manager's team == requester's team" also assumes the manager is a member of the team they manage. Acceptable for the project scope, but say it out loud as a limitation instead of letting an examiner find it.

### 5. SQLite until Week 10 means the locking design is untested for 5 days

The report's concurrency safety (`select_for_update` on transitions, and the row lock on the latest audit entry) is **ignored by SQLite**: Django documents that `select_for_update()` has no effect there. SQLite locks the whole database on write instead, which hides races rather than testing your handling of them. So the locking code in Weeks 4 to 8 is never actually exercised, and its bugs will only show up in Week 10. Moving PostgreSQL to Week 3 or 3 (Docker Desktop or a native install on Windows) removes the risk; leaving it is a gamble on the riskiest component.

### 6. The login throttle is weaker than it looks

- It is **per IP**, and counts successful logins too. Behind an office NAT, 10 logins per minute is shared by everyone.
- It stores counters in **LocMemCache**, which is per process. With 4 Gunicorn workers in Week 11 the real limit becomes about 40 per minute, applied inconsistently.
- Behind a proxy (Docker or nginx), DRF sees the proxy's IP, so **all users share one bucket** and one attacker locks everyone out. It needs `NUM_PROXIES` and a shared cache (Redis) to be real.
- It does nothing against slow, distributed password guessing.

### 7. PBKDF2 at 1,000,000 iterations costs about 200 ms of CPU per login

Measured: 0.20 to 0.21 s per login. That is the point (it slows offline cracking), but it makes the login endpoint a cheap CPU-exhaustion target, and it is why 26 tests take about 10 s. By Week 8, with more user fixtures, the suite will slow down noticeably. Fix: use `MD5PasswordHasher` in tests only, and keep the one PBKDF2 test on the real hasher.

### 8. One secret signs everything

With `JWT_SIGNING_KEY` unset, `SECRET_KEY` signs sessions, CSRF tokens, password-reset links **and** every JWT. One leak lets an attacker mint a valid token for any user, including admin. Set `JWT_SIGNING_KEY` separately in every non-dev environment; the setting is already wired.

### 9. Role checks will cause N+1 queries in Week 4

`has_role()` runs a query unless roles were prefetched. `request.user` from simplejwt is loaded without prefetching. Week 4's `available_transitions` per request in a list will call it once per row. Cache role names on the user object for the duration of a request.

### Harsh truth

Week 2 is boilerplate. Every Django tutorial builds this, and nothing here sets the project apart. The project's value, and its viva risk, is entirely in Weeks 5 to 7: object-level permissions and the hash chain. Spend the saved time there, not on polishing auth.

---

## What Week 3 builds on

- `Role` rows that `Transition.allowed_roles` will reference.
- `User.team` for the Week 5 team checks.
- `seed_demo` will grow to create the leave-approval workflow.
- Deny-by-default means every Week 3 endpoint is protected automatically.

Week 3 starts only when you say **continue**.
