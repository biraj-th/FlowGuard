# FlowGuard

A REST API for approval workflows, such as leave requests and expense claims, built with Django and Django REST Framework. It enforces who may approve what, records every action, and can show whether that record has been altered since.

- **Workflows are data.** States, transitions and the roles allowed on each transition are stored in the database, so a new approval process needs no code change.
- **Two layers of access control.** A role check (is this user a manager?) and an object check (is this request from the manager's own team?) on every action.
- **Tamper-evident audit trail.** Every action is written to an append-only log in which each entry carries the SHA-256 hash of the one before it. `GET /api/audit/verify/` recomputes the chain and names the first broken entry.

## Quick start with Docker

You need Docker Desktop (Windows, macOS) or Docker Engine with the Compose plugin (Linux).

1. Create your settings file from the example:

   ```sh
   cp .env.example .env            # Windows PowerShell: Copy-Item .env.example .env
   ```

2. In `.env`, set these four values. Generate each random value with
   `python -c "import secrets; print(secrets.token_urlsafe(50))"`, and avoid `$` in any value.

   | Variable | What it is |
   |---|---|
   | `DJANGO_SECRET_KEY` | Signs every login token. At least 50 characters, or the server refuses to start. |
   | `POSTGRES_PASSWORD` | Password of FlowGuard's own database user |
   | `POSTGRES_SUPERUSER_PASSWORD` | Password of the database superuser. FlowGuard never uses it. |
   | `DEMO_PASSWORD` | Password given to the demo users below |

3. Build and start both containers:

   ```sh
   docker compose up --build
   ```

   The first start creates the database, applies the migrations and creates the demo data. When the log shows `Listening at: http://0.0.0.0:8000`, open:

   - <http://localhost:8000/> for the demo client: log in as a demo user, create and submit requests, approve them, and (as `admin`) verify the audit trail.
   - <http://localhost:8000/api/docs/> for the interactive API documentation (Swagger UI).
   - <http://localhost:8000/admin/> for the Django admin site (log in as `admin`).

Two containers run: `web` (Django under gunicorn) and `db` (PostgreSQL 16). The API is published on this computer only (`127.0.0.1`). The database is not published at all; only the `web` container can reach it.

### Demo users

`seed_demo` runs on every start and creates only what is missing. Every demo user has the password from `DEMO_PASSWORD`.

| User | Team | Roles |
|---|---|---|
| admin | none | ADMIN (also a Django superuser) |
| alice | Engineering | EMPLOYEE |
| bob | Engineering | EMPLOYEE, MANAGER |
| carol | Sales | EMPLOYEE |
| dave | Sales | EMPLOYEE, MANAGER |
| frank | Finance | EMPLOYEE, FINANCE |
| fiona | Finance | EMPLOYEE, MANAGER, FINANCE |
| grace | Finance | EMPLOYEE, FINANCE |

### The demonstration (five minutes)

With the containers running, from the project folder:

```sh
python scripts/demo.py                # about 5 seconds; 36 checks, PASS or FAIL each
python scripts/demo.py --pause        # stops after each act, for presenting
```

It needs Python 3 only (no packages; with `python-dotenv` installed it reads `DEMO_PASSWORD` from `.env`, otherwise pass `--password`). In seven acts it shows the report's story with real logins: who may act on a leave request and who is refused (TC01 to TC08), a manager's own request going to ADMIN, the expense claim of 85,000 routed on to FINANCE (TC09, TC10), who sees what (TC15), the audit trail (TC11, TC12, TC17), and finally tampering: it edits, re-hashes and deletes an audit row **directly in the database** through `docker compose exec db psql`, shows that verification names the entry, and puts every row back exactly (TC13, TC14). It also shows the two things the chain cannot catch. Exit status 0 when every check passed.

Then open <http://localhost:8000/> and repeat a step by hand in the demo client. Logins are limited to 10 a minute per address and the script uses 6, so wait a minute between the script and the browser, or the page answers "Request was throttled. Expected available in N seconds."

Against `runserver` instead of Docker, act 7 needs `psql` and the database password: `PGPASSWORD=... python scripts/demo.py --psql "psql -h localhost -U flowguard -d flowguard"`, or skip it with `--no-tamper` (SQLite). Never run act 7 against real data: it rewrites rows.

### Trying it in Swagger UI

1. Open `POST /api/auth/token/`, press **Try it out**, send `{"username": "alice", "password": "<DEMO_PASSWORD>"}` and copy the `access` token.
2. Press **Authorize** at the top of the page and paste the token.
3. `GET /api/workflows/` lists both workflows. `POST /api/requests/` with `{"workflow": <expense id>, "title": "Conference trip", "amount": "85000.00"}` creates a draft.
4. `POST /api/requests/{id}/transition/` with `{"transition": "submit"}` sends it to bob. Log in as bob and `approve` it: because the amount is above 50,000 it moves to `PENDING_FINANCE`. Log in as grace and `approve` it again to reach `APPROVED`.
5. Log in as admin and call `GET /api/audit/verify/`: `{"valid": true, ...}`.

Access tokens expire after 15 minutes. Login is limited to 10 attempts a minute per address, so a burst of logins answers 429 until the minute is over.

### Everyday commands

```sh
docker compose up -d                  # start in the background
docker compose logs -f web            # follow the server's log (errors include tracebacks)
docker compose exec web python manage.py verify_audit_chain   # exit status 1 if broken
docker compose exec web python manage.py createsuperuser
docker compose down                   # stop; the data stays in the pgdata volume
docker compose down -v                # stop and DELETE all data
docker compose up --build             # after changing the code, frontend/index.html or requirements.txt
```

## Running without Docker

You need Python 3.12 or newer and a PostgreSQL 16 server.

1. Create the database (as a PostgreSQL superuser, in `psql`). The database must be UTF-8, and the user needs `CREATEDB` so the tests can create their own test database:

   ```sql
   CREATE USER flowguard WITH PASSWORD '...' CREATEDB;
   CREATE DATABASE flowguard OWNER flowguard ENCODING 'UTF8' TEMPLATE template0;
   ```

2. Copy `.env.example` to `.env` and set `POSTGRES_PASSWORD`. Keep `DJANGO_DEBUG=True` for local development; the secret key may then stay as it is.

3. Install, migrate, seed and run:

   ```sh
   python -m venv .venv
   source .venv/bin/activate          # Windows: .venv\Scripts\activate
   pip install -r requirements-dev.txt
   python manage.py migrate
   python manage.py seed_demo         # with DEBUG on, demo users get the password FlowGuard!2026
   python manage.py runserver
   ```

To skip PostgreSQL entirely, set `DATABASE=sqlite` in `.env`. Everything works except the concurrency tests, which are skipped.

`requirements.txt` holds what the server needs and is all the Docker image installs. `requirements-dev.txt` adds the test tools. gunicorn does not run on Windows; use `runserver` there, or Docker.

## Tests

```sh
python -m pytest                      # 348 tests on PostgreSQL
DATABASE=sqlite python -m pytest      # on SQLite: 5 PostgreSQL-only tests skip
python -m pytest --cov                # with branch coverage
python scripts/mutation_check.py      # breaks one rule at a time; every break must fail a test
ruff check .                          # lint (rules pinned in ruff.toml)
```

The tests do not need Docker. `tests/test_deployment.py` checks what the image relies on (static files served with DEBUG off, the deployment check, line endings, the Compose and Dockerfile settings) without starting a container. `tests/test_demo.py` checks the demo client's security policy and runs `scripts/demo.py` end to end against a test server (act 7 too, when the tests run on PostgreSQL and `psql` is installed).

## API

| Method | Route | Who |
|---|---|---|
| POST | `/api/auth/token/` | anyone: log in, receive access and refresh tokens |
| POST | `/api/auth/token/refresh/` | holder of a refresh token |
| GET | `/api/me/` | logged in: your profile, team and roles |
| GET, POST | `/api/workflows/` | read: everyone logged in; create: ADMIN |
| GET | `/api/workflows/{id}/` | logged in |
| GET, POST | `/api/requests/` | your visible requests (`?status=&workflow=&created_after=&created_before=`), or create one |
| GET | `/api/requests/{id}/` | anyone who may see it; includes `available_transitions` for you |
| POST | `/api/requests/{id}/transition/` | `{"transition": "approve", "comment": "..."}` |
| GET | `/api/requests/{id}/history/` | anyone who may see the request |
| GET | `/api/audit/`, `/api/audit/{sequence}/` | ADMIN |
| GET | `/api/audit/verify/` | ADMIN: recomputes the hash chain |
| GET | `/api/docs/`, `/api/schema/` | anyone: Swagger UI and the OpenAPI 3 schema |
| GET | `/` | anyone: the demo client (one HTML page; it only calls the routes above) |

Who sees a request: its creator; the manager of the creator's team; FINANCE and ADMIN see all. A request you may not see answers 404, not 403, so its existence is not revealed. Nobody reviews their own request or reviews two steps of the same request; a manager's own request is reviewed by ADMIN. Lists are paginated (20 per page, `?page_size=` up to 100).

### Built-in workflows

```
Leave approval     DRAFT --submit--> PENDING --approve--> APPROVED
                                        +-----reject----> REJECTED

Expense approval   DRAFT --submit--> PENDING_MANAGER --approve [amount <= 50,000]--> APPROVED
                                        |    +--approve [amount > 50,000]--> PENDING_FINANCE --approve--> APPROVED
                                        +--reject--> REJECTED <---------reject-------+
```

## Configuration

All settings come from environment variables, read from `.env` (see `.env.example` for every option). Docker Compose reads the same file. Inside the container, `DJANGO_DEBUG` is always off and `POSTGRES_HOST` is always `db`, whatever `.env` says.

| Variable | Default | Notes |
|---|---|---|
| `DJANGO_SECRET_KEY` | none | Required, at least 50 characters, when DEBUG is off |
| `DJANGO_DEBUG` | `False` | `True` for `runserver` only |
| `DJANGO_ALLOWED_HOSTS` | `localhost,127.0.0.1` | Host names the server answers to |
| `DATABASE` | `postgresql` | `sqlite` for a local file; anything else stops the server |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | `flowguard`, `flowguard`, none | In Docker, applied when the database volume is first created |
| `POSTGRES_HOST`, `POSTGRES_PORT` | `localhost`, `5432` | Ignored in Docker |
| `POSTGRES_SUPERUSER_PASSWORD` | none | Docker only |
| `DEMO_PASSWORD` | none | Required when DEBUG is off, so always in Docker |
| `WEB_PORT` | `8000` | Docker only: the port on this computer |
| `DJANGO_HTTPS` | `False` | `True` only behind a proxy that terminates TLS (see below) |
| `DJANGO_HSTS_SECONDS` | `3600` | With `DJANGO_HTTPS` only |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | none | e.g. `https://flowguard.example.com`, for the admin site behind HTTPS |
| `JWT_SIGNING_KEY` | `DJANGO_SECRET_KEY` | A separate key for tokens |
| `LOGIN_THROTTLE_RATE` | `10/min` | Login attempts per client address; empty means the default |
| `DJANGO_LOG_LEVEL` | `INFO` | Console log level |

## Before putting it on a real server

FlowGuard was built and demonstrated on one machine. `docker compose up` serves plain HTTP on localhost, and the setup assumes exactly that. Before anything is reachable from a network:

- **Put HTTPS in front** (a reverse proxy or load balancer), then set `DJANGO_HTTPS=True`. That turns on the redirect to https://, secure cookies and HSTS; `python manage.py check --deploy` then reports no issues. The setting trusts the proxy's `X-Forwarded-Proto` header, so the proxy must set it and the container must not be reachable around the proxy.
- **Remove the demo data step**: `docker/entrypoint.sh` runs `seed_demo` on every start, which creates eight users with one shared password, one of them a superuser. `seed_demo` refuses a password that fails Django's password rules, but one shared password is still one password.
- **The chain protects the log, not the business tables.** A request's state changed directly in SQL leaves the audit trail valid; only comparing the two would show it (`scripts/demo.py` demonstrates this; it was left out of scope).
- **The API documentation is public.** `/api/docs/` and `/api/schema/` describe every route to anyone, as the project report specifies. Security does not depend on hiding them, but many deployments close them.
- **The audit chain detects a changed or deleted entry, not a complete rewrite.** Someone with full database access can recompute every hash after their change, and removing the newest entries is not detected either. Closing that needs the latest hash kept somewhere the database's users cannot reach (anchoring), which this project does not do.
- **FlowGuard's database user owns its tables.** It has no superuser rights, but it could still change or delete audit rows directly in SQL; the chain is what reveals that.
- **One server process.** The login limit is counted in the process's memory. More gunicorn processes or containers would each count separately (and `migrate` at start-up would race); both need a shared cache and a separate migration step first.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `required variable ... is missing a value` | A required value is empty in `.env` (step 2 of the quick start). |
| `port is already allocated` | Something, often `runserver`, already uses port 8000. Set `WEB_PORT=8001` in `.env`. |
| `web` keeps restarting | `docker compose logs web` shows why. Most often the secret key is too short. |
| `password authentication failed for user "flowguard"` | `POSTGRES_PASSWORD` was changed after the database volume was created; the database still has the old one. Put the old value back, or `docker compose down -v` to start again with no data. |
| `set: Illegal option -` | `docker/entrypoint.sh` has Windows (CRLF) line endings. `.gitattributes` prevents this in a Git checkout; convert the file to LF if it was copied another way. |
| 400 Bad Request, and `Invalid HTTP_HOST header` in the log | The address you used is not in `DJANGO_ALLOWED_HOSTS`. |
| `Request was throttled. Expected available in N seconds.` | More than 10 logins in a minute from this address (the demo script uses 6). Wait. |
| `demo.py`: `Login as alice failed (HTTP 401)` | The password differs from `DEMO_PASSWORD` in `.env`. Pass `--password`, or install `python-dotenv` so the script reads `.env`. |
| `demo.py`: `docker compose exec ... failed` | Run it from the project folder with the containers up, or use `--psql` / `--no-tamper`. |
| The demo page did not change after editing it | The image holds a copy: `docker compose up -d --build`. |

## Project layout

```
config/       settings, root URLs, pagination; the view that serves the demo client
frontend/     index.html: the demo client (one file, no framework, no build step)
accounts/     User, Team, Role; login; /api/me/; seed_demo; UTF-8 database check
workflows/    Workflow, State, Transition, Request, RequestHistory; the engine (services.py)
audit/        AuditEntry; write_entry() and verify_chain() (services.py); verify_audit_chain command
tests/        pytest suite
scripts/      demo.py (the demonstration), per-week smoke tests against a running server, mutation check
docker/       container start-up script and database initialisation
docs/         weekly logs (week01 to week12: walkthrough and bug log for each) and PROJECT_STATE.md
```

The design, requirements and test plan are in the project's SDLC report. `docs/PROJECT_STATE.md` lists every file, route and deliberate deviation from that report, week by week. The logs are numbered by internship week: Week 1 was orientation and setup, and the SDLC report's build plan, Day 1 to Day 11, is Weeks 2 to 12.
