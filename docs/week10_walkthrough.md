# FlowGuard Week 10 walkthrough: PostgreSQL, OpenAPI documentation, filtering and pagination

**Done when (from the plan):** "The documentation page works and lists filter by status."

**Status: done and verified.** `/api/docs/` was rendered in a real browser (headless Chrome) against a live server on PostgreSQL. It shows the FlowGuard API with all 14 operations, and the schema behind it offers `status`, `workflow`, `created_after`, `created_before`, `page` and `page_size` on `GET /api/requests/`. `test_documentation_page_works_and_lists_filter_by_status` pins the same thing in the test suite.

**First, as you asked:** the three Week 9 recommendations were built before Week 10 itself:

- (A) nobody acts on two steps of the same request;
- (B) the demo data gains a Finance manager (fiona) and a second finance user (grace);
- (C) the four built-in role names cannot be renamed.

**Test results on the final, refactored code:**

| Run | End of Week 9 | End of Week 10 |
|---|---|---|
| PostgreSQL 16 (**now the project default**) | 296 passed | **324 passed** |
| SQLite (`DATABASE=sqlite`, the fallback) | 293 passed, 3 skipped | **319 passed, 5 skipped** (PostgreSQL-only tests) |
| Both again in reverse file order | same | same |
| PostgreSQL race tests, 3 runs in a row | 3 tests | **4 tests** (the new one is a double-click on the four-eyes rule) |
| Deliberate breakages caught (`scripts/mutation_check.py`) | 50 of 50 | **69 of 69**, plus 2 PostgreSQL-only ones checked by hand |
| Branch coverage | 97% | **97%** PostgreSQL (27 lines missed), **96%** SQLite (39) |
| Fresh virtualenv from `requirements.txt` only | | 324 passed (PostgreSQL), 319 passed and 5 skipped (SQLite) |
| Live server, `seed_demo` data, real logins | | smoke scripts Weeks 2 to 6 and the tamper demo: all passed |

Every output quoted below was captured during the real build on 13 Dec 2026.

---

## Contents

1. Decisions taken this week (and how to reverse them)
2. Files added and changed
3. Step 1 (follow-up A): each review step is a different person
4. Step 2 (follow-up B): a complete Finance team in the demo data
5. Step 3 (follow-up C): built-in role names are frozen
6. Step 4: PostgreSQL becomes the default database
7. Step 5: the OpenAPI schema and the Swagger page
8. Step 6: filtering the request list
9. Step 7: pagination on every list
10. Step 8: tests and scripts
11. Step 9: baseline, live run, code review, re-test
12. Traceability, how to verify, questions
13. Where this design will fail

---

## 1. Decisions taken this week (and how to reverse them)

| # | Decision | Why | To reverse |
|---|---|---|---|
| 1 | Whoever has already moved a request on (past the draft) cannot act on it again | Week 9 FIND-02: fiona (MANAGER + FINANCE) could approve the same claim twice. Recommended in Week 9; done first this week, as relayed | Delete the two lines after the `own` check in `refusal()` (`workflows/permissions.py`) and the `"history"` prefetch in the view |
| 2 | `seed_demo` adds fiona (Finance; EMPLOYEE, MANAGER, FINANCE) and grace (Finance; EMPLOYEE, FINANCE): 8 users, was 6 | Week 9 FIND-01: nobody could complete frank's claims. With rule 1, finance staff need each other | Remove the two rows from `DEMO_USERS` |
| 3 | EMPLOYEE, MANAGER, FINANCE and ADMIN cannot be renamed (`ValidationError`); the admin shows their name read-only | `ROLE_SCOPE` and `ESCALATE_TO` find these roles **by name** | Remove `Role.save()` and `RoleAdmin.get_readonly_fields()` |
| 4 | PostgreSQL is the default. `DATABASE=sqlite` switches to a local file. Any other value stops the project | Report 5.1 (PostgreSQL); SQLite kept for a quick try without a server; a typo must not fall back silently | Change the default in `DATABASE = os.environ.get("DATABASE", "postgresql")` |
| 5 | A system check (`flowguard.E001`) refuses a PostgreSQL database that is not UTF-8, before `migrate` | Week 8 ENV-01: a SQL_ASCII database failed on the first non-English name, with a 500 | Remove `checks` from the import in `accounts/apps.py` |
| 6 | Connections are kept for 60 s (`POSTGRES_CONN_MAX_AGE`) and health-checked before reuse | One new connection per HTTP request is slow on PostgreSQL | Set `POSTGRES_CONN_MAX_AGE=0` |
| 7 | `/api/schema/` added next to `/api/docs/`; both open to anyone | Report 4.5 opens `/api/docs/` to anyone; the page cannot work without the schema | `SERVE_PERMISSIONS` in `SPECTACULAR_SETTINGS` (mutant O1 shows the effect) |
| 8 | Swagger UI's files are served by FlowGuard itself (`drf-spectacular-sidecar`), never from a CDN | Works offline; no third-party script runs next to your tokens | Remove `SWAGGER_UI_DIST` and `SWAGGER_UI_FAVICON_HREF` |
| 9 | Swagger forgets the token when the page is closed (`persistAuthorization: False`) | A token left in browser storage outlives the session | Set it to `True` |
| 10 | **Every** list is paginated: requests, workflows and the audit trail. 20 per page, `?page_size=` up to 100. A request's history is not | FR11 asks for paginated request lists; an unbounded audit list grows forever | Remove `DEFAULT_PAGINATION_CLASS` (lists become plain arrays again) |
| 11 | Filters: `status` (exact state name), `workflow` (whole-number id), `created_after` / `created_before` (calendar days in UTC, ISO `YYYY-MM-DD` only, inclusive). A value that names nothing returns an empty list; a malformed value is 400 | FR11 names status, workflow and date; the report gives no parameter names | `workflows/filters.py` |
| 12 | Filters apply to the list only, never to a detail, transition or history URL | DRF would otherwise turn `/api/requests/5/?status=APPROVED` into a 404, and 404 must mean "not visible to you" (report 4.5) | Remove `filter_queryset()` from `RequestViewSet` |

In `PROJECT_STATE.md` decisions 1 to 5, 7, 8 and 10 to 12 are deviations 27 to 36 (decision 9 is part of 33; decision 6 is not a deviation).

---

## 2. Files added and changed

**Added**

| File | What it is |
|---|---|
| `accounts/checks.py` | the UTF-8 system check (decision 5) |
| `config/pagination.py` | the one pagination class every list uses |
| `workflows/filters.py` | `RequestFilter`: status, workflow, created_after, created_before |
| `tests/test_api_docs.py` | the documentation page, the schema's accuracy, every route documented, no generator warnings (4 tests) |
| `tests/test_listing.py` | filters, malformed filters, filters on the list only, pagination (14 tests) |
| `docs/week10_walkthrough.md`, `docs/week10_bugs.md` | this week's study and audit files |

**Changed**

| File | Change |
|---|---|
| `config/settings.py` | database block (PostgreSQL or SQLite), 3 new apps, pagination and schema classes, `SPECTACULAR_SETTINGS` |
| `config/urls.py` | `api/schema/` and `api/docs/` |
| `workflows/views.py` | schema hints and annotations, the filter backend, `filter_queryset()`, the `"history"` prefetch |
| `workflows/permissions.py` | the four-eyes rule in `refusal()` |
| `audit/views.py` | the response of `verify` described for the schema |
| `accounts/models.py` | `Role.save()` refuses renaming a built-in role |
| `accounts/admin.py` | built-in role names read-only |
| `accounts/apps.py` | registers the check |
| `accounts/management/commands/seed_demo.py` | fiona and grace |
| `requirements.txt` | psycopg, drf-spectacular, drf-spectacular-sidecar, django-filter |
| `.env.example` | the PostgreSQL variables |
| `tests/test_accounts.py`, `test_permissions.py`, `test_transitions.py`, `test_workflow_admin.py`, `test_workflow_api.py`, `test_audit.py` | new rules, and lists now read `["results"]` |
| `scripts/smoke_week3.py` to `smoke_week6.py`, `scripts/tamper_demo.py` | lists now read `["results"]`; `smoke_week6.py` follows `next` through the audit pages |
| `scripts/mutation_check.py` | runs every copy on SQLite; 50 → 69 mutants |
| `docs/PROJECT_STATE.md` | Week 10 section, snapshot, routes, deviations |

**No migration.** `makemigrations --check`: "No changes detected". The role-name rule lives in `save()`, not in the database.

**New packages** (pinned in `requirements.txt`): `psycopg[binary]==3.3.10` (the PostgreSQL driver), `drf-spectacular==0.30.0` (builds the OpenAPI schema from the code), `drf-spectacular-sidecar==2026.10.1` (Swagger UI's files, served locally), `django-filter==26.2` (query-string filters).

---

## 3. Step 1 (follow-up A): each review step is a different person

**The problem (Week 9 FIND-02).** fiona manages the Finance team and holds FINANCE. On frank's 90,000 claim she approved as his manager (PENDING_MANAGER → PENDING_FINANCE), then again as finance (→ APPROVED). Two steps, one person: the control the second step exists for was gone.

**The rule.** In `workflows/permissions.py`, `refusal()` decides whether a user may act on this particular request. After "nobody reviews their own request" it now says:

```python
    if own:
        return "nobody can review their own request"
    # Only the creator acts on a draft, so any other history row is a review.
    # Uses the view's prefetch of history; one query from the engine.
    if any(row.actor_id == user.pk for row in approval.history.all()):
        return "you already acted on an earlier step of this request"
```

**Why "any history row" is the right test.** Every transition writes one `RequestHistory` row with its `actor` (Week 5). Only the creator may move a draft (Week 5 rule), and the creator is already refused one line above. So any history row whose actor is this user means this user already reviewed this request. The refusal is a 403 with code `not_permitted_on_request`, the same code as the other object-level refusals.

**Why it costs no extra queries per row.** The list and detail views prefetch `"history"` (one query for the whole page), so `available_transitions` asks the rule without touching the database again. The query-count tests went up by exactly one query for this prefetch (request list: 7 queries, whatever the number of requests).

**The race.** A double-click sends two "approve" calls at once. Both views read the request with an empty history. Was the rule then judged on that stale copy? No: `perform_transition()` first locks the row (`select_for_update`, Week 4) and re-reads the request **without** the view's prefetch, so `approval.history.all()` is a fresh query made after the first call has committed. `test_a_double_click_cannot_take_two_steps` proves it on PostgreSQL: two threads, fiona both times, one "ok" and one "refused", and the claim stops at PENDING_FINANCE with history `["frank", "fiona"]`. I also checked that the test catches the bug it is for: a copy of the engine that reuses the view's prefetched history fails it.

**What it changes in the action table** (`tests/test_permissions.py`). In frank's claim at PENDING_FINANCE, fiona's cells changed from "APPROVED, marked KNOWN GAP" to `OBJECT` (403 object-level), with the comment "she took the manager step: two steps, two people (Week 10)". grace was added as an actor in every situation.

**What it costs.** A future workflow that sends a request back for changes ("return to the manager") could not be reviewed again by the same manager. No workflow this week has such a loop. See section 13.

---

## 4. Step 2 (follow-up B): a complete Finance team in the demo data

`seed_demo` now creates 8 users (was 6):

| User | Team | Roles |
|---|---|---|
| admin | none | ADMIN (superuser) |
| alice, carol | Engineering, Sales | EMPLOYEE |
| bob, dave | Engineering, Sales | EMPLOYEE, MANAGER |
| frank | Finance | EMPLOYEE, FINANCE |
| **fiona** | Finance | EMPLOYEE, MANAGER, FINANCE (the "finance manager" of report 3.1) |
| **grace** | Finance | EMPLOYEE, FINANCE |

Who completes a claim above 50,000 now (manager step, then finance step):

| Claim by | Manager step | Finance step | How it was checked |
|---|---|---|---|
| alice | bob | frank, grace or fiona | action table |
| frank | fiona | grace (not fiona: rule A) | action table; live run |
| fiona | admin (her own request escalates, Week 6) | frank or grace | a throwaway probe: frank and grace 403 `role_not_permitted` at the manager step, admin → PENDING_FINANCE, then admin 403 (no FINANCE), grace → APPROVED |

Without grace, frank's claim would now be stuck at PENDING_FINANCE: fiona already acted, and frank cannot review his own claim. Rules A and B depend on each other.

`test_seed_demo_is_idempotent` now checks the counts (4 roles, 3 teams, 8 users) **and** the team and roles of bob, fiona and grace. Before the review it only checked bob, so fiona losing MANAGER would have gone unnoticed (seen while writing mutant F4).

---

## 5. Step 3 (follow-up C): built-in role names are frozen

**Why a name matters.** Transitions point at role **rows**, so they survive a rename. But two rules find roles by **name**: `ROLE_SCOPE` (MANAGER sees its own team; FINANCE and ADMIN see all) and `ESCALATE_TO` (a manager's own request goes to ADMIN). Rename MANAGER to MGR and managers keep their transitions but lose their team scope: their team's requests turn into 404 and stay stuck.

**The guard**, in `accounts/models.py`:

```python
    def save(self, *args, **kwargs):
        if self.pk is not None:
            stored = Role.objects.filter(pk=self.pk).values_list("name", flat=True).first()
            if stored in RoleName.ALL and stored != self.name:
                raise ValidationError({"name": f"{stored} is a built-in role; its name cannot change."})
        super().save(*args, **kwargs)
```

It reads the name **as stored**, so it also refuses renaming a built-in role through a stale object. Its description can still change, and any other role (for example `HR`) can still be renamed. In the admin, `RoleAdmin.get_readonly_fields()` shows the name as plain text for the four built-ins, so nobody gets an error page. Tests: `test_built_in_role_names_cannot_change`, `test_admin_shows_built_in_role_names_read_only`.

**Its limit:** `Role.objects.filter(...).update(name=...)` and raw SQL do not call `save()`. Nothing in FlowGuard does that.

---

## 6. Step 4: PostgreSQL becomes the default database

**Settings** (`config/settings.py`). Credentials come from the environment only (report 4.6):

```python
DATABASE = os.environ.get("DATABASE", "postgresql")
if DATABASE == "postgresql":
    DATABASES = {"default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("POSTGRES_DB", "flowguard"),
        "USER": os.environ.get("POSTGRES_USER", "flowguard"),
        "PASSWORD": os.environ.get("POSTGRES_PASSWORD", ""),
        "HOST": os.environ.get("POSTGRES_HOST", "localhost"),
        "PORT": os.environ.get("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": int(os.environ.get("POSTGRES_CONN_MAX_AGE", "60")),
        "CONN_HEALTH_CHECKS": True,
    }}
elif DATABASE == "sqlite":
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": os.environ.get("SQLITE_PATH", ...)}}
else:
    raise ImproperlyConfigured(f"DATABASE must be postgresql or sqlite, not {DATABASE!r}.")
```

| Variable | Default | Meaning |
|---|---|---|
| `DATABASE` | `postgresql` | `sqlite` for a local file instead; anything else stops the project |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | `flowguard`, `flowguard`, empty | which database, as whom |
| `POSTGRES_HOST`, `POSTGRES_PORT` | `localhost`, `5432` | where the server is (`db` in Docker in Week 11) |
| `POSTGRES_CONN_MAX_AGE` | `60` | seconds a connection is reused; `0` = a new one per request |

`CONN_MAX_AGE` keeps a connection open between requests instead of opening a new one each time (opening one costs a few milliseconds and a server process on PostgreSQL). `CONN_HEALTH_CHECKS` tests a reused connection first, so a database restart does not make the next request fail.

**Why a typo must fail.** If `DATABASE=postgres` (missing "ql") fell back to SQLite, a container would happily write its data to a file that disappears on the next deploy. `test_an_unknown_database_setting_stops_the_project` starts Django in a separate process with that typo and expects exit status 1 and the message.

**The UTF-8 check** (`accounts/checks.py`). Django runs "database" checks before `migrate` and on `manage.py check --database default`. Ours asks the server `SHOW server_encoding` and refuses anything but UTF8. On a database deliberately created as SQL_ASCII, `migrate` stopped before creating a single table:

```
SystemCheckError: System check identified some issues:

ERRORS:
?: (flowguard.E001) Database 'default' (flowguard_ascii) uses SQL_ASCII; FlowGuard needs UTF8.
	HINT: Create it with: CREATE DATABASE <name> ENCODING 'UTF8' TEMPLATE template0;
```

This matters on Windows: the PostgreSQL installer often creates databases as WIN1252, which stores English fine and fails on "Bir" written in Devanagari. The check catches WIN1252 the same way.

**Tests on PostgreSQL.** `pytest` now runs on PostgreSQL. It creates and drops a test database `test_<POSTGRES_DB>` on each run, so the user needs `CREATEDB`. The 5 PostgreSQL-only tests (the request row-lock race, two audit-chain concurrency tests, the double-click race and the UTF-8 check) run by default now; they skip only with `DATABASE=sqlite`.

**Your old SQLite data does not move.** The PostgreSQL database starts empty: `migrate`, then `seed_demo`.

---

## 7. Step 5: the OpenAPI schema and the Swagger page

**OpenAPI** is a standard JSON/YAML description of an API: every route, its parameters, request body, responses and authentication. **Swagger UI** is a web page that reads that description and lets you try each route from the browser. **drf-spectacular** writes the description by reading the DRF code (serializers, viewsets, permissions, filters).

**Settings.** `drf_spectacular` and `drf_spectacular_sidecar` in `INSTALLED_APPS`; `"DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema"` in `REST_FRAMEWORK`; and:

```python
SPECTACULAR_SETTINGS = {
    "TITLE": "FlowGuard API",
    "DESCRIPTION": "... Log in with POST /api/auth/token/, then press Authorize and paste the access token.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,  # the schema route does not document itself
    "SWAGGER_UI_DIST": "SIDECAR",
    "SWAGGER_UI_FAVICON_HREF": "SIDECAR",
    "SWAGGER_UI_SETTINGS": {"persistAuthorization": False},  # never keep a token in the browser
}
```

`SIDECAR` means the page loads `swagger-ui-bundle.js` and its CSS from `/static/drf_spectacular_sidecar/...` on this server, not from a CDN (decision 8).

**Routes** (`config/urls.py`):

```python
path("api/schema/", SpectacularAPIView.as_view(), name="schema"),          # the description (YAML; ?format=json for JSON)
path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="docs"),  # the page
```

**Where the generator needed help** (each was a warning on the first run; see week10_bugs):

1. `queryset = Workflow.objects.none()` and `queryset = Request.objects.none()` on the viewsets. The generator calls `get_queryset()` without a logged-in user, which fails, so it could not tell the type of `{id}`. The class attribute only names the model; `get_queryset()` still decides what anyone sees.
2. `create` takes a `RequestCreateSerializer` but answers with a `RequestSerializer`: `@extend_schema(request=..., responses={201: ...})`.
3. `transition` takes `{"transition", "comment"}` and answers 200 with the request, or 400/403/409 with `{"detail", "code"}`. `REFUSED` describes that body; its `code` lists exactly the 5 codes the engine has (`invalid_transition`, `no_condition_matched`, `not_permitted_on_request`, `role_not_permitted`, `workflow_misconfigured`), taken from the error classes themselves so it cannot drift.
4. `history` returns a plain list: `responses=RequestHistorySerializer(many=True)`, and `pagination_class=None, filter_backends=[]`, or the page would offer `?page=` and `?status=` that do nothing there.
5. `verify` returns a hand-built dict: `inline_serializer("ChainVerification", ...)` with `valid`, `checked`, `last_hash`, `broken_at`, `error`, `detail`.

`test_schema_generates_without_warnings` runs `manage.py spectacular --validate --fail-on-warn`, so any future guess by the generator fails the suite. `test_every_api_route_is_documented` compares the schema's routes with the route table in `test_permissions.py`, and `test_schema_describes_what_the_api_does` checks the details above.

**Using the page.** Open `/api/docs/`. Expand `POST /api/auth/token/`, press "Try it out", enter `alice` / `FlowGuard!2026`, Execute, and copy the `access` value. Press **Authorize** at the top, paste the token alone (the scheme is `jwtAuth`, HTTP bearer, so "Bearer " is added for you), Authorize. Now `GET /api/requests/` → Try it out shows the `status` box: type `PENDING_MANAGER` and Execute.

**What the browser showed** (headless Chrome against the live server): the title "FlowGuard API 1.0.0, OAS 3.0", the description, the Authorize button, and the groups audit (3), auth (2), me (1), requests (5) and workflows (3), 14 operations in all, then the Schemas list.

---

## 8. Step 6: filtering the request list

**The filter set** (`workflows/filters.py`):

```python
class WholeNumberFilter(django_filters.NumberFilter):
    """An id: a plain NumberFilter reads 1.5 as 1 and quietly answers for workflow 1."""
    field_class = forms.IntegerField


def created_on_or(side: str, lookup: str) -> django_filters.DateFilter:
    # ISO dates only: Django would also read 10/01/2026, as 1 October (US order).
    return django_filters.DateFilter(
        field_name="created_at", lookup_expr=f"date__{lookup}", input_formats=["%Y-%m-%d"],
        help_text=f"Created on or {side} this day, YYYY-MM-DD (UTC).",
    )


class RequestFilter(django_filters.FilterSet):
    status = django_filters.CharFilter(field_name="current_state__name", help_text=...)
    workflow = WholeNumberFilter(field_name="workflow__id", help_text="Workflow id.")
    created_after = created_on_or("after", "gte")
    created_before = created_on_or("before", "lte")
```

Line by line:

- `status` compares the current state's name exactly: `PENDING` and `pending` are different (state names are upper case by validation, Week 3).
- `workflow` takes a whole number. `workflow__id` rather than `workflow_id` makes the schema say "integer"; Django still filters on the `workflow_id` column without a join (checked in the SQL: `WHERE "workflows_request"."workflow_id" = 2`). A number beyond PostgreSQL's range matches nothing: Django skips the query (no 500).
- `created_on_or()` builds both date filters, so they cannot drift apart. `date__gte` / `date__lte` compare the calendar day of `created_at` **in UTC** (the project's `TIME_ZONE`), both ends included. `input_formats=["%Y-%m-%d"]` refuses `10/01/2026`; without it Django reads that as 1 October.

**The view** (`workflows/views.py`):

```python
    filter_backends = [DjangoFilterBackend]
    filterset_class = RequestFilter

    def filter_queryset(self, queryset):
        return super().filter_queryset(queryset) if self.action == "list" else queryset
```

The filters are applied to `get_queryset()`, which starts from `visible_requests()` (Week 5). So a filter can only **narrow** what you may already see. bob filtering `?status=PENDING` gets alice's pending leave and never carol's, who is in Sales. `filter_queryset()` keeps the filters on the list: without it DRF also applies them when it looks up one request, and `GET /api/requests/5/?status=APPROVED` answered 404 for a pending request (found in the review, section 11).

**What the tests pin** (`test_filters_narrow_what_the_caller_sees`, bob as caller; data: alice's leave draft on 5 Jan, her leave pending on 10 Jan, her expense pending on 15 Jan, carol's leave pending on 10 Jan):

| Query | Result |
|---|---|
| none | alice's 3 (never carol's) |
| `status=PENDING` | leave pending |
| `status=pending` | nothing (exact names) |
| `workflow=<expense id>` | expense pending |
| `workflow=<leave id>&status=DRAFT` | leave draft |
| `created_after=2026-01-10` | leave pending, expense pending (10 Jan included) |
| `created_before=2026-01-10` | leave draft, leave pending (10 Jan included) |
| `created_after=2026-01-06&created_before=2026-01-14` | leave pending |
| `workflow=999` | nothing, not an error |
| `workflow=10**20` | nothing, not a 500 |

400s (`test_malformed_filters_are_400`): `created_after=10/01/2026`, `workflow=expense`, `workflow=1.5`.

---

## 9. Step 7: pagination on every list

`config/pagination.py`:

```python
class PageNumberPagination(pagination.PageNumberPagination):
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100
```

and in `REST_FRAMEWORK`: `"DEFAULT_PAGINATION_CLASS": "config.pagination.PageNumberPagination"`.

**This changes every list response** (a breaking change for any client written in Weeks 3 to 9):

```json
{"count": 101, "next": "http://.../api/requests/?page=2", "previous": null, "results": [ ... 20 requests ... ]}
```

was a bare `[ ... ]`. It applies to `/api/requests/`, `/api/workflows/` and `/api/audit/`. `?page_size=500` is cut to 100, so no client can pull the whole audit chain in one response. A page past the end is a 404. A request's `/history/` is **not** paginated: it is short and read as a whole.

Ordering is unchanged: requests newest first (`-created_at, -id`), the audit trail by sequence. Each page costs one extra `COUNT(*)` query (the query-count tests now expect it).

`test_lists_are_paginated_newest_first` creates 101 requests and checks: first page 20 with a link to page 2 and no previous; pages 1 and 2 together are the 40 newest in order; `page_size=5` gives 5; `page_size=500` gives 100; `page=99` is 404.

---

## 10. Step 8: tests and scripts

| Test | Proves |
|---|---|
| `test_documentation_page_works_and_lists_filter_by_status` | **the Week 10 "done when"**: the page loads Swagger UI from `/static/` only, points at `/api/schema/`, and the request list offers status, workflow, created_after, created_before, page, page_size |
| `test_schema_describes_what_the_api_does` | `workflow` is an integer; history is a plain array with only `{id}`; a refused transition documents 400, 403 and 409 with exactly the engine's 5 codes |
| `test_every_api_route_is_documented` | the schema's routes equal the route table's (minus the two docs routes) |
| `test_schema_generates_without_warnings` | `spectacular --validate --fail-on-warn` exits 0 |
| `test_filters_narrow_what_the_caller_sees` (10 cases), `test_malformed_filters_are_400` (3), `test_filters_apply_to_the_list_only`, `test_lists_are_paginated_newest_first` | sections 8 and 9 |
| `test_a_double_click_cannot_take_two_steps` (PostgreSQL) | rule A under a race |
| `test_built_in_role_names_cannot_change`, `test_admin_shows_built_in_role_names_read_only` | rule C |
| `test_an_unknown_database_setting_stops_the_project`, `test_a_database_that_is_not_utf8_is_refused` (PostgreSQL) | decisions 4 and 5 |
| route table: `GET /api/schema/`, `GET /api/docs/` | open to anonymous and every user (200); other methods 405 |

Test files: 11 → 13. Tests: 296 → 324 (+27 on PostgreSQL: test_listing +14, test_api_docs +4, test_permissions +4, test_accounts +3, test_transitions +1, test_workflow_admin +1). Existing tests that read lists now read `response.data["results"]`; the query counts went up by one for the history prefetch and one for the page count.

**Scripts.** `smoke_week3.py` to `smoke_week6.py` and `tamper_demo.py` read `["results"]`; `smoke_week6.py` follows `next` links to read the whole audit trail. `mutation_check.py` forces `DATABASE=sqlite` in each copy, because four parallel copies on one PostgreSQL test database would fight over it.

---

## 11. Step 9: baseline, live run, code review, re-test

**Baseline before this week:** the Week 9 files in the project folder were identical to the working copy; SQLite 293 passed, 3 skipped; PostgreSQL 296 passed.

**After the build:** PostgreSQL 318 passed; SQLite 314 passed, 4 skipped. `spectacular --validate --fail-on-warn`: exit 0. `makemigrations --check`: no changes.

**Live run** on a fresh UTF-8 PostgreSQL database (`migrate`, `seed_demo` → "created 4 roles, 3 teams, 8 users, 2 workflows", `runserver`, real JWT logins), repeated after the review:

```
docs: 200 assets: [('/static/drf_spectacular_sidecar/swagger-ui-dist/favicon-32x32.png', 200),
                   ('/static/drf_spectacular_sidecar/swagger-ui-dist/swagger-ui.css', 200),
                   ('/static/drf_spectacular_sidecar/swagger-ui-dist/swagger-ui-bundle.js', 200),
                   ('/static/drf_spectacular_sidecar/swagger-ui-dist/swagger-ui-standalone-preset.js', 200)]
schema: 200 FlowGuard API | request list params: ['created_after', 'created_before', 'page', 'page_size', 'status', 'workflow']
frank's 90,000 claim: [('frank', 'submit', 200, 'PENDING_MANAGER', None),
  ('fiona', 'approve', 200, 'PENDING_FINANCE', None),
  ('fiona', 'approve', 403, 'not_permitted_on_request',
   "You cannot 'approve' this request: you already acted on an earlier step of this request."),
  ('grace', 'approve', 200, 'APPROVED', None)]
admin ?workflow=1.5: 400 {'workflow': ['Enter a whole number.']}
admin ?created_after=13/12/2026: 400 {'created_after': ['Enter a valid date.']}
admin ?page_size=2: 200 (11, ["frank's claim", 'Leave 2-3 Feb'], True)
verify: 200 True 58
audit page 1: 58 20 http://127.0.0.1:8009/api/audit/?page=2
```

`smoke_week2.py` to `smoke_week6.py` against the same server: "All checks passed." five times. `tamper_demo.py`: every check passed, including tamper detected at #52, the deleted newest entry not detected by the chain (as documented in Week 7), and everything put back. The headless-Chrome render is described in section 7.

**Code review: how much was simplified.** This week's application code (the 12 files above, not tests): 462 code lines at the end of Week 9 (comments and docstrings not counted), **588 after the build, 587 after the review**. Non-blank lines including comments: 630, 799, 805. In plain words: **the review did not make this week's code shorter**. It removed 3 code lines and added 2 to fix a bug. Most of this week's code is declarative (settings, decorators, one filter class), and there was little to cut. What the review produced instead:

1. **Bug:** `?workflow=1.5` and `?workflow=1e0` answered for workflow 1. `NumberFilter` reads a decimal and the database truncates it. Fixed with `WholeNumberFilter` (400 "Enter a whole number.").
2. **Bug:** `GET /api/requests/5/?status=APPROVED` was a 404 for a pending request, and `?workflow=abc` on a detail URL a 400, because DRF applies list filters when it looks up one object. Fixed with `filter_queryset()` (decision 12).
3. **Documentation error:** `workflow` was typed "number" instead of "integer"; fixed through `workflow__id`. The 400 description now admits that a malformed body is also a 400, with errors per field.
4. **Duplication:** the two date filters were the same 4 lines twice. One helper, `created_on_or()`, now builds both, and the redundant `Meta` went.
5. **Clarity:** `responses={200: ...} | dict.fromkeys((400, 403, 409), ...)` became `{200: RequestSerializer, 400: REFUSED, 403: REFUSED, 409: REFUSED}`.
6. **Proof of a race:** the four-eyes rule was checked under concurrency (section 3) and a test was added.
7. **Test gaps** seen while writing the new mutants, and closed: the seed test checked only bob; nothing tested a typo in `DATABASE`; the docs test checked a substring that a CDN mirroring the same path would also match; the history schema and the refusal codes were untested.

**Re-test after the review:** PostgreSQL 324 passed; SQLite 319 passed, 5 skipped; both again in reverse file order; the 4 PostgreSQL race tests 3 times in a row; coverage 97% / 96%; `makemigrations --check` no changes; `spectacular --validate --fail-on-warn` exit 0; ruff clean except the 6 old long lines in the Week 3/4 smoke scripts. A fresh virtualenv built only from `requirements.txt`: 324 passed and 319 + 5 skipped.

**Mutation check: 69 of 69 caught** in 4 min 40 s (50 from earlier weeks, all anchors still valid, plus 19 new):

| New | Breaks |
|---|---|
| F1 to F4 | one person reviews two steps; a built-in role can be renamed; the admin offers to rename one; the demo's finance manager is not a manager |
| L1 to L9 | status ignores letter case; US dates accepted; date bounds exclusive; 1.5 read as 1; no page-size cap; no pagination; filters ignored; history not prefetched (one query per request); filters applied to detail URLs |
| O1 to O6 | docs need a login; Swagger from a CDN; a `DATABASE` typo falls back to SQLite; refusals undocumented; history documented as paginated; the schema cannot see the request model |

Checked by hand on PostgreSQL, because their tests skip on SQLite: the UTF-8 check disabled (the test fails), and the engine judging on the view's stale history (the double-click test fails).

---

## 12. Traceability, how to verify, questions

| Report | Where |
|---|---|
| 5.3 Day 9 (Week 10) "the documentation page works and lists filter by status" | `test_documentation_page_works_and_lists_filter_by_status`; headless-Chrome render; live run |
| 5.1 PostgreSQL | `config/settings.py` default; full suite on PostgreSQL |
| FR11 filter by status, workflow and date, with paginated results | `workflows/filters.py`, `config/pagination.py`; `tests/test_listing.py` |
| NFR7 every endpoint in OpenAPI with an interactive Swagger interface | `/api/schema/`, `/api/docs/`; `test_every_api_route_is_documented`, `test_schema_generates_without_warnings` |
| 4.5 `/api/docs/` open to anyone | route table rows for `/api/docs/` and `/api/schema/` |
| 4.5 404 rather than 403 outside your scope | filters start from `visible_requests()`; `test_filters_apply_to_the_list_only` |
| 4.6 secrets and credentials from the environment | `POSTGRES_*` variables; `.env.example` |

### How to verify Week 10 yourself (Windows PowerShell)

1. **Install PostgreSQL 16** with the installer from postgresql.org, and note the password you give the `postgres` user.
2. **Create the user and the database** (the user needs CREATEDB so the tests can create their own database):

   ```powershell
   & "C:\Program Files\PostgreSQL\16\bin\psql.exe" -U postgres
   ```
   ```sql
   CREATE USER flowguard WITH PASSWORD 'choose-a-password' CREATEDB;
   CREATE DATABASE flowguard OWNER flowguard ENCODING 'UTF8' TEMPLATE template0;
   \q
   ```
3. **Add to `.env`** (copy the block from `.env.example`): `POSTGRES_DB=flowguard`, `POSTGRES_USER=flowguard`, `POSTGRES_PASSWORD=choose-a-password`, `POSTGRES_HOST=localhost`, `POSTGRES_PORT=5432`.
4. **Install, check, run:**

   ```powershell
   pip install -r requirements.txt
   python manage.py check --database default     # expect: System check identified no issues (0 silenced).
   python manage.py migrate
   python manage.py seed_demo                    # expect: created 4 roles, 3 teams, 8 users, 2 workflows
   python -m pytest                              # expect: 324 passed
   python manage.py runserver
   ```
5. Open <http://127.0.0.1:8000/api/docs/> and follow "Using the page" in section 7. Try `?status=PENDING_MANAGER`, `?created_after=13/12/2026` (400), `?page_size=2` (look at `next`).
6. Without PostgreSQL: `$env:DATABASE="sqlite"; python -m pytest` → 319 passed, 5 skipped.
7. `python scripts\mutation_check.py F1 L4 L9 O3` checks four of this week's rules in about a minute.

### Check your understanding

1. Why is "any history row by this user" enough to detect a second review, without looking at which state the row came from?
2. The view prefetches history, yet a double-click cannot slip through. Which line in `perform_transition()` makes that true?
3. Why would frank's claim be stuck forever if grace did not exist?
4. Renaming MANAGER is refused; renaming a new role `HR` is allowed. Why the difference?
5. What happens to `DATABASE=postgres` (missing "ql"), and why is failing better than falling back to SQLite?
6. Why does the generator need `queryset = Request.objects.none()` when `get_queryset()` already exists?
7. `?workflow=1.5` used to return workflow 1's requests. Where exactly did 1.5 become 1?
8. Why is `GET /api/requests/5/?status=APPROVED` now 200 for a pending request, and why does that matter for report 4.5?
9. `?created_before=2026-01-10`: is a request created at 23:30 on 10 January UTC included? At 23:30 Nepal time on 10 January?

---

## 13. Where this design will fail (tech-lead review)

1. **Swagger UI will be a blank page in production unless static files are served.** This week `runserver` with `DEBUG=True` serves `/static/`. With `DEBUG=False` under gunicorn in Docker (Week 11), nobody serves the sidecar files, and `/api/docs/` (the report's demo page) loads an empty shell. Week 11 needs `collectstatic` plus WhiteNoise, or a web server in front. This is the single most likely Week 11 failure.
2. **The schema is a map for attackers.** `/api/schema/` tells anyone, without a login, every route, every field and every error code. The report asks for this (4.5), and the API does not rely on secrecy, but production deployments often close it (`SERVE_PERMISSIONS`). Decide before anything is public.
3. **The four-eyes rule forbids "send back".** A manager who returned a request for changes could not review the corrected version. Fine this week (no loops); a blocker the day a workflow gets a "request changes" transition. Then the rule must become "not two **consecutive** review steps" or "not two steps of different roles", which is harder to state and to test.
4. **Page numbers drift on a live list.** Requests are newest first; a request created between reading page 1 and page 2 pushes one row onto page 2 again (a duplicate on screen), and a deleted one skips a row. Cursor pagination fixes this but loses "page 7 of 12". The audit trail is not affected (it only grows at the end).
5. **Every page pays a `COUNT(*)`.** On a million visible requests the count costs more than the page itself. Fine for this project's scale; it is the first thing to remove under load.
6. **Date filters cannot use an index.** `created_at::date >= ...` is computed per row, and `created_at` has no index anyway. A range on the raw timestamp with an index would scale; at this scale it does not matter.
7. **Connections per worker.** With `CONN_MAX_AGE=60`, every gunicorn worker thread holds its own connection. 4 workers × 8 threads is 32 connections; PostgreSQL's default limit is 100. Week 11 must size workers with that in mind.
8. **Pagination broke every existing client, silently for scripts.** A script that did `for w in response.json()` now iterates over the keys `count`, `next`, `previous`, `results`. There is no API version to signal it. Acceptable before the first release; never after.
9. **The rename guard is only in `save()`.** A `QuerySet.update()` or a migration with raw SQL can still rename MANAGER. Nothing does that this week.

### Harsh truth

The "done when" is the weakest of the plan: "the documentation page works and lists filter by status" was true as soon as two packages were installed and two URLs added. Everything the generator guessed was wrong in a way the page would have shown with a straight face: `{id}` without a type, `transition` taking a full request object, `history` offering pagination it does not do, `verify` returning nothing. The page "worked". This week's value is not the page; it is that `--fail-on-warn` and three schema tests now make the documentation fail the build when it lies. And the two real bugs of the day (`1.5` read as 1, `10/01/2026` read as 1 October) were in the 30 lines of filter code, not in the three packages. Both returned 200 with plausible data. Filters are input parsing, and input parsing is where APIs lie quietly.

### Decisions for you

1. **Serving static files in Week 11** (point 1). Recommended: WhiteNoise (one package, one middleware line, `collectstatic` in the Dockerfile) rather than an extra nginx container, which report 7's two containers do not include.
2. **Close the schema in production?** (point 2). Recommended: keep it open, as the report says, for this project; note it in the README's security section.
3. Unchanged from earlier weeks: external anchor for `last_hash` (Week 11), keyed hash (HMAC), request reconciliation (Week 12), one run of a mechanical mutation tool (Week 12).

---

## What Week 11 builds on

Week 11 in the plan (the SDLC report's Day 10): Docker Compose (web + db), environment from `.env`, `seed_demo` creating both workflows, and the README. This week's settings already read every database value from the environment (`POSTGRES_HOST=db` in Compose), the UTF-8 check will refuse a wrongly created database before `migrate`, and the suite runs on PostgreSQL by default. Open for Week 11: static files for Swagger UI (point 1), the number of workers against PostgreSQL connections (point 7), and the database user needing CREATEDB only for tests.

Week 11 starts only when you say **continue for week 11**.
