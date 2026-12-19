# FlowGuard Week 11 walkthrough: Docker Compose and README

This explains every file, setting and command added in Week 11, in the final (reviewed) version, so you can study it and check it yourself. Week 11 is Day 10 in the SDLC report's plan (5.3): **"Docker Compose and README"**, done when **"`docker compose up` runs the whole system."**

Commands below are shown for a Linux or macOS shell. On Windows, use PowerShell or the Docker Desktop terminal; the `docker compose` commands are identical.

---

## 1. Result

| | |
|---|---|
| Done when | `docker compose up` runs the whole system |
| Met? | **Yes.** From an empty database volume, `docker compose up --build` had Swagger UI answering in 8.5 s (9.4 s on the re-run after the review). The page rendered fully styled in headless Chromium: 3 static files, all 200, 14 operations, no console errors. The smoke scripts of Weeks 2 to 6 all passed against the containers, and so did the report's use case 3.4 (an 85,000 expense claim: alice submits, bob approves as manager, grace approves as finance; history shows the 3 steps; audit verification `valid: true`). |
| Week 10 carry-overs closed | Swagger UI's styles and scripts are served with DEBUG off (WhiteNoise); production security settings exist (`DJANGO_HTTPS`); errors are logged under gunicorn; the README is written |
| Tests | 335 passed on PostgreSQL (324 in Week 10, +11); 330 passed and 5 skipped on SQLite; the PostgreSQL suite also passed on Python 3.12 inside a container (the image's version); branch coverage 97% |
| Mutation check | 81 of 81 caught (69 old, 12 new) |
| Code review | 215 code lines added during the build, 189 after the review (−12%) |

---

## 2. The big picture

```
your browser / Postman / smoke scripts
        |  http://localhost:8000          (published on 127.0.0.1 only)
        v
+---------------------------- docker compose ----------------------------+
|  web  (image built from ./Dockerfile)                                   |
|     docker/entrypoint.sh: migrate -> seed_demo -> exec gunicorn         |
|     gunicorn: 1 process x 4 threads, config.wsgi                        |
|     Django + WhiteNoise (serves /static/ from /app/staticfiles)         |
|        |  host "db", port 5432, user flowguard (not a superuser)        |
|        v                                                                |
|  db   (postgres:16-alpine)           not published on the host          |
|     first start only: docker/postgres/10-create-app-user.sql            |
|     data in the named volume "pgdata"                                   |
+-------------------------------------------------------------------------+
```

What happens, in order, when you type `docker compose up --build`:

1. **Compose reads `docker-compose.yml` and `.env`.** It fills in every `${...}` from `.env`. A required value that is empty stops everything here, with a message naming the variable (bugs FAIL-01).
2. **It builds the `web` image** from the `Dockerfile`: installs `requirements.txt`, copies the code, runs `collectstatic`, creates the user `flowguard`.
3. **It starts `db`.** On the very first start (empty volume) the postgres image creates the database cluster, runs `docker/postgres/10-create-app-user.sql` as the superuser, then restarts the server.
4. **It waits until `db` is healthy**: `pg_isready` over TCP succeeds for the FlowGuard user and database.
5. **It starts `web`.** The entrypoint runs `migrate`, then `seed_demo`, then replaces itself with gunicorn.
6. **gunicorn listens on port 8000** inside the container; Docker forwards `127.0.0.1:8000` on your computer to it.

On later starts, steps 3's script and the creation of data are skipped (the volume already exists), `migrate` finds nothing to do and `seed_demo` creates nothing. Checked: the audit trail had 51 entries before `docker compose down` and 51 after the next `up`.

---

## 3. File by file

### 3.1 `Dockerfile` (new)

The recipe for the `web` image.

```dockerfile
FROM python:3.12-slim
```

Starts from the official Python image, Debian-based, "slim" (no compilers). 3.12 is the version in report 5.1. Your local Python is newer (3.13 in the sandbox); the whole suite was also run on 3.12 in a container to make sure the code does not use anything newer (section 6).

```dockerfile
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_ROOT_USER_ACTION=ignore
```

- `PYTHONDONTWRITEBYTECODE`: no `.pyc` files. The code folder belongs to root and the server runs as another user, so it could not write them anyway.
- `PYTHONUNBUFFERED`: Python prints immediately instead of collecting output in a buffer, so `docker compose logs` shows lines as they happen.
- `PIP_NO_CACHE_DIR`: pip does not keep its download cache in the image (smaller image).
- The last two silence pip messages that do not apply inside a container (bugs WARN-02).

```dockerfile
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY . .
```

Docker caches each step ("layer"). Copying `requirements.txt` alone first means the slow `pip install` step is reused until `requirements.txt` itself changes; editing a `.py` file only re-runs the steps from `COPY . .` on. `COPY . .` copies only what `.dockerignore` lets through (3.2).

```dockerfile
RUN DJANGO_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_urlsafe(50))')" \
    python manage.py collectstatic --noinput
```

`collectstatic` gathers the static files of every app (the admin's CSS, Swagger UI's JavaScript from `drf_spectacular_sidecar`, DRF's browsable API files) into `/app/staticfiles`, and the storage backend writes a gzipped copy next to each one (3.7). The result: `169 static files copied to '/app/staticfiles', 158 post-processed.`

Why the odd secret key: loading the settings with DEBUG off requires a key of at least 50 characters (3.7). `collectstatic` never signs anything, so it gets a random throwaway key that exists only for this one command. Writing `ENV DJANGO_SECRET_KEY=...` instead would bake a key into the image for anyone who pulls it to read.

```dockerfile
RUN useradd --system --uid 10001 --no-create-home flowguard
USER flowguard
```

Everything after `USER` (including the running server) runs as `flowguard`, not root. The code was copied as root, so the server can read it but not change it. If someone found a way to make the server write files, they could not plant code. Checked in the container: `uid=10001(flowguard) gid=999(flowguard)`.

```dockerfile
EXPOSE 8000
ENTRYPOINT ["sh", "/app/docker/entrypoint.sh"]
CMD ["gunicorn", "config.wsgi", "--bind", "0.0.0.0:8000", "--workers", "1", "--threads", "4", \
     "--access-logfile", "-", "--no-control-socket"]
```

- `ENTRYPOINT` always runs; `CMD` is the default argument list it receives. `docker compose exec web python manage.py ...` bypasses both (it starts a new process in the running container).
- `sh /app/docker/entrypoint.sh` instead of running the script directly: a script copied from Windows may lose its "executable" flag, and `sh` does not need it.
- **gunicorn** is the application server (report 7). `config.wsgi` is the module holding Django's WSGI `application`. `--bind 0.0.0.0:8000`: listen on every network interface of the container (`127.0.0.1` would be unreachable from outside the container).
- **`--workers 1 --threads 4`: one process with four threads.** This is a deliberate trade-off. The login limit (10 attempts a minute, Week 2) is counted in Django's default cache, which lives in the memory of one process. With 2 processes, each would count separately: 20 attempts a minute. One process with threads keeps the limit exact while still handling 4 requests at a time. Password hashing (PBKDF2) runs in C and releases Python's lock, so logins on different threads run in parallel. Each thread keeps one database connection (`CONN_MAX_AGE=60`), so at most 4 connections out of PostgreSQL's 100: this answers Week 10's open item "connections per worker". Pinned by `test_image_runs_one_process_as_a_non_root_user` and mutant K11.
- `--access-logfile -`: one log line per request, to the container's output.
- `--no-control-socket`: see bugs BUG-01.

### 3.2 `.dockerignore` (new)

```
*
!manage.py
!requirements.txt
!config/
!accounts/
!workflows/
!audit/
!docker/entrypoint.sh
**/__pycache__
```

`*` excludes everything; each `!` line lets one thing back in. This is "deny by default", the same idea as NFR2 for the API. So `.env` (your secrets), `.git`, `db.sqlite3`, `tests/`, `docs/`, `scripts/`, and anything you create in the project folder later never end up in the image, without having to remember to list them. The image's `/app` holds exactly: `accounts`, `audit`, `config`, `docker/entrypoint.sh`, `manage.py`, `requirements.txt`, `workflows`, and the collected `staticfiles` (checked with `ls` inside the image). The first version listed 30 exclusions instead; the review turned it around (section 7).

The price: a new folder the server needs must be added here (latent issue 4 in the bug log).

### 3.3 `docker-compose.yml` (new)

Two services and one volume.

**`db`**

```yaml
image: postgres:16-alpine
```

The official PostgreSQL 16 image (16, as in Week 10), Alpine-based because it is smaller: 435 MB against 667 MB for the Debian-based `postgres:16`, measured here. The price is text sorting (bug log, latent issue 7).

```yaml
environment:
  POSTGRES_PASSWORD: ${POSTGRES_SUPERUSER_PASSWORD:?set POSTGRES_SUPERUSER_PASSWORD in .env}
  APP_DB_NAME: ${POSTGRES_DB:-flowguard}
  APP_DB_USER: ${POSTGRES_USER:-flowguard}
  APP_DB_PASSWORD: ${POSTGRES_PASSWORD:?set POSTGRES_PASSWORD in .env}
```

This is the subtle part. The postgres image reads `POSTGRES_USER` and `POSTGRES_PASSWORD` to create its **superuser**. FlowGuard's settings use the same names for the user it **connects as**. Passing `.env` straight to `db` would have made FlowGuard's own user a superuser. Instead:

- the image's superuser keeps its default name, `postgres`, with a separate password (`POSTGRES_SUPERUSER_PASSWORD`);
- FlowGuard's name, user and password are handed to the database under different names (`APP_DB_*`), for the creation script (3.5) to use.

`${X:?message}` means "X must be set and not empty, otherwise stop with this message". `${X:-default}` means "X, or the default when empty".

```yaml
volumes:
  - pgdata:/var/lib/postgresql/data
  - ./docker/postgres:/docker-entrypoint-initdb.d:ro
```

`pgdata` is a named volume managed by Docker: the database files survive `docker compose down` and are deleted by `docker compose down -v`. The second line shows the folder `docker/postgres` to the image's start-up script, read-only (`:ro`). The image runs every `.sql` file there once, when the data volume is first created.

```yaml
healthcheck:
  test: ["CMD-SHELL", "pg_isready -h 127.0.0.1 -U \"$$APP_DB_USER\" -d \"$$APP_DB_NAME\""]
```

`pg_isready` asks the server whether it accepts connections. `$$` is how Compose writes a literal `$`, so the shell inside the container expands `$APP_DB_USER`. **`-h 127.0.0.1` matters:** during first-time setup the image runs a temporary server that listens on a local socket only, runs the creation script, then stops and starts the real server. A check without `-h` would pass on the temporary server, and `web` could start migrating into a server that is about to shut down. Over TCP, the check passes only on the real server.

```yaml
restart: unless-stopped
```

Docker restarts the container if it crashes or the computer restarts, unless you stopped it yourself.

**`web`**

```yaml
build: .
env_file: .env
environment:
  DJANGO_DEBUG: "False"
  DATABASE: postgresql
  POSTGRES_HOST: db
  POSTGRES_PORT: "5432"
  DEMO_PASSWORD: ${DEMO_PASSWORD:?set DEMO_PASSWORD in .env (password of the demo users)}
```

`env_file` passes every line of `.env` into the container; `environment` overrides some of them. Why each override:

- `DJANGO_DEBUG: "False"`: your `.env` says `True` for `runserver`. The container is the production setup: gunicorn, WhiteNoise, no debug pages showing code and settings to anyone. Pinned by a test and mutant K9.
- `DATABASE: postgresql`: even if your `.env` says `sqlite` for local work.
- `POSTGRES_HOST: db`: Compose gives each service a host name equal to its service name. `localhost` inside the web container would be the web container itself.
- `DEMO_PASSWORD`: already in `env_file`; repeated here only so that Compose refuses to start when it is empty, instead of `seed_demo` failing inside a restart loop.

```yaml
depends_on:
  db:
    condition: service_healthy
```

Start `web` only after `db`'s health check passes (step 4 in section 2).

```yaml
ports:
  - "127.0.0.1:${WEB_PORT:-8000}:8000"
```

"Port `WEB_PORT` (default 8000) on this computer's loopback address goes to port 8000 in the container." Binding to `127.0.0.1` means other machines on your network cannot reach it. Do not count on the computer's firewall instead: on Linux, Docker writes its own network rules ahead of the usual firewall (ufw), and Docker Desktop is normally allowed through the Windows firewall when it is installed. `"8000:8000"` would offer the API (and the admin site) to the whole Wi-Fi. `db` has no `ports` at all. Both pinned by `test_compose_keeps_the_database_private_and_debug_off` and mutant K8. `WEB_PORT` exists because `runserver` usually already holds 8000.

### 3.4 `docker/entrypoint.sh` (new)

```sh
#!/bin/sh
set -e

python manage.py migrate --noinput
python manage.py seed_demo
exec "$@"
```

- `set -e`: stop at the first failing command. If `migrate` fails, the server must not start on a half-migrated database.
- `migrate --noinput`: apply any new migrations; never stop to ask a question. Before migrating, Django runs the database checks, including Week 10's UTF-8 check (`flowguard.E001`).
- `seed_demo`: report 7 says the container creates the demo data at start-up. It is idempotent (Week 2), and with DEBUG off it refuses to run without `DEMO_PASSWORD` (Week 2), which Compose guarantees.
- `exec "$@"`: `$@` is the `CMD` (gunicorn ...). `exec` replaces the shell with gunicorn instead of starting it as a child. That makes gunicorn process number 1 in the container, so `docker compose stop` sends its stop signal to gunicorn, which finishes the requests in progress. Without `exec`, the signal would reach `sh`, which ignores it, and Docker would kill everything after 10 seconds.

### 3.5 `docker/postgres/10-create-app-user.sql` (new)

```sql
\getenv app_db APP_DB_NAME
\getenv app_user APP_DB_USER
\getenv app_password APP_DB_PASSWORD

CREATE ROLE :"app_user" LOGIN PASSWORD :'app_password';
CREATE DATABASE :"app_db" OWNER :"app_user" ENCODING 'UTF8' TEMPLATE template0;
```

- `\getenv` (psql 15 and later) copies an environment variable into a psql variable.
- `:"name"` inserts a variable as a quoted identifier and `:'name'` as a quoted string. psql does the quoting, so a password containing `'` cannot break out of the statement (no SQL injection from `.env`).
- `CREATE ROLE ... LOGIN`: a user that can log in and has no other right. **Not a superuser:** a PostgreSQL superuser can run shell commands on the database server (`COPY ... TO PROGRAM`). Checked as the FlowGuard user: `ERROR: permission denied to COPY to or from an external program`. **No `CREATEDB`:** the server never needs it; only the test suite does, and the tests do not run against this database (Week 10's open item).
- `OWNER`: FlowGuard's user owns its database, so `migrate` can create tables in it.
- `ENCODING 'UTF8' TEMPLATE template0`: the same creation command as Week 10's setup instructions; Week 10's check refuses anything else. Checked: `flowguard|UTF8|en_US.utf8`.

Why SQL and not a shell script: SQL survives Windows line endings (bugs FAIL-04), and it needs no "executable" flag.

The number `10-` only fixes the order if more scripts are added later.

### 3.6 `.gitattributes` (new)

```
*.sh        text eol=lf
*.sql       text eol=lf
Dockerfile  text eol=lf
```

Git for Windows normally converts line endings to CRLF on checkout (`core.autocrlf=true`). Inside a Linux container, `sh` reads `set -e\r` and fails with `set: Illegal option -` (reproduced, bugs FAIL-04). These lines tell Git to keep LF for these files on every machine. `test_container_files_keep_unix_line_endings` checks the files themselves, in case they were copied without Git.

### 3.7 `config/settings.py` (changed)

**Secret key guard**

```python
if not DEBUG and len(SECRET_KEY) < 50:
    raise ImproperlyConfigured("DJANGO_SECRET_KEY must be a random string of at least 50 characters ...")
SECRET_KEY = SECRET_KEY or "django-insecure-dev-only-change-me"
```

The secret key signs every JWT (Week 2). Anyone who knows it can write themselves a token for `admin`. Before this week, any non-empty key was accepted with DEBUG off, including `.env.example`'s `replace-me-with-a-long-random-string`, which is public on GitHub. Now, with DEBUG off, a key under 50 characters stops the project at start-up. 50 is the length below which Django's own deployment check calls a key weak (`security.W009`). `secrets.token_urlsafe(50)` gives 67 characters. With DEBUG on, nothing changes: an empty key still gets the development fallback.

**HTTPS switch**

```python
HTTPS = env_bool("DJANGO_HTTPS")
SECURE_SSL_REDIRECT = SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = HTTPS
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https") if HTTPS else None
SECURE_HSTS_SECONDS = int(os.environ.get("DJANGO_HSTS_SECONDS", "3600")) if HTTPS else 0
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")
SILENCED_SYSTEM_CHECKS = ["security.W005", "security.W021"]
```

One switch for everything that only makes sense behind HTTPS:

| Setting | What it does when on |
|---|---|
| `SECURE_SSL_REDIRECT` | answers `http://` requests with a redirect to `https://` |
| `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE` | the admin site's cookies are never sent over plain HTTP |
| `SECURE_PROXY_SSL_HEADER` | TLS ends at the proxy, so Django sees plain HTTP; this tells it to believe the proxy's `X-Forwarded-Proto: https` header. Without it, the redirect would loop forever |
| `SECURE_HSTS_SECONDS` | tells browsers "only ever use HTTPS for this site" for that many seconds |
| `CSRF_TRUSTED_ORIGINS` | which `https://` origins may post the admin login form |

**Why off by default:** `docker compose up` serves `http://localhost`. With the redirect on, every request would bounce to `https://localhost`, where nothing listens. With HSTS on, the browser would refuse plain HTTP on `localhost` for **every** project on your computer, until the time runs out. That is also why HSTS starts at one hour: a browser cannot be told to forget it early. The two silenced checks ask for HSTS on all subdomains and for browser preload lists; both would bind other sites on the same domain to HTTPS, which is the domain owner's decision, not this app's.

What `manage.py check --deploy` says, with DEBUG off (pinned by `test_deploy_check`):

- `DJANGO_HTTPS=True`: no issues.
- `DJANGO_HTTPS=False` (the Compose default): exactly 4 warnings: W004 (no HSTS), W008 (no redirect), W012 and W016 (cookies not secure-only). These are the honest description of a plain-HTTP setup. Any fifth warning fails the test.

**WhiteNoise**

```python
"django.middleware.security.SecurityMiddleware",
"whitenoise.middleware.WhiteNoiseMiddleware",
```

In Week 10, `runserver` served `/static/` because DEBUG was on. gunicorn serves nothing but Django, and Django does not serve static files with DEBUG off. So in the container, `/api/docs/` would have loaded its HTML and none of its JavaScript or CSS: a blank page (week10_bugs FIND-01). WhiteNoise is a middleware that answers `/static/...` requests itself, from `STATIC_ROOT`, before Django's URL routing. It goes right after `SecurityMiddleware` so that static files still get the security headers. The alternative, an nginx container in front, would be a third container that report 7 does not have.

```python
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}
```

`collectstatic` uses the `staticfiles` storage. WhiteNoise's version writes a `.gz` copy of every text file; WhiteNoise then sends the compressed copy to any browser that accepts gzip. `swagger-ui-bundle.js` is 1,586,002 bytes, its `.gz` 429,309 (checked: `Content-Encoding: gzip`, `Content-Length: 429309`). `default` must be listed whenever `STORAGES` is set; it is Django's usual value. Why not the "Manifest" variant everyone recommends: bugs BUG-02.

**Logging**

```python
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "loggers": {"django": {"handlers": ["console"], "level": os.environ.get("DJANGO_LOG_LEVEL", "INFO")}},
}
```

Django's default logging prints errors to the console **only when DEBUG is on**, and with DEBUG off emails them to `ADMINS` (empty here). So under gunicorn a 500 left no trace anywhere. This sends everything Django logs at INFO and above to standard error, which `docker compose logs web` shows: every 500 with its traceback (proven with the database stopped, bugs FAIL-05), and a one-line warning for each refused request, such as `Unauthorized: /api/me/` or `Forbidden: /api/audit/`. Set `DJANGO_LOG_LEVEL=ERROR` to keep only the errors. `disable_existing_loggers: False` keeps the loggers of other libraries working.

### 3.8 `config/urls.py` (changed)

```python
path("", RedirectView.as_view(pattern_name="docs")),
```

`http://localhost:8000/` used to be a 404 page. It now redirects to `/api/docs/` (by the URL's name, so it follows if the path changes). Report 7 puts a demo client at the site root; the Week 2 notes plan that client for Week 12. `RedirectView` answers **302 (temporary)** by default, on purpose: browsers remember a 301 (permanent) redirect, and would keep jumping to `/api/docs/` after Week 12 puts the client there. Not under `/api/`, so the ROUTES table (Week 8) does not need a row; `test_the_site_root_opens_the_api_docs` and mutant K7 cover it.

### 3.9 `requirements.txt` split into two files

- `requirements.txt`: what the server needs to run. Added `gunicorn==27.0.1` and `whitenoise==6.12.0` (the latest releases on PyPI this week; both require Python 3.10 or newer). The Docker image installs only this file.
- `requirements-dev.txt` (new): `-r requirements.txt` (everything above) plus pytest, pytest-django, pytest-cov and coverage.

**What changes for you:** set up a local environment with `pip install -r requirements-dev.txt` from now on. `requirements.txt` alone no longer has pytest. gunicorn installs on Windows but cannot run there (it needs Unix process features); use `runserver` locally.

### 3.10 `pytest.ini` (changed)

```ini
filterwarnings =
    ignore:No directory at:UserWarning
```

Hides one specific WhiteNoise warning that appeared 148 times (bugs WARN-01). Only that message is ignored; every other warning still shows.

### 3.11 `.env.example` (changed)

Now serves both `runserver` and Docker. New entries: `POSTGRES_SUPERUSER_PASSWORD` (Docker only), `WEB_PORT`, `DJANGO_HTTPS`, `DJANGO_HSTS_SECONDS`, `DJANGO_CSRF_TRUSTED_ORIGINS`, `DJANGO_LOG_LEVEL`. `DEMO_PASSWORD=` is now an uncommented, empty line, because Docker requires it. Two new warnings in the comments: avoid `$` in values (Compose reads `$NAME` as a variable), and database passwords apply only when the volume is first created.

### 3.12 `README.md` (written; it was empty)

What FlowGuard is; Docker quick start (4 values to set, one command, the two URLs); the demo users; a Swagger UI walk through report 3.4's expense case; everyday Docker commands; running without Docker; tests; the API table; both workflows; every configuration variable; **"Before putting it on a real server"** (HTTPS, the demo seed, the public schema, the audit chain's limits, the database user, one process); a troubleshooting table built from the failures reproduced this week.

---

## 4. Tests added: `tests/test_deployment.py` (11)

None of these needs Docker; they check what the image relies on.

| Test | What it proves | Mutant |
|---|---|---|
| `test_swagger_ui_and_admin_styles_are_served_with_debug_off` | `collectstatic` into a temporary folder, DEBUG off (as in the container), then the 4 files `/api/docs/` loads plus the admin's CSS all answer 200, and the bundle is sent gzipped. **The Week 10 carry-over, closed** | K1, K2 |
| `test_the_site_root_opens_the_api_docs` | `/` answers 302 to `/api/docs/` | K7 |
| `test_deploy_check[True-warnings0]` | behind HTTPS, `check --deploy` reports nothing | K4, K5 |
| `test_deploy_check[False-warnings1]` | on plain HTTP, exactly W004, W008, W012, W016 | |
| `test_a_weak_secret_key_stops_the_project_with_debug_off` (3 keys: empty, the `.env.example` placeholder, 49 characters) | exit status 1 and the message | K3 |
| `test_server_errors_reach_the_console_with_debug_off` | an error logged by `django.request` appears on standard error | K6 |
| `test_container_files_keep_unix_line_endings` | `Dockerfile`, `entrypoint.sh` and the SQL file contain no `\r` | K12 |
| `test_image_runs_one_process_as_a_non_root_user` | the only `USER` is `flowguard`; `--workers` is 1 | K10, K11 |
| `test_compose_keeps_the_database_private_and_debug_off` | `db` has no ports; `web` is on `127.0.0.1` only; `DJANGO_DEBUG` is `"False"` | K8, K9 |

**Why several tests start a new Python process** (the `python()` helper): Django reads its settings once per process. To see what happens with a different DEBUG or key, the test has to start a fresh process with those environment variables, exactly as the container does. They use SQLite because none of them touches a database.

---

## 5. Commands run this week

### Baseline (before any change)

```
python -m pytest -q          ->  324 passed in 41.17s      (PostgreSQL 16, Week 10's result)
```

### Build, then the first test run

```
python -m pytest -q                   ->  324 passed, 148 warnings     (WARN-01; fixed)
python -m pytest tests/test_deployment.py   ->  10 passed in 3.53s     (11 after the Dockerfile test)
```

Each new rule was then broken by hand to see the test fail (removing WhiteNoise, the logging, the key guard, the CSRF cookie flag, compression): each broke 1 or 2 tests.

### Docker

```
docker compose build                       ->  image flowguard-web, 316 MB
docker compose up -d                       ->  db healthy, web started
```

Log of the first start (abridged):

```
db-1   | /usr/local/bin/docker-entrypoint.sh: running /docker-entrypoint-initdb.d/10-create-app-user.sql
db-1   | CREATE ROLE
db-1   | CREATE DATABASE
web-1  |   Applying workflows.0002_requesthistory... OK
web-1  | seed_demo: created 4 roles, 3 teams, 8 users, 2 workflows (existing rows left in place).
web-1  | [INFO] Starting gunicorn 27.0.1
web-1  | [INFO] Listening at: http://0.0.0.0:8000 (1)
web-1  | [INFO] Using worker: gthread
```

Requests from the host:

```
/                                                                    302
/api/docs/                                                           200 text/html
/api/schema/                                                         200 application/vnd.oai.openapi
/static/drf_spectacular_sidecar/swagger-ui-dist/swagger-ui-bundle.js 200 text/javascript  1586002B
/static/drf_spectacular_sidecar/swagger-ui-dist/swagger-ui.css       200 text/css
/static/admin/css/base.css                                           200 text/css
/admin/login/                                                        200 text/html
/api/me/                                                             401 application/json
```

Then, against the running containers:

| Check | Result |
|---|---|
| `scripts/smoke_week2.py` to `smoke_week6.py --password <DEMO_PASSWORD>` | all 5: `All checks passed.` (a minute apart: FAIL-06) |
| Report 3.4: 85,000 expense, title `Conference trip ₹ नेपाल` | create 201 DRAFT; alice submit → PENDING_MANAGER; bob approve → PENDING_FINANCE; grace approve → APPROVED; history 3 rows; `verify` → `valid: true, checked: 51` |
| `docker compose exec web python manage.py verify_audit_chain` | `Audit chain intact: 51 entries`, exit 0 |
| `docker compose exec web id` | `uid=10001(flowguard)` |
| Database roles | `postgres` superuser; `flowguard`: not superuser, no CREATEDB, no CREATEROLE |
| `docker compose down`, `up` | data kept: 51 audit entries, 9 requests before and after; `seed_demo: created 0 ...` |
| Database stopped, then started | 500 with the traceback in the log; 200 again once it is back |
| From an empty volume: `down -v`, `up --build` | `/api/docs/` 200 after 8.5 s |
| The whole suite on Python 3.12 in a container | `334 passed in 48.25s` (before the 11th deployment test existed) |

Headless Chromium on `http://127.0.0.1:8000/`: redirected to `/api/docs/`, title `FlowGuard API 1.0.0 OAS 3.0`, 14 operations, 3 static files all 200, no failed requests, no console errors. Screenshot: `screenshots/week11_docker_api_docs.png` in the project files (not in the repository).

---

## 6. Re-test after the review

| Check | Result |
|---|---|
| `python -m pytest --cov` (PostgreSQL) | **335 passed**, branch coverage 97% (24 lines missed; `config/settings.py` 87%: the SQLite branch and the line that raises for a weak key, which runs in a separate process) |
| `DATABASE=sqlite python -m pytest` | **330 passed, 5 skipped** (the same 5 PostgreSQL-only tests as Week 10) |
| `tests/test_deployment.py -W error::ResourceWarning` | 11 passed, no warnings (BUG-04) |
| `makemigrations --check` | No changes detected |
| `spectacular --validate --fail-on-warn` | exit 0 |
| `manage.py check` | no issues |
| ruff on `config/` and `tests/test_deployment.py` | All checks passed |
| Fresh Docker run (`down -v`, `up --build`) | `/api/docs/` 200 after 9.4 s; all 8 URLs as above; smoke Weeks 2 to 6 pass; the 85,000 expense flow passes; `verify` valid |
| Mutation check | 81 of 81 caught (section 8) |

---

## 7. Code review: what was shortened and why

Code lines (no blank lines, comments or docstrings) in the files touched this week:

| File | End of Week 10 | After build | After review |
|---|---|---|---|
| `Dockerfile` | – | 18 | 18 |
| `docker-compose.yml` | – | 34 | 34 |
| `docker/entrypoint.sh` | – | 4 | 4 |
| `docker/postgres/10-create-app-user.sql` | – | 5 | 5 |
| `.dockerignore` | – | 30 | **9** |
| `.gitattributes` | – | 3 | 3 |
| `requirements.txt` + `requirements-dev.txt` | 13 | 16 | 16 |
| `pytest.ini` | 7 | 9 | 9 |
| `config/settings.py` | 140 | 155 | 155 |
| `config/urls.py` | 11 | 13 | 13 |
| `tests/test_deployment.py` | – | 68 | **63** |
| `scripts/mutation_check.py` | 216 | 247 | 247 |
| **Total** | 387 | 602 (+215) | **576 (+189)** |

What the review changed:

1. **`.dockerignore` became an allow-list** (30 lines to 9). Shorter, and safer: a file nobody thought of stays out of the image by default.
2. **One subprocess helper with the container's defaults.** The tests used to pass `DJANGO_DEBUG="False", DJANGO_SECRET_KEY=KEY` at every call and build `manage.py` commands inside `-c` strings. `python("manage.py", "check", "--deploy", DJANGO_HTTPS=https)` now reads like the command it runs.
3. **The weak-key test stopped starting a second process for the good key** each time (3 processes fewer): the good key is already proven by `test_deploy_check`.
4. **The Dockerfile test checks text, not parsed JSON** (no `json` import, no regular expression across lines).
5. **Fixed a leak**: the static test now closes its responses (BUG-04).
6. **`useradd` got its own `RUN`** next to `USER`, instead of hiding at the end of the `collectstatic` step.

The settings did not get shorter; each Week 11 line there is a setting Django needs, and the comments say why a value was chosen, which is the part a reviewer would otherwise ask about.

---

## 8. Mutation check

**81 of 81 mutants caught** (`python scripts/mutation_check.py`, exit status 0; about 7 minutes, with Docker running alongside): the 69 from Weeks 8 to 10, all still applying to this week's code, plus 12 new:

```
CAUGHT   K1   nothing serves /static/ under gunicorn (week10 FIND-01)  1 failed, 329 passed, 5 skipped
CAUGHT   K2   static files are not compressed                         1 failed, 329 passed, 5 skipped
CAUGHT   K3   a short secret key is accepted with DEBUG off           2 failed, 328 passed, 5 skipped
CAUGHT   K4   the CSRF cookie travels over plain HTTP behind HTTPS    1 failed, 329 passed, 5 skipped
CAUGHT   K5   no HSTS header behind HTTPS                             1 failed, 329 passed, 5 skipped
CAUGHT   K6   a 500 under gunicorn leaves no trace in the logs        1 failed, 329 passed, 5 skipped
CAUGHT   K7   the site root is a 404                                  1 failed, 329 passed, 5 skipped
CAUGHT   K8   the database is published on the host                   1 failed, 329 passed, 5 skipped
CAUGHT   K9   the container takes DEBUG from .env                     1 failed, 329 passed, 5 skipped
CAUGHT   K10  the server runs as root                                 1 failed, 329 passed, 5 skipped
CAUGHT   K11  two gunicorn processes double the login attempts        1 failed, 329 passed, 5 skipped
CAUGHT   K12  CRLF line endings (a Windows checkout)                  1 failed, 329 passed, 5 skipped
```

K3 breaks 2 tests, not 3: the old rule ("refuse an empty key") still refuses the empty key.

The 12 new mutants (K1 to K12) each break one Week 11 decision; the table in section 4 shows which test catches each. Mutants run on copies of the project, so they cover the Compose file, the Dockerfile and the entrypoint as text, not a running container. That the containers actually start is shown only by the Docker runs in section 5.

---

## 9. Decisions made this week

New deviations from the SDLC report (to be added to PROJECT_STATE.md):

| # | Deviation | Why |
|---|---|---|
| 37 | Two database users in Docker: the superuser `postgres` (used once, to create the other) and `flowguard` (the server; no superuser, no CREATEDB) | Report 7 says "PostgreSQL"; the image's default would have made the server a superuser, able to run shell commands on the database container |
| 38 | The container always runs with DEBUG off, whatever `.env` says | `.env` keeps `DJANGO_DEBUG=True` for `runserver`; the container is the production setup |
| 39 | One gunicorn process with 4 threads | The login limit is counted per process |
| 40 | With DEBUG off, a secret key under 50 characters stops the project | `.env.example`'s placeholder is public |
| 41 | `DJANGO_HTTPS` switches the HTTPS-only settings on; off by default | `docker compose up` serves plain HTTP on localhost |
| 42 | The API is published on `127.0.0.1` only; the database not at all | Docker's published ports get past the usual host firewall rules |
| 43 | `/` redirects (302) to `/api/docs/` until the demo client exists | Report 7: something useful at the site root |
| 44 | `requirements.txt` (server) and `requirements-dev.txt` (tests) | The image carries no test tools |
| 45 | Errors are logged to the console | Django's default prints nothing with DEBUG off |

Decisions for you are in the bug log, section E: the demo seed at every start (FIND-01), how Week 12 runs the tamper demonstration against Docker (FIND-02), a second database user for the audit table (FIND-03), and the external anchor (FIND-04).

---

## 10. Where this design will fail (tech-lead review)

1. **It is a single-machine deployment, and only that.** One process, one container, in-memory login counting, migrations at start-up, plain HTTP. Each of those is the right choice for a demo on a laptop, and each breaks the moment there are two of anything. The README says so; nothing enforces it.
2. **Docker is now part of the test surface, and the suite does not run it.** 11 tests check the files Docker reads, but nothing in `pytest` builds the image or starts the stack. A broken `apt`/PyPI mirror, a new `postgres:16-alpine` release or a Docker Desktop update can break `docker compose up` while all 335 tests pass. This week's evidence that the stack works is the manual runs in section 5.
3. **The demo password is the admin password.** Every container start ensures `admin` exists, with `DEMO_PASSWORD`. Anyone who reads `.env` is a superuser, and `.env` is a file people paste into chats.
4. **"Passwords apply only on the first start" will bite.** It is the most common Docker-PostgreSQL support question, and the only fix that keeps data is psql. Documented, not solved.
5. **The `X-Forwarded-Proto` trust.** Switch on `DJANGO_HTTPS` with the container reachable directly, and any client can claim it is on HTTPS. Django has no way to tell.
6. **The image depends on two moving tags.** Reproducible this week, not next month.
7. **Image size.** 316 MB, of which ~17 MB is static files (with their `.map` and `.gz` copies) the API needs only for Swagger UI and the admin. Not a problem; a sign that "slim" is relative.

### Harsh truth

The "done when" is the easiest of the eleven to meet and the easiest to meet badly. `docker compose up` "ran the whole system" within the first 20 minutes, and that version would have shipped a server whose database login was a superuser, whose secret key could be the one printed in `.env.example`, which exposed the admin site to the local network, logged no errors, and would have silently stopped working on a Windows checkout. None of those would have shown up in a demo. What made this week worth more than the first `up` was reproducing the failures on purpose (section C of the bug log), not the YAML.

The other truth: this is still not deployable to the internet, and it should not be described as "production-ready" in the report. "Containerised, configured through the environment, reproducible on any machine with Docker, and checked by `manage.py check --deploy` behind HTTPS" is what the evidence supports, which is what report section 7 already claims.

---

## 11. Questions to test yourself

1. Why does the healthcheck use `-h 127.0.0.1`, and what would go wrong on the very first start without it?
2. Your `.env` says `DJANGO_DEBUG=True`. What is DEBUG inside the web container, and which line decides that?
3. Why is the database user created by a SQL file instead of by setting `POSTGRES_USER=flowguard` on the db service?
4. What would `--workers 2` change for someone trying passwords on `/api/auth/token/`?
5. Why `exec "$@"` and not just `"$@"` at the end of the entrypoint?
6. You edit `workflows/views.py`. Which Dockerfile steps run again on the next `docker compose up --build`, and why not `pip install`?
7. Why does the site root answer 302 and not 301?
8. You change `POSTGRES_PASSWORD` in `.env` and restart. What happens, and what are your two ways out?
9. A teammate adds a folder `reports/` with Python code the server imports. What else must they change, and what happens if they forget?
10. Why does `test_deploy_check` expect exactly four warnings with HTTPS off, rather than "some warnings"?

---

## What Week 12 builds on

Week 12 in the plan (the SDLC report's Day 11): "Bug fixes, clean-up and demonstration script", done when "the full demonstration runs in five minutes without errors". This week's stack starts from nothing in about 9 seconds and every smoke script passes against it. Open for Week 12: the demo client at the site root (report 7, planned since Week 2), how the tamper demonstration reaches the database in Docker (FIND-02), and the decisions in the bug log.

Week 12 starts only when you say **continue for week 12**.
