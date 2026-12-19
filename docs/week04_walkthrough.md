# FlowGuard Week 4 walkthrough: transition API with role checks

**Done when (from the plan):** submit and approve work; wrong roles get 403.

**Status: done and verified.**

- alice creates a leave request (DRAFT) and submits it (PENDING). bob, her team's manager, approves it (APPROVED).
- alice trying to approve gets **403**, frank (FINANCE) gets **403**, and the admin gets **403**, because ADMIN manages the system but does not approve.
- carol (another employee) gets **404**: she cannot even see the request.
- Approving twice gets **400**. `PATCH {"current_state": ...}` gets **405**.

**Test results on the final, shortened code:**

| Database | Result |
|---|---|
| SQLite (project default) | **142 passed**, 1 skipped (PostgreSQL-only race test), 2 xfailed (Week 5 gaps, by design) |
| PostgreSQL 16 (sandbox check, not a project change) | **143 passed**, 2 xfailed |

Thirteen deliberate code breakages (mutations) were each caught. The live smoke script passed 10 of 10 checks. As a clean-room check, the delivered folder was rebuilt in an empty directory with a fresh venv: no missing migrations, the same 142/1/2 result, and the Week 2, 2 and 3 smoke scripts all passed.

**Code review result:** Week 4's application code went from **480 to 407 added lines (−15%)** with zero test regressions. The locked-workflow admin page went from **66 to 46 queries**, and its lock checks from **21 to 1**.

Every output quoted below was captured during the real build on 13 Dec 2026.

---

## Contents

1. [Decisions taken this week (and how to reverse them)](#1-decisions-taken-this-week-and-how-to-reverse-them)
2. [Files added and changed](#2-files-added-and-changed)
3. [Step 1: the workflow lock](#step-1-the-workflow-lock)
4. [Step 2: the transition engine](#step-2-the-transition-engine-perform_transition)
5. [Step 3: who may see and create requests](#step-3-who-may-see-and-create-requests-workflowspermissionspy)
6. [Step 4: the requests API](#step-4-the-requests-api)
7. [Step 5: tests (baseline)](#step-5-tests-baseline)
8. [Step 6: code review and shortening](#step-6-code-review-and-shortening)
9. [Step 7: full suite after the refactor](#step-7-full-suite-after-the-refactor)
10. [Step 8: the PostgreSQL check that found a real race bug](#step-8-the-postgresql-check-that-found-a-real-race-bug)
11. [Step 9: mutation checks](#step-9-mutation-checks)
12. [Step 10: live run](#step-10-live-run)
13. [How to verify Week 4 yourself](#how-to-verify-week-4-yourself)
14. [Where this design will fail (tech-lead review)](#where-this-design-will-fail-tech-lead-review)
15. [What Week 5 builds on](#what-week-5-builds-on)

---

## 1. Decisions taken this week (and how to reverse them)

You did not answer the two questions from Week 3, so I went with these. Both can be reversed before Week 6, when names and rules start being written into the hash-chained audit log.

| # | Decision | Why | To reverse |
|---|---|---|---|
| D1 | **Kept the model name `Request`. Did NOT rename it to `ApprovalRequest`.** | Your updated project rule says to strictly follow the SDLC report's models, and the report names it `Request`. That rule outranks my Week 3 recommendation. The naming hazard is handled by convention instead: in views, `request` is always the HTTP request and a model instance is always `approval`. `perform_transition(request, ...)` keeps the report's signature. | Say so before Week 6; it is one `RenameModel` migration this week. |
| D2 | **Locked workflows**: once any request uses a workflow, its states, transitions and allowed roles cannot change. Changes go into a copy ("Leave approval v2"). | Stops an admin from stranding in-flight requests or changing who may approve them mid-way (Week 3 review item 1). It adds no model, field or endpoint, so it does not conflict with the report. | Delete `workflows/signals.py`, the `ready()` hook in `apps.py`, and `LockAwareInline` in `admin.py`. |
| D3 | **Who may create a request is derived from data**: anyone allowed on a transition leaving the initial state (leave approval: `submit` → EMPLOYEE). | The report says "an employee can create a request"; this gives the same result for leave approval with no hard-coded role, so a new workflow needs no code change (NFR6). | Replace `creator_roles()` with a fixed `{EMPLOYEE}`. |
| D4 | **Visibility in Week 4 is role-based**: you see your own requests, while MANAGER, FINANCE and ADMIN see all. | The report's access rule is "owner, team manager, finance, admin". The *team* part is Week 5's object-level work, so in Week 4 every manager sees every team. | Week 5 narrows it. |
| D5 | **`comment` is accepted on `/transition/` but not stored yet.** | The report's endpoint takes an optional comment; storage needs `RequestHistory`, which is Week 5. | Week 5 stores it. |
| D6 | **Tests use a fast password hasher** (MD5), except one test marked `real_hasher` that checks PBKDF2. | Week 2 review item 7. The suite went from 17.6 s to 1.8 s with the same 86 tests. Production still uses PBKDF2. | Remove `_fast_password_hashing` in `tests/conftest.py`. |

---

## 2. Files added and changed

**New**

| File | What it holds |
|---|---|
| `workflows/permissions.py` | `visible_requests`, `creator_roles`, `can_create_request` (the report puts permission checks here, 5.2) |
| `workflows/signals.py` | The workflow lock guards |
| `tests/test_transitions.py` | Engine and `/transition/` tests, including the PostgreSQL race test (report file name, 5.2) |
| `tests/test_permissions.py` | Who sees, creates and acts on what (report file name, 5.2) |
| `scripts/smoke_week4.py` | Live-server check |
| `docs/week04_walkthrough.md`, `docs/week04_bugs.md`, `docs/PROJECT_STATE.md` | Docs (new naming rule from Week 4) |

**Changed**

| File | Change |
|---|---|
| `workflows/services.py` | `perform_transition`, its error classes, `workflow_is_locked`, `copy_workflow` |
| `workflows/serializers.py` | `RequestCreateSerializer`, `TransitionInputSerializer`, `RequestSerializer` |
| `workflows/views.py` | `RequestViewSet` |
| `workflows/urls.py` | `requests` route |
| `workflows/admin.py` | Lock-aware inlines, lock status, "Copy as new workflow" action |
| `workflows/apps.py` | `ready()` registers the signal handlers |
| `tests/conftest.py` | `org`, `leave_request`, `as_user` fixtures, `REQUESTS` and `act()` helpers, fast hasher |
| `tests/test_workflow_models.py`, `tests/test_workflow_admin.py` | Lock tests |
| `tests/test_accounts.py` | `@pytest.mark.real_hasher` on the PBKDF2 test |
| `pytest.ini` | Registers the `real_hasher` marker |
| `.gitignore` | `.ruff_cache/` |

There is **no new migration**: Week 4 added behaviour, not tables (`makemigrations --check` reports `No changes detected`).

---

## Step 1: the workflow lock

**Rule:** once a single request uses a workflow, its structure is frozen. The `Workflow` row itself can still be renamed or **deactivated**; deactivating stops new requests, while in-flight requests continue.

It is enforced in two places.

**1. Admin site.** `LockAwareInline` makes the States and Transitions tables read-only, and the page shows:

```
Locked: 1 request(s) use this workflow, so its states and transitions cannot change.
Use the 'Copy as new workflow' action to make an editable copy.
```

The action creates "Leave approval v2" (then v3, and so on) as an **inactive**, editable copy. You edit the copy, activate it, and deactivate the original.

**2. Signals (`workflows/signals.py`)**, for every other code path:

```python
@receiver([pre_save, pre_delete], sender=State)
@receiver([pre_save, pre_delete], sender=Transition)
def guard_structure(sender, instance, signal, **kwargs):
    verb = "delete" if signal is pre_delete else "save"
    _guard(instance.workflow_id, f"{verb} {sender.__name__} {instance.name!r}")
```

These cover `save()`, `delete()`, `QuerySet.delete()`, and changes to `allowed_roles` from either side: `transition.allowed_roles.add(role)` and `role.transitions.add(transition)`. The second is the "reverse" case, where `instance` is the Role, not the Transition.

**Not covered:** `QuerySet.update()` and raw SQL. They send no signals; only a database trigger could stop them. This is documented, not hidden.

**One Django subtlety, learned the hard way (BUG-02):** `pre_save` fires *before* Django opens its save transaction, but `pre_delete` and `m2m_changed` fire *inside* Django's own `atomic` block. An exception raised there marks any outer transaction as broken. Code that catches `WorkflowLockedError` and carries on inside an outer `atomic()` must use its own savepoint.

---

## Step 2: the transition engine: `perform_transition()`

`workflows/services.py`, final code:

```python
@transaction.atomic
def perform_transition(request: Request, transition_name: str, user: User) -> Request:
    request = Request.objects.select_for_update().get(pk=request.pk)
    state = request.current_state

    candidates = list(
        Transition.objects.filter(
            from_state=state,
            name=transition_name,
            workflow_id=request.workflow_id,
            to_state__workflow_id=request.workflow_id,
        )
        .select_related("to_state")
        .prefetch_related("allowed_roles")
        .order_by("id")
    )
    if not candidates:
        raise InvalidTransition(...)                      # 400

    roles_of = {t: {r.name for r in t.allowed_roles.all()} for t in candidates}
    user_roles = user.role_names()
    permitted = [t for t in candidates if roles_of[t] & user_roles]
    if not permitted:
        raise RoleNotPermitted(...)                       # 403

    # Object-level checks: Week 5. Condition evaluation: Week 9.
    if any(t.condition is not None for t in permitted):
        raise ConditionsNotSupported(...)                 # 501
    if len(permitted) > 1:
        raise AmbiguousTransition(...)                    # 409

    request.current_state = permitted[0].to_state
    request.save(update_fields=["current_state", "updated_at"])
    return request
```

Line by line:

1. **`@transaction.atomic` and `select_for_update()`.** The request row is locked until the function returns. A second approver's call waits on that line, then reads the **new** state, finds no `approve` leaving APPROVED, and gets a 400. Step 8 proves this on PostgreSQL, where it went wrong at first.
2. **The fresh re-read** also means a stale Python object cannot replay a transition (tested: `test_service_uses_fresh_state_not_the_callers_copy`).
3. **Candidates must stay inside the request's workflow at both ends.** This closes Week 3's LATENT-02: a corrupted row pointing into another workflow is simply never found (tested).
4. **Check order follows the report (4.3):** wrong state → **400** before wrong role → **403**. So bob, a manager, trying to `approve` a DRAFT gets 400, not 403.
5. **Conditions are refused with 501, not ignored.** A conditional workflow can already be *defined* (Week 3), but evaluating conditions is Week 9. Silently taking the first branch would route a NPR 85,000 expense to APPROVED.
6. **Ambiguity is refused with 409.** The Week 3 validator forbids two unconditional twins, so this only fires when rows were written around validation.

The error classes carry their HTTP status, so the view needs one `except`:

```python
class TransitionError(Exception):
    status_code, code = 400, "transition_error"
class InvalidTransition(TransitionError):      code = "invalid_transition"            # 400
class RoleNotPermitted(TransitionError):       status_code, code = 403, "role_not_permitted"
class ConditionsNotSupported(TransitionError): status_code, code = 501, "conditions_not_supported_yet"
class AmbiguousTransition(TransitionError):    status_code, code = 409, "workflow_misconfigured"
```

The service still knows nothing about HTTP, so it stays usable from the shell, the admin site or a management command (report 4.1).

---

## Step 3: who may see and create requests (`workflows/permissions.py`)

```python
ROLES_THAT_SEE_ALL_REQUESTS = {RoleName.MANAGER, RoleName.FINANCE, RoleName.ADMIN}

def visible_requests(user, user_roles):
    if user_roles & ROLES_THAT_SEE_ALL_REQUESTS:
        return Request.objects.all()
    return Request.objects.filter(created_by=user)

def creator_roles(workflow):
    return set(Role.objects.filter(
        transitions__workflow=workflow, transitions__from_state__is_initial=True
    ).values_list("name", flat=True))
```

- **404, not 403**, for requests you cannot see (report 4.6). carol gets 404 for alice's request even on `/transition/`, so the API never confirms that a request id exists.
- **The Django superuser flag grants nothing in the API.** A superuser with no roles gets 404 (tested). The API trusts roles only, as decided in Week 3.
- `creator_roles()` reads the data. A "Hiring request" workflow whose first step allows MANAGER lets a manager start one and refuses alice, with no code change (tested).

---

## Step 4: the requests API

| Method | URL | Who | Result |
|---|---|---|---|
| GET | `/api/requests/` | logged in | visible requests (own; all for MANAGER/FINANCE/ADMIN until Week 5) |
| POST | `/api/requests/` | a role on the initial step | 201, starts in the initial state |
| GET | `/api/requests/{id}/` | can see it | request + `available_transitions` |
| POST | `/api/requests/{id}/transition/` | can see it + role | 200 / 400 / 403 / 404 / 501 / 409 |
| PUT / PATCH / DELETE | `/api/requests/{id}/` | anyone | **405** |

Create body: `{"workflow": 1, "title": "Leave 2-3 Jan", "data": {"days": 2}, "amount": null}`. The client **cannot** choose the starting state or the owner: extra fields such as `current_state` and `created_by` are ignored (tested). Transition body: `{"transition": "approve", "comment": "optional"}`.

Response (alice's request after she submits):

```json
{
  "id": 2, "workflow": {"id": 1, "name": "Leave approval"},
  "title": "Leave 2-3 Jan", "data": {"days": 2}, "amount": null,
  "current_state": "PENDING", "is_final": false,
  "created_by": {"id": 2, "username": "alice"},
  "created_at": "...", "updated_at": "...",
  "available_transitions": []
}
```

The same request read by bob shows `"available_transitions": ["approve", "reject"]`. The server computes this list with the **same filters as the engine** (role, and same workflow at both ends). The client only displays it.

**Efficiency:** the list takes **4 queries** whether it returns 1 row or 1,000: roles, requests (joined with workflow, state and owner), outgoing transitions, and their roles. Measured as `[4, 4]` for 1 and 10 requests, and locked in by `test_request_list_query_count_is_constant`. The caller's roles are read **once per HTTP request** (`cached_property`), which closes Week 2 review item 9 for this endpoint.

---

## Step 5: tests (baseline)

The first full run of the Week 4 code, before the review:

```
141 passed, 1 skipped, 2 xfailed
```

- **1 skipped:** `test_two_managers_approving_at_once_only_one_wins` runs only on PostgreSQL. SQLite ignores `SELECT ... FOR UPDATE`, so the test would prove nothing there.
- **2 xfailed (strict):** the two Week 5 rules, written now:
  - `test_tc07_manager_from_another_team_gets_404` (dave, Sales, approving alice's Engineering request);
  - `test_manager_cannot_approve_own_request` (bob approving bob's request).

  This week they fail, as expected. When Week 5 makes them pass, `strict=True` turns the unexpected pass into a **failure**, so the markers cannot be forgotten.

The report's test cases now covered: **TC01–TC06, TC08, TC15** (TC07 is the strict xfail above).

---

## Step 6: code review and shortening

As your updated rule asks, all of Week 4's code was reviewed after the baseline run and shortened where that did not cost efficiency, readability or security.

### What changed

| Area | Before | After | Why |
|---|---|---|---|
| Error classes | Five classes with custom `__init__` storing `.message` | `status_code, code = ...` class attributes; message via `str(exc)` | Plain Python exceptions; nothing custom to remember |
| `perform_transition` | Role sets rebuilt twice, long comments | `roles_of` dict built once; comments reduced to the *why* | Same queries, fewer lines |
| `copy_workflow` | `while` loop with a counter | `next(n for n in count(2) if ...)` and a dict merge | Idiomatic Python |
| Signals | Four handlers (save/delete × State/Transition), long m2m branch | One handler on `[pre_save, pre_delete]` for both models; m2m branch reduced to two cases | Django's `receiver` accepts a list of signals |
| Permissions | `Q(created_by=user)`; `values_list("allowed_roles__name")` minus `{None}` | Plain `filter(created_by=user)`; query `Role` directly | No `None` cleanup needed |
| `RequestCreateSerializer` | Plain `Serializer` repeating the model's limits | `ModelSerializer`: `title` length, `amount` digits and `>= 0` come **from the model** | One source of truth for field limits |
| `RequestViewSet` | `_user_roles()` with `hasattr` caching; two try/except blocks building responses by hand | `@cached_property user_roles`; `_respond()` helper; `create_request(**validated_data)` | Less code, same behaviour |
| `available_transitions` | `self.context.get("user_roles", set())` | `self.context["user_roles"]`, plus the same to-state check as the engine | A missing key now **fails loudly** instead of silently showing nobody any actions (a security-relevant fix) |
| Admin lock check | Looked up on every permission call: **21 queries** per page | Cached on the workflow object for the request: **1 query** | Page went from 66 to 46 queries |
| Tests | `act()` and `REQUESTS` copied in two files; a 6-case payload test whose first case was wrong (BUG-01) | Shared in `conftest.py`; every bad-payload case asserts the field it was rejected for | Less duplication, sharper tests |
| Lint (ruff: pyflakes, bugbear, Django, isort, pyupgrade) | 3 findings in Week 4 code (`raise ... from`, import order, long lines) | 0 in Week 4 code | 3 long lines remain in Week 3 files (out of this week's scope) |

### How much was simplified

Lines added by Week 4 compared with the Week 3 delivery (`git diff --numstat`; docs excluded):

| File | Before review | After review |
|---|---|---|
| `workflows/services.py` | 142 | 112 |
| `workflows/signals.py` | 64 | 44 |
| `workflows/permissions.py` | 50 | 42 |
| `workflows/serializers.py` | 71 | 64 |
| `workflows/views.py` | 96 | 86 |
| `workflows/admin.py` | 50 | 52 |
| `workflows/apps.py`, `urls.py` | 7 | 7 |
| **Application code** | **480** | **407 (−73, −15%)** |
| Tests (+ `pytest.ini`) | 592 | 606 (+14) |

The tests grew slightly, on purpose: one new query-count test for the request list, and stricter assertions in the bad-payload test. `admin.py` grew by 2 lines, because the cached lock check costs 4 lines and saves 20 queries per page.

### What was deliberately NOT shortened

- `ConditionsNotSupported` and `AmbiguousTransition`. Removing them makes the engine silently pick a branch, which is a security regression (mutations M6 and M7 prove the tests catch it).
- The comments that explain **why** (the PostgreSQL join comment, the cache-on-object comment). They exist because the obvious code is wrong.
- Separate input and output serializers. One combined serializer would be shorter but would let a client post `current_state` (mutation M13).

---

## Step 7: full suite after the refactor

```
$ python -m pytest        (clean-room rebuild, fresh venv)
tests/test_accounts.py ............                                      [  8%]
tests/test_auth.py ..............                                        [ 17%]
tests/test_permissions.py ..........................xx                   [ 37%]
tests/test_transitions.py ...................                            [ 50%]
tests/test_workflow_admin.py ........                                    [ 55%]
tests/test_workflow_api.py .............                                 [ 64%]
tests/test_workflow_models.py .........................                  [ 82%]
tests/test_transitions.py s                                              [ 82%]
tests/test_workflow_definition.py .........................              [100%]

SKIPPED [1] tests/test_transitions.py:242: SQLite ignores SELECT ... FOR UPDATE; runs automatically from Week 10 (PostgreSQL).
XFAIL tests/test_permissions.py::test_tc07_manager_from_another_team_gets_404 - Week 5: managers act on their own team only (FR6, TC07)
XFAIL tests/test_permissions.py::test_manager_cannot_approve_own_request - Week 5: nobody approves their own request (Week 2 LATENT-02)
================== 142 passed, 1 skipped, 2 xfailed in 3.17s ===================
```

**Zero regressions:** all 141 baseline tests still pass, plus the 1 new query-count test. One regression **did** appear mid-refactor and was caught by the suite before moving on (BUG-03).

---

## Step 8: the PostgreSQL check that found a real race bug

SQLite cannot test the row lock, which the Week 2 review warned about. Docker is not available in my build environment, but PostgreSQL 16 binaries are, so I started a throwaway local server and ran the **whole suite** against it through a sandbox-only settings file. **Nothing in the project changed**: no new dependency, and the default database is still SQLite until Week 10.

**First run:**

```
FAILED tests/test_transitions.py::test_two_managers_approving_at_once_only_one_wins
E       AssertionError: assert ['ok'] == ['invalid', 'ok']
  workflows.models.Request.DoesNotExist: Request matching query does not exist.
1 failed, 142 passed, 2 xfailed
```

bob and dave approved the same PENDING request at the same instant. bob won. dave's call, instead of waiting and then getting a clean "already approved" 400, **crashed with `DoesNotExist`**, which would have been a 500.

**Cause:** the locked query was `select_for_update().select_related("current_state")`, a JOIN. In PostgreSQL's default isolation level, a query that waited for a row lock re-checks its conditions against the **updated** row. bob had moved the request to APPROVED, so the request no longer matched the PENDING state row it was joined to, the row dropped out of the result, and `.get()` found nothing. SQLite never shows this, because it has no row locks.

**Fix:** lock the request row alone, then read the state:

```python
request = Request.objects.select_for_update().get(pk=request.pk)
state = request.current_state
```

**Evidence:**

| Run | Result |
|---|---|
| With the fix, 5 runs | `1 passed` × 5 |
| Lock removed entirely (throwaway copy), 5 runs | `AssertionError: assert ['ok', 'ok'] == ['invalid', 'ok']` × 5: **both managers approved** |
| Whole suite on PostgreSQL after the fix | **143 passed, 2 xfailed** |

So the lock is necessary (without it, double approval happens every time), and it now works. Details are in BUG-04 in `week04_bugs.md`.

---

## Step 9: mutation checks

Each mutation breaks one rule in a throwaway copy. **All 13 were caught.**

| Mutation | Caught by (example) |
|---|---|
| M1 role check skipped | 7 tests failed; the engine also crashed with 500s (`Internal Server Error: /api/requests/1/transition/`) |
| M2 current-state check skipped | `test_tc08_...`, `test_skipping_a_step_is_400_not_403` |
| M3 cross-workflow guard removed | `test_transition_pointing_into_another_workflow_is_never_used` |
| M4 everyone sees every request | `test_tc15_...`, `test_other_employees_request_is_404_not_403` |
| M5 creator roles not checked | `test_user_without_a_starting_role_cannot_create` |
| M6 ambiguity guard removed | `test_ambiguous_rows_written_around_validation_are_refused` |
| M7 conditions silently ignored | `test_conditional_transitions_wait_for_day_8` |
| M8 lock on delete removed | `test_locked_workflow_refuses_structural_changes[delete transition]` |
| M9 reverse m2m lock removed | `...[reverse add role]` |
| M10 admin inlines not locked | `test_locked_workflow_shows_read_only_states_and_transitions` |
| M11 `available_transitions` ignores roles | `test_available_transitions_depend_on_the_caller` |
| M12 `select_related` removed from the request list | `test_request_list_query_count_is_constant` |
| M13 client may set `current_state` on create | 9 tests |

Plus the PostgreSQL-only mutation (row lock removed), caught 5 out of 5 times, in Step 8.

---

## Step 10: live run

`python manage.py runserver`, then `python scripts/smoke_week4.py`:

```
[PASS] alice creates a leave request -> 201, DRAFT, can 'submit'  (HTTP 201, id 2)
[PASS] carol (other employee) cannot see it -> 404  (HTTP 404)
[PASS] bob approves a DRAFT (skips submit) -> 400  (HTTP 400: 'approve' is not a valid action from DRAFT.)
[PASS] alice submits -> 200, PENDING  (HTTP 200)
[PASS] alice (EMPLOYEE) approves -> 403  (HTTP 403: 'approve' requires one of these roles: MANAGER.)
[PASS] frank (FINANCE) approves leave -> 403  (HTTP 403)
[PASS] bob sees available_transitions ['approve', 'reject']  (['approve', 'reject'])
[PASS] bob (MANAGER, same team) approves -> 200, APPROVED, final  (HTTP 200)
[PASS] approve again -> 400 invalid_transition  (HTTP 400)
[PASS] PATCH current_state directly -> 405  (HTTP 405)
[GAP ] dave (Sales manager) approves alice's Engineering request -> HTTP 200 (Week 5 makes this 404)
[GAP ] bob approves his own request -> HTTP 200 (Week 5 makes this 403)

All checks passed.
```

The two `[GAP ]` lines are shown on purpose. They are what Week 5 fixes, and the strict-xfail tests will force their markers off when it does.

---

## How to verify Week 4 yourself

PowerShell, from the `FlowGuard` folder, with the venv active:

```powershell
python manage.py migrate      # nothing new in Week 4, but harmless
python manage.py seed_demo
python -m pytest              # expect: 142 passed, 1 skipped, 2 xfailed
python manage.py runserver
```

Second window:

```powershell
python scripts\smoke_week4.py  # expect: All checks passed (plus 2 GAP lines)
```

The script makes 5 logins. Running all three smoke scripts back to back makes 9, close to the limit of 10 per minute, so wait a minute between runs or raise `LOGIN_THROTTLE_RATE` in `.env`.

By hand:

```powershell
function Token($u) { (Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/auth/token/ `
  -ContentType 'application/json' -Body "{`"username`":`"$u`",`"password`":`"FlowGuard!2026`"}").access }
$a = Token alice; $b = Token bob
$r = Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/requests/ -Headers @{Authorization="Bearer $a"} `
  -ContentType 'application/json' -Body '{"workflow": 1, "title": "My leave"}'
Invoke-RestMethod -Method Post "http://127.0.0.1:8000/api/requests/$($r.id)/transition/" `
  -Headers @{Authorization="Bearer $a"} -ContentType 'application/json' -Body '{"transition":"submit"}'
Invoke-RestMethod -Method Post "http://127.0.0.1:8000/api/requests/$($r.id)/transition/" `
  -Headers @{Authorization="Bearer $b"} -ContentType 'application/json' -Body '{"transition":"approve"}'
```

To see a 403 in PowerShell, wrap the call in `try { ... } catch { $_.Exception.Response.StatusCode }`.

In the admin site (http://127.0.0.1:8000/admin/), open **Leave approval**. It now says **Locked**, and its states and transitions are plain text. Select it on the list page and run **Copy as new workflow** to get an editable "Leave approval v2".

### Check your understanding

1. Why does bob trying to `approve` a DRAFT get 400 and not 403?
2. Why is a request you cannot see a 404 and not a 403?
3. What exactly went wrong on PostgreSQL with `select_related` inside `select_for_update`, and why could SQLite never show it?
4. Why does a `WorkflowLockedError` from `delete()` break the surrounding transaction, but one from `save()` does not?
5. What would happen to a NPR 85,000 expense if `ConditionsNotSupported` were removed this week?

---

## Where this design will fail (tech-lead review)

1. **Every manager can approve every team's requests, including their own.** This is Week 5's scope, but it is the single biggest hole in the system right now, and the live run shows it. Do not demo Week 4 to anyone without saying so.
2. **Visibility hard-codes three role names.** `ROLES_THAT_SEE_ALL_REQUESTS` follows the report's access column exactly, but a future approver role such as `HR` will not see the requests it must approve without a code change. That contradicts NFR6. A data-driven rule ("you can see requests whose workflow has a transition you may perform", narrowed by team in Week 5) fixes it; it should be decided **in Week 5**, while the visibility code is being rewritten anyway.
3. **The API accepts `comment` and throws it away** until Week 5. A client author reading the report will assume comments are stored. Week 5 must not slip.
4. **The lock has a back door.** `QuerySet.update()` and raw SQL bypass signals. In Week 10 (PostgreSQL), a `BEFORE UPDATE OR DELETE` trigger on the state, transition and role-link tables would make the lock absolute. Until then the guarantee is "every Django code path except `update()`".
5. **A conditional workflow can be created this week but cannot be used.** The API accepts a definition with conditions (Week 3), and its requests then stop with 501 at the conditional step until Week 9. Either reject conditions in the validator until Week 9, or accept the 501. The current state is honest but unfriendly.
6. **The 403 message names the required roles** (`requires one of these roles: MANAGER`). That helps clients, but it tells a probing user which role to go after. It is low risk here, since roles are not secret in an org chart; it would be wrong in a system where they are.
7. **The race test only runs on PostgreSQL**, and the project still runs on SQLite until Week 10. Any CI set up before then will skip the one test that proves the lock works. This week's PostgreSQL run is the evidence until Week 10 makes it permanent.

### Harsh truth

This week's most valuable output is not the API. It is the race bug in Step 8, which the project's own plan (SQLite until Week 10) would have hidden for six more weeks. The code passed every SQLite test and a careful review, and would still have returned 500s to the second of two simultaneous approvers in production. Running on the real database early is not optional for the riskiest component.

---

## What Week 5 builds on

- `visible_requests()`: narrow MANAGER to the user's own team (TC07 → 404).
- `perform_transition()`, at the "Object-level checks: Week 5" line: block self-approval and cross-team actions.
- `RequestHistory`: store `comment`, add `GET /api/requests/{id}/history/`.
- Two strict-xfail tests turn green and lose their markers.

Week 5 starts only when you say **continue for week 5**.
