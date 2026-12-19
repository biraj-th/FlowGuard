# FlowGuard Week 9 bug and error log

Every error, warning and problem met while building, testing and reviewing Week 9, with its cause and fix. Outputs are the real ones from 13 Dec 2026.

## Summary

| Kind | Count | Open |
|---|---|---|
| Bugs in this week's code, caught by the test runs | 1 (BUG-01, PostgreSQL only) | 0 |
| Expected breaks when the Week 4 placeholder was replaced | 3 (BREAK-01 to 03) | 0 |
| Holes found while designing the conditions, fixed before any test ran | 6 (HOLE-01 to 06) | 0 |
| Mistakes in my own drafts, caught in review before running | 3 (DRAFT-01 to 03) | 0 |
| Lint (ruff, three runs) | 18 in this week's files | 0 (6 old ones in the Week 3/4 smoke scripts left alone) |
| Findings about the application, not fixed this week | 2 (FIND-01, FIND-02) | 2, decisions for you |
| Latent issues | 6 | 6 |

---

## A. Bug caught by the tests

### BUG-01: an error message differed on PostgreSQL

After the build, SQLite was green and PostgreSQL had one failure:

```
FAILED tests/test_transitions.py::test_an_action_whose_conditions_the_request_misses_is_400
1 failed, 295 passed in 19.38s

E   assert '{"field": "amount", "op": "<=", "value": 1000}' in '\'approve\' has no route for this
    request: it meets none of {"op": "<=", "field": "amount", "value": 1000}.'
```

**Cause.** The "no condition matched" message printed each condition with `json.dumps(t.condition)`. SQLite stores JSON as text, so the keys come back in the order they were written. PostgreSQL stores `jsonb`, which keeps keys in its own order (shorter keys first), so `op` came before `field`. Same request, different message, depending on the database.

**Fix.** `json.dumps(t.condition, sort_keys=True)` in `choose_transition()`, with a comment saying why. 296 passed on PostgreSQL.

**Lesson.** Anything built from a JSON field that a person or a test compares as text must be canonical. The audit chain already does this (`canonical_json`, Week 6); this message had not. It is exactly the kind of bug that only shows on the production database, which is why the PostgreSQL run is part of every week.

---

## B. Expected breaks

### BREAK-01: `ImportError: cannot import name 'ConditionsNotSupported'`

```
tests/test_transitions.py:18: in <module>
E   ImportError: cannot import name 'ConditionsNotSupported' from 'workflows.services'
```

Week 4's placeholder (501 `conditions_not_supported_yet`) was removed on purpose. The test that pinned it, `test_conditional_transitions_wait_for_day_8`, was deleted; real routing tests replace it.

### BREAK-02: `seed_demo` now creates 2 workflows

```
tests/test_workflow_models.py:188: AssertionError
>       assert Workflow.objects.count() == 1
E       assert 2 == 1
```

Correct new behaviour (report 7: `seed_demo` creates "both workflows"). The test became `test_seed_demo_creates_both_workflows_once` and checks both are usable.

### BREAK-03: the known-gap test for role deletion

`test_known_gap_deleting_a_role_in_use_strands_its_requests` pinned Week 8 FIND-01. With the guard in place its `delete()` raises `ProtectedError`, as intended. Replaced by `test_a_role_that_a_transition_allows_cannot_be_deleted`.

---

## C. Holes found while designing the conditions (fixed before any test ran)

Each of these is a way a request could get stuck, or a rule could quietly never hold. None existed in a running system yet, because conditions were not evaluated before this week.

| ID | Hole | What would have happened | Fix |
|---|---|---|---|
| HOLE-01 | An expense could be created without an amount | Submitted, then stuck at the manager: neither `<= 50000` nor `> 50000` fits it; only reject works | `input_errors()` at creation: 400 "amount is required, as a number" |
| HOLE-02 | `amount < 50000` / `amount > 50000` was a valid definition | A claim of exactly 50,000 has no route | `route_errors()`: "amount = 50000 fits none of them" |
| HOLE-03 | `<=` / `>=` was a valid definition | 50,000 fits both; the report's "first candidate" would depend on row ids | `route_errors()` ("fits 2 of them"); 409 at run time for rows written around validation |
| HOLE-04 | The admin's JSON box accepts `NaN` (Python's `json` allows it) | `Decimal('NaN') > 1` raises `InvalidOperation`: a 500; PostgreSQL's `jsonb` refuses NaN outright | `condition_errors()`: "must be a finite number" |
| HOLE-05 | `{"field": "amount", "op": "==", "value": "high"}` was valid | Can never hold; and with HOLE-01's fix, no request could even be created | "amount is a number, so condition.value must be a number" |
| HOLE-06 | One field compared with text in one condition and a number in another | No request could satisfy both at creation | `field_type_errors()` |

Also decided at design time: a missing or wrongly typed value meets **no** condition, including `!=` (fail closed), and `true` is not the number 1 (Python's `bool` is an `int`).

---

## D. Mistakes in my own drafts (caught in review, before running)

### DRAFT-01: a nonsense line in a parametrize list

While writing the "twins that are fine" test I typed:

```python
(kind("=="), kind("!=")) if False else (kind("==", "sick"), kind("!=", "sick")),
```

It would have run (the `if False` picks the second tuple), so no test would ever have complained. Caught reading the file back; replaced by the plain tuple.

### DRAFT-02: a mutant that could not even be parsed

The first version of mutant T3 replaced `    if reason := refusal(` with `    if False and (reason := refusal(`, which leaves a bracket unclosed. The script would have reported `ERROR` (a syntax error is not a caught mutant) instead of testing the rule. Caught before the run; T3 now replaces the whole line with `    if False:`.

### DRAFT-03: `NameError` in a throwaway check

`from tests.test_workflow_definition import *` does not import names that start with `_`, so `_route_gap` was undefined. Used `import tests.test_workflow_definition as t` instead. Scratch code only.

---

## E. Code-review findings (refactor step)

### REVIEW-01: every condition was validated twice

`validate_definition()` called `condition_errors()` for the messages and again to collect the valid conditions for the new route checks. Now the loop does it once and keeps the valid ones.

### REVIEW-02: the action list asked the engine twice for "approve"

`{t.name for t in outgoing if may_take(..., t.name, ...)}` runs once per transition, so twice for an expense's two `approve` routes. Now once per action name.

### REVIEW-03: a guard that is now unreachable

`refusal()` starts with "if the user acts through no role, refuse". Since the role check moved before it in `choose_transition()`, the engine never calls it with no roles, and coverage marks the line as missed. Kept on purpose: without it, `refusal()` would allow a creator with no roles to move their own draft, so any future direct caller would fail open.

### LINT-01: ruff

```
workflows/conditions.py:134  E501 Line too long (116 > 110)
workflows/conditions.py:154  B905 `zip()` without an explicit `strict=` parameter
workflows/services.py:457    E501 Line too long (114 > 110)
workflows/serializers.py:157 E501 Line too long (121 > 110)
tests/test_permissions.py    2 x E501     tests/test_transitions.py   7 x E501
scripts/mutation_check.py    5 x E501
```

All wrapped. B905: `zip(cuts, cuts[1:])` became `itertools.pairwise(cuts)`, which says what it means. Left untouched, as in Week 8: 6 long lines in `scripts/smoke_week3.py` and `smoke_week4.py`.

---

## F. Environment (not project bugs)

* The PostgreSQL sandbox server was stopped at the end of Week 8; restarted with `runuser -u postgres -- pg_ctl ... start` (pg_ctl refuses to run as root, Week 8 ENV-02).
* A throwaway check on the live database first failed with `WorkflowLockedError: Cannot change a transition's allowed roles: requests already use this workflow`. Correct behaviour: the live run had created expense requests, so the Week 4 lock froze the workflow. The check used a fresh scratch workflow instead.

---

## G. Findings about the application (not fixed this week; decisions for you)

### FIND-01: in the demo data, nobody can complete a finance officer's claim

The Finance team has no manager, and frank is the only FINANCE holder. Live run, frank's own 90,000 claim after he submits it:

```
frank's claim offers: {'alice': '404', 'bob': '404', 'frank': [], 'admin': []}
```

Nobody can move it, and above the limit it would stall a second time at PENDING_FINANCE (frank cannot review his own claim). The same was already true of frank's leave since Week 5. The engine is right: this is missing demo data. Recommended: a Finance manager in `seed_demo` (fiona, MANAGER + FINANCE, as in the tests) and a second FINANCE holder.

### FIND-02: one person can pass both approval steps of the same claim

fiona (MANAGER of Finance + FINANCE) approves frank's 85,000 claim at PENDING_MANAGER as his manager, then at PENDING_FINANCE as finance. Both succeed. The action table row ("expense 85,000", frank, PENDING_FINANCE) pins it with the comment `KNOWN GAP`. FR7 says a large claim must "pass finance after manager approval"; it does, but the two approvals are the same person, which defeats the point of a second step. Recommended fix in the walkthrough, decision 1.

---

## H. Latent issues (open)

| ID | Issue | Fix by |
|---|---|---|
| LATENT-01 | Renaming a built-in role (MANAGER to MGR) keeps its transitions but loses its scope and escalation, which are keyed by name: requests strand, failing closed | Freeze the four built-in names (walkthrough decision 3) |
| LATENT-02 | Route coverage is proven only for twins on one field; twins on different fields can overlap or leave gaps, refused at run time (409 / 400) after submission | Accepted; document for workflow authors |
| LATENT-03 | A single conditional transition with no twin (approve only up to 1,000) leaves larger amounts with that action unavailable, by design; nothing warns the author | Accepted; the action list does not offer it, the engine answers 400 with the conditions |
| LATENT-04 | Strict types: `{"days": "5"}` does not meet `data.days > 3` | Accepted; refused at creation with a clear message |
| LATENT-05 | A refused role deletion writes `role.deleted` (Week 7 signal runs first) and rolls it back; on PostgreSQL it takes the chain lock for nothing | Accepted; tested that nothing is left behind |
| LATENT-06 | The 50 mutants are still hand-written | One mechanical mutation run before the final report (Week 12) |

### Carried over from Week 8

| From | Item | Status |
|---|---|---|
| Week 8 FIND-01 / Week 7 LATENT-07 | Deleting a role strands its requests | **Fixed this week** |
| Week 8 LATENT-02 | Both tables cover the leave workflow only | **Fixed this week**: 10 expense situations in `ACTION_TABLE` |
| Week 8 LATENT-03 | PostgreSQL-only tests skip on SQLite | Unchanged (Week 10) |
| Week 8 LATENT-04..06, Week 7 LATENT-01..03 and others | Admin list pages untested, status codes not bodies, after-commit code, tail deletion, chain protects the log not the data, unkeyed hash | Unchanged |
