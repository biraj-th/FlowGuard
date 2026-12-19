# FlowGuard Week 11 bug and error log

Every error, warning and problem met while building, testing and reviewing Week 11 (Docker Compose and README), with its cause and fix. Outputs are the real ones from 14 Dec 2026, copied from the terminal.

## Summary

| Kind | Count | Open |
|---|---|---|
| Bugs and mistakes in this week's work | 5 (BUG-01 to 05): 3 while building, 2 in the review | 0 |
| Warnings | 3 (WARN-01 to 03) | 0 |
| Failure modes reproduced on purpose (to check the error a user would see) | 7 (FAIL-01 to 07) | 0: each gives a clear message; README lists them |
| Environment (the sandbox, not the project) | 4 (ENV-01 to 04) | 0 |
| Findings about the application, not fixed this week | 4 (FIND-01 to 04) | 4, decisions for you |
| Latent issues | 9 | 9 |

---

## A. Bugs and mistakes in this week's work

### BUG-01: gunicorn tried to create a control socket in a home folder that does not exist

**Found** on the first `docker compose up`:

```
web-1  | [2026-12-14 03:58:26 +0000] [1] [INFO] Using worker: gthread
web-1  | [2026-12-14 03:58:26 +0000] [9] [INFO] Booting worker with pid: 9
web-1  | [2026-12-14 03:58:27 +0000] [1] [ERROR] Control server error: [Errno 13] Permission denied: '/home/flowguard'
```

**Cause.** gunicorn 25.1 added a "control socket": a local Unix socket through which the `gunicornc` tool can change the number of workers, reload or shut the server down. By default it lives in `$HOME/.gunicorn/`. The image runs as the system user `flowguard`, created with `--no-create-home`, so `/home/flowguard` does not exist and cannot be created. The server kept serving; only the control socket failed.

**Fix.** `--no-control-socket` in the Dockerfile's `CMD`. FlowGuard never uses `gunicornc`, and a socket that can reconfigure the server is one more thing to secure. After the fix the line is gone from the log.

**Lesson.** gunicorn 27 is newer than most tutorials. Read the release notes of a pinned server before trusting a default.

### BUG-02: the "Manifest" static storage broke 10 existing tests

**Found while building.** The usual WhiteNoise recommendation is `CompressedManifestStaticFilesStorage`, which renames each file with a hash of its content (`base.3a7f.css`) so browsers can cache it for a year. `collectstatic` worked with it (`169 static files copied to '/tmp/manifest_static', 485 post-processed.`), but the test suite did not:

```
E               ValueError: Missing staticfiles manifest entry for 'admin/css/base.css'
10 failed, 4 passed in 1.72s
```

**Cause.** pytest-django runs every test with `DEBUG=False`. With DEBUG off, the manifest storage looks every file up in `staticfiles.json`, which exists only after `collectstatic`. The admin pages and the Swagger page failed to render in 10 tests.

**Fix.** `whitenoise.storage.CompressedStaticFilesStorage`: compressed copies, no renaming, nothing to look up. Browsers cache files for 60 seconds instead of a year (WhiteNoise's default without hashed names), which does not matter at this scale.

**My own mistake inside this one.** The first comment I wrote in `settings.py` gave a different reason: that the manifest storage "stops on any missing file a third-party CSS or JS file refers to". That is a real failure mode of the manifest storage in general, but I then tested it with these packages and `collectstatic` succeeded. The comment now states the reason that was actually measured.

### BUG-03: two Week 11 mutants had the same ids as two Week 3 mutants

**Found while building**, the first time the new mutants ran:

```
CAUGHT   D3   a transition may loop to itself                         1 failed, 329 passed, 5 skipped in 20.34s
CAUGHT   D4   duplicate transitions allowed                           1 failed, 329 passed, 5 skipped in 20.80s
...
15 of 15 mutants caught.
```

I asked for 12 mutants and got 15. **Cause:** I named the Week 11 mutants D1 to D12 ("Docker"), but D1 to D4 already existed for the workflow definition rules (Week 3). Asking for `D3` ran both mutants called D3. Running the whole list would have hidden the clash, and `python scripts/mutation_check.py D3` would have been ambiguous forever.

**Fix.** The Week 11 mutants are K1 to K12 ("container"), and `main()` now refuses duplicate ids before running anything:

```python
ids = [m[0] for m in every]
if duplicates := {i for i in ids if ids.count(i) > 1}:  # an id must name one mutant (week11_bugs)
    print(f"Duplicate mutant id(s): {', '.join(sorted(duplicates))}")
    return 2
```

### BUG-04: the static-files test left open file handles (found in the review)

Run with warnings turned into errors:

```
ResourceWarning: unclosed file <_io.FileIO name='/tmp/pytest-of-root/pytest-32/test_swagger_ui_and_admin_styl0/drf_spectacular_sidecar/swagger-ui-dist/swagger-ui-bundle.js.gz' mode='rb' closefd=True>
ResourceWarning: unclosed file <_io.FileIO name='/tmp/pytest-of-root/pytest-32/test_swagger_ui_and_admin_styl0/admin/css/base.css' mode='rb' closefd=True>
...
```

**Cause.** WhiteNoise answers with a streaming response that holds the file open until the response is closed. A real server closes it after sending; the test client does not, and the test never did either.

**Fix.** A small `get()` helper in the test that calls `response.close()` after each request. `-W error::ResourceWarning` is now silent: `11 passed in 3.07s`.

### BUG-05: dead code in the secret key check (found while building)

The first version refused a key when it was shorter than 50 characters **or** started with `replace-me` (the `.env.example` placeholder). The placeholder `replace-me-with-a-long-random-string` is 36 characters, so the length test already refuses it; the second condition could only matter for someone who padded the placeholder to 50 characters. It was removed, and the test keeps the placeholder as one of its three bad keys, so the behaviour is still pinned.

---

## B. Warnings

### WARN-01: 148 "No directory at" warnings in the test run

The first full run after adding WhiteNoise:

```
tests/test_permissions.py: 71 warnings
...
  /home/user/venv/lib/python3.13/site-packages/django/core/handlers/base.py:61: UserWarning: No directory at: /home/user/FlowGuard/staticfiles/
    mw_instance = middleware(adapted_handler)
324 passed, 148 warnings in 34.92s
```

**Cause.** WhiteNoise's middleware looks for `STATIC_ROOT` (`staticfiles/`) when it starts, and warns when the folder is missing. Every test client starts the middleware again, and only the Docker image has run `collectstatic`.

**Fix.** `pytest.ini` ignores exactly that message (`ignore:No directory at:UserWarning`), with a comment. The one test that needs collected files (`test_swagger_ui_and_admin_styles_are_served_with_debug_off`) collects them into a temporary folder. Running `collectstatic` before every test run was rejected: a step people forget, and a stale `staticfiles/` would then hide changes.

### WARN-02: pip's "running as root" warning in the image build

```
#9 7.354 WARNING: Running pip as the 'root' user can result in broken permissions and conflicting behaviour with the system package manager ...
```

Inside a single-purpose image there is no system Python for pip to conflict with, and the server itself does not run as root (`USER flowguard`). `PIP_ROOT_USER_ACTION=ignore` in the Dockerfile silences it, so a real warning in the build log stands out.

### WARN-03: ruff findings in this week's files

```
tests/test_deployment.py:28:12: PLW1510 `subprocess.run` without explicit `check` argument
tests/test_deployment.py:108:52: FURB167 [*] Use of regular expression alias `re.M`
```

Both fixed: `check=False` says on purpose that the tests read the return code themselves, and `re.MULTILINE` replaces `re.M`. `ruff check` on `config/` and `tests/test_deployment.py`: `All checks passed!`. The two older findings in `scripts/mutation_check.py` (ISC004 on the Week 10 mutant O1, PLW1510 in `run()`) were there before this week and are left alone.

---

## C. Failure modes reproduced on purpose

Each of these was caused deliberately, to make sure a user sees a clear message rather than a silent failure. None needed a code change after the check except where noted.

### FAIL-01: `docker compose up` with required values missing

With no `.env` values set:

```
error while interpolating services.db.environment.APP_DB_PASSWORD: required variable POSTGRES_PASSWORD is missing a value: set POSTGRES_PASSWORD in .env
error while interpolating services.db.environment.POSTGRES_PASSWORD: required variable POSTGRES_SUPERUSER_PASSWORD is missing a value: set POSTGRES_SUPERUSER_PASSWORD in .env
error while interpolating services.web.environment.DEMO_PASSWORD: required variable DEMO_PASSWORD is missing a value: set DEMO_PASSWORD in .env (password of the demo users)
```

Compose stops before creating anything. That is what the `${VAR:?message}` form in `docker-compose.yml` is for.

### FAIL-02: `.env.example` copied without changing the secret key

```
web-1  | django.core.exceptions.ImproperlyConfigured: DJANGO_SECRET_KEY must be a random string of at least 50 characters when DEBUG is off. Generate one with: python -c "import secrets; print(secrets.token_urlsafe(50))"
db Up 8 seconds (healthy)
web Restarting (1) 1 second ago
```

The web container stops and Docker restarts it (`restart: unless-stopped`), so it loops until the key is fixed. The README's troubleshooting table points at `docker compose logs web`.

### FAIL-03: `POSTGRES_PASSWORD` changed after the first start

```
web-1  | django.db.utils.OperationalError: connection failed: connection to server at "172.18.0.2", port 5432 failed: FATAL:  password authentication failed for user "flowguard"
```

The postgres image applies passwords only when it first creates its data volume; later changes to `.env` are not seen by the database. Documented in `.env.example` and the README (put the old value back, or `docker compose down -v`, which deletes all data).

### FAIL-04: Windows line endings in the container scripts

`docker/entrypoint.sh` converted to CRLF and run in `python:3.12-slim`:

```
/x/entrypoint.sh: 7: set: Illegal option -
```

The shell reads `set -e\r` and the container exits. A Windows checkout with `core.autocrlf=true` produces exactly this. **Fix:** `.gitattributes` keeps `*.sh`, `*.sql` and `Dockerfile` as LF, and `test_container_files_keep_unix_line_endings` fails if a copy arrives some other way (mutant K12).

The same test on the database script: `docker/postgres/10-create-app-user.sql` converted to CRLF still worked (`CREATE ROLE`, `CREATE DATABASE`, role name 9 characters long, login OK), because psql treats `\r` as white space. It is kept LF anyway.

### FAIL-05: the database stops while the server runs

`docker compose stop db`, then a login:

```
login with db down: 500
web-1  | Internal Server Error: /api/auth/token/
web-1  | Traceback (most recent call last):
web-1  | psycopg.OperationalError: failed to resolve host 'db': [Errno -2] Name or service not known
```

The client gets a plain 500 page (no traceback, DEBUG is off), and the traceback is in the log. That second part is new this week: before the `LOGGING` setting, Django printed errors only with DEBUG on, so this 500 would have left no trace at all. After `docker compose start db`: `login after db back: 200`, with no restart of the web container: Django opens a new connection for the next request (and `CONN_HEALTH_CHECKS` throws away a pooled connection that died).

### FAIL-06: the smoke scripts hit the login limit

```
=== smoke week 5
Login as bob failed (HTTP 429). Run seed_demo, or wait a minute (throttle).
```

Expected: the five smoke scripts log in more than 10 times a minute from one address. Run with a minute's pause between them, all five pass. This is also evidence that the limit is shared by the whole server, which is what the single gunicorn process is for (see the walkthrough, section 3.1).

### FAIL-07: a request with a Host name that is not allowed

```
400
web-1  | Invalid HTTP_HOST header: 'evil.example'. You may need to add 'evil.example' to ALLOWED_HOSTS.
```

Listed in the README's troubleshooting table under the message a user will actually see.

---

## D. Environment (the sandbox, not the project)

### ENV-01: the Docker daemon was not running

```
failed to connect to the docker API at unix:///var/run/docker.sock; check if the path is correct and if the daemon is running: dial unix /var/run/docker.sock: connect: no such file or directory
```

The sandbox has Docker installed but not started. Started with `dockerd` by hand. On your machine Docker Desktop does this.

### ENV-02: containers cannot reach the internet through the sandbox's proxy

The sandbox reaches PyPI only through a local proxy with its own certificate, which a container cannot see. For the sandbox only (none of it is in the repository): a local copy of `python:3.12-slim` with the proxy's certificate added, and a Compose override file in `/tmp` that builds with `network: host` and the proxy address. The committed `Dockerfile` and `docker-compose.yml` are unchanged by this; on your machine `docker compose up --build` reaches PyPI directly.

### ENV-03: dockerd printed nftables errors at start

```
level=info msg="Deleting nftables IPv4 rules" error="running nft: /dev/stdin:1:17-30: Error: Could not process rule: No such file or directory\ndelete table ip docker-bridges ...
```

Logged at `info` level: Docker clearing rules that did not exist yet on a fresh start. Container networking worked (the web container reached `db`, and the host reached port 8000).

### ENV-04: PostgreSQL could not create an IPv6 socket

```
db-1  | LOG:  could not create IPv6 socket for address "::": Address family not supported by protocol
```

The sandbox has no IPv6. PostgreSQL listens on IPv4 and carries on.

---

## E. Findings about the application (not fixed this week; decisions for you)

### FIND-01: every container start creates the demo users, including a superuser

Report section 7 says the web container runs `seed_demo` at start-up, so it does. That means any deployment of this image has eight users sharing one password, one of them `admin` with full rights. For the demo that is the point. For anything else it is a backdoor with a password written in `.env`. The README says to remove the line from `docker/entrypoint.sh`. A `SEED_DEMO` switch was written and removed again (it added a second variable that still required `DEMO_PASSWORD`). **Decision:** keep as is (recommended for this project), or add the switch.

### FIND-02: the tamper demonstration cannot run against the Docker stack

`scripts/tamper_demo.py` (Week 7) edits audit rows directly with SQL and refuses to run unless DEBUG is on. In Docker, DEBUG is always off and the database is not published, so the script cannot reach it. Week 12's demonstration needs a way: for example a Compose override file, used only for the demo, that publishes the database on `127.0.0.1`, or running the tampering SQL through `docker compose exec db psql`. **Decision for Week 12.**

### FIND-03: FlowGuard's database user can still rewrite the audit table

The app user is no longer a superuser (it cannot run `COPY ... TO PROGRAM`, checked: `ERROR: permission denied to COPY to or from an external program`), but it owns every table it created, including the audit trail, so it can `UPDATE` and `DELETE` audit rows in SQL. Closing that needs two database users: one that owns the tables and runs `migrate`, and one the server uses, with only `INSERT` and `SELECT` on the audit table. **Decision:** worth doing only together with the external anchor (FIND-04); alone it moves the attacker from "has the app's password" to "has the migration password".

### FIND-04: external anchor for the last hash (carried since Week 7)

Unchanged. The README now states the limit plainly in "Before putting it on a real server". Report 2.3 lists anchoring as out of scope.

---

## F. Latent issues (open)

1. **One server process.** The login limit lives in process memory. A second gunicorn process, or a second container, would count separately (and `migrate` at start-up would race). Scaling out needs a shared cache (database or Redis) and a separate migration step.
2. **Image tags move.** `python:3.12-slim` and `postgres:16-alpine` get new patch releases; a rebuild next month is not byte-identical. Pinning digests fixes that at the cost of manual security updates.
3. **No health check on the web container.** `docker compose ps` says "Up" for a running gunicorn even if every request fails. A check needs an address that is in `DJANGO_ALLOWED_HOSTS`, which `.env` can change.
4. **`.dockerignore` is an allow-list.** A new folder the server needs (Week 12's demo client) must be added, or the image will not have it. A missing Python app fails loudly at start; a missing HTML file is a quiet 404.
5. **`DJANGO_HTTPS=True` trusts `X-Forwarded-Proto`.** If the container is reachable without going through the proxy, a client can claim HTTPS. Safe only behind a proxy that sets the header.
6. **HSTS starts at one hour.** Deliberately short (a mistake cannot be undone in browsers for as long as it lasts); raise it once HTTPS is proven.
7. **Text sorting differs between databases.** In the Docker database, `ORDER BY` on names sorts by byte: `Alice Bob alice bob zoe émile`. A PostgreSQL on Windows usually sorts with the Windows locale, where `alice` and `Alice` sit together. Team, role and workflow lists are ordered by name, so the same data can be listed in a different order locally and in Docker. No test depends on it.
8. **Static files are cached for 60 seconds only** (BUG-02's trade-off). Every page view re-validates the 1.6 MB Swagger bundle after a minute; gzip makes it 0.43 MB.
9. **The demo passwords are not checked against Django's password rules.** `seed_demo` uses `set_password()`, which does not run the validators, so `DEMO_PASSWORD=1` is accepted.
