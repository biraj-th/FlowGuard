# FlowGuard Week 5 bug and error log

Every error, failure or surprise during Week 5, including the code review and refactor, with the real output, the cause and the fix. Nothing is invented. Items found by **reading the code** (no failing run) are labelled that way.

## Summary

| ID | Type | Found by | Status |
|---|---|---|---|
| EXPECTED-01 | Both Week 4 strict-xfail tests "failed" as XPASS | First test run (by design) | Markers removed |
| DESIGN-01 | First object rule would have made manager-started workflows unsubmittable | Reading my own code before the first run | Fixed before any run |
| BUG-01 | Test bug: `make_user` only knows the 4 built-in roles | First test run (failure) | Fixed in the test |
| **BUG-02** | **Week 4 race test broke on PostgreSQL only; SQLite reported all green** | **Suite run on PostgreSQL** | **Fixed; 5/5 runs pass** |
| REVIEW-01 | Engine re-derived the refusal reason with its own copy of the policy | Code review | Fixed: one function |
| REVIEW-02 | Comment and state-name lengths written twice | Code review | Fixed: one source each |
| REVIEW-03 | `{id, username}` built by hand twice | Code review | Fixed: `UserSummarySerializer` |
| REVIEW-04 | Redundant settings (`required=False` + `default`, `extra = 0`, `can_delete = False`) | Code review + probe | Removed |
| REVIEW-05 | `may_act` said "yes" to a user with no role on their own draft | Code review | Fixed |
| TEST-GAP-01 | A mutation of REVIEW-05's guard was not caught by any test | Mutation check M13 | Test added; now caught |
| TEST-WEAK-01 | Admin test only looked at row 0, so it could miss a blank row | Probe during review | Assertion tightened |
| LINT-01 | 7 long lines in `scripts/smoke_week5.py` | ruff | Fixed |
| ENV-01 | `rsync` missing; default Python is 3.13 | Build environment | Worked around; not a project bug |
| LATENT-01..09 | Design gaps | Review | Open, with target week |

The SQLite baseline was green on the second run. The most important finding (BUG-02) was invisible on SQLite, for the second week running.

---

## A. Expected failures

### EXPECTED-01: the two Week 4 strict-xfail tests turned into failures

**Found:** first full run after building the object-level rules. **This is the strict-xfail mechanism working, not a bug.**

**Real output:**

```
_________________ test_tc07_manager_from_another_team_gets_404 _________________
[XPASS(strict)] Week 5: managers act on their own team only (FR6, TC07)
___________________ test_manager_cannot_approve_own_request ____________________
[XPASS(strict)] Week 5: nobody approves their own request (Week 2 LATENT-02)
FAILED tests/test_permissions.py::test_tc07_manager_from_another_team_gets_404
FAILED tests/test_permissions.py::test_manager_cannot_approve_own_request - [...
2 failed, 142 passed, 1 skipped in 3.18s
```

**Why:** Week 4 marked both tests `xfail(strict=True)`. "Strict" means an unexpected pass is reported as a failure, so the marker cannot be forgotten once the gap is closed.

**Fix:** removed both markers. Both tests now pass as ordinary tests, and each was strengthened: TC07 also checks that dave's detail view is 404 and dave's list is empty; the self-approval test also checks the `not_permitted_on_request` code and that bob is offered no actions.

---

## B. Bugs

### DESIGN-01: my first object rule would have broken manager-started workflows

**Found:** reading my own code before the first test run. **No failing run**, because no existing test covered it.

**First version** (never run): each role had a scope, and a user could act on their own request only through an own-scoped role (EMPLOYEE). That gives the right answers for leave approval: alice (EMPLOYEE) submits alice's own draft, bob (MANAGER) cannot approve bob's own request.

**The problem:** Week 4 decision D3 lets a workflow be started by any role. In the "Hiring request" workflow from Week 4's tests, `submit` allows MANAGER only. Under the first rule, a manager could **create** a hiring request (Week 4 allows it) but never **submit** it, because MANAGER is team-scoped and team scope excludes your own requests. The request would sit in DRAFT forever. Week 4's test only checked that creation returns 201, so it would have stayed green.

**Fix:** the rule now depends on the request's **state**, not the role:

- While a request is in its workflow's initial state, only its creator moves it on.
- After that, the creator never acts on it again, and reviewers need a role whose scope reaches it.

This matches `creator_roles()` (roles on transitions leaving the initial state are the roles that start requests). A new test, `test_a_manager_started_workflow_can_still_be_submitted`, pins it, and mutation M4 proves the test would catch a regression.

**Cost of the fix:** an owner action **after** submission (for example "withdraw") cannot be expressed. The report's workflows have none. Recorded as LATENT-05.

---

### BUG-01: `make_user` cannot give a user a role that is not built in

**Found:** first run of the new tests.

**Real output:**

```
    def _make(username="alice", password=PASSWORD, team=None, role_names=(), **extra):
        user = User.objects.create_user(username=username, password=password, team=team, **extra)
>       user.roles.set([roles[name] for name in role_names])
E       KeyError: 'HR'
tests/conftest.py:51: KeyError
FAILED tests/test_permissions.py::test_a_new_approver_role_fails_closed - Key...
1 failed, 180 passed, 1 skipped in 4.01s
```

**Cause:** the test created a new `HR` role in the database, then asked `make_user` for it. `make_user` looks roles up in the `roles` fixture, a dict of the 4 built-in roles made before the test ran.

**Fix:** the test creates the user without roles and adds the HR role object directly. The fixture was left alone: it is shared by 180 other tests and is right for them.

---

### BUG-02: the Week 4 race test broke on PostgreSQL only

**Severity:** test bug, but it hid the only proof that the row lock works. SQLite reported **all green** while this test was broken.

**Found:** running the whole suite against a throwaway PostgreSQL 16 server (same method as Week 4). I suspected it while designing the team rule; the PostgreSQL run confirmed it.

**Real output:**

```
  PytestUnhandledThreadExceptionWarning: Exception in thread Thread-2 (approve)
    File "/home/user/work/fg/workflows/services.py", line 422, in perform_transition
      raise NotPermittedOnRequest(f"You cannot '{transition_name}' this request: {reason}.")
  workflows.services.NotPermittedOnRequest: You cannot 'approve' this request: this request is outside the reach of your role.
FAILED tests/test_transitions.py::test_two_managers_approving_at_once_only_one_wins
1 failed, 181 passed, 1 warning in 6.85s
```

**Cause:** the race test had bob (Engineering manager) and dave (Sales manager) approve alice's request at the same moment. Before Week 5 both were allowed, so one won and the other lost the race. After Week 5, dave is refused for being on the wrong team before the race matters, so the test no longer tests the lock at all. Its thread only caught `InvalidTransition`, so dave's `NotPermittedOnRequest` escaped as a thread error and the results list had one entry instead of two.

**Fix:** the second approver is now erin, a second Engineering manager created in the test. The test also checks that exactly one approval reached history:

```python
assert [h.transition.name for h in approval.history.all()] == ["submit", "approve"]
```

**Evidence:**

```
5 runs on PostgreSQL:              1 passed, 19 deselected   (x5)
full suite on PostgreSQL after:    182 passed in 6.26s
```

**Lesson:** Week 4's LATENT-06 again, with a second concrete case: a test that is skipped on your database is a test that can silently stop testing anything. The fix for good is Week 10 (PostgreSQL by default) or a CI job on PostgreSQL before then.

---

## C. Code-review findings (from the refactor step)

### REVIEW-01: the engine had its own copy of the policy, just to pick an error message

**Found:** reading the code.

The first engine version asked `may_act()` for yes or no, then re-derived **why not** with its own `if/else` (draft? own request? out of scope?). Two copies of the same three rules: the first time someone changed one copy, the error messages would start lying.

**Fix:** one function, `refusal()`, returns `None` (allowed) or the reason. The engine prints the reason; `may_act()` is a one-line wrapper (`refusal(...) is None`) for the serializer.

### REVIEW-02: length limits written twice

**Found:** reading the code. The same lesson as Week 4's REVIEW-03, caught in my own new code.

- `comment`: `max_length=1000` on the serializer **and** on `RequestHistory.comment`.
- state names: `max_length=50` on `State.name` **and** on `RequestHistory.from_state` and `to_state`, which copy state names.

They matched this week, so there was no live bug. If they drift on PostgreSQL, a longer value accepted by one side is refused by the column as a `DataError`, which is a 500.

**Fix:** `TransitionInputSerializer` is now a `ModelSerializer` over `RequestHistory`, so `comment`'s limits come from the model. `STATE_NAME_MAX_LENGTH = 50` is used by `State.name` and both history columns. `makemigrations --check` reports `No changes detected`, so the database schema is unchanged.

### REVIEW-03: `{id, username}` built by hand twice

`RequestSerializer.get_created_by` (Week 4) and `RequestHistorySerializer.get_actor` (Week 5) built the same dict. Replaced by `UserSummarySerializer` in `accounts/serializers.py`, next to the existing `TeamSummarySerializer`. The JSON is byte-for-byte the same.

### REVIEW-04: settings that did nothing

- `CharField(required=False, default="")`: a field with a default is already optional.
- Admin inline `extra = 0` and `can_delete = False`: Django already drops blank rows when adding is refused, and hides delete boxes when deleting is refused. Checked with a probe before removing them, not assumed:

```
['history-0-id', 'history-0-request', 'history-INITIAL_FORMS', 'history-MAX_NUM_FORMS',
 'history-MIN_NUM_FORMS', 'history-TOTAL_FORMS']
```

One row, hidden keys only, no blank rows.

### REVIEW-05: `may_act` said "yes" to someone with no role, on their own draft

**Found:** reading the code. **No failing run.**

`may_act(user, approval, set())` returned `True` when the user was the creator and the request was a draft, because the draft rule only asked "is it yours?". Both callers filtered out empty role sets first, so nothing was exposed. But a function named `may_act` that answers "yes" for a user with no role is a trap for the next caller.

**Fix:** `refusal()` checks for an empty role set first. That let the serializer drop its own `acting and ...` guard, so the guard is now load-bearing. See TEST-GAP-01.

### TEST-GAP-01: mutation M13 survived

**Found:** mutation check M13 (remove the empty-role guard).

```
MISSED  M13 empty acting roles allowed on own draft: 180 passed, 1 skipped in 4.24s
```

No test covered a creator who has **lost** the role their draft needs. With the guard removed, alice (all roles removed) would be offered `submit` on that draft, and the engine would then refuse it: the action list would promise something the server refuses.

**Fix:** `test_creator_who_lost_the_role_is_offered_nothing`. After it:

```
CAUGHT  M13 empty acting roles allowed on own draft: 1 failed, 180 passed, 1 skipped in 4.14s
```

### TEST-WEAK-01: the admin test could not see a blank row

The first admin test asserted `'name="history-0-comment"' not in page`. A blank extra row would be `history-1-...`, which that check would not notice. It now asserts the complete list of row inputs:

```python
assert re.findall(r'name="history-(\d+)-(\w+)"', page) == [("0", "id"), ("0", "request")]
```

### LINT-01: ruff

`ruff check --select F,E,W,B,UP,DJ,SIM,I --line-length 110` on every file changed this week: application and test code clean on the first try; 7 `E501` long lines in `scripts/smoke_week5.py` (the `call()` helper was copied from `smoke_week4.py`, which has the same long line). Fixed in the Week 5 script; Week 4's script was not touched.

---

## D. Environment notes (not project bugs)

### ENV-01

- `rsync: command not found`. I copied the project into a scratch folder with `tar` instead. The shared project folder was only written at the end, after checking it had not changed since the start of the week.
- The build machine's default `python3` is 3.13.18. The venv was built on `/usr/bin/python3.12`, the version the report names (5.1).
- The PostgreSQL check used local PostgreSQL 16.15 binaries (`initdb` plus `pg_ctl` on port 54329 in `/tmp/pgfg4`) and a settings file **outside** the project, as in Week 4. The project still uses SQLite until Week 10.
- For the live run, the login throttle was raised through the `LOGIN_THROTTLE_RATE=100/min` environment variable, because the 4 smoke scripts make 14 login attempts (2 + 2 + 5 + 5) in under a minute, over the limit of 10. No project file changed.

---

## E. Latent issues (open)

Full reasoning is in `week05_walkthrough.md`, "Where this design will fail".

| ID | Issue | Fix by |
|---|---|---|
| LATENT-01 | **A manager's own request can never be approved** when they are their team's only manager (true for bob and dave in the demo data). The report's flat teams have no "manager's manager". | **Decided:** escalate to ADMIN, built as Week 6's first step |
| LATENT-02 | A request whose creator has no team (team deleted, `SET NULL`) is reachable by no manager. It stays PENDING with no warning. | Week 12, or an admin report |
| LATENT-03 | Scope uses **current** teams. Moving a user moves their pending requests to the new manager, and history does not record the team or role the approver acted through. | Week 6: put actor team and acting roles in the audit payload |
| LATENT-04 | `ROLE_SCOPE` is code. A new approver role (say HR) fails closed until a developer adds one line. NFR6 holds for new workflows, not new roles. | Your decision: a `Role.scope` field is one migration |
| LATENT-05 | No owner action after submission (withdraw, cancel) can be expressed: after submission the creator is locked out. | Week 9 if needed (per-transition flag) |
| LATENT-06 | FINANCE and ADMIN see every request, including leave drafts and free-form `data`. Managers see their team's drafts. This follows the report's access column, not least privilege. | Your decision |
| LATENT-07 | `RequestHistory` is plain rows: anyone with database access can edit it. | Week 6 (audit chain) |
| LATENT-08 | `/history/` is not paginated. | Week 10 |
| LATENT-09 | The race test is still PostgreSQL-only; this week it broke silently on SQLite (BUG-02). | Week 10, or a PostgreSQL CI job earlier |

### Carried over from Week 4

| From | Item | Status |
|---|---|---|
| Week 4 LATENT-01 | Cross-team approval and self-approval | **Closed** (TC07 and self-approval tests pass without markers) |
| Week 4 LATENT-02 | Visibility hard-codes role names | **Decided**: kept the report's rule as one `ROLE_SCOPE` table; remaining cost is LATENT-04 |
| Week 4 LATENT-03 | `comment` discarded | **Closed**: stored on `RequestHistory` |
| Week 4 LATENT-04 | `QuerySet.update()` and raw SQL bypass the workflow lock | Open, Week 10 |
| Week 4 LATENT-05 | Conditional workflows stop with 501 | Open, Week 9 |
| Week 4 LATENT-06 | Race test skipped on SQLite | Open, and it bit this week (BUG-02); now LATENT-09 |
| Week 2 LATENT-02 | Self-approval | **Closed** |
