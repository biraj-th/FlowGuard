# FlowGuard Week 4 bug and error log

Every error, failure or surprise during Week 4, including the code review and refactor, with the real output, the cause and the fix. Nothing is invented. Items found by **reading the code** (no failing run) are labelled that way.

## Summary

| ID | Type | Found by | Status |
|---|---|---|---|
| BUG-01 | Test bug: a "bad payload" case was actually valid | First test run (failure) | Fixed |
| BUG-02 | `TransactionManagementError` after a lock error | First test run (failure) | Fixed; lesson recorded |
| BUG-03 | Refactor regression: `AttributeError` → 500 | Test run during refactor | Fixed |
| **BUG-04** | **Real race bug: second simultaneous approver crashes (PostgreSQL only)** | **Suite run on PostgreSQL** | **Fixed; proven 5/5** |
| REVIEW-01 | Silent empty default hid a missing serializer context | Code review | Fixed |
| REVIEW-02 | Lock checked 21 times per admin page | Code review + query count | Fixed (21 → 1) |
| REVIEW-03 | Field limits duplicated between serializer and model | Code review | Fixed |
| LINT-01 | `raise` without `from`, import order, long lines | ruff | Fixed in Week 4 code; 3 Week 3 lines left |
| ENV-01 | Docker not available; one cleanup command blocked | Build environment | Worked around; not a project bug |
| LATENT-01..06 | Design gaps | Review | Open, with target week |

The baseline suite was **not** green on its first run (BUG-01, BUG-02), unlike Weeks 2 and 3. The most important finding of the week (BUG-04) passed every SQLite test and the code review, and only appeared on the real database.

---

## A. Bugs

### BUG-01: A "bad payload" test case was actually a valid payload

**Found:** first run of `tests/test_permissions.py`.

**Real output:**

```
    def test_bad_create_payloads_are_400(as_user, org, leave_workflow, payload):
        body = {"workflow": leave_workflow.pk, **payload} if "workflow" not in payload else payload
        response = as_user(org.alice).post(REQUESTS, body, format="json")
>       assert response.status_code == 400
E       assert 201 == 400
FAILED tests/test_permissions.py::test_bad_create_payloads_are_400[payload0]
```

**Cause:** the case labelled "no workflow" was `{"title": "no workflow"}`. The helper line added the real workflow id to every payload that lacked one, which is exactly the case it was meant to test. The API was right (201); the test was wrong.

**Fix:** each case now states the workflow explicitly (a `WF` placeholder for the real id, or no key at all), and the test asserts **which field** was rejected:

```python
assert set(response.data) == {bad_field}  # rejected for the RIGHT reason
```

**Lesson:** a test helper that "fills in the defaults" can erase the very input under test. And a 400 is not enough: check that it is the 400 you meant.

---

### BUG-02: `TransactionManagementError` after the lock refused a change

**Found:** first run of the lock tests.

**Real output (3 of the 6 cases):**

```
        with pytest.raises(WorkflowLockedError):
E           django.db.transaction.TransactionManagementError: An error occurred in the current transaction. You can't execute queries until the end of the 'atomic' block.
FAILED tests/test_workflow_models.py::test_locked_workflow_refuses_structural_changes[delete transition]
FAILED ...[queryset delete]
FAILED ...[clear roles]
FAILED ...[reverse add role]
```

**Cause:** the lock **worked**, since `WorkflowLockedError` was raised. The failure came from the next line, which queried the database. Django runs `delete()` and many-to-many changes inside its **own** `transaction.atomic()` block, and the signal fires **inside** it. An exception there marks the surrounding transaction (here, the test's) as broken, and every later query is refused. `pre_save` fires **before** Django opens its block, which is why the "save state" and "add state" cases passed.

**Fix:** the test wraps the refused change in its own savepoint:

```python
with pytest.raises(WorkflowLockedError), transaction.atomic():
    edit(locked_workflow)
assert workflow_problems(locked_workflow) == []   # now allowed: nothing changed
```

**Why it matters beyond tests:** any production code that catches `WorkflowLockedError` inside a larger `atomic()` block (or with `ATOMIC_REQUESTS = True`) and then carries on will hit the same error. Catch it in its own savepoint, or let it propagate.

---

### BUG-03: Refactor regression: `AttributeError` turned errors into 500s

**Found:** running the transition tests right after shortening the error classes, before touching the views.

**Real output:**

```
E           AttributeError: 'RoleNotPermitted' object has no attribute 'message'
workflows/views.py:133: AttributeError
FAILED tests/test_transitions.py::test_skipping_a_step_is_400_not_403 - Attri...
FAILED tests/test_transitions.py::test_unknown_transition_name_is_400 - Attri...
5 failed, 38 passed, 1 skipped
```

**Cause:** the refactor removed the custom `__init__` that stored `self.message`, but the view still read `exc.message`. Every 400 and 403 from the engine would have become a 500.

**Fix:** the view now uses `str(exc)`, the standard way to read an exception's message. Full suite afterwards: 141 passed, 1 skipped, 2 xfailed, the same as the baseline.

**Lesson:** shorten one layer, run the tests, then the next layer. A refactor done in one go would have mixed this regression in with everything else.

---

### BUG-04: Second simultaneous approver crashed with `DoesNotExist` (PostgreSQL only)

**Severity:** high. In production, the second of two managers clicking "approve" at the same moment would get a **500** instead of a clean "already approved" 400.

**Found:** running the whole suite against a throwaway local PostgreSQL 16 (Week 4 step 8). On SQLite the test is skipped, because SQLite ignores row locks. The baseline code and the refactored code both had this bug.

**Real output:**

```
>       assert sorted(results) == ["invalid", "ok"]
E       AssertionError: assert ['ok'] == ['invalid', 'ok']
  PytestUnhandledThreadExceptionWarning: Exception in thread Thread-1 (approve)
  workflows.models.Request.DoesNotExist: Request matching query does not exist.
1 failed, 142 passed, 2 xfailed in 5.08s
```

**First suspicion, ruled out:** that the module-level `pytestmark = pytest.mark.django_db` overrode the test's `django_db(transaction=True)`, so the threads could not see uncommitted data. A minimal check showed the function-level marker wins (`closest django_db marker kwargs: {'transaction': True} | in_atomic_block = False`), and a thread **could** see the row. So the data was visible; one thread was losing it.

**Cause:** the locked query was

```python
Request.objects.select_for_update().select_related("current_state").get(pk=request.pk)
```

which is `SELECT ... FROM request JOIN state ... FOR UPDATE`. dave's transaction waits for bob's lock. When bob commits, PostgreSQL (in its default *read committed* mode) re-checks dave's query conditions against the **updated** request row, but against the state row as it first read it. The request now points at APPROVED while the joined row is still PENDING, so the join condition fails, the row drops out of the result, and `.get()` raises `DoesNotExist`.

**Fix:** lock the request row on its own, then read its state in a second query:

```python
request = Request.objects.select_for_update().get(pk=request.pk)
state = request.current_state
```

A comment in `perform_transition` explains why the "obvious" `select_related` must not come back.

**Evidence:**

```
with fix, 5 runs:      1 passed (x5)
lock removed, 5 runs:  AssertionError: assert ['ok', 'ok'] == ['invalid', 'ok']   (x5)
full suite on PostgreSQL after fix: 143 passed, 2 xfailed
```

The second line proves the lock is **necessary**: without it, both managers approve, every time.

**Lessons:**

1. `select_for_update()` combined with `select_related()` is a trap on PostgreSQL whenever the update changes a joined key.
2. A test that is skipped on your database is a test you are not running. This one was correct, but the code it guards was not. That is the Week 2 review's warning about SQLite, now with a concrete bug attached.

---

## B. Code-review findings (from the refactor step)

### REVIEW-01: Silent default could hide every action from every user

**Found:** reading the code. **No failing run.**

`RequestSerializer.get_available_transitions` read `self.context.get("user_roles", set())`. If anyone serialized a request **without** passing the caller's roles (a new endpoint, a shell script, a test), every user would silently see `available_transitions: []`, and no error would point at the cause.

**Fix:** `self.context["user_roles"]`. A missing key is now a loud `KeyError` during development, not a quiet wrong answer in production. The same method now also applies the engine's to-state check, so it can never offer an action the engine would refuse.

### REVIEW-02: Lock checked 21 times per admin page

**Found:** reading the code, then measuring.

```
before: change page queries: 66, lock checks: 21
after:  change page queries: 46, lock checks: 1
```

**Cause:** each inline permission method (`has_add`, `has_change`, `has_delete`, for 2 inlines, called several times while rendering) ran its own `EXISTS` query.

**Fix:** the result is cached on the **workflow object**, which Django builds fresh for each HTTP request, never on the `ModelAdmin` (`self`), which is shared by every request in the process (Week 3 TRAP-03).

### REVIEW-03: Field limits written twice

**Found:** reading the code.

`RequestCreateSerializer` re-declared `title` (200 characters) and `amount` (14 digits, 2 decimals, `>= 0`), copying the model. Two copies drift. It is now a `ModelSerializer`, so the limits come from `Request`. Only `workflow` (active workflows only) and `data` (must be a JSON object) are declared, because they add rules the model does not have.

### LINT-01: ruff findings

`ruff check --select F,E,W,B,UP,DJ,SIM,I` before the cleanup:

```
workflows/views.py:114:13: B904 Within an `except` clause, raise exceptions with `raise ... from err` ...
workflows/serializers.py:61:13: B904 ...
workflows/services.py:210:9: B904 ...
workflows/services.py:30:1: I001 [*] Import block is un-sorted or un-formatted
tests/test_permissions.py:74:111: E501 Line too long (111 > 110)
... (16 in total, 3 of them in generated migrations)
```

All the Week 4 findings were fixed. The two B904 findings in Week 3 code (`serializers.py`, `services.py`) were fixed too, since they sat in files edited this week. `raise ... from exc` keeps the original error in the traceback. Three long lines in Week 3 tests and scripts were left alone (out of this week's scope).

---

## C. Environment notes (not project bugs)

### ENV-01: No Docker; one cleanup command blocked

- `docker info` → `failed to connect to the docker API at unix:///var/run/docker.sock`. The PostgreSQL check used the PostgreSQL 16 binaries already installed in the build environment instead: `initdb` plus `pg_ctl` on port 54329, a separate virtual environment with `psycopg`, and a settings file outside the project. **The delivered project is unchanged; it still uses SQLite until Week 10.**
- A command that combined `rm -rf` of a scratch folder with starting PostgreSQL as another user was **blocked by a safety check** in my environment. Nothing was deleted. I started PostgreSQL in a new, empty folder instead (`/tmp/pgfg`), so no removal was needed.

---

## D. Latent issues (open)

Full reasoning is in `week04_walkthrough.md`, "Where this design will fail".

| ID | Issue | Fix by |
|---|---|---|
| LATENT-01 | Managers can act on other teams' requests and on their own (strict-xfail tests in place) | Week 5 |
| LATENT-02 | Visibility hard-codes MANAGER/FINANCE/ADMIN; a new approver role needs a code change | Week 5, when visibility is rewritten |
| LATENT-03 | `comment` is accepted and discarded | Week 5 (`RequestHistory`) |
| LATENT-04 | `QuerySet.update()` and raw SQL bypass the workflow lock | Week 10: database trigger on PostgreSQL |
| LATENT-05 | Conditional workflows can be created but their requests stop with 501 | Week 9, or reject conditions in the validator until then |
| LATENT-06 | The race test is skipped on SQLite, so any SQLite-only CI never runs it | Week 10 (or earlier PostgreSQL) |

### Carried over

| From | Item | Status |
|---|---|---|
| Week 2 LATENT-02 | Self-approval | Still open, now has a strict-xfail test |
| Week 2 review 7 | Slow PBKDF2 in tests | **Closed**: fast test hasher, suite 17.6 s → about 3 s |
| Week 2 review 9 | Role checks causing N+1 | **Closed for `/api/requests/`**: roles read once per request, list takes 4 queries flat |
| Week 3 LATENT-02 | Engine trusting `Transition.workflow` | **Closed**: candidates filtered on both ends' workflow |
| Week 3 LATENT-03 | `Request` name | **Kept** (strict report rule); hazard handled by naming convention |
| Week 3 LATENT-05 | Who may create is not data-driven | **Closed**: `creator_roles()` |
