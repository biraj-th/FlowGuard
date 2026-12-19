# FlowGuard project state

A running record of what exists after each build week: files, API routes, test status and open items. **Append a section at the end of every week; never rewrite earlier sections.** Weeks 2 and 3 were back-filled in Week 4, when this file was introduced.

**Weeks, not days (renamed 19 Dec 2026).** These logs follow the weekly log of the internship report (Table 3.2): Week 1 was orientation and environment setup, and the SDLC report's eleven build days (its plan in 5.3, Day 1 to Day 11) are Weeks 2 to 12. Day *N* of the plan is Week *N+1* here. The files were renamed from `DAY1_*`, `DAY2_*` and `dayNN_*` to `weekNN_*`; dates and git commit messages quoted in the logs are left exactly as they were recorded.

Project root: `/mnt/project-files/FlowGuard/`. Internal layout follows the SDLC report (section 5.2): `config/`, `accounts/`, `workflows/`, `audit/` (from Week 6), `tests/`.

---

## Current snapshot (end of Week 12)

This snapshot and the two tables below it are refreshed each week; the per-week sections further down are append-only.

| | |
|---|---|
| Last completed week | **Week 12** (the last week of the plan): bug fixes, clean-up and the demonstration: `scripts/demo.py` (36 checks in seven acts, including tampering in the database) and the demo client at `/` (`frontend/index.html`) |
| Tests (PostgreSQL 16, the default) | 348 passed |
| Tests (SQLite, `DATABASE=sqlite`) | 343 passed, 5 skipped (PostgreSQL-only: 3 concurrency tests, the double-click race, the UTF-8 check) |
| Coverage (`python -m pytest --cov`) | 97% branch coverage on PostgreSQL, 96% on SQLite |
| Mutation check (`python scripts/mutation_check.py`) | 90 of 90 deliberate breakages caught (copies run on SQLite); 2 PostgreSQL-only rules broken by hand in Week 10 |
| Lint (`ruff check .`) | Clean; rules pinned in `ruff.toml`, `ruff==0.17.7` (Week 12) |
| Demonstration (`python scripts/demo.py`) | 36 of 36 against Docker in about 5 s; also run by `tests/test_demo.py` against a test server |
| Workflows (`seed_demo`) | Leave approval; Expense approval (claims above NPR 50,000 go on to FINANCE) |
| Demo users (`seed_demo`) | 8: admin, alice, bob, carol, dave, frank, fiona (Finance manager, also FINANCE), grace (FINANCE) |
| Database | PostgreSQL from `POSTGRES_*` environment variables (must be UTF-8); `DATABASE=sqlite` for a local file |
| Docker (Week 11) | `docker compose up --build`: `web` (Python 3.12, gunicorn 1 process x 4 threads, WhiteNoise, runs as `flowguard`, DEBUG always off; `migrate` and `seed_demo` at start) and `db` (`postgres:16-alpine`, volume `pgdata`; FlowGuard connects as a non-superuser without CREATEDB). API on `127.0.0.1:8000` only; database not published |
| API documentation | Swagger UI at `/api/docs/` (linked from the demo client), OpenAPI 3 schema at `/api/schema/` |
| Demo client (Week 12) | `/`: one HTML file, tokens in memory only, Content-Security-Policy allowing its one script and one style by hash |
| Migrations | `accounts.0001_initial`, `workflows.0001_initial`, `workflows.0002_requesthistory`, `audit.0001_initial` (none added in Weeks 10 to 12) |
| Next | The plan is complete (Weeks 1 to 12). Open by decision: external anchor, keyed hash, request reconciliation (left out, Week 12), a second database user for the audit table. Open items: week12_bugs section F. |

### All API routes so far

| Method | Route | Access | Since |
|---|---|---|---|
| POST | `/api/auth/token/` | anyone (10/min per IP) | Week 2 |
| POST | `/api/auth/token/refresh/` | holder of a refresh token | Week 2 |
| GET | `/api/me/` | authenticated | Week 2 |
| GET | `/api/workflows/` | authenticated (non-admins: active only); paginated (Week 10) | Week 3 |
| POST | `/api/workflows/` | ADMIN role | Week 3 |
| GET | `/api/workflows/{id}/` | authenticated | Week 3 |
| GET | `/api/requests/` | authenticated: own; MANAGER also own team's; FINANCE/ADMIN all (Week 5); paginated, filtered by `?status=&workflow=&created_after=&created_before=` within that scope (Week 10) | Week 4 |
| POST | `/api/requests/` | a role allowed on the workflow's first step; must carry every field the workflow's conditions read (Week 9) | Week 4 |
| GET | `/api/requests/{id}/` | can see it (else 404) | Week 4 |
| POST | `/api/requests/{id}/transition/` | can see it + allowed role + object rules (Week 5); stores `comment`; a manager's own request is reviewed by ADMIN (Week 6); the request's amount or data picks the route, 400 `no_condition_matched` if none fits (Week 9); 403 `not_permitted_on_request` for anyone who already acted on an earlier step (Week 10) | Week 4 |
| GET | `/api/requests/{id}/history/` | can see it (else 404) | Week 5 |
| GET | `/api/audit/` | ADMIN role (whole chain, in order); paginated (Week 10) | Week 6 |
| GET | `/api/audit/{sequence}/` | ADMIN role (one entry, by its place in the chain) | Week 6 |
| GET | `/api/audit/verify/` | ADMIN role (recompute the chain; first broken entry, if any) | Week 7 |
| GET | `/api/schema/` | anyone (OpenAPI 3 schema; YAML, `?format=json` for JSON) | Week 10 |
| GET | `/api/docs/` | anyone (Swagger UI, report 4.5) | Week 10 |
| — | `/admin/` | Django staff | Week 2 |
| GET | `/` | anyone: the demo client (`frontend/index.html`, with a Content-Security-Policy); GET and HEAD only (Week 12; a redirect to `/api/docs/` in Week 11) | Week 11 |

PUT, PATCH and DELETE are not offered on workflows or requests (405). Only GET is offered on history and on the audit trail (405 otherwise, TC17).

Since Week 10 every list answers `{"count", "next", "previous", "results"}`: `?page=`, `?page_size=` (20 by default, at most 100). A request's `/history/` is a plain list. Filters apply to `GET /api/requests/` only, never to a detail, transition or history URL.

Command line (Week 7): `python manage.py verify_audit_chain` (exit status 1 when the chain is broken).

Every `/api/` route above has a row in `tests/test_permissions.py::ROUTES` (who gets which status). A new route fails `test_every_api_route_has_an_access_rule` until it has one (Week 8). `/` is covered by `tests/test_demo.py` (Week 12).

### Deviations from the SDLC report (for your decision)

| # | Deviation | Week | Why |
|---|---|---|---|
| 1 | `Role.name` is a validated free code, not a fixed list of 4 | 2 | NFR6: a new workflow may need a new role without a code change |
| 2 | Login rate limit (10/min per IP) | 2 | Brute-force brake; not in the report |
| 3 | No PUT/PATCH/DELETE on workflows | 3 | Report lists GET/POST only; edits need versioning |
| 4 | Workflow lock + "Copy as new workflow" | 4 | Protects in-flight requests; adds no model or endpoint |
| 5 | Creator roles derived from the first step's roles | 4 | Same result as "employee creates" for leave; data-driven |
| 6 | ~~`comment` accepted but not stored until Week 5~~ | 4 | **Resolved Week 5**: stored on `RequestHistory` |
| 7 | Log names `weekNN_walkthrough.md` / `weekNN_bugs.md` (renamed from `DAY1_*`, `DAY2_*` and `dayNN_*` on 19 Dec 2026) | 4 | The internship report keeps a weekly log; one naming rule for all twelve weeks |
| 8 | Nobody reviews their own request, whatever their role | 5 | Report is silent; separation of duties (Week 2 LATENT-02) |
| 9 | A draft (initial state) is moved on by its creator only | 5 | Stops a teammate submitting your draft; report is silent |
| 10 | A role not in `ROLE_SCOPE` reaches its holder's own requests only | 5 | Deny by default (NFR2); report lists only 4 roles |
| 11 | Audit hash covers the fields as one canonical JSON list, not `a \|\| b \|\| c` | 6 | Literal concatenation lets digits slide between fields (week06_bugs DESIGN-01) |
| 12 | Chain writers serialised by a PostgreSQL advisory lock, not a lock on the latest row | 6 | The report's row lock lost 5 of 8 concurrent writers (week06_bugs BUG-01) |
| 13 | A manager's own request (past the draft) is reviewed by ADMIN | 6 | Your decision after Week 5: one manager per team; report is silent |
| 14 | Audit payload values that are not plain JSON are stored as strings (`"85000.00"`) | 6 | A stored payload must hash the same after a round trip on SQLite and PostgreSQL |
| 15 | `GET /api/audit/` and `/api/audit/{sequence}/` added in Week 6 (report 4.5 lists them, no day given) | 6 | Makes the trail visible; TC17 needs a route that answers 405 |
| 16 | Users, teams, roles and a user's Django groups/permissions are audited; email and password recorded only as "changed" | 7 | FR8 "key record"; closes Week 6 LATENT-01; an append-only log can never forget a value |
| 17 | `GET /api/audit/verify/` answers 200 with `valid: false`, plus `broken_at`, an error code and a message | 7 | Report gives no response format; a broken chain is a finding, not a failed request |
| 18 | `manage.py verify_audit_chain` command added | 7 | Report 4.1: services reusable from a command-line tool; lets cron raise the alarm |
| 19 | `tests/` has 13 files (11 in Week 8; `test_api_docs.py` and `test_listing.py` in Week 10), not the report's 4 (5.2); `test_history.py` merged into `test_transitions.py` | 8, 10 | The report's four names hold exactly their four concerns; one `test_audit.py` would be about 900 lines and workflow-definition tests would have no home |
| 20 | `scripts/mutation_check.py` added; test strength measured by deliberate breakages, not only coverage (6.3) | 8 | 96% coverage hid 11 untested rules, one a security rule |
| 21 | The route is chosen before the role check (report 4.3 checks roles first) | 9 | Otherwise a wrong-role user can get 400 "no condition matched" instead of 403 when routes need different roles |
| 22 | Two routes that both fit: 409 `workflow_misconfigured`, not "first candidate" (4.3) | 9 | "First" would depend on row ids; valid definitions can no longer overlap (25) |
| 23 | A request must carry every field its workflow's conditions read (400 at creation) | 9 | An expense without an amount would stall at the manager with no route |
| 24 | `evaluate_condition()` is in `workflows/conditions.py`, not `services.py` (5.2) | 9 | One module owns the condition format; `services.py` imports it |
| 25 | Twin transitions must give every value exactly one route, checked when the workflow is defined | 9 | `<` / `>` at the limit would strand exactly 50,000; `<=` / `>=` would give it two routes |
| 26 | Deleting a role that any transition allows is refused (`ProtectedError`; admin shows "cannot delete") | 9 | Week 8 FIND-01: the deletion stranded requests for good; your go-ahead in Week 9 |
| 27 | Whoever has already moved a request on cannot act on it again (403 `not_permitted_on_request`) | 10 | Week 9 FIND-02: one person holding MANAGER and FINANCE approved both steps of a claim |
| 28 | EMPLOYEE, MANAGER, FINANCE and ADMIN cannot be renamed; the admin shows their names read-only | 10 | Team scope and escalation find these roles by name; a rename silently stranded requests |
| 29 | `seed_demo` creates 8 users: fiona (Finance manager, also FINANCE) and grace (FINANCE) added | 10 | Week 9 FIND-01; with rule 27 every demo claim needs two different finance-side people |
| 30 | `DATABASE=sqlite` keeps a SQLite fallback (report 5.1: PostgreSQL); any other value stops the project | 10 | A quick try without a server; a typo must never fall back silently |
| 31 | A system check (`flowguard.E001`) refuses a PostgreSQL database that is not UTF-8, before `migrate` | 10 | Week 8 ENV-01: a SQL_ASCII database failed with a 500 on the first non-English name |
| 32 | `GET /api/schema/` added (report 4.5 lists only `/api/docs/`); open to anyone | 10 | The Swagger page reads the schema from it |
| 33 | Swagger UI's files are served by FlowGuard (`drf-spectacular-sidecar`), not a CDN; the page does not keep tokens | 10 | Works offline; no third-party script next to the tokens |
| 34 | Every list is paginated (requests, workflows, audit trail; 20 per page, at most 100); a request's history is not | 10 | FR11 names request lists only; an unbounded audit list grows forever |
| 35 | Filter parameters: `status` (exact state name), `workflow` (whole-number id), `created_after` / `created_before` (calendar days in UTC, ISO dates only, inclusive); a value that names nothing gives an empty list, a malformed one a 400 | 10 | FR11 names status, workflow and date but no parameters; `10/01/2026` would otherwise be read as 1 October |
| 36 | Filters apply to the request list only, never to detail, transition or history URLs | 10 | DRF would otherwise turn `/api/requests/5/?status=APPROVED` into a 404; 404 must mean "not visible to you" (4.5) |
| 37 | Two database users in Docker: superuser `postgres` (used once, by `docker/postgres/10-create-app-user.sql`) and `flowguard` (the server: no superuser, no CREATEDB) | 11 | The image's default would make the server a superuser, able to run shell commands on the db container (`COPY ... TO PROGRAM`) |
| 38 | The container always runs with DEBUG off, whatever `.env` says | 11 | `.env` keeps `DJANGO_DEBUG=True` for `runserver`; the container is the production setup |
| 39 | One gunicorn process with 4 threads (report 7 names gunicorn, no sizing) | 11 | The login limit is counted per process; at most 4 database connections |
| 40 | With DEBUG off, a secret key under 50 characters stops the project (was: only an empty key) | 11 | `.env.example`'s placeholder is public and signs JWTs |
| 41 | `DJANGO_HTTPS` switches on the HTTPS redirect, secure cookies, HSTS (1 hour by default) and the proxy header; off by default | 11 | `docker compose up` serves plain HTTP on localhost; HSTS on localhost would stick for every project |
| 42 | The API is published on `127.0.0.1` only (`WEB_PORT`, default 8000); the database is not published | 11 | Docker's published ports get past the usual host firewall rules |
| 43 | `/` redirects (302) to `/api/docs/` | 11 | Report 7 puts the demo client at the root (Week 12); 302 so browsers do not remember it |
| 44 | `requirements.txt` (server, installed in the image) and `requirements-dev.txt` (adds the test tools) | 11 | The image carries no test tools; local setup is now `pip install -r requirements-dev.txt` |
| 45 | Django logs to the console (INFO; every 500 with its traceback) | 11 | Django's default prints nothing with DEBUG off, so a 500 under gunicorn left no trace |
| 46 | Static files: `CompressedStaticFilesStorage` (gzip, no hashed names, 60-second browser cache) | 11 | The "Manifest" variant failed 10 tests (DEBUG off without `collectstatic`) |
| 47 | `/` serves the demo client with a hash-based Content-Security-Policy (replaces deviation 43's redirect) | 12 | Report 7 places the client at the root; the policy is an addition |
| 48 | The client keeps tokens in memory only; reloading the page logs out | 12 | Storage outlives the page and is readable by any script on the address |
| 49 | The demonstration is a script with a PASS/FAIL line per check (`scripts/demo.py`), plus the client by hand | 12 | A demonstration that can fail visibly; it also runs inside the test suite |
| 50 | The demo's tamper act reaches the database through `docker compose exec db psql`, as the database superuser | 12 | The database is not published (week11 FIND-02, decided as recommended) |
| 51 | `scripts/tamper_demo.py` removed; `scripts/demo.py` act 7 replaces it | 12 | One place that rewrites the audit table; the old one could not reach Docker |
| 52 | `seed_demo` enforces Django's password rules on `DEMO_PASSWORD` | 12 | One of the demo users is a superuser (week11 latent 9) |
| 53 | Lint rules pinned in `ruff.toml`, `ruff==0.17.7` in `requirements-dev.txt` | 12 | "Clean" must mean the same on every machine |

Not a deviation: the model is still named `Request`, as the report says (the rename to `ApprovalRequest` was declined in Week 4).

---

## Week 1: orientation and environment setup

**Done when:** not a step of the SDLC report's plan (its Day 1 is Week 2). The tools the project starts from run: Python 3.12, Git, Django 5.2.

No code, no files in the repository, no routes. The internship report's weekly log (Table 3.2) records onboarding, agreeing the internship's goals, and installing Python, Django and Git. `docs/week01_walkthrough.md` sets out the plan (all twelve weeks against the report's eleven build days) and the environment step by step; `docs/week01_bugs.md` records no errors for the week (none were logged) and lists the setup problems met in later weeks. Both were written on 19 Dec 2026, when the logs were renamed from days to weeks.

---

## Week 2: setup, custom User, Team, Role, JWT login

**Files added**

```
.env.example  .gitignore  manage.py  pytest.ini  requirements.txt
config/__init__.py  config/settings.py  config/urls.py  config/asgi.py  config/wsgi.py
accounts/__init__.py  accounts/apps.py  accounts/models.py  accounts/admin.py
accounts/serializers.py  accounts/views.py  accounts/urls.py
accounts/migrations/__init__.py  accounts/migrations/0001_initial.py
accounts/management/__init__.py  accounts/management/commands/__init__.py
accounts/management/commands/seed_demo.py
tests/__init__.py  tests/conftest.py  tests/test_auth.py  tests/test_accounts.py
scripts/smoke_week2.py
docs/week02_walkthrough.md  docs/week02_bugs.md
```

**API routes added:** `POST /api/auth/token/`, `POST /api/auth/token/refresh/`, `GET /api/me/`, `/admin/`

**Tests at end of week:** 26 passed

---

## Week 3: Workflow, State, Transition (allowed roles), Request

**Files added**

```
accounts/permissions.py
workflows/__init__.py  workflows/apps.py  workflows/models.py  workflows/conditions.py
workflows/services.py  workflows/definitions.py  workflows/serializers.py
workflows/views.py  workflows/urls.py  workflows/admin.py
workflows/migrations/__init__.py  workflows/migrations/0001_initial.py
tests/test_workflow_definition.py  tests/test_workflow_models.py
tests/test_workflow_api.py  tests/test_workflow_admin.py
scripts/smoke_week3.py
docs/week03_walkthrough.md  docs/week03_bugs.md
```

**Files changed:** `config/settings.py`, `config/urls.py`, `accounts/management/commands/seed_demo.py`, `tests/conftest.py`

**API routes added:** `GET /api/workflows/`, `POST /api/workflows/`, `GET /api/workflows/{id}/`

**Tests at end of week:** 86 passed

---

## Week 4: transition API with role checks

**Files added**

```
workflows/permissions.py
workflows/signals.py
tests/test_transitions.py
tests/test_permissions.py
scripts/smoke_week4.py
docs/week04_walkthrough.md
docs/week04_bugs.md
docs/PROJECT_STATE.md
```

**Files changed**

```
workflows/services.py      perform_transition(), error classes, workflow_is_locked(), copy_workflow()
workflows/serializers.py   RequestCreateSerializer, TransitionInputSerializer, RequestSerializer
workflows/views.py         RequestViewSet
workflows/urls.py          "requests" route
workflows/admin.py         lock-aware inlines, lock status, "Copy as new workflow" action
workflows/apps.py          ready() registers signals
tests/conftest.py          org / leave_request / as_user fixtures, REQUESTS + act(), fast test hasher
tests/test_workflow_models.py, tests/test_workflow_admin.py   lock tests
tests/test_accounts.py     @pytest.mark.real_hasher on the PBKDF2 test
pytest.ini                 real_hasher marker
.gitignore                 .ruff_cache/
```

**API routes added**

```
GET  /api/requests/
POST /api/requests/
GET  /api/requests/{id}/
POST /api/requests/{id}/transition/
```

**Migrations added:** none

**Tests at end of week:** 142 passed, 1 skipped, 2 xfailed (SQLite); 143 passed, 2 xfailed (PostgreSQL 16 sandbox)

**Code review:** Week 4 application code went from 480 to 407 added lines (−15%) with zero regressions.

**Open items handed to Week 5:** cross-team approval (TC07), self-approval, storing `comment` (`RequestHistory`), data-driven visibility.

---

## Week 5: object-level checks and request history

**Files added**

```
workflows/migrations/0002_requesthistory.py
tests/test_history.py
scripts/smoke_week5.py
docs/week05_walkthrough.md
docs/week05_bugs.md
```

**Files changed**

```
workflows/models.py        RequestHistory; STATE_NAME_MAX_LENGTH shared with State.name
workflows/permissions.py   ROLE_SCOPE, team-scoped visible_requests(), refusal(), may_act()
workflows/services.py      perform_transition(..., comment=""): object check, NotPermittedOnRequest (403), history row
workflows/serializers.py   TransitionInputSerializer (ModelSerializer), object-aware available_transitions, RequestHistorySerializer
workflows/views.py         comment passed to the engine; history action
workflows/admin.py         read-only RequestHistoryInline on the request page
accounts/serializers.py    UserSummarySerializer ({id, username})
tests/test_permissions.py  xfail markers removed; object-level tests
tests/test_transitions.py  race test uses two managers of the same team; checks history
docs/PROJECT_STATE.md      this section; snapshot, routes and deviations refreshed
```

**API routes added**

```
GET  /api/requests/{id}/history/
```

**API routes changed**

```
GET  /api/requests/                   managers see their own team only (was: all teams)
GET  /api/requests/{id}/              same narrowing: another team's request is 404 (TC07)
POST /api/requests/{id}/transition/   object-level 403 (code not_permitted_on_request); comment stored
```

**Migrations added:** `workflows.0002_requesthistory`

**Tests at end of week:** 181 passed, 1 skipped (SQLite); 182 passed (PostgreSQL 16.15 sandbox). The two Week 4 strict-xfail tests pass without markers. 13/13 mutations caught. Smoke scripts Weeks 2 to 5: 38/38.

**Code review:** Week 5 application code went from 174 to 168 added lines (−3%), net 137 to 131 (−4%), with zero regressions. Main gains: one source for the permission policy, no duplicated length limits.

**Open items handed on:** a team's only manager cannot get their own request approved (decision needed); teamless requests reachable by no manager; actor's team and acting roles not recorded (Week 6 audit payload); `ROLE_SCOPE` is code; no owner action after submission; finance and admin see all drafts; history editable until Week 6; history unpaginated until Week 10; race test still PostgreSQL-only.

**Decision after Week 5 (13 Dec 2026, revised the same day):** each team has exactly one manager, so a manager's own request is approved by the role above them. Option B (a second manager per team) is **dropped**; no seed change was made.

- When the creator of a request holds MANAGER, its review steps (the transitions that allow MANAGER) are performed by **ADMIN** instead. There is no hierarchy model, so ADMIN is the role above a manager.
- The self-approval block stays: an ADMIN never reviews their own request.
- ADMIN still cannot approve an ordinary employee's request (Week 4's role matrix keeps `admin approve -> 403`).
- Trade-off to record in the Week 6 docs: ADMIN both defines workflows and approves managers' requests, so one account holds both powers for that case.
- To be built and tested as the first step of Week 6. **Implemented in Week 6** (deviation 13).

---

## Week 6: ADMIN escalation and hash-chained audit log

**Done when:** every action creates a chained entry. **Met:** creating a workflow, creating a request and every transition each append one `AuditEntry` linked to the one before it, in the same transaction as the action.

**Files added**

```
audit/__init__.py
audit/apps.py
audit/models.py                 AuditEntry, AppendOnlyQuerySet, AuditImmutableError
audit/services.py               canonical_json, plain, sha256_json, entry_hash, write_entry (advisory lock on PostgreSQL)
audit/serializers.py            AuditEntrySerializer
audit/views.py                  AuditEntryViewSet (read-only, IsAdminRole, lookup by sequence)
audit/urls.py
audit/admin.py                  read-only AuditEntryAdmin
audit/migrations/__init__.py
audit/migrations/0001_initial.py
tests/test_audit.py             39 tests
scripts/smoke_week6.py           20 live checks, recomputes every hash client-side
docs/week06_walkthrough.md
docs/week06_bugs.md
```

**Files changed**

```
accounts/permissions.py     IsAdminRole; IsAdminRoleOrReadOnly now extends it
config/settings.py          "audit" in INSTALLED_APPS
config/urls.py              audit routes under /api/
workflows/permissions.py    ESCALATE_TO, effective_roles()
workflows/services.py       escalation in the role check; write_entry() in create_workflow, create_request (now atomic), perform_transition
workflows/serializers.py    available_transitions uses effective_roles(); WorkflowSerializer.create passes the actor
workflows/views.py          prefetch creators' roles; perform_create passes the actor
workflows/admin.py          "Copy as new workflow" records who copied
tests/test_permissions.py   escalation tests; self-approval now 403 role_not_permitted (needs ADMIN)
tests/test_history.py       query count 5 -> 6
tests/test_transitions.py   list query count 4 -> 5
scripts/smoke_week5.py       bob's own approval: expects 403 (now needs ADMIN)
docs/PROJECT_STATE.md       this section; snapshot, routes and deviations refreshed
```

**API routes added**

```
GET  /api/audit/                ADMIN role; POST is 405
GET  /api/audit/{sequence}/     ADMIN role; PUT, PATCH, DELETE are 405 (TC17)
```

**API routes changed**

```
POST /api/requests/{id}/transition/   on a request whose creator holds MANAGER, past the draft:
                                      MANAGER steps need ADMIN (403 role_not_permitted otherwise)
GET  /api/requests/, /{id}/           available_transitions follows the same rule
POST /api/workflows/, /api/requests/  now also write an audit entry
```

**Migrations added:** `audit.0001_initial`

**Audited actions:** `workflow.created`, `request.created`, `request.transitioned`. Not yet audited: user, team and role changes; workflow edits in the admin site.

**Tests at end of week:** 220 passed, 3 skipped (SQLite); 223 passed (PostgreSQL 16.15 sandbox). 18/18 mutations caught. Smoke scripts Weeks 2 to 6: 59/59 on a fresh database, 0 server 500s. Clean-room rebuild: 220 passed, 3 skipped.

**Code review:** Week 6 application code went from 266 to 262 added lines (−2%), net 251 to 237 (−6%), with zero regressions. Creating a request: 17 to 14 queries (Week 5: 10). `QuerySet.update()` on audit entries is now refused.

**Key finding:** the report's chain lock (lock the latest row) lost 5 of 8 concurrent writers on PostgreSQL, and 6 of 8 on an empty chain. Replaced by an advisory lock; 5/5 runs pass.

**Open items handed on:** user, team and role changes not audited (decision: recommended as Week 7's first step); workflow edits in the admin site not audited; ADMIN defines workflows, approves managers' requests and reads the trail; a full rewrite is undetectable without anchoring; one global chain lock; free text kept forever; `/api/audit/` unpaginated until Week 10; the database user can still UPDATE/DELETE audit rows; concurrency tests PostgreSQL-only. Week 5 items closed: a manager's own request (ADMIN reviews it), acting team and roles (in the audit payload).

---

## Week 7: account auditing, chain verification and tamper demonstration

**Done when:** editing a database row makes verification report the broken link. **Met:** editing any column of an entry is reported at that entry; deleting one is reported at the next (TC12, TC13, TC14), in tests and live on SQLite and PostgreSQL.

**Files added**

```
accounts/signals.py                                audit handlers for users, teams, roles and their links
audit/middleware.py                                audit_actor_middleware, current_actor()
audit/management/__init__.py
audit/management/commands/__init__.py
audit/management/commands/verify_audit_chain.py    command-line check, exit 1 when broken
tests/test_audit_accounts.py                       21 tests
tests/test_tamper.py                               28 tests (TC12, TC13, TC14, known limits)
scripts/tamper_demo.py                             live demonstration: edits rows in SQL, verifies, restores
docs/week07_walkthrough.md
docs/week07_bugs.md
```

**Files changed**

```
accounts/models.py                          SavedInTransaction mixin on Team, Role, User
accounts/apps.py                            ready() connects the signal handlers
accounts/management/commands/seed_demo.py   a new user is saved once (one user.created entry)
audit/services.py                           verify_chain(), _link_problem()
audit/views.py                              verify action
config/settings.py                          audit.middleware.audit_actor_middleware
tests/test_audit.py                         5 tests adjusted for account entries
tests/test_auth.py                          throttle test pins its own rate
scripts/smoke_week6.py                       entry 1 may be role.created
docs/PROJECT_STATE.md                       this section; snapshot, routes and deviations refreshed
```

**API routes added**

```
GET  /api/audit/verify/     ADMIN role; 200 with {"valid", "checked", "last_hash"} or
                            {"valid": false, "checked", "broken_at", "error", "detail"}; POST is 405
```

**Command added:** `python manage.py verify_audit_chain`

**Migrations added:** none

**New audit actions:** `user.created/changed/deleted`, `team.created/changed/deleted`, `role.created/changed/deleted`, `user.roles_added/removed`, `user.groups_added/removed`, `user.user_permissions_added/removed`. Actor: the signed-in user of the web request, empty for `seed_demo`, `createsuperuser` and the shell.

**Tests at end of week:** 269 passed, 3 skipped (SQLite); 272 passed (PostgreSQL 16.15 sandbox). 19/19 mutations caught. Live on a fresh database, SQLite and PostgreSQL: smoke Weeks 2 to 6 all passed (59/59 on SQLite), tamper demo 8/8, 0 server 500s. Clean-room rebuild: 269 passed, 3 skipped.

**Code review:** Week 7 application code went from 183 to 188 added lines (+3%), net 172 to 177 (+3%). The review made the code longer, not shorter: it removed a wasted query at every admin sign-in (2 to 1), stopped false "role removed" entries, replaced an abstract base that leaked its Meta, removed a line a mutation proved redundant, and added a missing test for the genesis link.

**Measured:** verification takes about 15 µs per entry (1.4 s for 100,000 entries on SQLite, 1.6 s on PostgreSQL). Creating a user costs 10 queries instead of 3; the suite runs 60 to 100% longer.

**Open items handed on:** deleting the newest entries or rewriting a suffix with recomputed hashes is not detected (pinned by tests; needs an external anchor); the hash has no key; business tables (request state) are not protected by the chain; nobody is alerted unless verification is scheduled; verification is linear (~15 s per million entries); deleting a role strips it from locked workflows (now audited, not blocked); `QuerySet.update()`, `team.members.add()`, `bulk_create()`, `loaddata` and raw SQL bypass the account audit; group permission changes and admin workflow edits are not audited; an empty `LOGIN_THROTTLE_RATE` breaks login. Week 6 items closed: role, team and user changes are audited.

---

## Week 8: tests for permissions, transitions and tampering

**Done when:** about 15 to 20 tests pass. **Met** (it was already met in Week 4, so the week measured test strength instead): 249 passed, 3 skipped on SQLite; 252 passed on PostgreSQL. Deliberate breakages caught: 33 of 44 with the Week 7 suite, **44 of 44** now.

**Files added**

```
.coveragerc                      settings for `python -m pytest --cov` (report 6.3)
scripts/mutation_check.py        44 deliberate breakages, each run against the full suite in a throwaway copy
docs/week08_walkthrough.md
docs/week08_bugs.md
```

**Files changed**

```
requirements.txt                    pytest-cov==7.1.0, coverage==7.18.0
tests/test_permissions.py           ROUTES table (every /api/ route x 8 callers), 405 for every other method,
                                    every served route must be in the table; ACTION_TABLE (2 creators x 4 states
                                    x 8 people x 3 actions, plus the action list); special cases (46 -> 61 tests)
tests/test_transitions.py           lifecycle over HTTP (history, audit, verify), typed errors, TC16 for each step,
                                    history tests from test_history.py, role-deletion known gap (20 -> 23)
tests/test_tamper.py                known limit: editing a request in its own table (28 -> 24)
tests/test_audit.py                 access, TC16, TC17 tests moved to the tables / test_transitions.py (39 -> 29)
tests/test_auth.py                  TC03 and a 405 test moved to the route table (14 -> 12)
tests/test_workflow_api.py          access and 405 tests moved to the route table (13 -> 7)
tests/test_workflow_definition.py   initial-and-final, self-loop, duplicate transition (25 -> 28)
tests/test_workflow_models.py       admin-side transition checks: out of a final state, to itself (25 -> 27)
tests/test_workflow_admin.py        one long line wrapped
docs/PROJECT_STATE.md               this section; snapshot and deviations (19, 20) refreshed
```

**Files removed**

```
tests/test_history.py               21 tests: 6 moved to test_transitions.py, 15 covered by the tables and the lifecycle test
```

**Application code changed:** none. **Migrations added:** none (`makemigrations --check`: no changes).

**API routes added:** none. **API routes changed:** none. Every existing route now has a row in `tests/test_permissions.py::ROUTES`:

```
POST /api/auth/token/                  POST /api/auth/token/refresh/        GET /api/me/
GET  /api/workflows/                   POST /api/workflows/                 GET /api/workflows/{id}/
GET  /api/requests/                    POST /api/requests/                  GET /api/requests/{id}/
POST /api/requests/{id}/transition/    GET  /api/requests/{id}/history/
GET  /api/audit/                       GET  /api/audit/verify/              GET /api/audit/{sequence}/
```

**Commands added:** `python -m pytest --cov`, `python scripts/mutation_check.py [ids]` (exit 1 if any breakage survives).

**Tests at end of week:** 249 passed, 3 skipped (SQLite); 252 passed (PostgreSQL 16.15 sandbox). 272 tests became 252: 65 removed as duplicates of a table row or merged, 45 added, 7 moved. Branch coverage 96% to 97% (SQLite and PostgreSQL). Mutation check 33/44 to 44/44; PostgreSQL-only breakages (row lock, chain lock) 2/2 on PostgreSQL. Clean-room rebuild: 249 passed, 3 skipped. ruff clean on every file changed this week.

**Code review:** test code 1,972 non-blank lines before and after the review (−5, +5): a duplicate helper, an unused alias and a hand-built set removed; explicit steps instead of a clever loop. Against Week 7: +31 lines (+1.6%) for 20 fewer tests and 11 more rules defended. `scripts/mutation_check.py`: 162 lines first draft, 175 lint-clean (a formatter would have made it 391).

**Key finding:** the Week 7 suite never tested that a finance manager (MANAGER + FINANCE) cannot approve another team's leave, nor that a new route gets an access rule. The code was right in both cases; nothing would have noticed if it stopped being right.

**Open items handed on:** deleting a role in use strands its requests permanently, even if the role is re-created (pinned; recommended fix first thing in Week 9); a request edited in its own table and tail deletion/rewrite of the chain still pass verification (pinned); both tables cover the leave workflow only (Week 9 must add the expense workflow); mutants are hand-written (mechanical run recommended for Week 12); PostgreSQL-only tests skip locally until Week 10; the database must be UTF-8 (week08_bugs ENV-01); admin list pages for teams and users untested.

---

## Week 9: expense workflow with amount-based routing to finance

**Done when:** two workflows run without changes to the engine code. **Met:** the expense workflow is data (`workflows/definitions.py`), and `test_expense_lifecycle_on_a_workflow_posted_as_json` POSTs it to `/api/workflows/` as plain JSON and runs report 3.4 end to end. The engine gained one general ability (choosing between transitions by condition); nothing in it names expenses, finance or the limit.

**First step (your go-ahead):** deleting a role that any transition allows is refused (Week 8 FIND-01).

**Files added**

```
docs/week09_walkthrough.md
docs/week09_bugs.md
```

**Files changed**

```
workflows/conditions.py              evaluate_condition(), input_errors(), route_errors(), field_type_errors();
                                     condition_errors() refuses NaN and text values on amount
workflows/services.py                choose_transition() and may_take() (one decision for engine and action list);
                                     NoConditionMatched (400) replaces ConditionsNotSupported (501);
                                     create_request() checks input_errors(); validate_definition() checks routes;
                                     transitions_allowing()
workflows/serializers.py             available_transitions asks services.may_take()
workflows/permissions.py             may_act() removed (no caller left)
workflows/signals.py                 guard_role_in_use (pre_delete on Role)
workflows/definitions.py             EXPENSE_APPROVAL, FINANCE_LIMIT; BUILT_IN = [LEAVE_APPROVAL, EXPENSE_APPROVAL]
accounts/admin.py                    RoleAdmin.get_deleted_objects: transitions listed as protected
accounts/management/commands/seed_demo.py   docstring (creates both workflows)
tests/conftest.py                    expense_workflow fixture
tests/test_permissions.py            ACTION_TABLE keyed by (workflow, creator, state), 8 -> 18 situations,
                                     success cells name the state reached (61 -> 71 tests)
tests/test_transitions.py            role deletion refused; expense lifecycle (JSON workflow); TC09/TC10 through
                                     the database; no amount; no route; route before role (23 -> 28)
tests/test_workflow_definition.py    both built-ins; route gaps/overlaps; mixed types; evaluation; inputs (28 -> 56)
tests/test_workflow_admin.py         admin refuses to delete a role in use (8 -> 9)
tests/test_workflow_models.py        seed_demo creates both workflows (27 -> 27)
scripts/mutation_check.py            44 -> 50 mutants (C1-C8, R1-R2 added; engine anchors moved; P13-P16 retired)
docs/PROJECT_STATE.md                this section; snapshot, routes and deviations 21-26 refreshed
```

**Migrations added:** none (`makemigrations --check`: no changes).

**API routes added:** none. **API routes changed (behaviour):**

```
POST /api/requests/                   400 when a field the workflow's conditions read is missing or of the wrong type
                                      ("amount is required, as a number: this workflow routes on it.")
POST /api/requests/{id}/transition/   the request's amount/data picks the route among same-named transitions;
                                      400 no_condition_matched if none fits; 409 workflow_misconfigured if two do;
                                      the role and object checks apply to the chosen route
GET  /api/requests/ and /{id}/        available_transitions computed by the engine's own choose_transition()
GET  /api/workflows/                  seed_demo data now lists "Expense approval" too
/admin/accounts/role/                 deleting a role in use shows Django's "cannot delete" page
```

**Tests at end of week:** 293 passed, 3 skipped (SQLite); 296 passed (PostgreSQL 16 sandbox; the 3 race tests 3 runs in a row). 252 -> 296 tests (2 removed, 46 added). Branch coverage 97% (SQLite 25 lines missed, PostgreSQL 23). Mutation check 50 of 50. Reverse file order: 293 passed, 3 skipped. Live server on a fresh PostgreSQL database with `seed_demo`: report 3.4 end to end with real logins, chain verified; `scripts/smoke_week6.py` all passed. ruff clean on every file changed this week.

**Code review:** application code in this week's 8 files: 897 non-blank lines in Week 8, 1,113 after the build, 1,118 after the review (+3 for a function list in a docstring; double validation of conditions and a double engine call per action removed). The structural simplification was in the build: the engine's per-candidate bookkeeping became one chosen route, and the action list's separate copy of the permission rules became one call into the engine (5 mutants guarding the copy retired, 1 kept).

**Key findings (open, decisions for you):** one person holding MANAGER and FINANCE can approve the same claim at both steps (FIND-02, pinned in the action table as KNOWN GAP); in the demo data nobody can complete frank's claims, because the Finance team has no manager and frank is the only FINANCE holder (FIND-01); renaming a built-in role silently drops its scope.

**Open items handed on:** route coverage is proven only for twins on one field; strict typing of `data.<key>` values; PostgreSQL-only tests still skip on SQLite until Week 10; external anchor, keyed hash, reconciliation, mechanical mutation run (Week 11 and 11).


---

## Week 10: PostgreSQL, OpenAPI documentation, filtering and pagination

**Done when:** the documentation page works and lists filter by status. **Met:** `/api/docs/` rendered in headless Chrome against a live server on PostgreSQL (14 operations, Authorize button, schemas); the schema offers `status`, `workflow`, `created_after`, `created_before`, `page` and `page_size` on `GET /api/requests/`; `test_documentation_page_works_and_lists_filter_by_status` pins it, and `spectacular --validate --fail-on-warn` runs in the suite.

**First (the Week 9 recommendations, as relayed):** nobody acts on two steps of the same request (Week 9 FIND-02); `seed_demo` adds fiona (Finance manager, also FINANCE) and grace (FINANCE) (Week 9 FIND-01); the four built-in role names cannot be renamed.

**Files added**

```
accounts/checks.py                   system check flowguard.E001: the PostgreSQL database must be UTF-8
config/pagination.py                 PageNumberPagination: 20 per page, ?page_size= up to 100
workflows/filters.py                 RequestFilter (status, workflow, created_after, created_before),
                                     WholeNumberFilter, created_on_or()
tests/test_api_docs.py               documentation page, schema accuracy, every route documented, no warnings (4)
tests/test_listing.py                filters, malformed filters, filters on the list only, pagination (14)
docs/week10_walkthrough.md
docs/week10_bugs.md
```

**Files changed**

```
config/settings.py                   DATABASE=postgresql (default) | sqlite, POSTGRES_* variables, CONN_MAX_AGE and
                                     health checks; django_filters, drf_spectacular, drf_spectacular_sidecar;
                                     DEFAULT_PAGINATION_CLASS, DEFAULT_SCHEMA_CLASS; SPECTACULAR_SETTINGS
config/urls.py                       api/schema/, api/docs/
workflows/views.py                   queryset hints for the schema; @extend_schema on create, transition, history;
                                     REFUSED response; DjangoFilterBackend + RequestFilter; filter_queryset() (list
                                     only); "history" prefetch; history unpaginated and unfiltered
workflows/permissions.py             refusal(): "you already acted on an earlier step of this request"
audit/views.py                       ChainVerification response described for the schema
accounts/models.py                   Role.save() refuses renaming EMPLOYEE, MANAGER, FINANCE, ADMIN
accounts/admin.py                    RoleAdmin.get_readonly_fields(): built-in names read-only
accounts/apps.py                     imports checks
accounts/management/commands/seed_demo.py   fiona, grace (8 users)
requirements.txt                     psycopg[binary]==3.3.10, drf-spectacular==0.30.0,
                                     drf-spectacular-sidecar==2026.10.1, django-filter==26.2
.env.example                         POSTGRES_* block, CREATE USER / CREATE DATABASE hint, DATABASE=sqlite option
tests/test_accounts.py               seed counts (4, 3, 8) and fiona/grace roles; role rename refused; DATABASE typo
                                     stops the project; UTF-8 check (PostgreSQL) (12 -> 15)
tests/test_permissions.py            grace in every situation; fiona refused at frank's finance step; routes
                                     /api/schema/ and /api/docs/; lists read ["results"] (71 -> 75)
tests/test_transitions.py            double-click race on the four-eyes rule (PostgreSQL); query counts 7;
                                     skip reasons (28 -> 29)
tests/test_workflow_admin.py         built-in role names read-only (9 -> 10)
tests/test_workflow_api.py, tests/test_audit.py   paginated responses; query counts
scripts/smoke_week3.py ... smoke_week6.py, scripts/tamper_demo.py   lists read ["results"]; smoke_week6 follows `next`
scripts/mutation_check.py            copies run with DATABASE=sqlite; 50 -> 69 mutants (F1-F4, L1-L9, O1-O6)
docs/PROJECT_STATE.md                this section; snapshot, routes and deviations 19, 27-36 refreshed
```

**Migrations added:** none (`makemigrations --check`: no changes).

**API routes added**

```
GET  /api/schema/                    anyone: OpenAPI 3 schema (YAML; ?format=json for JSON)
GET  /api/docs/                      anyone: Swagger UI (report 4.5), its files served from /static/
```

**API routes changed (behaviour)**

```
GET  /api/requests/                  {"count","next","previous","results"}; ?page=, ?page_size= (max 100);
                                     ?status=<state name>, ?workflow=<id>, ?created_after=YYYY-MM-DD,
                                     ?created_before=YYYY-MM-DD (UTC days, inclusive), all within what the caller
                                     may see; malformed values 400, unknown values an empty list
GET  /api/workflows/                 paginated
GET  /api/audit/                     paginated
POST /api/requests/{id}/transition/  403 not_permitted_on_request: "you already acted on an earlier step of this
                                     request" (four-eyes rule)
GET  /api/requests/{id}/, transition, history   query strings no longer filter the lookup
/admin/accounts/role/<built-in>/     name shown read-only
```

**Tests at end of week:** 324 passed on PostgreSQL (the default); 319 passed, 5 skipped on SQLite (`DATABASE=sqlite`). Both also in reverse file order. The 4 PostgreSQL race tests 3 runs in a row. 296 -> 324 tests (+27 PostgreSQL). Branch coverage 97% (PostgreSQL, 27 lines missed) and 96% (SQLite, 39). Mutation check 69 of 69 in 4 min 40 s, plus the UTF-8 check and the double-click race broken by hand on PostgreSQL and caught. A fresh virtualenv from `requirements.txt`: same results. Live server on a fresh UTF-8 PostgreSQL database with `seed_demo`: smoke scripts Weeks 2 to 6 and `tamper_demo.py` all passed; frank's 90,000 claim: fiona approves as manager, fiona refused at finance (403), grace approves. A SQL_ASCII database is refused before `migrate` (`flowguard.E001`). ruff clean on every file changed this week.

**Code review:** application code in this week's 12 files: 462 code lines at the end of Week 9 (comments and docstrings not counted), 588 after the build, 587 after the review (non-blank lines 630, 799, 805). The review did not shorten the code; it fixed it: `?workflow=1.5` read as workflow 1, list filters turning detail URLs into 404s, `workflow` typed as "number" in the schema, an overstated 400 description; plus one helper for the two date filters and an explicit responses dict.

**Key findings (open, decisions for you):** Swagger UI will be a blank page with `DEBUG=False` until static files are served (WhiteNoise recommended for Week 11); the schema is public (report 4.5); the four-eyes rule rules out future "send back" loops.

**Open items handed on:** page drift and a `COUNT(*)` per page; date filters not index-friendly; connections per gunicorn worker (Week 11); the database user needs CREATEDB for tests only; the rename guard is in `save()` only; external anchor, keyed hash, reconciliation, mechanical mutation run (Weeks 11 and 12).

---

## Week 11: Docker Compose and README

**Done when:** `docker compose up` runs the whole system. **Met:** from an empty volume, `docker compose up --build` answered `/api/docs/` in 8.5 s (9.4 s after the review); Swagger UI rendered fully styled in headless Chromium (3 static files 200, 14 operations, no console errors); smoke scripts Weeks 2 to 6 passed against the containers; report 3.4's 85,000 expense claim went DRAFT → PENDING_MANAGER → PENDING_FINANCE → APPROVED with `verify` valid.

**First (the Week 10 carry-overs, as relayed):** Swagger UI's static files are served with DEBUG off (WhiteNoise); production security settings behind `DJANGO_HTTPS`; README written.

**Files added**

```
Dockerfile                               python:3.12-slim; pip install; collectstatic (throwaway key); user flowguard;
                                         gunicorn config.wsgi, 1 worker x 4 threads, --no-control-socket
.dockerignore                            allow-list: manage.py, requirements.txt, config/, accounts/, workflows/,
                                         audit/, docker/entrypoint.sh
docker-compose.yml                       db (postgres:16-alpine, pgdata volume, TCP healthcheck, not published);
                                         web (build ., env_file .env, DEBUG off, POSTGRES_HOST=db, 127.0.0.1:${WEB_PORT:-8000})
docker/entrypoint.sh                     migrate --noinput; seed_demo; exec "$@"
docker/postgres/10-create-app-user.sql   first start only: CREATE ROLE (login, no superuser, no CREATEDB);
                                         CREATE DATABASE ... OWNER ... ENCODING 'UTF8' TEMPLATE template0
.gitattributes                           *.sh, *.sql, Dockerfile: LF line endings
requirements-dev.txt                     -r requirements.txt + pytest, pytest-django, pytest-cov, coverage
tests/test_deployment.py                 static files with DEBUG off, root redirect, check --deploy, weak key,
                                         errors logged, LF line endings, Dockerfile user/workers, Compose ports/DEBUG (11)
docs/week11_walkthrough.md
docs/week11_bugs.md
```

**Files changed**

```
config/settings.py                       secret key: 50 characters with DEBUG off; DJANGO_HTTPS block (SSL redirect,
                                         secure cookies, proxy header, HSTS, CSRF_TRUSTED_ORIGINS, 2 checks silenced);
                                         WhiteNoiseMiddleware; STORAGES (CompressedStaticFilesStorage); LOGGING
config/urls.py                           "" -> RedirectView(pattern_name="docs") (302)
requirements.txt                         + gunicorn==27.0.1, whitenoise==6.12.0; test tools moved to requirements-dev.txt
pytest.ini                               filterwarnings: ignore WhiteNoise's "No directory at"
.env.example                             Docker section: POSTGRES_SUPERUSER_PASSWORD, WEB_PORT; DEMO_PASSWORD line;
                                         DJANGO_HTTPS, DJANGO_HSTS_SECONDS, DJANGO_CSRF_TRUSTED_ORIGINS, DJANGO_LOG_LEVEL
README.md                                written (was empty)
scripts/mutation_check.py                69 -> 81 mutants (K1-K12); refuses duplicate mutant ids
docs/PROJECT_STATE.md                    this section; snapshot, routes and deviations 37-46 refreshed
```

**Migrations added:** none (`makemigrations --check`: no changes).

**API routes added**

```
GET  /                                   anyone: 302 to /api/docs/ (until the Week 12 demo client)
```

**Routes changed (behaviour):** `/static/...` is served by WhiteNoise when DEBUG is off (gzip when accepted). No `/api/` route changed.

**Commands added**

```
docker compose up --build                build and start web + db (first start: create database user, migrate, seed)
docker compose logs -f web               server log, including 500 tracebacks
docker compose exec web python manage.py verify_audit_chain
docker compose down / down -v            stop (data kept) / stop and delete the pgdata volume
```

**Tests at end of week:** 335 passed on PostgreSQL (324 → 335); 330 passed, 5 skipped on SQLite; the PostgreSQL suite on Python 3.12 in a container: 334 passed (before the 11th deployment test). Branch coverage 97% (PostgreSQL) and 96% (SQLite). Mutation check 81 of 81. `spectacular --validate --fail-on-warn` exit 0; `check` no issues; `check --deploy` with DEBUG off: no issues with `DJANGO_HTTPS=True`, exactly W004/W008/W012/W016 without. In Docker: smoke Weeks 2 to 6 passed; data and audit count (51) kept across `down`/`up`; no audit entries added by a restart; database stopped → 500 with traceback in the log, 200 once it is back; FlowGuard's database user refused `COPY ... TO PROGRAM`; container runs as uid 10001.

**Code review:** code lines (no blanks, comments, docstrings) in this week's files: 387 at the end of Week 10, 602 after the build (+215), 576 after the review (+189, −12%). `.dockerignore` 30 → 9 lines (allow-list); one subprocess helper in the tests; a test that leaked file handles fixed.

**Key findings (open, decisions for you):** `seed_demo` at every container start creates a superuser with the shared demo password; `scripts/tamper_demo.py` cannot reach the database in Docker (Week 12 demo); FlowGuard's database user still owns, and can rewrite, the audit table.

**Open items handed on:** one server process (in-memory login limit; `migrate` at start would race with replicas); image tags not pinned to digests; no web health check; `.dockerignore` allow-list must grow with new folders (Week 12's demo client); `DJANGO_HTTPS` trusts `X-Forwarded-Proto`; byte-order text sorting in the Alpine database; external anchor, keyed hash, reconciliation.

---

## Week 12: bug fixes, clean-up and the demonstration

**Done when:** the full demonstration runs in five minutes without errors. **Met:** from a no-cache image build and an empty database volume: image 14 s, site root answering 8 s later, `python scripts/demo.py` 36 of 36 checks in 4.2 s (29 s end to end). The demo client in headless Chromium: 16 of 16 checks (alice, bob, grace and admin; an 85,000 claim through manager and finance; chain verified; no console errors or policy violations). Week 12 is the last week of the plan.

**Decisions:** week11_bugs section E taken as recommended (FIND-01 keep `seed_demo` at start; FIND-02 tamper through `docker compose exec db psql`; FIND-03 no second database user now; FIND-04 anchor out of scope). Decision card: the request-against-audit reconciliation check is left out (your choice); the demo shows its consequence.

**Files added**

```
frontend/index.html                      the demo client: login, create, submit/approve/reject with comment, filters,
                                         pages, detail and history, ADMIN: verify + the 10 newest audit entries
config/views.py                          demo_client: serves the page (GET/HEAD) with a Content-Security-Policy
                                         that allows its one script and one style by SHA-256
scripts/demo.py                          the demonstration: 7 acts, 36 checks (TC01-TC15, TC17); act 7 edits,
                                         re-hashes and deletes audit rows through psql and restores them exactly
ruff.toml                                lint rules: E, F, W, I, B, UP, SIM; line length 120; migrations excluded
tests/test_demo.py                       the site root and its policy, CRLF, read-only, no HTML parsing/storage/
                                         other sites, every called path exists; demo.py end to end; wrong password (9)
docs/week12_walkthrough.md
docs/week12_bugs.md
```

**Files changed**

```
config/urls.py                           "" -> demo_client (was a redirect to /api/docs/)
config/settings.py                       LOGIN_THROTTLE_RATE: empty means the default (week07 LATENT-12)
accounts/management/commands/seed_demo.py   validate_password() on DEMO_PASSWORD
.dockerignore                            + !frontend/index.html
requirements-dev.txt                     + ruff==0.17.7
tests/conftest.py                        run_python() and STRONG_KEY, shared by the subprocess tests
tests/test_accounts.py                   + weak demo passwords refused (3), empty login rate (1); uses run_python
tests/test_deployment.py                 - root redirect test; + the image lets in the demo client; uses run_python
tests/test_audit_accounts.py             io.StringIO() instead of /dev/null (Windows)
scripts/mutation_check.py                81 -> 90 mutants (E1-E9); K7 retargeted to the demo client
README.md                                the demonstration; the client at /; ruff; 348 tests; troubleshooting rows
.env.example                             DEMO_PASSWORD must pass Django's password rules
docs/PROJECT_STATE.md                    this section; snapshot, routes and deviations 47-53 refreshed
```

**Files removed**

```
scripts/tamper_demo.py                   replaced by scripts/demo.py act 7 (it could not reach the database in Docker)
```

**Migrations added:** none.

**API routes changed**

```
GET  /                                   anyone: the demo client (was: 302 to /api/docs/); POST/PUT -> 405
```

No `/api/` route changed.

**Commands added**

```
python scripts/demo.py                   the demonstration against http://127.0.0.1:8000 (Docker); exit status 0 = all passed
python scripts/demo.py --pause           wait for Enter between acts
python scripts/demo.py --no-tamper       skip act 7 (no database access, or SQLite)
python scripts/demo.py --psql "psql -h localhost -U flowguard -d flowguard"   act 7 against a local database
ruff check .                             lint with the pinned rules
```

**Tests at end of week:** 348 passed on PostgreSQL (335 → 348); 343 passed, 5 skipped on SQLite. Branch coverage 97% (PostgreSQL), 96% (SQLite). Mutation check 90 of 90 (9 min 6 s). `ruff check .` clean. Against Docker: demo 36 of 36; browser 16 of 16; probes: Enter in the comment box submits nothing, a slow earlier answer no longer mixes into the detail panel, the 11th login in a minute shows "Request was throttled. Expected available in N seconds."

**Code review:** code lines in this week's files: 1,096 at the start, 1,676 after the build (+580), 1,671 after the review (+575). `tamper_demo.py` (143) removed; `move()` + `expect()` merged into `step()` (every transition now checked); one helper and one repeated role check removed from the client. The review's main result was three bugs: a restore that was not one transaction, a race in the detail panel, Enter submitting the action form.

**Fixed this week (from earlier logs):** empty `LOGIN_THROTTLE_RATE` (week07 LATENT-12); weak `DEMO_PASSWORD` accepted (week11 latent 9); `/dev/null` in two tests (Windows); lint rules unpinned; the tamper demo unreachable in Docker (week11 FIND-02); the image's allow-list and the demo client (week11 latent 4).

**Open items:** the login limit (10 a minute per address) is shared by a whole demo; act 7 needs PostgreSQL and `psql`, and must not run while others use the system; the client's behaviour is tested in a browser by hand only; the hash formula is copied in two scripts; only `/` has a Content-Security-Policy; external anchor, keyed hash, reconciliation, second database user (by decision).

