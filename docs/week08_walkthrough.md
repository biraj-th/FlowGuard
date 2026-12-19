# FlowGuard Week 8 walkthrough: tests for permissions, transitions and tampering

**Done when (from the plan):** about 15 to 20 tests pass.

**Status: done and verified. That target was met in Week 4, so it measures nothing.** This week's work was to find out how strong the existing 272 tests really are, close the holes, and fold the duplicates into two tables that are the permission specification.

**Test results on the final, refactored code:**

| Database | Week 7 suite (baseline) | Week 8 suite |
|---|---|---|
| SQLite (project default) | 269 passed, 3 skipped | **249 passed, 3 skipped** |
| PostgreSQL 16.15 (sandbox check, not a project change) | 272 passed | **252 passed** |
| Clean-room rebuild (fresh venv, `requirements.txt` only) | | **249 passed, 3 skipped** |

**The numbers that matter:**

| Measure | Week 7 suite | Week 8 suite |
|---|---|---|
| Tests | 272 | **252** (65 removed as duplicates, 45 added, 7 moved) |
| Deliberate breakages caught (`scripts/mutation_check.py`) | 33 of 44 | **44 of 44** |
| PostgreSQL-only breakages (row lock, chain lock), run on PostgreSQL | not measured | **2 of 2** |
| Branch coverage, SQLite (`pytest --cov`) | 96% (31 lines missed) | **97%** (24 lines missed) |
| Test code, non-blank lines | 1,941 | 1,972 (+1.6%) |
| Application code changed | | **none** |

**The finding that matters most:** the Week 7 suite never tested that a **finance manager** (MANAGER and FINANCE together, the example in report 3.1) cannot approve another team's leave. The code was right. But if someone had changed one argument in `perform_transition()` (judge all of the user's roles instead of the roles they act through), that person could approve any team's leave and all 272 tests would still have passed. It is now a cell in the action table.

Every output quoted below was captured during the real build on 13 Dec 2026.

---

## Contents

1. [Decisions taken this week (and how to reverse them)](#1-decisions-taken-this-week-and-how-to-reverse-them)
2. [Files added, changed and removed](#2-files-added-changed-and-removed)
3. [Step 1: baseline](#step-1-baseline)
4. [Step 2: coverage](#step-2-coverage)
5. [Step 3: breaking the code on purpose](#step-3-breaking-the-code-on-purpose)
6. [Step 4: Table 1, every route](#step-4-table-1-every-route)
7. [Step 5: Table 2, every action](#step-5-table-2-every-action)
8. [Step 6: test_transitions.py](#step-6-test_transitionspy)
9. [Step 7: what the chain cannot see, all three pinned](#step-7-what-the-chain-cannot-see-all-three-pinned)
10. [Step 8: definition rules nobody tested](#step-8-definition-rules-nobody-tested)
11. [Step 9: where every removed test went](#step-9-where-every-removed-test-went)
12. [Step 10: the tests/ layout against the report](#step-10-the-tests-layout-against-the-report)
13. [Step 11: code review](#step-11-code-review)
14. [Step 12: re-test](#step-12-re-test)
15. [Traceability: report test cases to tests](#traceability-report-test-cases-to-tests)
16. [How to verify Week 8 yourself](#how-to-verify-week-8-yourself)
17. [Where this design will fail (tech-lead review)](#where-this-design-will-fail-tech-lead-review)
18. [What Week 9 builds on](#what-week-9-builds-on)

---

## 1. Decisions taken this week (and how to reverse them)

| # | Decision | Why | To reverse |
|---|---|---|---|
| D1 | **Test strength is measured by breaking the code, not by counting tests or lines covered** | Coverage says a line ran, not that a wrong result would fail a test. 96% coverage hid 11 untested rules. | Stop running `scripts/mutation_check.py` |
| D2 | **Two tables are the permission specification** (`ROUTES`, `ACTION_TABLE` in `tests/test_permissions.py`) | Report 6.1 asks for "every forbidden role and action combination", NFR9 for "every permission rule". A table shows the whole policy on one screen and reports every wrong cell at once. | Go back to one test per rule |
| D3 | **A new route fails the suite until it has a row in `ROUTES`** | Deny by default (NFR2) for the tests themselves: no endpoint ships without someone deciding who may use it. | Delete `test_every_api_route_has_an_access_rule` |
| D4 | **A test is removed only if another test asserts everything it asserted**, and the breakage check must not drop | "Don't pad the count" works both ways: removing tests can also lose coverage. | Restore from Week 7 |
| D5 | **The report's named test cases keep their own tests** (TC04, TC05, TC06, TC08 and others), even where a table cell covers them | They are the report's acceptance list (6.2). An examiner looks for `test_tc06`. The cost is about 25 lines. | Delete them; the tables still cover the rules |
| D6 | **`test_tamper.py` and `test_audit_accounts.py` stay separate files** instead of joining `test_audit.py` | Report 5.2 lists four test files, but `test_audit.py` would grow to about 900 lines. Week 8's own goal names tampering. | Merge the files |
| D7 | **`test_history.py` merged into `test_transitions.py`** | History is written by `perform_transition()` in the same transaction; the report has no history test file. | Split it out again |
| D8 | **Known gaps are pinned by tests that assert this week's (bad) behaviour** | Nobody can claim in a report or a demo that the gap is closed. Fixing a gap makes its test fail, which forces the claim to be updated too. | Delete the `known_gap` and `known_limit` tests |
| D9 | **The breakage check ships in `scripts/`**, not just as numbers in these docs | So you can check the claim "44 of 44 caught" yourself instead of trusting it. | Delete the script |

No application code changed: no model, view, serializer, service or setting. `makemigrations --check`: `No changes detected`.

---

## 2. Files added, changed and removed

**New**

| File | What it holds |
|---|---|
| `.coveragerc` | Settings for `python -m pytest --cov`: which apps to measure, branches on, migrations left out |
| `scripts/mutation_check.py` | 44 deliberate breakages; runs the suite against each, in a throwaway copy |
| `docs/week08_walkthrough.md`, `docs/week08_bugs.md` | This week's docs |

**Changed**

| File | Change |
|---|---|
| `requirements.txt` | `pytest-cov==7.1.0`, `coverage==7.18.0` |
| `tests/test_permissions.py` | Rewritten: route table, action table, then the special cases (46 tests to 61) |
| `tests/test_transitions.py` | Rewritten: whole-lifecycle test, typed errors, TC16, the history tests, a known gap (20 to 23) |
| `tests/test_tamper.py` | Pins the third known limit (request table); access tests moved to the route table (28 to 24) |
| `tests/test_audit.py` | Access tests, TC16 and TC17 moved (39 to 29) |
| `tests/test_auth.py` | TC03 and one 405 test moved to the route table (14 to 12) |
| `tests/test_workflow_api.py` | Access and 405 tests moved to the route table (13 to 7) |
| `tests/test_workflow_definition.py` | 3 untested definition rules (25 to 28) |
| `tests/test_workflow_models.py` | 2 untested admin-side transition rules (25 to 27) |
| `tests/test_workflow_admin.py` | One long line wrapped (lint) |
| `docs/PROJECT_STATE.md` | Week 8 section; snapshot refreshed |

**Removed:** `tests/test_history.py` (21 tests: 6 moved to `test_transitions.py`, 15 covered by the tables or the lifecycle test; Step 9 lists each one).

---

## Step 1: baseline

The Week 7 files, copied unchanged into a fresh virtual environment:

```
$ python -m pytest -q
269 passed, 3 skipped in 9.26s

$ python -m pytest -q --ds=settings_pg       # PostgreSQL 16.15, settings file outside the project
272 passed in 15.55s
```

The 3 skips are the concurrency tests: SQLite takes one writer at a time and ignores `SELECT ... FOR UPDATE`, so they run only on PostgreSQL.

The first PostgreSQL run actually failed one test. The sandbox database had been created with the `SQL_ASCII` encoding, which cannot store `é` in a `jsonb` column. Re-created as UTF-8, it passed. Not a project bug, but a Week 10/11 lesson (week08_bugs ENV-01).

**"About 15 to 20 tests pass"** was true in Week 4 (142 tests). So the question for this week was not "how many" but "would these tests notice if a rule broke?"

---

## Step 2: coverage

Report 6.3 says coverage is measured with `pytest --cov` and the figure is reported. It had never been run.

**`.coveragerc`** (new):

```ini
[run]
source = accounts, workflows, audit, config
branch = True
omit = */migrations/*

[report]
show_missing = True
skip_covered = True
```

- `source`: measure our three apps and `config`, nothing from Django or the libraries.
- `branch = True`: count both sides of every `if`. A line can run while one of its branches never does.
- `omit`: migrations are generated by Django.
- `skip_covered`: list only files with something missing, so the report stays short.

With that file in place, `python -m pytest --cov` needs no other arguments. `pytest-cov` is now in `requirements.txt`.

**Week 7 suite, SQLite** (same configuration):

```
Name                                        Stmts   Miss Branch BrPart  Cover   Missing
accounts/admin.py                              30      3      0      0    90%   17, 21, 49
accounts/management/commands/seed_demo.py      59      3     20      3    92%   66, 111, 123
audit/services.py                              53      2     20      1    96%   70-71
config/asgi.py                                  4      4      0      0     0%   10-16
config/settings.py                             40      4      6      2    83%   27, 45-50
config/wsgi.py                                  4      4      0      0     0%   10-16
workflows/conditions.py                        28      3     16      0    89%   57-59
workflows/models.py                            89      2     14      3    95%   132->137, 138, 140
workflows/services.py                         181      4     80      4    97%   98, 115, 134, 150
workflows/views.py                             62      2      4      0    97%   119-120
TOTAL                                        1061     31    230     13    96%
```

**Week 8 suite, SQLite:**

```
accounts/admin.py                              30      3      0      0    90%   17, 21, 49
accounts/management/commands/seed_demo.py      59      3     20      3    92%   66, 111, 123
audit/services.py                              53      2     20      1    96%   70-71
config/asgi.py                                  4      4      0      0     0%   10-16
config/settings.py                             40      4      6      2    83%   27, 45-50
config/wsgi.py                                  4      4      0      0     0%   10-16
workflows/conditions.py                        28      3     16      0    89%   57-59
workflows/models.py                            89      0     14      1    99%   132->137
workflows/services.py                         181      1     80      1    99%   98
TOTAL                                        1061     24    230      8    97%
32 files skipped due to complete coverage.
```

On PostgreSQL the advisory-lock lines (`audit/services.py` 70-71) run too: **97%, 22 lines missed**.

The service layers the report singles out: `workflows/services.py` **99%**, `workflows/permissions.py` **100%**, `audit/services.py` **96%** (SQLite) / **99%** (PostgreSQL).

What is still not covered, and why it is left:

| Lines | What | Why left |
|---|---|---|
| `accounts/admin.py` 17, 21, 49 | The member count and role list columns of the admin list pages for teams and users | No test ever opens those two list pages. Outside this week's scope; recorded (week08_bugs LATENT-04) |
| `seed_demo.py` 66, 111, 123 | Messages printed by `seed_demo` | Wording only |
| `config/asgi.py`, `wsgi.py`, `settings.py` 27, 45-50 | Server entry points; the "no secret key and DEBUG off" error | Run by a server, not by tests (Week 11) |
| `conditions.py` 57-59 | `validate_condition()`, the field validator for conditions | Week 9 builds conditions |
| `services.py` 98 | "A workflow needs at least one state" | Removing that check changes only the message: an empty workflow is still refused, with "Exactly one state must be initial (found 0)" |

**Coverage is not the claim.** 96% looked fine, and Step 3 found 11 rules no test would defend.

---

## Step 3: breaking the code on purpose

**What it is.** A *mutant* is a copy of the project with one deliberate mistake, for example "a manager reaches every team". The whole suite runs against it. If at least one test fails, the mutant is *caught*: the tests defend that rule. If every test still passes, the mutant *survived*: nothing would notice if that rule broke tomorrow. This is called mutation testing.

**The script:** `scripts/mutation_check.py`. Each mutant is one line in a table: an id, the rule it breaks, the exact text to replace and its replacement.

```python
MUTANTS = {
    "workflows/permissions.py": [  # who sees and who acts (report 4.6; FR5c, FR6)
        ("P1", "everyone sees every request", "    if ALL in scopes:\n", "    if True:\n"),
        ...
```

For each mutant it copies the project into a temporary folder (your files are never touched), makes the edit, runs `pytest`, and reads the exit status: 1 means a test failed (caught), 0 means everything passed (survived). If the text to replace no longer occurs exactly once, because the code changed since, it says `STALE` instead of guessing.

**The 44 mutants**, by area:

| Area | Ids | What they break |
|---|---|---|
| Who sees and who acts | P1 to P11 | Visibility scopes, the NULL-team trap, escalation, drafts, self-review, fail-closed roles, acting roles |
| The action list (`available_transitions`) | P12 to P16 | Offers something the engine would refuse, or hides something it allows |
| What a transition does | T1 to T8 | Cross-workflow moves, the role check, the object check, `updated_at`, atomicity, audit payload, ambiguity, unknown names |
| Tamper detection | V1 to V6 | Each of the three verification checks, the walk order, the payload in the hash, the reported last hash |
| Routes | A1 to A9 | ADMIN-only routes, visibility on history and transition, verify, creation rights, inactive workflows, a 500 on creation, **a new route nobody listed**, PUT/PATCH on requests |
| Which transitions may exist | D2 to D4, M1, M2 | Initial-and-final states, self-loops, duplicates, exits from final states |

**Result on the Week 7 suite** (real output; the 33 caught lines are left out):

```
SURVIVED P11  engine judges ALL the user's roles, not the acting ones 269 passed, 3 skipped in 8.10s
SURVIVED P14  action list offers transitions into another workflow    269 passed, 3 skipped in 9.30s
SURVIVED P16  action list judges ALL the caller's roles               269 passed, 3 skipped in 8.16s
SURVIVED T4   a transition does not stamp updated_at                  269 passed, 3 skipped in 8.47s
SURVIVED A7   an unusable workflow makes request creation a 500       269 passed, 3 skipped in 8.77s
SURVIVED A8   a new route ships with no access rule                   269 passed, 3 skipped in 8.18s
SURVIVED D2   a state may be initial and final                        269 passed, 3 skipped in 8.67s
SURVIVED D3   a transition may loop to itself                         269 passed, 3 skipped in 8.62s
SURVIVED D4   duplicate transitions allowed                           269 passed, 3 skipped in 7.74s
SURVIVED M1   admin: a final state may have exits                     269 passed, 3 skipped in 8.73s
SURVIVED M2   admin: a transition may loop to itself                  269 passed, 3 skipped in 8.33s

33 of 44 mutants caught.
```

What each survivor meant, and which new test now catches it:

| Id | If this broke tomorrow... | Caught now by |
|---|---|---|
| **P11** | **A finance manager approves any team's leave.** FINANCE lets them *see* every request; the engine must judge them only as the MANAGER they act through. | Action table, `fiona` on alice's PENDING request |
| **P16** | The same mistake in the action list: the button would be offered | Action table (action-list check) |
| P14 | The action list offers a transition that leads into another workflow (corrupted rows) | `test_transition_pointing_into_another_workflow_is_never_used` now checks the list too |
| T4 | A transition stops updating `updated_at`; Week 10's date filters would lie | The lifecycle test compares `updated_at` before and after |
| A7 | Creating a request on a workflow that has become unusable is a 500 instead of a 400 | `test_known_gap_deleting_a_role_in_use_strands_its_requests` |
| **A8** | **A new endpoint ships open to anyone**, as long as nobody writes a test for it | `test_every_api_route_has_an_access_rule` |
| D2 | An initial-and-final state reaches the database check and becomes a 500 | Definition test `initial_and_final` |
| D3 | A transition from a state to itself is accepted | Definition test `self_loop` |
| D4 | A duplicate transition reaches the unique index and becomes a 500 | Definition test `duplicate_transition` |
| M1, M2 | The same two rules, on the admin site's form | `test_transition_clean_refuses_impossible_moves` |

**Result on the Week 8 suite:**

```
44 of 44 mutants caught.
real    1m47.175s
```

**PostgreSQL-only mutants**, run by hand against the PostgreSQL sandbox (their tests skip on SQLite, so they are not in the script):

```
T9   PG: no row lock on the request                             CAUGHT  1 failed, 251 passed in 16.11s
V7   PG: chain writers not serialised                           CAUGHT  2 failed, 250 passed in 15.50s
```

None of the 11 survivors was a bug in the application. Every new test passed on the **unchanged** Week 7 code the first time it ran. Week 7 behaved correctly; nothing proved it would keep doing so.

---

## Step 4: Table 1, every route

**File:** `tests/test_permissions.py`. Each row is one route and method; each column is a kind of caller; each cell is the status code that caller must get.

```python
CALLERS = ("anon", "alice", "bob", "carol", "dave", "frank", "admin", "root")

ROUTES = {
    # method  path                                 anon alice bob carol dave frank admin root
    ("POST", "/api/auth/token/"):                 (400, 400, 400, 400, 400, 400, 400, 400),  # open
    ("POST", "/api/auth/token/refresh/"):         (400, 400, 400, 400, 400, 400, 400, 400),  # open
    ("GET", "/api/me/"):                          (401, 200, 200, 200, 200, 200, 200, 200),  # TC03
    ("GET", "/api/workflows/"):                   (401, 200, 200, 200, 200, 200, 200, 200),
    ("POST", "/api/workflows/"):                  (401, 403, 403, 403, 403, 403, 400, 403),
    ("GET", "/api/workflows/{id}/"):              (401, 200, 200, 200, 200, 200, 200, 200),
    ("GET", "/api/requests/"):                    (401, 200, 200, 200, 200, 200, 200, 200),
    ("POST", "/api/requests/"):                   (401, 400, 400, 400, 400, 400, 400, 400),
    ("GET", "/api/requests/{id}/"):               (401, 200, 200, 404, 404, 200, 200, 404),
    ("POST", "/api/requests/{id}/transition/"):   (401, 400, 400, 404, 404, 400, 400, 404),
    ("GET", "/api/requests/{id}/history/"):       (401, 200, 200, 404, 404, 200, 200, 404),
    ("GET", "/api/audit/"):                       (401, 403, 403, 403, 403, 403, 200, 403),
    ("GET", "/api/audit/verify/"):                (401, 403, 403, 403, 403, 403, 200, 403),
    ("GET", "/api/audit/{id}/"):                  (401, 403, 403, 403, 403, 403, 200, 403),
}
```

How to read it:

- **The callers** are the `org` fixture (the seed_demo people) plus **root**: Django's superuser flag, **no role**. root's column proves that `is_superuser` grants nothing in the API, on every route.
- **`{id}`** is alice's submitted leave request, the leave workflow, or audit entry #1.
- **POST rows send an empty body.** So 400 means "got past authentication and permissions, then the body was refused", and 403 means "stopped before the body was read". Which bodies succeed is Table 2's job and the creation tests'.
- **The anon column is TC03 for every route.** Login and refresh are the only open routes (400 for an empty body, not 401).
- **404 instead of 403** on another team's request: report 4.6, the API does not confirm the request exists.

**Three tests read this table.**

1. `test_route_access[route]`, one per row: calls the route as each of the 8 callers and compares the whole row. A wrong cell shows up like this (a deliberate error during the build, root given 200 on verify):

   ```
   E         Differing items:
   E         {'root': 403} != {'root': 200}
   FAILED tests/test_permissions.py::test_route_access[GET /api/audit/verify/]
   ```

2. `test_methods_missing_from_the_table_are_405[path]`, one per path: every method the table does not list for that path (out of GET, POST, PUT, PATCH, DELETE) must give **405**. It is sent as admin, who passes every permission check, so the 405 comes from the method itself and not from a refusal. This one test contains **TC17** (PUT, PATCH and DELETE on an audit entry) and report 4.5's key rule (no `PATCH {"current_state": "APPROVED"}` on a request).

3. `test_every_api_route_has_an_access_rule`: asks Django for every route it serves under `/api/` and compares that list with the table's keys.

   ```python
   def api_routes() -> set[tuple[str, str]]:
       def walk(patterns, prefix=""):
           for p in patterns:
               if isinstance(p, URLResolver):
                   yield from walk(p.url_patterns, prefix + str(p.pattern))
               elif "(?P<format>" not in str(p.pattern):
                   yield prefix + str(p.pattern), p.callback

       found = set()
       for route, view in walk(get_resolver().url_patterns):
           if route.startswith("api/"):
               path = "/" + re.sub(r"\(\?P<\w+>[^)]*\)", "{id}", route).replace("^", "").replace("$", "")
               offered = getattr(view, "actions", None) or dir(view.cls)
               found |= {(m, path) for m in HTTP_METHODS if m.lower() in offered}
       return found
   ```

   - `get_resolver().url_patterns` is Django's own list of URL patterns; `walk` follows every `include()`.
   - DRF's router writes a pattern like `^requests/(?P<pk>[^/.]+)/transition/$`. The `re.sub` turns the named group into `{id}` and the `replace` calls drop `^` and `$`, giving `/api/requests/{id}/transition/`.
   - **Which methods a route offers:** a viewset route carries its methods in `view.actions` (`{"get": "list", "post": "create"}`); a plain view (login, `/api/me/`) offers a method by defining it (`dir(view.cls)` includes `post`).
   - **Format suffixes are skipped.** DRF also serves every route as `/api/requests.json`; those reach the same view with the same permissions.

   **Why this test matters most:** mutant A8 adds a route with no permission check to the audit viewset. On the Week 7 suite all 269 tests passed. Now:

   ```
   CAUGHT   A8   a new route ships with no access rule                   1 failed, 248 passed
   ```

   The same test fails if someone adds PATCH to requests (mutant A9). It will fail in Week 10 when `/api/docs/` arrives, until its row says who may read it. That is intended.

**A trap found while building it:** this test passed alone and failed in the full suite, with four extra routes such as `('HEAD', '/api/workflows/')`. DRF adds `"head"` to a viewset's `actions` the **first time** that viewset answers a GET (`rest_framework/viewsets.py`, line 105). So the answer depended on which tests ran first. The test now compares only the five methods it knows. Full story: week08_bugs BUG-01.

---

## Step 5: Table 2, every action

Who may perform which action, in which state, on whose request:

```python
OK, BAD, HIDDEN = 200, 400, 404
ROLE, OBJECT = "403 role", "403 object"  # wrong role / right role, but not on THIS request

ACTION_TABLE = {
    ("alice", "DRAFT"): {                # approve/reject do not leave DRAFT: 400 before roles (4.3)
        #        submit  approve  reject
        "alice": (OK,     BAD,     BAD),
        "bob":   (OBJECT, BAD,     BAD),     # holds EMPLOYEE, but a draft is moved on by its creator only
        "frank": (OBJECT, BAD,     BAD),
        "fiona": (OBJECT, BAD,     BAD),
        "admin": (ROLE,   BAD,     BAD),     # holds no EMPLOYEE
    },
    ("alice", "PENDING"): {
        "alice": (BAD,    ROLE,    ROLE),    # TC05
        "bob":   (BAD,    OK,      OK),      # TC06: her team's manager
        "frank": (BAD,    ROLE,    ROLE),    # FINANCE is not on leave approval
        "fiona": (BAD,    OBJECT,  OBJECT),  # FINANCE lets her see it; her MANAGER reaches Finance only
        "admin": (BAD,    ROLE,    ROLE),    # ADMIN manages; it does not approve employees
    },
    ("bob", "DRAFT"): { ... },
    ("bob", "PENDING"): {                # a manager's own request: its MANAGER steps need ADMIN
        "bob":   (BAD,    ROLE,    ROLE),
        "frank": (BAD,    ROLE,    ROLE),
        "fiona": (BAD,    ROLE,    ROLE),
        "admin": (BAD,    OK,      OK),
    },
}
# No action leaves a final state (TC08), for anyone who can see the request.
ACTION_TABLE |= {
    (creator, final): dict.fromkeys(ACTION_TABLE[creator, "DRAFT"], (BAD, BAD, BAD))
    for creator in REVIEWER for final in ("APPROVED", "REJECTED")
}
```

How to read it:

- **Two creators:** alice (an employee) and bob (a manager, so ADMIN reviews his request; decided after Week 5).
- **Four states each:** DRAFT, PENDING, APPROVED, REJECTED. That is 8 tests, one per (creator, state).
- **Eight people each:** alice, bob, carol, dave, frank, **fiona**, admin, root. Anyone missing from a table cannot see that request and must get 404 for all three actions (alice cannot see her manager's request; carol, dave and root see neither).
- **Two kinds of 403.** `ROLE` is the code `role_not_permitted` (you hold none of the allowed roles). `OBJECT` is `not_permitted_on_request` (right role, wrong request: someone else's draft, your own request, another team). Telling them apart matters: a client shows different messages, and a bug can turn one into the other.
- **fiona** is new: manager of the Finance team **and** a FINANCE holder, the "finance manager" of report 3.1. She is the only person who can catch mutant P11. FINANCE lets her see alice's request; her MANAGER role reaches the Finance team only; so `OBJECT`.
- **Final states** are generated, not typed: everyone who can see the request gets 400 for every action.

**Every cell is checked three ways** by `outcome()`:

```python
def outcome(client, approval: Request, action: str):
    def snapshot():
        return (Request.objects.get(pk=approval.pk).current_state_id,
                RequestHistory.objects.count(), AuditEntry.objects.count())

    before = snapshot()
    with transaction.atomic():
        response = act(client, approval, action)
        if response.status_code == 200:
            assert response.data["current_state"] == REACHES[action]
        else:
            assert snapshot() == before
        transaction.set_rollback(True)
    if response.status_code == 403:
        return ROLE if response.data["code"] == "role_not_permitted" else OBJECT
    return response.status_code
```

1. **The status** is compared with the table.
2. **A success must reach the right state** (`approve` reaches APPROVED, `reject` reaches REJECTED).
3. **A refusal must change nothing:** not the state, not the history, not the audit trail.

**Why `transaction.atomic()` and `set_rollback(True)`:** bob's approval succeeds and moves the request to APPROVED. Without an undo, frank (next in line) would meet an APPROVED request and get 400 instead of the 403 the table expects. `atomic()` inside a test opens a **savepoint**; `set_rollback(True)` undoes everything since it, including bob's approval, its history row and its audit entry. Every person therefore meets the request in exactly the same state. The API runs in the same process and on the same database connection as the test, so the undo reaches what the API wrote.

**Then the action list is checked against the outcomes:**

```python
    assert offered == {
        name: [a for a, r in zip(ACTIONS, row, strict=True) if r == OK] if name in table else HIDDEN
        for name, row in expected.items()
    }
```

`available_transitions` (report 5.4, the buttons a client shows) must list **exactly** the actions that returned 200 for that person. The engine (`perform_transition`) and the list (`RequestSerializer`) are two separate pieces of code that must agree; this checks they do, for 8 people in 8 situations. It caught mutants P12, P13, P15 and P16.

Size: 8 tests, 192 actions and 64 detail reads, about 1.5 s on SQLite.

---

## Step 6: test_transitions.py

This file is now about what a transition **does**; who may do it is in `test_permissions.py`.

**The whole lifecycle over HTTP** (`test_full_leave_lifecycle_over_http`, report 6.1 "integration"). It replaces Week 4's happy-path test and goes further. With real JWT logins:

1. alice creates a request (201, DRAFT, offered `submit`), submits it with a comment, and is refused `approve` (`role_not_permitted`).
2. bob approves it (APPROVED, final, nothing left to offer). `updated_at` must be later than after the submit (mutant T4).
3. alice reads the history: two rows, in order, with actors and comments, and only the 7 expected fields.
4. admin reads the audit trail: this request has exactly `request.created`, `request.transitioned`, `request.transitioned`, and **each transition entry carries the id of its history row**. That is the first test that ties history and audit together.
5. admin verifies the chain: valid, and `last_hash` equals the last entry's hash.

**Typed errors** (`test_refusals_raise_typed_errors`, 3 cases): the engine called as a plain function (report 6.1 "unit") raises `InvalidTransition`, `RoleNotPermitted` or `NotPermittedOnRequest`, each with its message. This replaced 4 older tests that each checked part of it.

**TC16 for every step** (`test_tc16_a_failure_at_any_step_leaves_nothing_behind[history|audit]`): the history row and the audit entry are each made to fail in turn. Each time, the state, the history and the audit trail are all unchanged. Before this week, the two halves lived in two files and each checked only part of the outcome.

```python
@pytest.mark.parametrize(
    "step",
    ["workflows.models.RequestHistory.save", "workflows.services.write_entry"],
    ids=["history", "audit"],
)
def test_tc16_a_failure_at_any_step_leaves_nothing_behind(org, leave_request, monkeypatch, step):
    ...
    monkeypatch.setattr(step, boom)
```

`monkeypatch.setattr("module.Class.method", replacement)` swaps the named function for the length of one test and puts it back afterwards.

**The history tests from `test_history.py`**: one row per transition, history protects what it refers to, the admin site shows it read-only, and the query count stays constant.

**A known gap, pinned** (`test_known_gap_deleting_a_role_in_use_strands_its_requests`): Week 7 found that deleting a role silently removes it from every transition. This week's test shows how bad that is:

```python
    perform_transition(leave_request, "submit", org.alice)
    Role.objects.get(name=RoleName.MANAGER).delete()
    org.bob.roles.add(Role.objects.create(name=RoleName.MANAGER))
    stuck = act(as_user(org.bob), leave_request, "approve")       # 403 role_not_permitted
    new = as_user(org.alice).post(REQUESTS, body, format="json")  # 400, "needs at least one allowed role"
```

**Re-creating the role does not help.** A new `MANAGER` row has a new id, and `approve` was linked to the old one. The pending request can never move again, and the only fix is copying the workflow. The test also checks that new requests get a clean 400, not a 500 (mutant A7).

---

## Step 7: what the chain cannot see, all three pinned

Week 7 named three limits. Two had tests; the third was only shown in the live demo. All three are now tests in `test_tamper.py`, so nobody, including an examiner, is told more than is true:

| Limit | Test |
|---|---|
| Deleting the newest entries | `test_known_limit_removing_the_newest_entries_goes_unnoticed` (Week 7) |
| Rewriting from any point with every hash recomputed | `test_known_limit_a_rewrite_with_every_hash_recomputed_goes_unnoticed` (Week 7) |
| **Changing a request directly in its own table** | `test_known_limit_editing_a_request_in_its_own_table_goes_unnoticed` (**new**) |

```python
def test_known_limit_editing_a_request_in_its_own_table_goes_unnoticed(trail, as_user, org, leave_request):
    rejected = leave_request.workflow.states.get(name="REJECTED")
    sql("UPDATE workflows_request SET current_state_id = %s WHERE id = %s", rejected.pk, leave_request.pk)

    assert verify_chain()["valid"] is True
    assert as_user(org.admin).get(f"/api/requests/{leave_request.pk}/").data["current_state"] == "REJECTED"
    logged = AuditEntry.objects.filter(entity_type="request", entity_id=str(leave_request.pk)).last()
    assert logged.payload["to_state"] == "APPROVED"
```

The API says REJECTED, the log says APPROVED, and verification says everything is fine. The evidence of tampering is there; nothing compares the two. That is Week 7's open decision 3 (a reconciliation check).

---

## Step 8: definition rules nobody tested

Coverage pointed at lines 115, 134 and 150 of `workflows/services.py`, and the mutants confirmed that removing them broke nothing in the tests. They are real rules:

| Rule | Without it | New case in `test_broken_definitions_are_rejected_with_a_clear_reason` |
|---|---|---|
| A state cannot be both initial and final | The database's check constraint refuses the row inside `create_workflow()`: a **500** instead of a 400 | `initial_and_final` |
| A transition must change state | `DRAFT --submit--> DRAFT` is accepted | `self_loop` |
| No duplicate transition | The unique index refuses the row: a **500** | `duplicate_transition` |

`Transition.clean()` holds the same two transition rules for the admin site's form (models.py lines 138, 140). New test `test_transition_clean_refuses_impossible_moves` (2 cases: out of a final state, to itself).

---

## Step 9: where every removed test went

A test was removed only if another test asserts everything it asserted. The breakage check (44 of 44) is the evidence that nothing was lost.

| Removed | Count | Now covered by |
|---|---|---|
| Anonymous gets 401 (`test_anonymous_gets_401_everywhere`, TC03 on `/api/me/`, history, audit, verify, workflows "needs a token") | 6 | Route table, anon column (all 14 routes, not 6) |
| Only admin reads the trail / verifies (3 people each) | 6 | Route table, audit rows |
| Read-only checks: TC17 (3), audit POST, verify POST, history (4), requests PUT/PATCH/DELETE (3), workflows PUT/PATCH/DELETE (3), `/api/me/` PATCH | 16 | `test_methods_missing_from_the_table_are_405` (12 paths) |
| Visibility of detail and history (`test_history_has_the_same_visibility_as_the_detail` (6), `test_manager_finance_and_admin_can_see_requests` (3), `test_other_employees_request_is_404_not_403`) | 10 | Route table, request rows |
| Superuser and staff flags grant nothing; employee cannot create workflows | 3 | Route table, root column and POST workflows row |
| Role matrix on PENDING (10), draft belongs to its creator, manager rejects, skipping a step is 400, unknown name is 400, action list depends on caller | 15 | Action table (plus TC08 for the error code) |
| Refusals write no history (3) / no audit entry; engine refuses cross-team; typed errors | 6 | Action table (`outcome()` checks all three) and `test_refusals_raise_typed_errors` |
| History endpoint lists rows in order with comments | 1 | Lifecycle test |
| `test_manager_cannot_approve_own_request` | 1 | Action table (bob's PENDING) and `test_admin_approves_a_managers_own_request` (now also checks the message names ADMIN) |
| `test_a_manager_started_workflow_can_still_be_submitted` | 1 | Merged with `test_a_workflow_started_by_managers_needs_no_code_change` (same setup) |
| **Total removed** | **65** | |

**Moved, unchanged in substance (7):** 5 history tests to `test_transitions.py`; the history and audit halves of TC16, now one test with 2 cases.

**Added (45):** route table 14 + 12 + 1; action table 8; typed errors 3 (replacing 1); 1 known gap; 1 known limit; 3 definition rules; 2 model rules.

272 − 65 + 45 = **252**.

---

## Step 10: the tests/ layout against the report

Report 5.2 lists `test_auth.py`, `test_permissions.py`, `test_transitions.py` and `test_audit.py`. All four exist and now hold what their names say:

| File | Tests | Holds |
|---|---|---|
| `test_auth.py` | 12 | Login, tokens, expiry, throttle (TC01, TC02) |
| **`test_permissions.py`** | **61** | **Route table, action table, visibility, creation rights, object-level special cases (TC03, TC07, TC15, TC17)** |
| **`test_transitions.py`** | **23** | **Lifecycle, engine, history, one transaction (TC04, TC05, TC06, TC08, TC16), race** |
| `test_audit.py` | 29 | The chain, its hash, append-only, the trail API (TC11) |
| `test_tamper.py` | 24 | Verification and every tampering case, the three known limits (TC12, TC13, TC14) |
| `test_audit_accounts.py` | 21 | Auditing of users, teams and roles (Week 7) |
| `test_accounts.py` | 12 | User model, roles, seed_demo |
| `test_workflow_definition.py`, `_models.py`, `_api.py`, `_admin.py` | 28, 27, 7, 8 | Defining workflows (Week 3), which the report's list does not mention |

**Deviation (recorded in PROJECT_STATE, #19):** 11 files instead of 4. Merging into four would put about 900 lines in `test_audit.py` and leave the workflow-definition tests nowhere. The report's four names are kept for exactly the four concerns it names.

---

## Step 11: code review

This week's code is test code plus one script. The review pass on it:

| # | Finding | Change |
|---|---|---|
| 1 | My `client_for()` helper did exactly what `conftest.as_user()` already does (`as_user(None)` is anonymous) | Removed; the tables use `as_user` |
| 2 | Route introspection built a set of method names by hand | `dir(view.cls)`: one expression |
| 3 | Final-state rows were added by a `for` loop at module level, leaving `_creator` and `_final` behind as module variables | One `|=` with a comprehension |
| 4 | `request_in()` used a loop with a two-part condition to decide which transitions to run | Two plain `if` statements. My first "shorter" version used `state.lower().removesuffix("d")`, which turns REJECTED into `rejecte`. Caught before it ran (week08_bugs BUG-03) |
| 5 | `E, M, F, A` role aliases at module level, `A` unused | Removed |
| 6 | The action table's columns were not aligned | Aligned, so it reads as a table |
| 7 | `ruff format` would have made `scripts/mutation_check.py` go from 162 to **391** lines to fix long lines | Rejected; mutants grouped by file instead (the file name is no longer repeated on each line): **175 lines** |
| 8 | The script said `0 of 0 mutants caught` (exit 0) for an unknown id | Exit 2 with `Unknown mutant id(s): NOPE` |

### How much was simplified

| | Built | After review |
|---|---|---|
| `tests/` non-blank lines | 1,972 | **1,972 (0)** |
| `test_permissions.py` | 352 | 352 (−5, +5) |
| `scripts/mutation_check.py` | 162 (first draft) | 175 (+13, lint-clean) |

**Harsh read:** the review did not shorten anything. It removed 5 lines (a duplicate helper, an unused alias, a hand-built set) and added 5 (an explicit `ACTORS` tuple, a wrapped line, plain `if`s instead of a clever loop). The week's real reduction happened during the build: **20 fewer tests and 1 fewer file than Week 7, for 11 more rules defended**, at +31 lines of test code (+1.6%).

### What was deliberately NOT shortened

- **The named TC tests** (TC04, TC05, TC06, TC08, TC15) although table cells cover them (decision D5).
- **The comments in the two tables.** Each says why a cell is what it is; they are the policy written in English.
- **`outcome()`'s three checks.** "A refusal changes nothing" looks redundant because the engine's own transaction already guarantees it. It is the test that fails if someone ever catches the engine's error inside the transaction.

---

## Step 12: re-test

| Check | Result |
|---|---|
| SQLite | **249 passed, 3 skipped** (8.6 s) |
| PostgreSQL 16.15 | **252 passed** (16.8 s) |
| PostgreSQL race tests, 3 more runs | 3 × all passed |
| Suite in reverse file order (order dependence, BUG-01) | 249 passed, 3 skipped |
| `scripts/mutation_check.py` | **44 of 44 caught** (1 min 47 s, 4 cores) |
| PostgreSQL-only mutants, on PostgreSQL | 2 of 2 caught |
| `pytest --cov`, SQLite / PostgreSQL | 97% / 97% branch coverage |
| `makemigrations --check` | No changes detected |
| `ruff check --select F,E,W,B,UP,DJ,SIM,I --line-length 110 tests scripts/mutation_check.py` | All checks passed |
| Clean-room (fresh venv, `requirements.txt` only, `LOGIN_THROTTLE_RATE` unset, `--cov`) | **249 passed, 3 skipped** |
| Live smoke scripts and tamper demo | **Not re-run:** no application file changed since Week 7's passing run (checked with `diff -rq`) |

---

## Traceability: report test cases to tests

| TC | Scenario | Test |
|---|---|---|
| TC01 | Valid login | `test_auth.py::test_tc01_login_with_valid_credentials_returns_both_tokens` |
| TC02 | Wrong password, 401 | `test_auth.py::test_tc02_login_with_wrong_password_returns_401` |
| TC03 | No token, 401 | `test_permissions.py::test_route_access`, anon column, **every** route |
| TC04 | Employee submits own draft | `test_transitions.py::test_tc04_employee_submits_own_draft`; action table, alice's DRAFT |
| TC05 | Employee approves, 403 | `test_transitions.py::test_tc05_employee_attempts_to_approve_gets_403`; action table |
| TC06 | Manager approves own team's request | `test_transitions.py::test_tc06_manager_approves_request_from_own_team`; action table |
| TC07 | Manager of another team, 404 | `test_permissions.py::test_tc07_manager_from_another_team_gets_404`; both tables |
| TC08 | Approve an APPROVED request, 400 | `test_transitions.py::test_tc08_approving_an_approved_request_is_400`; action table, final states |
| TC09, TC10 | Expense at or above the limit | **Not yet: Week 9** (conditions are refused with 501 until then) |
| TC11 | One audit entry per transition | `test_audit.py::test_tc11_each_transition_creates_exactly_one_entry`; lifecycle test |
| TC12 | Fresh chain verifies | `test_tamper.py::test_tc12_a_fresh_chain_verifies` |
| TC13 | Edited entry reported | `test_tamper.py::test_tc13_editing_an_entry_is_reported_at_that_entry` (6 columns) |
| TC14 | Deleted entry reported | `test_tamper.py::test_tc14_deleting_an_entry_from_the_middle_is_reported` |
| TC15 | Employee lists own requests only | `test_permissions.py::test_tc15_employee_lists_only_own_requests`; `test_visibility_matrix` |
| TC16 | Failure part-way, nothing saved | `test_transitions.py::test_tc16_a_failure_at_any_step_leaves_nothing_behind` (2 cases) |
| TC17 | Update or delete an audit entry, 405 | `test_permissions.py::test_methods_missing_from_the_table_are_405[/api/audit/{id}/]` |

**NFR9** ("automated tests cover every permission rule and tamper detection"): every rule in `workflows/permissions.py` and every check in `verify_chain()` has a mutant, and all are caught. Limits: the leave workflow only, and hand-written mutants (see below).

---

## How to verify Week 8 yourself

PowerShell, from the `FlowGuard` folder, with the venv active. Install the two new packages first:

```powershell
pip install -r requirements.txt
python -m pytest                                  # expect: 249 passed, 3 skipped
python -m pytest --cov                            # expect: TOTAL ... 97%
python -m pytest tests\test_permissions.py -v     # the two tables, one line per route / situation
python scripts\mutation_check.py                  # expect: 44 of 44 mutants caught (a few minutes)
python scripts\mutation_check.py P11              # just the finance-manager rule
```

To see a table catch something, change one cell in `tests/test_permissions.py` (for example fiona's PENDING row to `(BAD, OK, OBJECT)`) and run `python -m pytest tests\test_permissions.py`. The failure shows the expected and actual cell. Put it back.

To see the route rule work, add an action to `audit/views.py`:

```python
    @action(detail=False)
    def ping(self, request):
        return Response({"ok": True})
```

`test_every_api_route_has_an_access_rule` fails with `Extra items in the left set: ('GET', '/api/audit/ping/')`. Remove it again.

### Check your understanding

1. Coverage was 96% and 11 rules were still undefended. How can a line run during the tests and still not be tested?
2. Why does fiona have to exist for mutant P11 to be caught? Which of her roles lets her see alice's request, and which one is she acting through?
3. In `outcome()`, what would go wrong without `transaction.set_rollback(True)`?
4. Why are POST rows in the route table sent with an empty body?
5. The route-table test passed alone and failed in the full suite. What did DRF change between the two?
6. Why does re-creating a deleted MANAGER role not un-stick the pending request?
7. Why is a "known limit" test written to **pass** while the limit exists?

---

## Where this design will fail (tech-lead review)

1. **The mutants are hand-written by the person who wrote the tests.** 44 breakages find the holes I thought to look for. A mechanical tool (mutmut, cosmic-ray) generates hundreds of mutants from the code itself and would find the ones I did not. Not run: at about 9 s per suite run, 500 mutants take over 20 minutes on 4 cores. Worth one run before the final report (Week 12).
2. **Both tables cover the leave workflow only.** Week 9 adds the expense workflow, with a FINANCE step and amount conditions. Nothing forces the action table to grow: the route table catches a new **route**, but nothing catches a new **workflow's** rules going untested. Week 9 must add an expense block to `ACTION_TABLE`, or the strongest test in the project will quietly describe a system that no longer exists.
3. **The route table checks status codes, not bodies.** A route that answers 200 but includes another team's data, or a serializer that starts returning a sensitive field, passes the table. Visibility is covered elsewhere (`test_visibility_matrix`, the action table's 404s); field leaks only for `/api/me/` (no password) and the trail's field list.
4. **The PostgreSQL-only tests still skip on your machine.** The request row lock and the chain lock are defended only when someone runs the suite on PostgreSQL. Until Week 10, a regression in either one passes your local `pytest`.
5. **The tables use `force_authenticate`, not real tokens.** JWT handling is tested separately (`test_auth.py`, the lifecycle test). A bug that appears only with a real token (for example, a user loaded without their roles) would pass the tables.
6. **The rollback trick assumes everything happens on one connection inside one transaction.** True this week. Code that runs after commit (`transaction.on_commit`, a task queue for report 8.2's notifications) would never fire inside the tables and would need its own tests.
7. **DRF serves every route twice** (`/api/requests/` and `/api/requests.json`). The table skips the suffixed copies because they reach the same view. A future view that behaves differently by format would not be covered.
8. **The `known_gap` tests are a debt register, not a fix.** Three tests pass precisely because something is wrong: deleting a role strands requests, a request's table can be edited, the chain's tail can be cut. Each one is a decision waiting for you (below).

### Harsh truth

The plan's Week 8 target ("about 15 to 20 tests") was met in Week 4, and the Week 7 suite of 272 tests looked thorough by every count. It still let a finance manager's cross-team approval, a new unprotected endpoint and three 500-errors through without a single failure. More tests did not fix that: this week's suite is **smaller** (252) and catches all 44 breakages instead of 33. The count was never the measure. And 44 of 44 does not mean "fully tested". It means fully tested **against the 44 ways I thought of breaking it**.

### Decisions for you

1. **Block deleting a role that a workflow uses** (Week 7 decision 4). This week's test shows it is worse than Week 7 said: even re-creating the role does not repair the workflow. Recommended **at the start of Week 9**, before the expense workflow adds FINANCE steps that a role deletion would strand in the same way. It is a small change (refuse the delete while any transition references the role, in the admin and in the model), and it will turn `test_known_gap_deleting_a_role_in_use_strands_its_requests` into a test of the refusal.
2. **Run a mechanical mutation tool once** (point 1). Recommended for Week 12, as evidence for the report.
3. Unchanged from Week 7: external anchor for `last_hash` (Week 11), keyed hash (HMAC), reconciliation check for requests (Week 12).

---

## What Week 9 builds on

Week 9 in the plan (the SDLC report's Day 8): "Expense workflow with amount-based routing to finance; two workflows run without changes to the engine code" (TC09, TC10). `perform_transition()` currently answers 501 `conditions_not_supported_yet` for a conditional transition; `test_conditional_transitions_wait_for_day_8` pins that and must change. The action table should gain an expense block (employee's expense below and above the limit, the FINANCE step). The route table needs no change unless Week 9 adds a route.

Week 9 starts only when you say **continue for week 9**.
