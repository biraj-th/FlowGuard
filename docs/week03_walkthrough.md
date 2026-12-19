# FlowGuard Week 3 walkthrough: Workflow, State, Transition, Request

**Done when (from the plan):** the admin can define a leave-approval workflow.

**Status: done and verified, two ways.**

1. **Admin site:** a test fills in the real Django admin forms as a person would (states first, then transitions) and ends with a usable leave-approval workflow that a request can start in.
2. **API:** the admin logs in with JWT and sends one `POST /api/workflows/` with the whole definition. It returns 201. An employee gets 403, and a broken definition gets 400 with every problem listed.

The suite has 86 tests, all passing (26 from Week 2, 60 new). Ten deliberate code breakages (mutations) were each caught by a test. The live smoke script passed 7 of 7 checks. As a clean-room check, the delivered folder was rebuilt in an empty directory with a fresh venv: no missing migrations, 86 passed, and both the Week 2 and Week 3 smoke scripts passed. All outputs below were captured during the real build on 13 Dec 2026.

---

## Contents

1. [What Week 3 adds, in one picture](#1-what-week-3-adds-in-one-picture)
2. [Decisions and deviations from the SDLC report](#2-decisions-and-deviations-from-the-sdlc-report)
3. [Files added and changed](#3-files-added-and-changed)
4. [Step 1: create the workflows app](#step-1-create-the-workflows-app)
5. [Step 2: models and database constraints](#step-2-models-and-database-constraints)
6. [Step 3: conditions (shape only)](#step-3-conditions-shape-only)
7. [Step 4: the service layer](#step-4-the-service-layer-workflowsservicespy)
8. [Step 5: the admin site](#step-5-the-admin-site)
9. [Step 6: the API](#step-6-the-api)
10. [Step 7: seed_demo gets the leave workflow](#step-7-seed_demo-gets-the-leave-workflow)
11. [Step 8: migrations](#step-8-migrations)
12. [Step 9: automated tests](#step-9-automated-tests)
13. [Step 10: mutation checks](#step-10-mutation-checks)
14. [Step 11: live run](#step-11-live-run)
15. [How to verify Week 3 yourself](#how-to-verify-week-3-yourself)
16. [Where this design will fail (tech-lead review)](#where-this-design-will-fail-tech-lead-review)
17. [Week 2 review items: status](#week-2-review-items-status)
18. [What Week 4 builds on](#what-week-4-builds-on)

---

## 1. What Week 3 adds, in one picture

A workflow is a **finite state machine stored as rows**, not code:

```
Workflow --< State
   |          ^   ^
   |          |   | from_state / to_state
   +--< Transition >--< Role (allowed_roles)
   |
   +--< Request   (sits in exactly one State at a time)
```

The leave-approval workflow (SDLC report, section 4.3):

```
DRAFT --submit [EMPLOYEE]--> PENDING --approve [MANAGER]--> APPROVED (final)
                                |
                                +----reject [MANAGER]-----> REJECTED (final)
```

Week 3 only **stores and validates** workflows and lets a request **start** in the initial state. Moving a request between states (`perform_transition`) is Week 4.

---

## 2. Decisions and deviations from the SDLC report

| # | Decision | Why |
|---|---|---|
| 1 | Workflows are created **whole and atomically**: one POST holds the states and the transitions, which refer to each other by name. | A workflow is only meaningful as a complete graph. Creating states and transitions in separate calls would leave half-built, unusable workflows in the database between calls. |
| 2 | **Graph validation** before anything is saved: exactly one initial state, at least one final state, every state reachable, no dead ends, no exits from final states, every transition has a known role. | The report says workflows are data. Data typed by a person will be wrong sometimes. Better to refuse it at the door than to let a request get stuck in a state with no way out. |
| 3 | **No PUT/PATCH/DELETE** on `/api/workflows/` (405). | The report's API table lists only GET and POST. Also, editing the rules of a workflow with requests in flight is unsafe without versioning (review item 1). |
| 4 | The API decides "admin" by the **ADMIN role**, never by `is_staff`. | This settles Week 2 review item 3. It is tested: a user with `is_staff` and no ADMIN role gets 403. |
| 5 | **Requests are read-only in the admin site** (no add, no delete, no editable fields). | An editable `current_state` in the admin would be a back door around every permission rule (the report's own argument against `PATCH {"status": ...}`). |
| 6 | **Request API endpoints are not built this week.** `create_request()` exists as a service and is tested, but `/api/requests/` comes in Week 4. | Week 3's goal is defining workflows. Week 4 ("submit and approve work") is where requests are created and moved over HTTP. |
| 7 | **Naming rules**: state names `UPPER_SNAKE_CASE` (`PENDING_MANAGER`), transition names `lower_snake_case` (`approve`). | They show up in API payloads and audit entries. One spelling per concept avoids `Approve` vs `approve` bugs. |
| 8 | **Ambiguity rule**: if two transitions share a name and a source state (Week 9's two "approve" actions), every one of them must have a condition. | Otherwise the engine has to guess which one applies. See review item 4 for a flaw in this rule. |
| 9 | `seed_demo` stays in `accounts/` (as the report says), even though it now imports from `workflows`. | Follows the report's module layout. The cost is a dependency from `accounts` back to `workflows`; moving the command to its own `core` app would be cleaner. |

---

## 3. Files added and changed

**New**

```
workflows/
├── models.py          Workflow, State, Transition, Request + DB constraints
├── conditions.py      condition shape validation (no model imports)
├── services.py        validate_definition, create_workflow, workflow_problems, create_request
├── definitions.py     LEAVE_APPROVAL as plain data
├── serializers.py     JSON in/out for /api/workflows/
├── views.py           WorkflowViewSet (list, retrieve, create)
├── urls.py            router for /api/workflows/
├── admin.py           Workflow admin with State + Transition inlines; read-only Request admin
└── migrations/0001_initial.py
accounts/permissions.py   IsAdminRoleOrReadOnly
scripts/smoke_week3.py     live-server checks, standard library only
tests/test_workflow_definition.py   25 tests (validator, conditions; no DB)
tests/test_workflow_models.py       16 tests (constraints, services)
tests/test_workflow_api.py          13 tests (HTTP)
tests/test_workflow_admin.py         6 tests (the real admin forms)
docs/week03_walkthrough.md, docs/week03_bugs.md
```

**Changed**

- `config/settings.py`: `"workflows"` added to `INSTALLED_APPS`.
- `config/urls.py`: `path("api/", include("workflows.urls"))`.
- `accounts/management/commands/seed_demo.py`: also creates the leave workflow.
- `tests/conftest.py`: rewritten with all imports at the top; new fixtures `admin_user`, `leave_definition`, `leave_workflow`.

---

## Step 1: create the workflows app

```bash
python manage.py startapp workflows
```

Then delete `workflows/tests.py` (tests live in `tests/`) and add `"workflows"` to `INSTALLED_APPS` after `"accounts"`.

---

## Step 2: models and database constraints

Open `workflows/models.py` alongside this section.

### What the database enforces

These are rules the database itself refuses to break, even for a raw ORM call or a script in the shell:

| Rule | How |
|---|---|
| Workflow names are unique | `name = CharField(unique=True)` |
| State names are unique within a workflow (two workflows may both have `DRAFT`) | `UniqueConstraint(fields=["workflow", "name"])` |
| **At most one initial state per workflow** | **Partial unique index**: `UniqueConstraint(fields=["workflow"], condition=Q(is_initial=True))` |
| A state cannot be both initial and final | `CheckConstraint(condition=~(Q(is_initial=True) & Q(is_final=True)))` |
| No duplicate `(from_state, name, to_state)` transitions | `UniqueConstraint` |
| A state, workflow or user that a request points at cannot be deleted | `on_delete=PROTECT` on all three Request foreign keys |

The partial unique index is the interesting one. The SQL Django generated:

```sql
CREATE UNIQUE INDEX "one_initial_state_per_workflow" ON "workflows_state" ("workflow_id") WHERE "is_initial";
```

It means "among rows where `is_initial` is true, `workflow_id` must be unique". Rows where `is_initial` is false are not in the index, so a workflow can have any number of non-initial states. SQLite and PostgreSQL both support this, so it survives the Week 10 move.

Django 5.2 note: `CheckConstraint` takes `condition=`. The older `check=` keyword was deprecated in Django 5.1.

### What only validation enforces (and why that matters)

The database cannot express some rules, so they live in Python (`clean()`, the admin forms, `validate_definition()`):

- a transition's `from_state`/`to_state` belong to the transition's own workflow;
- a request's `current_state` belongs to the request's workflow;
- whole-graph rules (reachability, dead ends and so on).

**A raw ORM call skips all of these.** That is why `workflow_problems()` also checks the foreign keys directly, and why Week 4's engine must not trust `Transition.workflow` blindly (review item 2).

### Request fields

`workflow`, `current_state`, `created_by` (all `PROTECT`), `title`, `data` (JSON, default `{}`), `amount` (decimal, nullable, cannot be negative), `created_at`, `updated_at`, and an index on `(workflow, current_state)` for Week 10's "list by status" filter.

---

## Step 3: conditions (shape only)

`workflows/conditions.py` checks that a condition looks like this:

```json
{"field": "amount", "op": ">", "value": 50000}
```

- `field` is `"amount"` or `"data.<lowercase_key>"`.
- `op` is one of `== != > >= < <=`.
- `value` is a number or a string. A string only works with `==` or `!=`. `true`/`false` are rejected, because in Python `True` is an `int`, and `amount > True` would silently mean `amount > 1`.

It is attached to `Transition.condition` as a field validator, and used by the definition validator. **Evaluation** (does this request match?) is Week 9. The module imports no models on purpose, to avoid a circular import between `models.py` and `services.py`.

---

## Step 4: the service layer (`workflows/services.py`)

All business rules are plain functions, so the API, the admin site, `seed_demo` and the tests share **one** code path (SDLC report, 4.1).

### `validate_definition(defn, role_names) -> list[str]`

A pure function, with no database access, that returns **every** problem, not just the first. Checks:

1. at least one state; names valid and not repeated;
2. exactly one initial state; at least one final state; none both;
3. each transition: valid name, both states exist, source differs from target, source not final, at least one role, all roles known, valid condition, not a duplicate;
4. ambiguity: twins (same source and same name) must all have conditions;
5. graph shape: a breadth-first search from the initial state; every state must be reachable, and every non-final state must have an exit.

Example output for a definition with no initial state and a misspelled role (captured live):

```
- Exactly one state must be initial (found 0).
- transitions[1] (approve): unknown role(s) BOSS.
```

### `create_workflow(defn) -> Workflow`

Runs inside `transaction.atomic()`: it validates, then creates the workflow, its states and its transitions. If anything fails, **nothing** is saved (tested: after a failure, the workflow, state and transition counts are all 0).

The race it guards against: two admins POST the same name at the same moment. Both pass the `exists()` check; the unique index stops the second insert with an `IntegrityError`. The insert runs in a nested `atomic()` (a savepoint), and the `IntegrityError` is turned into a normal `DefinitionError`. Tested by making `exists()` lie.

### `definition_from_workflow(workflow)` and `workflow_problems(workflow)`

These turn stored rows back into a definition and validate it, and also check for transitions that point at another workflow's states. The admin site shows the result, and `create_request` refuses any workflow that has problems.

### `create_request(*, workflow, created_by, title, data=None, amount=None)`

FR4: the request starts in the workflow's **initial state**. It refuses inactive workflows and workflows with problems, and runs `full_clean()` before saving (that is how a negative amount is caught). **Who** may create requests is a Week 4 API decision.

---

## Step 5: the admin site

### How an admin defines the leave workflow by hand

1. **Workflows → Add.** Enter the name, description and active flag, and the four states in the **States** table (tick *Is initial* on DRAFT; tick *Is final* on APPROVED and REJECTED). Click **Save and continue editing**.
2. The **Transitions** table appears. Its *From state* and *To state* drop-downs offer **only this workflow's states**. Add `submit`, `approve` and `reject`, tick the allowed roles, and leave *Condition* as `null`. Save.
3. At the top, **Definition problems** says `None. This workflow is usable.` If you made a mistake (for example, forgot `reject` and `approve`), it lists the problem in plain English instead.

This exact sequence is automated in `tests/test_workflow_admin.py::test_admin_defines_leave_workflow_in_the_admin_site`, which posts the real admin forms.

### Three admin details worth understanding

- **Two initial states is a form error, not a crash.** The database index would catch it, but only as an `IntegrityError` when the second row is saved, which the admin shows as a 500 page. `StateInlineFormSet.clean()` counts initial states across the whole table first. When this check was removed on purpose (mutation M2), the test got exactly that crash: `django.db.utils.IntegrityError: UNIQUE constraint failed: workflows_state.workflow_id`.
- **Drop-downs limited per request, safely.** `TransitionInline.get_formset()` narrows the state choices on the form class that Django builds fresh for each request. The tempting alternative, saving `obj` on `self`, is a real concurrency bug: one `ModelAdmin` object is shared by every request in the process, so two admins editing different workflows would see each other's states.
- **Requests are read-only.** No add (403), no delete (403), and every field is shown as text. Changing state happens only through the Week 4 engine.

Live check as `admin` (captured):

```
200 /admin/workflows/workflow/
200 /admin/workflows/workflow/add/
200 /admin/workflows/workflow/1/change/
200 /admin/workflows/request/
200 /admin/workflows/request/1/change/
403 /admin/workflows/request/add/
Definition problems shown: None. This workflow is usable.
add page has states inline: True | has transitions inline: False
```

---

## Step 6: the API

| Method | URL | Who | Result |
|---|---|---|---|
| GET | `/api/workflows/` | any logged-in user | list; non-admins see active workflows only |
| GET | `/api/workflows/{id}/` | any logged-in user | one workflow with states and transitions |
| POST | `/api/workflows/` | **ADMIN role** | 201 with the created definition, or 400 with every problem |
| PUT / PATCH / DELETE | `/api/workflows/{id}/` | anyone | 405 |

The request body and the response body have the **same shape**, so what you POST is what you GET back (tested for equality):

```json
{
  "name": "Leave approval",
  "description": "Employee submits a leave request; their team manager approves or rejects it.",
  "is_active": true,
  "states": [
    {"name": "DRAFT", "is_initial": true},
    {"name": "PENDING"},
    {"name": "APPROVED", "is_final": true},
    {"name": "REJECTED", "is_final": true}
  ],
  "transitions": [
    {"name": "submit",  "from_state": "DRAFT",   "to_state": "PENDING",  "allowed_roles": ["EMPLOYEE"]},
    {"name": "approve", "from_state": "PENDING", "to_state": "APPROVED", "allowed_roles": ["MANAGER"]},
    {"name": "reject",  "from_state": "PENDING", "to_state": "REJECTED", "allowed_roles": ["MANAGER"]}
  ]
}
```

### Two layers of checking

- `WorkflowSerializer` checks **types and shape** (is `states` a list, is `name` a string). A payload like `{"states": "DRAFT", "transitions": 5}` gets a 400, not a 500 (tested).
- `services.validate_definition()` checks the **rules**, the same ones the admin and `seed_demo` use.

### A Django trap handled here

If a Django `ValidationError` escapes a DRF view, DRF does **not** turn it into a 400; the client gets a **500**. `WorkflowSerializer.create()` catches it and re-raises it as a DRF `ValidationError`. When that line was disabled (mutation M4), the test got `Internal Server Error: /api/workflows/`.

### Query count

The list endpoint prefetches states, transitions (with their states) and roles. It runs **at most 5 queries whether there is 1 workflow or 6** (tested with `django_assert_max_num_queries`). When the prefetch was removed (mutation M9), the test failed.

---

## Step 7: seed_demo gets the leave workflow

`workflows/definitions.py` holds `LEAVE_APPROVAL` as **plain data**, the same dict an admin would POST. `seed_demo` creates it with `create_workflow()`, the same code path as the API. If a workflow with that name already exists, it is **left untouched** (never overwritten, since requests may depend on it). If the existing one has problems, the command prints a warning.

```
$ python manage.py seed_demo
seed_demo: created 0 roles, 0 teams, 0 users, 1 workflows (existing rows left in place).
$ python manage.py seed_demo
seed_demo: created 0 roles, 0 teams, 0 users, 0 workflows (existing rows left in place).
```

(0 users because the Week 2 users already existed in this database.)

---

## Step 8: migrations

```
$ python manage.py makemigrations workflows
Migrations for 'workflows':
  workflows/migrations/0001_initial.py
    + Create model Workflow
    + Create model State
    + Create model Request
    + Create model Transition
    + Create constraint state_name_unique_per_workflow on model state
    + Create constraint one_initial_state_per_workflow on model state
    + Create constraint state_not_both_initial_and_final on model state
    + Create index workflows_r_workflo_b38b9e_idx on field(s) workflow, current_state of model request

$ python manage.py migrate
  Applying workflows.0001_initial... OK
```

To see the SQL, including the partial index: `python manage.py sqlmigrate workflows 0001`.

`makemigrations --check --dry-run` reported `No changes detected` at the end of the week, so the models and the migration file agree.

---

## Step 9: automated tests

```
$ python -m pytest
collected 86 items

tests/test_accounts.py ............                                      [ 13%]
tests/test_auth.py ..............                                        [ 30%]
tests/test_workflow_admin.py ......                                      [ 37%]
tests/test_workflow_api.py .............                                 [ 52%]
tests/test_workflow_models.py ................                           [ 70%]
tests/test_workflow_definition.py .........................              [100%]

============================= 86 passed in 18.11s ==============================
```

### Mapping to the goal and the report

| Claim | Test(s) |
|---|---|
| **Done when: admin defines leave workflow (admin site)** | `test_admin_defines_leave_workflow_in_the_admin_site` |
| **Done when: admin defines leave workflow (API)** | `test_admin_defines_leave_workflow_through_the_api` (real JWT login) |
| FR3: transitions specify permitted roles | the two tests above check `allowed_roles`; `test_create_workflow_builds_the_leave_graph` |
| FR4: new request starts in the initial state | `test_create_request_starts_in_the_initial_state` |
| NFR2: deny by default | `test_anonymous_cannot_list_workflows` |
| NFR6: new workflow, no code change | both "done when" tests create workflows from data only; `test_two_workflows_may_reuse_state_names` |
| Only ADMIN may write | `test_employee_cannot_create_workflows`, `test_staff_flag_alone_does_not_grant_api_admin` |
| Every broken shape is refused, with a reason | `test_broken_definitions_are_rejected_with_a_clear_reason` (13 cases), `test_invalid_definition_returns_400_with_every_problem`, `test_validator_reports_every_problem_at_once` |
| Database rules hold without Python | `test_database_refuses_a_second_initial_state`, `test_database_refuses_initial_and_final_state` |
| Atomic creation | `test_invalid_definition_creates_nothing`, `test_lost_race_on_workflow_name_is_a_clean_error` |
| No 500s | `test_malformed_payload_returns_400_not_500`, `test_service_error_after_serializer_validation_is_400_not_500`, `test_two_initial_states_in_admin_is_a_form_error_not_a_crash` |
| History can't be destroyed | `test_state_with_requests_cannot_be_deleted`, `test_user_with_requests_cannot_be_deleted`, `test_requests_are_read_only_in_admin` |
| No N+1 queries | `test_list_query_count_does_not_grow_with_workflows`, `test_admin_workflow_list_query_count_is_constant` |
| Week 9 is possible without engine changes | `test_conditional_twins_are_allowed` |

Suite time: about 18 s for 86 tests. Most of it is still PBKDF2 hashing in Week 2 tests (Week 2 review item 7).

---

## Step 10: mutation checks

Each mutation breaks one rule in a throwaway copy, then runs the relevant test file. **All 10 were caught.**

| Mutation | Caught by |
|---|---|
| M1 transition drop-downs not limited to the workflow's own states | `test_transition_dropdowns_only_offer_this_workflows_states` |
| M2 formset check for one initial state removed | `test_two_initial_states_in_admin_is_a_form_error_not_a_crash` (got the IntegrityError crash) |
| M3 API admin check uses `is_staff` instead of the ADMIN role | `test_staff_flag_alone_does_not_grant_api_admin` |
| M4 serializer stops converting service errors | `test_service_error_after_serializer_validation_is_400_not_500` (got a 500) |
| M5 `create_workflow` stops catching `IntegrityError` | `test_lost_race_on_workflow_name_is_a_clean_error` |
| M6 cross-workflow foreign key check removed | `test_workflow_problems_catches_rows_written_around_validation` |
| M7 `current_state` editable in the request admin | `test_requests_are_read_only_in_admin` |
| M8 inactive workflows shown to everyone | `test_non_admins_only_see_active_workflows` |
| M9 prefetching removed from the list endpoint | `test_list_query_count_does_not_grow_with_workflows` |
| M10 reachability check removed | `test_broken_definitions_are_rejected...[unreachable_state]` |

Plus one more after the N+1 fix: putting the "usable" column back in the admin list made `test_admin_workflow_list_query_count_is_constant` fail with `assert 35 == 10`.

Honest caveat: M4 and M5 would have **survived** against the first green suite (82 tests), because those two error paths had no tests then. I found that by reading the code, added the tests, and only then ran the mutations. See BUG-02 in `week03_bugs.md`.

---

## Step 11: live run

Dev server running, `seed_demo` applied, then `python scripts/smoke_week3.py`:

```
[PASS] alice can list workflows and sees the seeded 'Leave approval'  (HTTP 200, ['Leave approval'])
[PASS] alice (EMPLOYEE) cannot create a workflow -> 403  (HTTP 403)
[PASS] admin posts a broken definition -> 400 listing every problem  (HTTP 400)
       - Exactly one state must be initial (found 0).
       - transitions[1] (approve): unknown role(s) BOSS.
[PASS] admin defines a new leave workflow -> 201  (HTTP 201)
       created: {"id": 2, "name": "Half-day leave (smoke 1797169147)"}
       states: ['DRAFT', 'PENDING', 'APPROVED', 'REJECTED']
       transitions: ["DRAFT --submit--> PENDING ['EMPLOYEE']", "PENDING --approve--> APPROVED ['MANAGER']", "PENDING --reject--> REJECTED ['MANAGER']"]
[PASS] alice reads it back, identical to what admin posted  (HTTP 200)
[PASS] PATCH is not allowed, even for admin -> 405  (HTTP 405)
[PASS] same name again -> 400  (HTTP 400: ["A workflow named 'Half-day leave (smoke 1797169147)' already exists."])

All checks passed.
```

Then, in the Django shell, a request was created for alice on the seeded workflow:

```
created request 1 state = DRAFT
```

---

## How to verify Week 3 yourself

You need the Week 2 setup (venv, `.env`). In PowerShell from the `FlowGuard` folder:

```powershell
.\.venv\Scripts\Activate.ps1
python manage.py migrate            # applies workflows.0001_initial
python manage.py seed_demo          # adds "Leave approval"
python -m pytest                    # expect: 86 passed
python manage.py runserver
```

Second window:

```powershell
.\.venv\Scripts\Activate.ps1
python scripts\smoke_week3.py        # expect: All checks passed.
python scripts\smoke_week2.py        # Week 2 still passes
```

Wait about a minute between the two scripts, or set `LOGIN_THROTTLE_RATE=100/min` in `.env`. Together they make several logins from the same IP (Week 2 BUG-02).

Then do it by hand in the browser: http://127.0.0.1:8000/admin/ → **Workflows → Add**. Build "Leave approval (by hand)" following Step 5. Then try to break it: tick *Is initial* on two states and watch the form error, or delete the `reject` and `approve` rows and read **Definition problems**.

Calling the API from PowerShell:

```powershell
$t = (Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/auth/token/ -ContentType 'application/json' `
      -Body '{"username":"admin","password":"FlowGuard!2026"}').access
Invoke-RestMethod http://127.0.0.1:8000/api/workflows/ -Headers @{Authorization="Bearer $t"} | ConvertTo-Json -Depth 6
```

### Check your understanding

1. Why can a workflow have many non-initial states when there is a unique index on `workflow_id`?
2. Which Week 3 rules would a raw `Transition.objects.create(...)` in the shell get past, and which would still stop it?
3. Why does a Django `ValidationError` raised inside a DRF view turn into a 500?
4. Why is storing `obj` on `self` inside a `ModelAdmin` a concurrency bug?
5. What happens in Week 9 to an expense with `amount = null` under the rules `amount <= 50000` and `amount > 50000`?

---

## Where this design will fail (tech-lead review)

Worst first.

### 1. Workflow edits change the rules for requests already in flight

The API refuses edits, but **the admin site does not**. An admin can delete the `approve` transition while ten requests sit in PENDING, and those requests are stranded. Their state still exists (PROTECT stops it from being deleted), but there is no way out. The admin page will then list the problem, but only **after** the damage. Changing `allowed_roles` mid-flight silently changes who can approve requests that were submitted under the old rules.

Steel-manning the opposition: every serious workflow engine (Camunda, Temporal, AWS Step Functions) **versions** definitions, and each running instance stays pinned to the version it started on. Without versioning, FlowGuard's audit trail in Week 6 will faithfully record actions taken under rules that no longer exist, and you will not be able to show which rules applied.

Cheapest fix before Week 4: once a workflow has requests, make its states and transitions **read-only in the admin**. To change the process, create "Leave approval v2" and deactivate v1. Proper versioning is out of scope, but it will come up in the viva.

### 2. Integrity rules that only Python enforces

`Transition.workflow` duplicates `from_state.workflow`, and the database cannot ensure they agree. `Request.current_state` belonging to `Request.workflow` is likewise checked only in `clean()`. A shell script or a careless data migration can break both. **For Week 4:** have `perform_transition` look up candidates by `from_state=request.current_state` (which implies the workflow) and **not** by `Transition.workflow`, so a mismatched row can never be used.

### 3. The model is called `Request`

Every DRF view method receives an HTTP `request`. From Week 4, views will juggle `request` (HTTP) and a `Request` (approval) side by side. Something like `request.user` vs `req.created_by` is a mistake waiting to happen in exactly the permission code where mistakes are security bugs. Renaming to `ApprovalRequest` costs one migration **this week**. After Week 6, audit entries will store `entity_type="Request"` inside hashed payloads, and the old name is frozen into the chain forever. Decide before Week 4.

### 4. The ambiguity rule blocks an "else" branch

Week 3 requires every twin transition to have a condition. Week 9's expense rule then needs `amount <= 50000` and `amount > 50000`. An expense with **no amount** (`null`) fails both, and the request is stuck with "no condition matched". The Week 3 validator does not check whether twin conditions cover every possible value. For single-field comparisons like these it could, with interval checks, but `null` amounts and `data.*` keys of unknown type make it messy, so gaps will exist. A better rule for Week 9: allow **exactly one unconditional twin** as an explicit fallback (`else`), always evaluated last, and define what `null` means in comparisons. Week 3's rule should be relaxed then.

### 5. Who may create a request is not data-driven yet

FR4 says "an employee can create a request". If Week 4 hard-codes `has_role("EMPLOYEE")` in the view, the next workflow that a contractor or a manager can start needs a code change, which breaks NFR6. Options: derive it from the roles on the initial state's outgoing transitions, or add `Workflow.creator_roles`. The first needs no schema change.

### 6. `workflow_problems()` costs about 5 queries per call

It ran once per row in the admin list (BUG-05, fixed) and still runs on every `create_request()`. That is fine at demo scale, but for Week 4's request-creation endpoint, cache the result per workflow or validate only on save.

### 7. Amount has no currency

`Request.amount` is a bare decimal. The report assumes NPR everywhere. If a second currency ever appears, every comparison against the 50,000 limit becomes wrong without an error. Acceptable for scope; say it out loud.

### Harsh truth

Week 3 is where FlowGuard stops being a tutorial. But "workflows as data" is a well-worn idea (BPMN engines, Django packages like `django-fsm` and `viewflow`). The project is credible only if the guard rails are visibly better than a hard-coded `if status == "PENDING"`. This week's validator, constraints and tests are that evidence. Items 1 and 3 above are the ones an examiner will find first.

---

## Week 2 review items: status

| Week 2 item | Status after Week 3 |
|---|---|
| 1. Self-approval (bob) | Still open; scheduled for Week 5 |
| 2. JWT revocation | Open; before Week 11 |
| 3. Three permission systems | **Decided and tested**: API trusts the ADMIN role only (`accounts/permissions.py`) |
| 5. SQLite ignores row locks | Still open, and now more urgent: Week 4 writes the first `select_for_update` |
| 7. Slow PBKDF2 in tests | Open; suite at about 18 s for 86 tests |

---

## What Week 4 builds on

- `Transition.allowed_roles` + `User.has_role()` → role checks (wrong role gets 403).
- `create_request()` → `POST /api/requests/`.
- `workflow_problems()` → refuse to move requests in broken workflows.
- The `(workflow, current_state)` index → list by state.

Week 4 starts only when you say **continue**.
