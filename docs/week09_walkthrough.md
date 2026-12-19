# FlowGuard Week 9 walkthrough: expense workflow with amount-based routing to finance

**Done when (from the plan):** two workflows run without changes to the engine code.

**Status: done and verified.** The engine learned one general thing this week, how to choose between transitions by their conditions. The expense workflow itself is pure data: it is POSTed to `/api/workflows/` as JSON in a test and runs end to end, and `seed_demo` creates it from a dict. No line of engine code mentions expenses, finance or 50,000.

**First step, as you asked:** a role that any transition allows can no longer be deleted (Week 8 FIND-01).

**Test results on the final, refactored code:**

| Run | Week 8 suite | Week 9 suite |
|---|---|---|
| SQLite (project default) | 249 passed, 3 skipped | **293 passed, 3 skipped** |
| PostgreSQL 16 (sandbox check, not a project change) | 252 passed | **296 passed** |
| Live server on PostgreSQL, `seed_demo` data, real logins | | report 3.4 end to end, chain verified |
| Deliberate breakages caught (`scripts/mutation_check.py`) | 44 of 44 | **50 of 50** |
| Branch coverage (`pytest --cov`) | 97% | **97%** (SQLite 25 lines missed, PostgreSQL 23) |

Every output quoted below was captured during the real build on 13 Dec 2026.

---

## Contents

1. Decisions taken this week (and how to reverse them)
2. Files added and changed
3. Step 1: a role in use cannot be deleted
4. Step 2: conditions, and how one is evaluated
5. Step 3: the engine picks a route, then judges the user
6. Step 4: the action list asks the engine
7. Step 5: the expense workflow is data
8. Step 6: a new request must carry what its routes read
9. Step 7: definitions that would strand a request are refused
10. Step 8: tests
11. Step 9: baseline, live run, code review, re-test
12. Traceability, how to verify, questions
13. Where this design will fail

---

## 1. Decisions taken this week (and how to reverse them)

| # | Decision | Why | To reverse |
|---|---|---|---|
| 1 | Deleting a role that any transition allows is refused (`ProtectedError`), in code and in the admin | Your go-ahead via the coordinator; Week 8 FIND-01 | Delete `guard_role_in_use` in `workflows/signals.py` and `get_deleted_objects` in `accounts/admin.py` |
| 2 | The **route** is chosen before the role check (report 4.3 checks roles first) | Otherwise a wrong-role user gets "no condition matched" (400) instead of "role not permitted" (403) in a workflow where routes need different roles | Move the role check in `choose_transition()` above the route lines |
| 3 | Two routes that both fit: 409 `workflow_misconfigured`, never "take the first" (report 4.3 says "first candidate") | "First" depends on row ids, which nobody sees in the admin. Valid definitions can no longer produce two matches (decision 5), so this only fires on rows written around validation | `routes[0]` without the length check |
| 4 | Creating a request is refused if it lacks a field its workflow's conditions read (an expense without an amount) | Otherwise it is submitted and then stalls at the manager, where no route fits it | Remove the `input_errors` call in `create_request()` |
| 5 | Twin transitions (same name, same source state) must give every value exactly one route, checked when the workflow is defined | `amount < 50000` / `amount > 50000` leaves exactly 50,000 stuck; `<=` / `>=` gives it two routes | Remove the `route_errors` branch in `validate_definition()` |
| 6 | `evaluate_condition()` lives in `workflows/conditions.py`, next to the validation of the same JSON; report 5.2 puts it in `services.py` | One module owns the condition format; `services.py` imports it | Move the evaluation functions |
| 7 | A missing value, or one of the wrong type, meets **no** condition, not even `!=` | Fail closed: a request without an amount must never slip through a route meant for other amounts | Change `_holds()` |

In `PROJECT_STATE.md` these are deviations 21 to 26 (decision 1 is number 26).

---

## 2. Files added and changed

**Added:** `docs/week09_walkthrough.md`, `docs/week09_bugs.md`. No new Python module, no migration, no new route.

**Changed (application):**

```
workflows/conditions.py      evaluate_condition(), input_errors(), route_errors(), field_type_errors();
                             condition_errors() also refuses NaN, and text values on amount
workflows/services.py        choose_transition() + may_take(): one decision for engine and action list;
                             perform_transition() uses it; NoConditionMatched (400) replaces the Week 4
                             ConditionsNotSupported (501); create_request() checks input_errors();
                             validate_definition() checks routes; transitions_allowing()
workflows/serializers.py     available_transitions asks services.may_take()
workflows/permissions.py     may_act() removed (no caller left)
workflows/signals.py         guard_role_in_use: refuse deleting a role that transitions allow
workflows/definitions.py     EXPENSE_APPROVAL, FINANCE_LIMIT; BUILT_IN has both workflows
accounts/admin.py            RoleAdmin.get_deleted_objects lists those transitions as protected
accounts/management/commands/seed_demo.py   docstring (it already creates everything in BUILT_IN)
```

**Changed (tests and tools):**

```
tests/conftest.py                  expense_workflow fixture
tests/test_permissions.py          ACTION_TABLE keyed by (workflow, creator, state): 8 -> 18 situations;
                                   a success cell is now the state reached, not just 200
tests/test_transitions.py          role deletion refused; expense lifecycle on a workflow POSTed as JSON;
                                   TC09/TC10 at the limit through the database; no amount; no route; route
                                   before role (23 -> 28)
tests/test_workflow_definition.py  both built-ins valid; route gaps, overlaps, mixed types; evaluation and
                                   input tables (28 -> 56)
tests/test_workflow_admin.py       the admin's "cannot delete" page for a role in use (8 -> 9)
tests/test_workflow_models.py      seed_demo creates both workflows (renamed, same count)
scripts/mutation_check.py          44 -> 50 mutants: engine anchors moved, C1-C8 and R1-R2 added, P13-P16 retired
docs/PROJECT_STATE.md              Week 9 section; snapshot and deviations refreshed
```

---

## 3. Step 1: a role in use cannot be deleted

**The problem (Week 8 FIND-01).** `Transition.allowed_roles` is a many-to-many field. When a `Role` is deleted, Django first deletes its rows in the hidden link table, without any signal. So deleting MANAGER silently left "approve" with no role. A pending leave could never be approved, and re-creating MANAGER did not help: the new row has a new id, and the transitions pointed at the old one.

**The fix, in `workflows/signals.py`:**

```python
@receiver(pre_delete, sender=Role)
def guard_role_in_use(sender, instance, **kwargs):
    if used := transitions_allowing([instance]):
        workflows = ", ".join(sorted({t.workflow.name for t in used}))
        raise ProtectedError(
            f"Cannot delete role {instance.name}: {len(used)} transition(s) in {workflows} allow it. "
            "Remove it from those transitions first (a workflow in use keeps its roles).",
            used,
        )
```

Why each piece:

* `pre_delete` runs **before** Django touches any row, for `role.delete()` and for `Role.objects.filter(...).delete()` (a queryset delete sends the signal once per object).
* `ProtectedError` is the exception Django itself raises for an `on_delete=PROTECT` foreign key, so any code that already handles "this cannot be deleted" handles this too.
* `transitions_allowing(roles)` (in `services.py`) is one query: transitions whose `allowed_roles` include any of the roles, with their workflow and states joined, `distinct()` because one transition can allow several of the roles being deleted.

**Why not a real `on_delete=PROTECT`?** That needs an explicit "through" model for the many-to-many field. Django's admin then refuses to show that field in a form at all (admin check E013), and the transition inline, where admins tick allowed roles, would lose its role checkboxes.

**The admin, in `accounts/admin.py`.** Without help, the admin's delete page would call `delete()`, hit the exception and show a server error. Django builds its "are you sure?" page from `get_deleted_objects()`, which returns a list of **protected** objects; if that list is not empty, Django shows "Deleting the role would require deleting the following protected related objects" and deletes nothing. `RoleAdmin.get_deleted_objects` adds the transitions to that list. It serves both the single delete page and the bulk "Delete selected roles" action.

**What is still allowed.** Deleting a role that no transition allows (FINANCE, on a database with only the leave workflow) works as before and is audited as `role.deleted` with the users who lost it. A role held by users but used by no transition is an organisational change, not a broken workflow.

**Raw SQL.** The database refuses it on its own, because the link table has a foreign key to the role. Checked by hand on both databases:

```
sqlite refused: FOREIGN KEY constraint failed
postgresql refused: update or delete on table "accounts_role" violates foreign key constraint "workflows_transition_role_id_08734bf6_fk_acco...
```

**A consequence to know.** A workflow that requests use is locked (Week 4), so its roles cannot be removed from its transitions, and the workflow cannot be deleted while requests point at it. So a role used by a workflow in use is permanent. That is intended: history and the audit trail name it.

---

## 4. Step 2: conditions, and how one is evaluated

A condition is JSON on `Transition.condition` (report 4.2):

```json
{"field": "amount", "op": ">", "value": 50000}
```

`field` is `amount` (the `Request.amount` column) or `data.<key>` (a key inside `Request.data`). `op` is one of `== != > >= < <=`. `value` is a number, or text compared with `==` / `!=` only.

`workflows/conditions.py` now has four layers, from small to large:

| Function | Question it answers |
|---|---|
| `_read(field, request)` | What is the request's value for this field? `None` if it has none. |
| `_number(value)` | Is it a real number? Returns an exact `Decimal`, or `None` for text, `True`/`False`, NaN. |
| `_operands(condition, value)` | Can this value be compared with this condition's value? Returns the pair, or `None`. |
| `_holds(condition, value)` | Does the comparison come out true? |

and the public function the engine calls:

```python
def evaluate_condition(condition, request) -> bool:
    if condition is None:
        return True
    return not condition_errors(condition) and _holds(condition, _read(condition["field"], request))
```

Rules worth knowing, each one a row in `test_evaluate_condition`:

* **Exact decimals.** Both sides become `Decimal`, so `50000 == 50000.00`. Floats go through `str()` first: `Decimal(0.1)` is `0.1000000000000000055511151231257827...`, `Decimal(str(0.1))` is `0.1`.
* **Strict types.** `"5"` is not `5`, and `true` is not `1` (in Python, `bool` is a subclass of `int`, so `True > 0` is true; `_number` rejects it explicitly).
* **Missing means no.** A request without an amount meets neither `amount <= 50000` nor `amount > 50000`, and not `amount != 0` either. This is "fail closed": no route rather than the wrong route.
* **A broken condition means no.** If someone writes `{"op": "=>"}` straight into the database, `condition_errors` finds it and the condition is simply false.

`condition_errors()` (Week 3, the validator) also refuses two more things this week: `NaN` (the admin's JSON field accepts it, Python's `json` allows it) and text values on `amount` (`amount == "high"` could never hold).

---

## 5. Step 3: the engine picks a route, then judges the user

All decisions now live in one function in `services.py`, `choose_transition()`. `perform_transition()` locks the row, fetches the transitions leaving the current state, asks `choose_transition()`, then writes exactly what it wrote before (new state, history row, audit entry).

```python
candidates = [t for t in outgoing
              if t.name == name and t.workflow_id == request.workflow_id == t.to_state.workflow_id]
if not candidates:                     -> 400 invalid_transition
routes = [t for t in candidates if evaluate_condition(t.condition, request)]
if not routes:                         -> 400 no_condition_matched (lists the conditions)
if len(routes) > 1:                    -> 409 workflow_misconfigured
transition = routes[0]
allowed = effective_roles(request, roles of transition)    # a manager's own request -> ADMIN
acting = allowed & user_roles
if not acting:                         -> 403 role_not_permitted
if reason := refusal(user, request, acting):  -> 403 not_permitted_on_request
return transition, acting
```

**Walk through report 3.4.** alice's NPR 85,000 claim is in PENDING_MANAGER. bob asks for `approve`.

1. Candidates: the two `approve` transitions leaving PENDING_MANAGER (to APPROVED and to PENDING_FINANCE).
2. Routes: `85000 <= 50000` is false, `85000 > 50000` is true. One route: to PENDING_FINANCE.
3. Its roles: MANAGER. alice does not hold MANAGER, so no escalation. bob holds MANAGER: acting roles {MANAGER}.
4. Object check: not a draft, not his own, MANAGER reaches his own team, alice is in his team. Allowed.

**Why the route comes first (decision 2).** Report 4.3 checks the user's roles against all candidates, then picks the first route whose condition holds. Imagine a workflow where large amounts need ADMIN to pass on. With the report's order, bob holds a role of *some* candidate (MANAGER, on the small-amount route), passes the role check, then no condition matches for him and he gets 400 "no condition matched". The real answer is 403 "this needs ADMIN". The request's own data decides the route; the user is judged on that route only. `test_the_route_is_chosen_before_the_role_check` pins this with exactly that workflow.

**Simpler than Week 8.** The Week 8 engine kept four dictionaries (roles per candidate, acting roles per candidate, refusal per candidate, permitted list) because several candidates could each be valid for different users. With the route chosen first there is exactly one transition to judge, so those became three lines.

**The error message is the same on both databases.** It lists the conditions with `json.dumps(..., sort_keys=True)`, because PostgreSQL's `jsonb` does not keep the order of keys (week09_bugs BUG-01).

---

## 6. Step 4: the action list asks the engine

`available_transitions` (the list of actions a caller may take, report 5.4) used to re-implement the engine's rules in `serializers.py`. Two copies of security rules drift apart, which is why Week 8 needed five separate breakages (P12 to P16) just to guard the copy. Now:

```python
outgoing = obj.current_state.outgoing.all()        # prefetched by the view: no query per row
names = {t.name for t in outgoing}
return sorted(name for name in names if services.may_take(obj, name, user, roles, outgoing))
```

`may_take()` calls `choose_transition()` and returns `False` on any `TransitionError`. So the list offers an action **if and only if** the engine would accept it, including routing: on alice's 85,000 claim, frank (FINANCE) is offered nothing at PENDING_MANAGER and `approve`/`reject` at PENDING_FINANCE. The query-count tests still pass unchanged (5 queries for a list of any length, 6 for history).

---

## 7. Step 5: the expense workflow is data

`workflows/definitions.py`, report 3.4 and 4.3:

```
DRAFT --submit--> PENDING_MANAGER --approve [amount <= 50,000]--> APPROVED
                     |       |
                     |       +--approve [amount > 50,000]--> PENDING_FINANCE --approve--> APPROVED
                     |                                             |
                     +--reject--> REJECTED <--------reject---------+
```

| Transition | From | To | Role | Condition |
|---|---|---|---|---|
| submit | DRAFT | PENDING_MANAGER | EMPLOYEE | |
| approve | PENDING_MANAGER | APPROVED | MANAGER | amount <= 50000 |
| approve | PENDING_MANAGER | PENDING_FINANCE | MANAGER | amount > 50000 |
| reject | PENDING_MANAGER | REJECTED | MANAGER | |
| approve | PENDING_FINANCE | APPROVED | FINANCE | |
| reject | PENDING_FINANCE | REJECTED | FINANCE | |

`FINANCE_LIMIT = 50000` is a constant only so the description and both conditions agree. In the database the limit is just the number inside two conditions. **To change the limit:** in the admin, "Copy as new workflow" on Expense approval, edit the two conditions on the copy, activate it, deactivate the old one. Claims already in flight keep the old limit (the Week 4 lock). No code change, which is FR7's "configured amount" and NFR6.

`seed_demo` loops over `BUILT_IN`, so adding the dict there was enough:

```
seed_demo: created 4 roles, 3 teams, 6 users, 2 workflows (existing rows left in place).
```

How the existing rules apply to expenses, without any new code:

* **A manager's own claim** (bob): the MANAGER step escalates to ADMIN (Week 6), and the FINANCE step stays with FINANCE, because bob does not hold FINANCE.
* **A finance officer's own claim** (frank): his manager approves it; at PENDING_FINANCE he holds FINANCE but "nobody reviews their own request" (Week 5) refuses him. Another FINANCE holder must do it.
* **FINANCE reaches every team** (`ROLE_SCOPE`, Week 5), as report 3.1 says: "escalated requests from any team".

---

## 8. Step 6: a new request must carry what its routes read

`create_request()` now ends its checks with:

```python
missing = input_errors([t["condition"] for t in defn["transitions"]], request)
if missing:
    raise RequestCreationError(missing)
```

`input_errors()` looks at every condition of the workflow and asks `_operands()` whether this request's value could be compared with it. For the expense workflow that means: an amount, as a number. Over the API:

```
POST /api/requests/ {"workflow": 2, "title": "Taxi"}
400 {"detail": ["amount is required, as a number: this workflow routes on it."]}
```

The leave workflow has no conditions, so nothing changes for leave. The rule is derived from data: a workflow that routes on `data.days` would require `days`, as a number, with no code change.

Requests cannot be edited after creation (no PUT/PATCH, Week 4), so checking once at creation is enough. The engine still fails closed if a value is removed by a raw database write.

---

## 9. Step 7: definitions that would strand a request are refused

Two checks join `validate_definition()`, which the API, the admin's "Definition problems" box, `seed_demo` and request creation all use.

**Every value needs exactly one route (`route_errors`).** For twins (transitions with one name leaving one state) whose conditions all read the same field, the function probes: every boundary value, the midpoint between two boundaries, and one step beyond each end. Between two boundaries no condition can change its answer, so these few probes cover every possible value. Real output from this week:

```
Transitions named 'approve' leaving PENDING: amount = 50000 fits none of them; every value needs exactly one route.
Transitions named 'approve' leaving PENDING: amount = 50000 fits 2 of them; every value needs exactly one route.
Transitions named 'approve' leaving PENDING: data.type = any other text fits none of them; every value needs exactly one route.
```

The first is `<` / `>` (an off-by-one at the limit), the second `<=` / `>=`, the third `== "sick"` / `== "annual"` (any other type of leave has no route). Negative probes are skipped for `amount`, which cannot be negative, so `amount == 0` / `amount > 0` is accepted.

**A field is either text or a number (`field_type_errors`).** If one condition compares `data.type` with `"sick"` and another with `3`, no request could ever satisfy both at creation.

Not checked statically: twins reading **different** fields (say `amount > 1000` and `data.urgent == "yes"`). Those can overlap, and the engine refuses at run time with 409 (decision 3).

---

## 10. Step 8: tests

**The action table (test_permissions.py) now covers both workflows.** Each key is (workflow and amount, creator, state); each cell is what an action returns for one caller. A success cell is now the **state reached**, so the table itself says that bob's approve sends a 12,000 claim to APPROVED (TC09) and an 85,000 claim to PENDING_FINANCE (TC10):

```python
    ("expense 85,000", "alice", "PENDING_MANAGER"): {
        "alice": (BAD,       ROLE,     ROLE),
        "bob":   (BAD,  PENDING_FINANCE, REJECTED),  # TC10: above the limit
        "frank": (BAD,       ROLE,     ROLE),
        "fiona": (BAD,       OBJECT,   OBJECT),
        "admin": (BAD,       ROLE,     ROLE),
    },
```

18 situations x 8 people x 3 actions = 432 checked outcomes, plus the action list for each person in each situation. `request_in()` builds each situation by walking the request forward with `REVIEWERS` (who moves whose request on from which state), so the amount decides the path, exactly as in production.

**Other new tests:**

| Test | What it proves |
|---|---|
| `test_a_role_that_a_transition_allows_cannot_be_deleted` | `delete()` and queryset delete both refused, nothing written to the audit trail, the pending leave still approvable, an unused role still deletable |
| `test_admin_refuses_to_delete_a_role_in_use_and_names_its_transitions` | single delete page and bulk action show the protected transitions; an unused role is deleted (302) |
| `test_expense_lifecycle_on_a_workflow_posted_as_json` | the "done when": the expense workflow POSTed as plain JSON, then report 3.4 end to end, history and chain verified |
| `test_tc09_tc10_the_limit_survives_the_database` | 50,000.00 goes to APPROVED, 50,000.01 to PENDING_FINANCE, through the API and the database (SQLite stores decimals as floating point) |
| `test_an_expense_without_an_amount_is_refused_at_creation` | 400 with the reason, nothing created |
| `test_an_action_whose_conditions_the_request_misses_is_400` | report 4.3's "no condition matched", and the action list offers reject only |
| `test_the_route_is_chosen_before_the_role_check` | decision 2 |
| `test_evaluate_condition` (15 cases), `test_a_new_request_must_carry_what_its_routes_read` (3), route and type cases in the definition table (4 + 2) | the condition rules of steps 2, 6 and 7 |

**Removed:** `test_conditional_transitions_wait_for_day_8` (the 501 it pinned is gone) and `test_known_gap_deleting_a_role_in_use_strands_its_requests` (replaced by the refusal test).

---

## 11. Step 9: baseline, live run, code review, re-test

**Baseline (Week 8 code, before any change):** SQLite 249 passed, 3 skipped; PostgreSQL 252 passed.

**After the build:** SQLite 293 passed, 3 skipped; PostgreSQL 295 passed, **1 failed** (BUG-01: the error message's key order on PostgreSQL), then 296 passed after the fix. `makemigrations --check`: no changes. ruff: clean except 6 long lines in the Week 3/4 smoke scripts, left untouched.

**Live run** on a fresh PostgreSQL database (`migrate`, `seed_demo`, `runserver`, real JWT logins, a throwaway script not shipped):

```
workflows: ['Expense approval', 'Leave approval']
85,000: [(201, 'DRAFT', None), ('alice', 'submit', 200, 'PENDING_MANAGER'), ('bob', 'approve', 200, 'PENDING_FINANCE'),
         ('bob', 'approve', 403, 'role_not_permitted'), ('frank', 'approve', 200, 'APPROVED')]
50,000: [(201, 'DRAFT', None), ('alice', 'submit', 200, 'PENDING_MANAGER'), ('frank', 'approve', 403, 'role_not_permitted'),
         ('bob', 'approve', 200, 'APPROVED')]
no amount: [(400, None, ['amount is required, as a number: this workflow routes on it.'])]
verify: 200 True 28
frank's claim offers: {'alice': '404', 'bob': '404', 'frank': [], 'admin': []}
```

`scripts/smoke_week6.py` against the same server: "All checks passed." The last line is a finding, not a bug in the code: in the demo data **nobody** can move frank's claim (week09_bugs FIND-01).

**Code review.** This week's application code, 8 files, non-blank lines: Week 8 897, after the build 1,113, after the review 1,118 (+3 of them a function list in the `services.py` docstring). What the review changed:

1. `validate_definition()` ran `condition_errors()` twice on every condition (once for messages, once to collect the valid ones). Now once.
2. The action list called the engine once per **transition**, so twice for "approve" on an expense. Now once per action name.
3. Five over-long lines wrapped; `zip(cuts, cuts[1:])` became `itertools.pairwise(cuts)`.

The real simplification happened in the build, and it is structural rather than a line count: the engine's per-candidate bookkeeping (4 dictionaries) became one route and three lines, and the action list's second copy of the permission rules (12 lines, guarded by 5 mutants) became one call into the engine (1 mutant). `may_act()` in `permissions.py` lost its last caller and was removed.

What was deliberately **not** shortened: `EXPENSE_APPROVAL` stays one dict per transition, because it is exactly the JSON an admin POSTs; and `refusal()` keeps its "no acting roles" guard, now unreachable from the engine, so a future direct caller fails closed (it is the one uncovered line in `permissions.py`).

**Re-test after the review:** SQLite 293 passed, 3 skipped (also in reverse file order); PostgreSQL 296 passed; the 3 PostgreSQL race tests 3 times in a row; coverage 97% on both. **Mutation check: 50 of 50 caught** in 2 min 46 s. New breakages include a claim at exactly 50,000 going to finance (C2: 9 tests fail and 21 cannot even set up, because the built-in expense definition itself becomes invalid), every condition holding (C1, 22 tests), `true` counting as 1 (C3), float noise (C4), a request without its routing field (C5), a gap between routes (C6), and a role in use being deletable (R1) or the admin offering to delete it (R2).

---

## 12. Traceability, how to verify, questions

| Report | Where |
|---|---|
| TC09 manager approves an expense at or below the limit: APPROVED | `ACTION_TABLE` ("expense 12,000", alice, PENDING_MANAGER), bob's cell; `test_tc09_tc10_the_limit_survives_the_database[TC09 at the limit]` |
| TC10 manager approves an expense above the limit: PENDING_FINANCE | `ACTION_TABLE` ("expense 85,000", alice, PENDING_MANAGER); `test_tc09_tc10...[TC10 one paisa above]`; `test_expense_lifecycle_on_a_workflow_posted_as_json` |
| FR7 expense above the configured amount passes finance after the manager | the rows above, plus ("expense 85,000", *, PENDING_FINANCE) |
| 3.4 example use case | `test_expense_lifecycle_on_a_workflow_posted_as_json`; live run |
| 4.3 "no condition matched" | `test_an_action_whose_conditions_the_request_misses_is_400` |
| NFR6 a new workflow needs no code change | the expense workflow POSTed as JSON |

### How to verify Week 9 yourself

PowerShell, from the `FlowGuard` folder, with the venv active. No new packages.

```powershell
python -m pytest                                   # expect: 293 passed, 3 skipped
python -m pytest tests\test_permissions.py -k expense -v   # the 10 expense situations
python scripts\mutation_check.py C2 R1             # the limit rule and the role guard (under a minute)
python manage.py seed_demo                         # on an existing database: "created ... 1 workflows"
```

Then, with `python manage.py runserver`, log in at `/admin/` as `admin`, open **Roles**, tick MANAGER and choose "Delete selected roles": the page lists the transitions that still allow it and deletes nothing. Under **Workflows > Expense approval**, the two "approve" rows from PENDING_MANAGER show the conditions. On a copy ("Copy as new workflow"), change `<=` to `<` in one of them and save: "Definition problems" now says that 50000 fits none of them.

### Check your understanding

1. Why can re-creating a deleted role never repair the transitions that allowed it?
2. Why does the guard raise `ProtectedError` rather than `ValidationError`, and why does the admin need `get_deleted_objects()` on top of it?
3. alice's claim of exactly 50,000.00 is approved by bob. Which route is taken, and which test fails if `<=` behaves like `<`?
4. Why does a request without an amount meet neither `amount <= 50000` nor `amount != 0`?
5. Why must `Decimal(str(0.1))` be used instead of `Decimal(0.1)`?
6. In a workflow where only ADMIN approves large amounts, what does bob get for approving one, with the report's order and with ours?
7. Why does `route_errors()` only need to test a handful of values to cover every possible amount?
8. Why did one test fail only on PostgreSQL?

---

## 13. Where this design will fail (tech-lead review)

1. **One person can pass both steps of the same claim** (FIND-02). fiona manages the Finance team and holds FINANCE, the "finance manager" of report 3.1. She approves frank's 85,000 claim as his manager, then again as finance. FR7 is met on paper ("passes finance after the manager"), but the second pair of eyes is the same pair. The action table pins it, marked KNOWN GAP. This is the most important open point of the day.
2. **The demo data cannot complete a finance officer's claim** (FIND-01). The Finance team has no manager, and frank is the only FINANCE holder, so his claims stall at PENDING_MANAGER forever, and above the limit they would stall again at PENDING_FINANCE. The live run shows nobody is offered an action. The engine is right; the demo organisation is incomplete.
3. **Renaming a built-in role breaks its meaning silently.** Transitions follow the role row, but `ROLE_SCOPE` and `ESCALATE_TO` are keyed by **name**. Rename MANAGER to MGR and managers keep their transitions but lose their team scope (fails closed: 404 and 403, requests stuck). Deletion is guarded now; renaming is not.
4. **Route coverage is proven only for twins on one field.** Twins on different fields can overlap or leave gaps; the engine then refuses at run time (409 or 400), after the request has already been submitted.
5. **Strict types will surprise API clients.** `{"days": "5"}` does not meet `data.days > 3`. Creation refuses it with a clear message, but a client that sends numbers as strings will see refusals it does not expect.
6. **The limit lives in two conditions, not in one setting.** Changing it means copying the workflow and editing both conditions consistently. `route_errors()` catches an inconsistent pair (a gap or an overlap), but not a consistent pair at the wrong value (`<= 5000` / `> 5000`).
7. **A refused role deletion briefly writes an audit entry.** The account-audit signal (Week 7) runs before the workflow guard, writes `role.deleted`, and is rolled back when the guard raises. Correct (one transaction), but it takes the chain lock for nothing.

### Harsh truth

The "done when" was easy to fake. The 501 placeholder plus one `if amount > 50000` in `perform_transition()` would have passed TC09 and TC10 in ten minutes, and the next workflow would have needed another `if`. What makes this week's claim true is that the expense workflow runs after being POSTed as plain JSON, and that the same function decides for the engine and for the action list. But the risk that matters in an approval system is not routing, it is **who** approves. This week's routing is correct, and it still lets one person approve a large claim twice (FIND-02). A correct engine does not make a correct control.

### Decisions for you

1. **Segregation of duties between the two approval steps (FIND-02).** Recommended: in `refusal()`, refuse a user who has already moved the same request past the draft stage ("nobody reviews the same request twice"). It is general, about 3 lines, and blocks fiona's double approval. Cost: a future workflow that sends a request back for changes could not be reviewed again by the same manager.
2. **Complete the demo organisation (FIND-01).** Recommended: add a Finance-team manager to `seed_demo` (fiona, MANAGER + FINANCE, as in the tests) and a second FINANCE holder, so every demo user's claim can be completed. Changes the seed's user count from 6.
3. **Freeze the names of the four built-in roles** (point 3). Recommended: refuse renaming EMPLOYEE, MANAGER, FINANCE and ADMIN, the same way deletion is refused.
4. Unchanged from Week 8: external anchor for `last_hash` (Week 11), keyed hash (HMAC), request reconciliation (Week 12), one run of a mechanical mutation tool (Week 12).

---

## What Week 10 builds on

Week 10 in the plan (the SDLC report's Day 9): PostgreSQL, API documentation, filtering. Everything ran on PostgreSQL 16 this week in the sandbox (296 passed, including the race tests that skip on SQLite). The route table in `test_permissions.py` will force an access rule onto any new route (Swagger UI, schema). Filtering `/api/requests/` must keep `visible_requests()` as the base queryset, or the 404 rules break.

Week 10 starts only when you say **continue for week 10**.
