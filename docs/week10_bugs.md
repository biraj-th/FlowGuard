# FlowGuard Week 10 bug and error log

Every error, warning and problem met while building, testing and reviewing Week 10, with its cause and fix. Outputs are the real ones from 13 Dec 2026. Where the exact text of a message was not kept, the entry says so and describes it instead of quoting it.

## Summary

| Kind | Count | Open |
|---|---|---|
| Bugs in this week's code | 4 (BUG-01 to 04): 1 found while building, 3 in the review | 0 |
| Expected breaks (tests and scripts that had to follow the new behaviour) | 5 (BREAK-01 to 05) | 0 |
| Warnings from the schema generator | 5 (GEN-01 to 05) | 0 (`--fail-on-warn` now guards it) |
| Gaps in my own tests, found while writing the new mutants | 4 (GAP-01 to 04) | 0 |
| Mistakes in throwaway checks (not project code) | 2 (SCRATCH-01, 02) | 0 |
| Lint (ruff) | 6 in this week's files | 0 (6 old ones in the Week 3/4 smoke scripts left alone) |
| Environment (not project bugs) | 2 (ENV-01, 02) | 0 |
| Findings about the application, not fixed this week | 3 (FIND-01 to 03) | 3, decisions for you |
| Latent issues | 8 | 8 |

---

## A. Bugs in this week's code

### BUG-01: the date filters accepted US-order dates

**Found while building**, before the filters were finished.

`django_filters.DateFilter` uses Django's `forms.DateField`, whose accepted formats come from the active locale. For `en-us` they include `%m/%d/%Y`. So `?created_after=10/01/2026` was accepted and read as **1 October 2026**. A user in Nepal or the UK means 10 January. The answer was a 200 with the wrong requests, and nothing in it hinted at the misreading.

**Fix.** `input_formats=["%Y-%m-%d"]` on both date filters: ISO only. Now:

```
admin ?created_after=13/12/2026: 400 {'created_after': ['Enter a valid date.']}
```

Covered by `test_malformed_filters_are_400[query0]` and mutant L2.

**Lesson.** Setting `DATE_INPUT_FORMATS` in settings would **not** have fixed it. Localisation is always on since Django 5.0, and the `en` locale's own list (`['%Y-%m-%d', '%m/%d/%Y', '%m/%d/%y', ...]`) wins over the setting. Checked: with `DATE_INPUT_FORMATS=['%Y-%m-%d']` in settings, `forms.DateField().clean('10/01/2026')` still returns `2026-10-01`. The format has to be pinned on the field.

### BUG-02: `?workflow=1.5` answered for workflow 1 (found in the review)

```
'1.5' True {}  "workflows_request"."workflow_id" = 1
'1e0' True {}  "workflows_request"."workflow_id" = 1
```

**Cause.** `NumberFilter` parses its value with `forms.DecimalField`, so `1.5` became `Decimal("1.5")`. The integer column's lookup then ran `int()` on it, which truncates to 1. A client with a bug (or a typo) got workflow 1's requests and a 200.

**Fix.** `WholeNumberFilter`, a `NumberFilter` whose form field is `forms.IntegerField`:

```
{'workflow': '1.5'} False {'workflow': ['Enter a whole number.']}
{'workflow': '1e0'} False {'workflow': ['Enter a whole number.']}
```

A number beyond PostgreSQL's `bigint` (`99999999999999999999999`) is accepted by the form and matches nothing: Django raises `EmptyResultSet` internally and sends no query, so there is no 500. Covered by `test_malformed_filters_are_400[query2]`, the `workflow=10**20` case, and mutant L4.

### BUG-03: `workflow` was documented as "number", not "integer" (found in the review)

drf-spectacular types a `NumberFilter` from the model field it points at. `field_name="workflow_id"` resolves to the foreign key, which is not an integer field, so the schema said `number`. A client generated from the schema would have sent floats. I had first noted this as an accepted limitation; in the review it turned out to be a one-word fix.

**Fix.** `field_name="workflow__id"`: the target is `Workflow.id`, an integer, so the schema now says `{"type": "integer"}`. The SQL is unchanged (Django trims the join: `WHERE "workflows_request"."workflow_id" = 2`). Covered by `test_schema_describes_what_the_api_does`.

### BUG-04: list filters turned detail URLs into 404s (found in the review)

A probe after the review:

```
detail plain 200
detail ?status=APPROVED 404
detail ?workflow=abc 400
transition ?status=APPROVED 404
history ?status=APPROVED 200
```

**Cause.** DRF's `get_object()` runs `filter_queryset(get_queryset())`, so the list's filters also applied to the lookup of one request. A client that kept the list's query string when it built a detail or transition URL got "not found" for a request it can see. Report 4.5 makes 404 mean "outside your scope"; here it meant "your URL has a stray parameter". History was not affected only because its action has `filter_backends=[]`.

**Fix.** `RequestViewSet.filter_queryset()` applies the filters for the `list` action only. Covered by `test_filters_apply_to_the_list_only` and mutant L9.

---

## B. Expected breaks

### BREAK-01: the seed test counted 8 users, expected 6

```
assert (4, 3, 8) == (4, 3, 6)
```

(The exact assertion text was not kept; this is its content.) Correct new behaviour: fiona and grace (follow-up B). The expected counts became `(4, 3, 8)`, and the test now also checks bob's, fiona's and grace's teams and roles (GAP-01).

### BREAK-02: the action table's KNOWN GAP cell changed

In frank's claim at PENDING_FINANCE, fiona's cell had been "APPROVED, marked KNOWN GAP" since Week 9. With rule A it became 403 `OBJECT`, as intended. grace was added as an actor in every situation, and frank's reviewer at PENDING_FINANCE became grace.

### BREAK-03: query counts went up by one, twice

`test_request_list_query_count_is_constant` and `test_history_query_count_is_constant` failed with one query more than expected: first for the `"history"` prefetch (rule A), then again for the `COUNT(*)` of pagination. Both are fixed costs per page, not per row, so the tests were updated to 7 and kept as "constant" tests.

### BREAK-04: pagination broke every test and script that read a list

Tests that did `len(response.data)` or iterated over a list got the 4 keys of the page object (`count`, `next`, `previous`, `results`) or a `TypeError`. The exact messages were not kept. The audit tests that read the whole chain got only the first 20 entries. Fixes: `response.data["results"]` everywhere, and `?page_size=100` where a test reads the whole chain. The same change in `smoke_week3.py` to `smoke_week6.py` and `tamper_demo.py`. `smoke_week6.py` follows the `next` links instead, so it works whatever the chain's length.

### BREAK-05: the route table found two new routes

`test_every_api_route_has_an_access_rule` (Week 8) failed: `/api/schema/` and `/api/docs/` were served but had no row in `ROUTES`. That is the test doing its job. Both got a row: 200 for anonymous and for every user.

---

## C. Warnings from the schema generator

The first `manage.py spectacular --validate --fail-on-warn` printed several warnings and exited non-zero. The exact texts were not kept; what each meant and how it was fixed:

### GEN-01: the type of `{id}` could not be derived

The generator calls each view's `get_queryset()` with an anonymous user. Ours call `visible_requests(user, ...)` and `user.has_role(...)`, which fail for that user, so the generator could not find the model behind `{id}` and left it untyped. **Fix:** `queryset = Workflow.objects.none()` / `Request.objects.none()` as class attributes. They name the model and nothing else; `get_queryset()` still decides what anyone sees. Mutant O6 removes one and the warnings test fails.

### GEN-02: wrong bodies for `create`, `transition`, `history` and `verify`

No warning for some of these, just wrong documentation: `create` showed the response serializer as its input, `transition` took a whole request object, `verify` returned nothing. **Fix:** `@extend_schema` on each (walkthrough section 7).

### GEN-03: a tuple as a response key

My first draft wrote `responses={200: ..., (400, 403, 409): REFUSED}`. drf-spectacular expects one status code per key and rejected it. **Fix:** first `dict.fromkeys((400, 403, 409), ...)`, then in the review the plain `{200: RequestSerializer, 400: REFUSED, 403: REFUSED, 409: REFUSED}`.

### GEN-04: history documented as paginated and filterable

Because history returns a list, the generator added `?page=`, `?page_size=` and the 4 filters to it, though the view uses none of them. **Fix:** `pagination_class=None, filter_backends=[]` on the action. Mutant O5 and `test_schema_describes_what_the_api_does` guard it.

### GEN-05: the 400 description overstated the error format

Not a warning but a documentation error found in the review: every 400 on `transition` was described as `{"detail", "code"}`, but a body without `transition` gets DRF's field errors (`{"transition": ["This field is required."]}`). **Fix:** the description now says so.

---

## D. Gaps in my own tests (found while writing the new mutants)

Writing each new mutant meant asking which test would catch it. For three of them no test would have (I did not run them against the old tests; the reasoning is in the table). The fourth row is a weak check, tightened at the same time:

| | Gap | Closed by |
|---|---|---|
| GAP-01 | The seed test checked only bob's roles: fiona without MANAGER (F4) would have passed | it now checks bob, fiona and grace |
| GAP-02 | Nothing tested `DATABASE=postgres` (a typo) falling back to SQLite (O3) | `test_an_unknown_database_setting_stops_the_project` (a subprocess) |
| GAP-03 | The docs test only looked for the substring `swagger-ui-dist/swagger-ui-bundle.js`. This week's CDN default (`.../swagger-ui-dist@latest/...`) would still have failed it, but a CDN that mirrors the plain path would pass (O2) | every `src`/`href` on the page must start with `/static/` |
| GAP-04 | The history schema (O5) and the refusal codes (O4) were untested | `test_schema_describes_what_the_api_does` |

The four-eyes rule under concurrency was also untested; `test_a_double_click_cannot_take_two_steps` covers it (PostgreSQL only, checked by hand against a stale-history variant of the engine).

---

## E. Mistakes in throwaway checks (not project code)

### SCRATCH-01: `ImproperlyConfigured: Requested setting LOGGING_CONFIG, but settings are not configured`

A one-off script called `django.setup()` without `DJANGO_SETTINGS_MODULE`. Re-run with `DJANGO_SETTINGS_MODULE=config.settings`.

### SCRATCH-02: `ProgrammingError: relation "workflows_request" does not exist`

The same script then ran on the default database `flowguard`, which the sandbox had never migrated (the tests use `test_flowguard`). Re-run against the migrated live database (`POSTGRES_DB=flowguard_live9`). Also a reminder for you: a fresh PostgreSQL database needs `migrate` before anything else.

---

## F. Lint (ruff)

| Where | Rule | Fix |
|---|---|---|
| `accounts/checks.py` | E501 line too long | the database name moved into a variable |
| `tests/test_accounts.py` | I001 import order | `ruff --fix` |
| `tests/test_accounts.py` (review) | SIM905 `"a b c".split()`, E501 | a list literal over three lines |
| `workflows/views.py` (review) | E501 | `cls` → `c` in a one-line comprehension |
| `scripts/mutation_check.py` | E501 | the O1 replacement split over two lines |

Left alone, as on every week since Week 4: 6 E501 in `scripts/smoke_week3.py` (1) and `smoke_week4.py` (5).

---

## G. Environment (not project bugs)

### ENV-01: headless Chrome's own network calls

Rendering `/api/docs/` in headless Chrome printed `On demand update of the SODA language component failed with error: 5`, and the sandbox proxy refused two connections to `redirector.gvt1.com`. Both are Chrome updating itself; the page and its 4 assets came from the local server. The screenshot was written (115,613 bytes) and the page's DOM listed all 14 operations.

### ENV-02: the mutation check could not run its copies on PostgreSQL

Not hit, but designed around: since PostgreSQL is now the default, four parallel copies would all create and drop the same `test_flowguard` database. `mutation_check.py` now forces `DATABASE=sqlite` in each copy. The price: the 5 PostgreSQL-only tests do not take part, so their rules (UTF-8 check, double-click race) were broken by hand once instead.

---

## H. Findings about the application (not fixed this week; decisions for you)

### FIND-01: Swagger UI needs static files served in production

With `DEBUG=True`, `runserver` serves `/static/`. With `DEBUG=False` (Docker, Week 11) nothing does, and `/api/docs/` becomes a blank page: the HTML loads, its JavaScript does not. Recommended for Week 11: WhiteNoise and `collectstatic` in the image.

### FIND-02: the schema is public

`/api/schema/` describes every route, field and error code to anyone. Report 4.5 wants the docs open, and the API's security does not depend on hiding routes. Recommended: keep it open for this project, and say so in the README.

### FIND-03: the four-eyes rule rules out "send back" loops

A reviewer who sends a request back could not review it again. No workflow has a loop this week. If one is added, the rule must be redefined (for example: not two consecutive review steps).

---

## I. Latent issues (open)

1. **Page drift:** page-number pagination over a newest-first list repeats or skips a row when requests are created or deleted between two page reads. Cursor pagination would fix it.
2. **`COUNT(*)` per page:** grows with the number of visible requests.
3. **Date filters are not index-friendly:** `created_at::date` is computed per row; `created_at` has no index.
4. **Connections:** `CONN_MAX_AGE=60` means one open connection per worker thread; size gunicorn against PostgreSQL's `max_connections` (100 by default) in Week 11.
5. **Rename guard only in `save()`:** `QuerySet.update()` or raw SQL bypass it.
6. **The tests' `org` fixture has no fiona or grace:** tests add them where needed. Fine this week; easy to forget.
7. **The database user needs CREATEDB** for the tests. In production the application user should not have it; Week 11's Compose file should separate them or document it.
8. **Breaking list format, no API version:** any client written before Week 10 iterates over the page object's keys. Acceptable before a first release only.

### Carried over

External anchor for `last_hash` (Week 11); keyed hash (HMAC); request reconciliation (Week 12); route coverage proven only for twins on one field; strict typing of `data.<key>` values (Week 9).
