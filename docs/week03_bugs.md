# FlowGuard Week 3 bug and error log

Every error, failure or surprise during Week 3, with the real output where one exists, the root cause and the fix. Nothing is invented. Items found by **reading the code** (no failing run) are labelled that way, and so are items **reproduced on purpose**.

## Summary

| ID | Type | Where | Status |
|---|---|---|---|
| BUG-01 | Test could pass for the wrong reason | `test_database_refuses_initial_and_final_state` | Fixed |
| BUG-02 | Untested error paths in a green suite | Serializer error conversion; workflow-name race | Tests added; confirmed by mutation |
| BUG-03 | Crash risk found in review | `validate_definition` on a state with no name | Fixed before first run |
| BUG-04 | Name shadowing after a rename | `validate_definition(defn, known_roles)` | Fixed |
| BUG-05 | N+1 queries | Admin workflow list | Fixed; regression test added |
| TRAP-01 | Reproduced on purpose (mutation M2) | Two initial states in the admin → 500 | Prevented by formset check |
| TRAP-02 | Reproduced on purpose (mutation M4) | Django `ValidationError` inside DRF → 500 | Prevented by conversion |
| TRAP-03 | Explained, **not** reproduced | Per-request state stored on a `ModelAdmin` | Avoided by design |
| NOTE-01 | Looks like an error, is not | Traceback printed for an expected 403 | No action |
| LATENT-01..05 | Design weaknesses | See the walkthrough's review section | Open, with target week |

**Honest note:** the first full run of the Week 3 suite was green (82 passed). As in Week 2, a suite that has never failed proves little. BUG-01 and BUG-02 were found by reviewing the tests **after** that green run, and both are cases where green did not mean what it seemed to mean.

---

## A. Bugs

### BUG-01: A constraint test that could pass for the wrong reason

**Found:** reviewing tests after the first green run.

**The original test:**

```python
def test_database_refuses_initial_and_final_state(leave_workflow):
    with pytest.raises(IntegrityError), transaction.atomic():
        State.objects.create(workflow=leave_workflow, name="BOTH", is_final=True, is_initial=False)
        State.objects.filter(name="BOTH").update(is_initial=True)
```

**The problem:** `leave_workflow` already has an initial state (DRAFT). Setting `BOTH` to initial breaks **two** rules at once: the check constraint (initial and final) and the partial unique index (a second initial state). `pytest.raises(IntegrityError)` is satisfied by either one, so the test cannot tell which rule actually works.

**What SQLite did** (verified by running the same statements in the shell):

```
IntegrityError: CHECK constraint failed: state_not_both_initial_and_final
```

So on SQLite it happened to test the right rule. Which constraint a database reports first is not guaranteed. On PostgreSQL (Week 10) the unique index could fire first, and the test would stay green even if the check constraint were deleted.

**Fix:**

```python
def test_database_refuses_initial_and_final_state(db):
    bare = Workflow.objects.create(name="Bare")   # no states, so no initial state yet
    with pytest.raises(IntegrityError, match="state_not_both_initial_and_final"), transaction.atomic():
        State.objects.create(workflow=bare, name="BOTH", is_initial=True, is_final=True)
```

Now only one rule can fail, and `match=` checks it by name. The constraint name appears in both SQLite's and PostgreSQL's error text.

**Lesson:** a negative test must break exactly one rule. If it breaks two, it proves neither.

---

### BUG-02: Two error-handling paths had no tests in a green suite

**Found:** reading `serializers.py` and `services.py` after the first green run (82 passed). There was **no failing run**. I did not run the mutations before adding the tests, so there is no "survived" output to show. What follows is what each path guards and what the mutation showed **after** the tests were added.

**Path 1: `WorkflowSerializer.create()` converting Django errors.** Without it, a `DefinitionError` raised by the service (for example, a name taken between validation and save) escapes the view. DRF does not handle Django's `ValidationError`, so the client gets a 500. Real output with the conversion disabled (mutation M4):

```
ERROR    django.request:log.py:293 Internal Server Error: /api/workflows/
FAILED tests/test_workflow_api.py::test_service_error_after_serializer_validation_is_400_not_500
```

**Path 2: `create_workflow()` catching `IntegrityError` on the name.** Two admins POST the same name at the same moment, both pass `exists()`, and the unique index rejects the second insert. Real output with the `except` disabled (mutation M5):

```
E       django.db.utils.IntegrityError: UNIQUE constraint failed: workflows_workflow.name
FAILED tests/test_workflow_models.py::test_lost_race_on_workflow_name_is_a_clean_error
```

**Fix:** two tests. One patches the serializer's `validate()` to let a duplicate through; the other makes `QuerySet.exists()` return `False` to simulate the race. Both mutations are now caught.

**Lesson:** error branches are the code most likely to be untested, because the happy path never reaches them. Ask, for every `except`: which test makes this line run?

---

### BUG-03: `KeyError` crash path in the validator

**Found:** reading the code before the first test run. **No failing run.**

**Problem:** the first version read state names as `s["name"]` when collecting initial and final states. A definition containing a state without `"name"` would raise `KeyError`. Through the API that becomes a 500, not a 400 explaining the problem.

**Reachability:** the API serializer requires `name`, so HTTP clients could not trigger it. `seed_demo`, the shell, or a future caller of `create_workflow()` could.

**Fix:** `s.get("name")` in those three places. A missing name then fails the `UPPER_SNAKE_CASE` check and is reported as a normal problem.

---

### BUG-04: Parameter shadowed a function after a rename

**Found:** in the `grep` output right after renaming `_known_roles()` to `known_roles()` with `sed`:

```
workflows/services.py:65:def validate_definition(defn: dict, known_roles: set[str]) -> list[str]:
workflows/services.py:166:def known_roles() -> set[str]:
```

**Problem:** inside `validate_definition`, the name `known_roles` now meant the **parameter** (a set), hiding the module function of the same name. Nothing failed yet, because the body only used the set. But the next person to call `known_roles()` inside that function would get `TypeError: 'set' object is not callable`, in code that looks correct.

**Fix:** renamed the parameter to `role_names`.

**Lesson:** a mechanical rename (sed, or find and replace) can create collisions the original names did not have. Grep the result.

---

### BUG-05: N+1 queries in the admin workflow list

**Found:** measuring the admin changelist on the live database, after all tests were green.

**Real output:**

```
workflows: 2 changelist queries: 15
workflows: 12 changelist queries: 65
```

That is 5 extra queries **per workflow row**.

**Cause:** a "Usable" yes/no column in `list_display` called `workflow_problems(obj)` for every row. Each call loads states, transitions and roles, lists all role names, and checks cross-workflow foreign keys.

**Fix:** removed the column from the list. Problems are still shown on each workflow's change page, where only one workflow is loaded. After the fix:

```
workflows: 2  changelist (status, queries): (200, 5)
workflows: 12 changelist (status, queries): (200, 5)
```

**Regression test:** `test_admin_workflow_list_query_count_is_constant`. Putting the column back in a throwaway copy made it fail with:

```
E       assert 35 == 10
FAILED tests/test_workflow_admin.py::test_admin_workflow_list_query_count_is_constant
```

**Lesson:** a "harmless" display column can be the most expensive line on the page. The API list got its query-count test on day one; the admin list did not, and that is exactly where the N+1 was.

---

## B. Traps prevented, and what they look like

### TRAP-01: Two initial states in the admin crash with a 500

**Reproduced on purpose** by removing `StateInlineFormSet.clean()` (mutation M2). Real output:

```
sqlite3.IntegrityError: UNIQUE constraint failed: workflows_state.workflow_id
django.db.utils.IntegrityError: UNIQUE constraint failed: workflows_state.workflow_id
FAILED tests/test_workflow_admin.py::test_two_initial_states_in_admin_is_a_form_error_not_a_crash
```

**Why:** the database index is the last line of defence, but Django's per-row validation only compares against rows **already saved**. Two new rows in the same form submission are invisible to each other until the second insert fails. The formset-level `clean()` counts across all rows first and shows `Exactly one state must be marked initial (found 2).` instead.

### TRAP-02: A Django `ValidationError` inside DRF becomes a 500

**Reproduced on purpose** (mutation M4); output in BUG-02. DRF's exception handler knows its own `rest_framework.exceptions.ValidationError`, not Django's `django.core.exceptions.ValidationError`. Any service that raises the Django one must be wrapped at the API boundary.

### TRAP-03: Storing per-request state on a `ModelAdmin`

**Not reproduced**; explained so you recognise it. The common snippet for "limit an inline's drop-down to the parent object" saves the parent in `get_form()` (`self.parent_obj = obj`) and reads it in `formfield_for_foreignkey()`. One `ModelAdmin` instance serves **every** request in the process, so under concurrent use admin A can see admin B's workflow states. FlowGuard instead narrows `formset.form.base_fields[...]` inside `get_formset()`, on a form class Django builds fresh for each call. Mutation M1 confirms the narrowing is tested.

---

## C. Looks like an error, is not

### NOTE-01: A traceback printed for an expected 403

During the live admin check, opening `/admin/workflows/request/add/` printed:

```
Forbidden (Permission denied): /admin/workflows/request/add/
Traceback (most recent call last):
  ...
django.core.exceptions.PermissionDenied
403 /admin/workflows/request/add/
```

That is the intended result: `RequestAdmin.has_add_permission()` returns `False`. Django's request logger records every `PermissionDenied` with its traceback. A 403 plus a traceback in the console is not a crash. A **500** would be.

---

## D. Latent issues (not failing this week)

Full reasoning is in `week03_walkthrough.md`, "Where this design will fail".

| ID | Issue | Fix by |
|---|---|---|
| LATENT-01 | Admin can edit or delete transitions of a workflow with requests in flight; those requests can be stranded or judged by new rules | Before Week 4: freeze structure once requests exist |
| LATENT-02 | `Transition.workflow` vs `from_state.workflow`, and request state vs request workflow, agree only by Python validation | Week 4: engine looks transitions up by `from_state`, never by `Transition.workflow` |
| LATENT-03 | Model named `Request` will sit next to DRF's `request` in every view | Decide before Week 4; renaming gets expensive after Week 6's audit log |
| LATENT-04 | Twin conditions cannot express an "else"; `amount = null` matches neither `<=` nor `>` | Week 9: allow one unconditional fallback and define null handling |
| LATENT-05 | Who may create a request is not data-driven yet | Week 4: derive from the initial state's transition roles |

### Still open from Week 2

LATENT-02 of Week 2 (self-approval) is unchanged and due in Week 5. Week 2 review item 3 (the three permission systems) is **closed**: the API now trusts only the ADMIN role, and a test proves `is_staff` alone gets 403.
