# FlowGuard Week 8 bug and error log

Every error, failure or surprise during Week 8, including the code review, with the real output, the cause and the fix. Nothing is invented. Items found by **reading the code** (no failing run) are labelled that way.

## Summary

| ID | Type | Found by | Status |
|---|---|---|---|
| **GAP-01..11** | **11 rules no test defended**, one of them a security rule | Deliberate breakages (mutation check) | **Closed: 44 of 44 caught** |
| **BUG-01** | **A new test passed alone and failed in the full suite**: DRF changes a view's method list at its first GET | Full-suite run | Fixed |
| BUG-02 | My first fix for BUG-01 looked at only two classes | Re-reading before running | Fixed |
| BUG-03 | Parametrize ids came out as `a's l-P's E` | Collect-only | Fixed |
| BUG-04 | A "shorter" line in the review turned REJECTED into `rejecte` | A one-line check before running | Fixed |
| ENV-01 | 1 PostgreSQL test failed: the sandbox database used `SQL_ASCII` | First PostgreSQL run | Not a project bug; lesson for Week 10/11 |
| ENV-02, ENV-03 | `pg_ctl` refuses root; no `.env` in a fresh copy | Build environment | Not project bugs |
| REVIEW-01..05 | A duplicate helper, a formatter that more than doubled a file, a silent exit 0, and smaller items | Code review | Fixed |
| LINT-01 | Long lines, 3 unused imports left by removed tests | ruff | Fixed |
| FIND-01..04 | Behaviour of the application, pinned by tests, not changed | New tests | Open, decisions for you |
| LATENT-01..06 | Limits of this week's tests | Review | Open, with target week |

**Application bugs found this week: none.** Every new test passed against the unchanged Week 7 code the first time it ran. The 11 gaps were in the **tests**: the code was right, and nothing would have noticed if it stopped being right.

---

## A. Gaps in the Week 7 suite (GAP-01 to GAP-11)

**Found by:** `scripts/mutation_check.py`, which breaks one rule at a time and runs the whole suite against it. Real output against the Week 7 tests (the 33 caught lines left out):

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

| ID | Mutant | Severity | Why no test noticed | Fix (test) |
|---|---|---|---|---|
| **GAP-01** | **P11**: `perform_transition()` passes all the user's roles to the object check | **Security** | Nobody in the tests held MANAGER and FINANCE together. With the mutation, FINANCE's "all teams" scope would apply to a MANAGER-only action: a finance manager approves any team's leave. | `fiona` (MANAGER of Finance + FINANCE) in the action table: alice's PENDING request, `approve` must be `403 object` |
| GAP-02 | **P16**: the same mistake in `available_transitions` | Security (display) | Same | Action table, action-list check |
| GAP-03 | P14: the action list follows a transition into another workflow | Corrupted data only | The test checked the engine, not the list | One assertion added to `test_transition_pointing_into_another_workflow_is_never_used` |
| GAP-04 | T4: a transition stops updating `updated_at` | Correctness | Nothing compared timestamps | Lifecycle test |
| GAP-05 | A7: creating a request on an unusable workflow is a 500 | Robustness | No test made a workflow unusable after it had requests | `test_known_gap_deleting_a_role_in_use_strands_its_requests` |
| **GAP-06** | **A8: a new route with no permission check** | **Security** | Every access test named its route. A route nobody wrote a test for was invisible. | `test_every_api_route_has_an_access_rule` |
| GAP-07 | D2: initial-and-final state accepted by the validator | Robustness (500) | No case in the definition tests | New case `initial_and_final` |
| GAP-08 | D3: self-loop accepted | Correctness | Same | `self_loop` |
| GAP-09 | D4: duplicate transition accepted (then a 500 at the unique index) | Robustness (500) | Same | `duplicate_transition` |
| GAP-10, 11 | M1, M2: the admin form's two transition checks | Correctness | Only the "foreign state" check had a test | `test_transition_clean_refuses_impossible_moves` |

After the fixes, against the Week 8 suite:

```
44 of 44 mutants caught.
```

And the two PostgreSQL-only mutants, run by hand on the PostgreSQL sandbox (`--ds=settings_pg`):

```
T9   PG: no row lock on the request                             CAUGHT  1 failed, 251 passed in 16.11s
V7   PG: chain writers not serialised                           CAUGHT  2 failed, 250 passed in 15.50s
```

**Why coverage did not show these:** line coverage was 96% before. P11, P16, T4 and A8 are on lines that **do** run in many tests; what was missing was a test whose result depends on them. D2 to D4 and M1, M2 did show up as uncovered lines, which is how they were found.

---

## B. Bugs in my own test code

### BUG-01: a test passed alone and failed in the full suite

**What I did:** `test_every_api_route_has_an_access_rule` asks Django for every `/api/` route and the methods each offers, and compares with the route table. For a viewset, the methods come from `view.actions`.

**Real output:**

```
$ python -m pytest -q tests/test_permissions.py
61 passed in 3.82s

$ python -m pytest -q
E         Extra items in the left set:
E         ('HEAD', '/api/workflows/')
E         ('HEAD', '/api/audit/')
E         ('HEAD', '/api/requests/')
E         ('HEAD', '/api/audit/{id}/')
FAILED tests/test_permissions.py::test_every_api_route_has_an_access_rule - A...
1 failed, 243 passed, 3 skipped in 9.95s
```

**Cause:** DRF changes that dictionary the first time the view answers a request:

```
rest_framework/viewsets.py
105:            if 'get' in actions and 'head' not in actions:
106:                actions['head'] = actions['get']
```

`view.actions` is the same dict object the router created, so after any test has made a GET on a viewset, its routes "offer" HEAD too. Only routes that earlier tests had already called with GET showed it (four in that run). The test's answer depended on which tests ran before it.

**Fix:** compare only the five methods the table covers (GET, POST, PUT, PATCH, DELETE). Checked in three orders: alone (1 passed), full suite (249 passed), full suite in reverse file order (249 passed).

**Lesson:** a test that reads a library's runtime state is order-dependent unless that state is immutable. Run new tests alone **and** in the full suite.

### BUG-02: the first fix for BUG-01 looked at two classes only

**Found by reading, before running.** To find which methods a plain view offers, my first fix used `vars(view.cls) | vars(view.cls.__mro__[1])`: the view class and its first parent. `LoginView` gets `post` from simplejwt's `TokenViewBase`, two levels up, so the login route would have "lost" POST. A second attempt, `vars(view.cls).keys() | dir(view.cls)`, worked but was redundant. Final: `dir(view.cls)`, which lists every inherited attribute.

### BUG-03: parametrize ids came out as garbage

`ids="{0[0]}'s {0[1]}".format` was meant to name each case `alice's DRAFT`. pytest calls an `ids` function once per **argument value**, not per tuple, so it formatted the strings `"alice"` and `"DRAFT"` separately, giving:

```
FAILED tests/test_permissions.py::test_action_table[a's l-P's E] - AssertionE...
```

**Fix:** an explicit list, `ids=[f"{c}'s {s}" for c, s in ACTION_TABLE]`. Now `test_action_table[alice's PENDING]`.

### BUG-04: a "shorter" line in the review was wrong

**Found by a one-line check before running the tests.** In the review, I replaced an explicit mapping with `state.lower().removesuffix("d")` to turn APPROVED into `approve` and REJECTED into `reject`:

```
$ python3 -c "print('approved'.removesuffix('d'), 'rejected'.removesuffix('d'))"
approve rejecte
```

It would have made every REJECTED case in the action table fail with an `InvalidTransition`. **Fix:** back to an explicit lookup, `{"APPROVED": "approve", "REJECTED": "reject"}[state]`. **Lesson:** string tricks that depend on English spelling are not "concise", they are fragile.

---

## C. Environment (not project bugs)

### ENV-01: one PostgreSQL test failed because the sandbox database was SQL_ASCII

**Real output** (first baseline run on PostgreSQL):

```
E           psycopg.errors.UntranslatableCharacter: unsupported Unicode escape sequence
E           DETAIL:  Unicode escape value could not be translated to the server's encoding SQL_ASCII.
E           CONTEXT:  JSON data, line 1: {"z": 1, "a": [3, 2, 1], "nested": {"é...
FAILED tests/test_audit.py::test_awkward_payloads_hash_the_same_after_a_database_round_trip
1 failed, 271 passed in 17.01s
```

**Cause:** I created the sandbox cluster with `initdb` and no encoding option. In this container the default locale is `C`, which gives `SQL_ASCII`, and PostgreSQL refuses to store `é` inside `jsonb` in that encoding. **Fix:** `initdb -E UTF8 --locale=C.UTF-8`; `SHOW server_encoding` gives `UTF8`; 272 passed.

**Why it matters for Week 10/11:** audit payloads contain user-typed text (titles, comments, names). On a database that is not UTF-8, the first request with an accent in its title fails **inside the transition's transaction**, so the transition itself is refused. The test caught it, which is what it is for. Whatever creates the project's PostgreSQL database must make it UTF-8; check with `SHOW server_encoding;`.

### ENV-02: `pg_ctl: cannot be run as root`

The sandbox runs as root; PostgreSQL refuses. Ran `initdb` and `pg_ctl` as the `postgres` user (`runuser -u postgres`) on port 54329, as in earlier weeks.

### ENV-03: no `.env` in a fresh copy

```
ImportError: DJANGO_SECRET_KEY is not set. Copy .env.example to .env and set it, or set DJANGO_DEBUG=True for local development.
```

Expected: `.env` is git-ignored and not shipped. I wrote a local one for the sandbox (not copied back); the clean-room run used `DJANGO_DEBUG=True` instead.

---

## D. Code-review findings (from the refactor step)

### REVIEW-01: my helper duplicated a fixture

`client_for(api_client, user)` called `force_authenticate(user)` and returned the client. `conftest.as_user(user)` already does exactly that, and `as_user(None)` gives an anonymous client. Removed; 3 lines and one concept fewer.

### REVIEW-02: the formatter would have more than doubled a file

The first draft of `scripts/mutation_check.py` had 19 long lines (E501). `ruff format --line-length 110` fixed them by putting every field of every mutant on its own line:

```
  162 /tmp/mc.bak
  391 scripts/mutation_check.py
```

Rejected. Instead, the mutants are grouped by file, so the file name is no longer repeated on all 44 entries, and the few long ones wrap onto a second line: **175 lines**, lint-clean.

### REVIEW-03: an unknown mutant id "passed"

```
$ python scripts/mutation_check.py NOPE
0 of 0 mutants caught.          (exit status 0)
```

A typo in an id would look like success in a script or CI. Now:

```
Unknown mutant id(s): NOPE      (exit status 2)
```

### REVIEW-04: module-level loop variables

The final-state rows of the action table were added by a `for` loop at module level, which left `_creator` and `_final` behind as module variables. Replaced by one `ACTION_TABLE |= {...}` with a comprehension.

### REVIEW-05: smaller items

- `E, M, F, A` role aliases at module level; `A` was never used. Removed; fiona's roles are spelled out.
- `request_in()` decided which transitions to run with a loop and a two-part condition. Two plain `if` statements instead (and BUG-04 on the way).
- The action table's columns were aligned, so it can be read as a table.

### LINT-01: ruff

`ruff check --select F,E,W,B,UP,DJ,SIM,I --line-length 110` on every test file and the new script:

- 7 long lines (E501) in this week's tests, plus 2 that were already there in files I changed (`test_workflow_admin.py:110`, `test_workflow_api.py:100`): all wrapped.
- 3 unused imports (F401) left behind by removed tests (`RoleName` in `test_workflow_api.py`; `RequestHistory`, `NotPermittedOnRequest` in `test_audit.py`): removed with `--fix`.
- 19 long lines in the first draft of the script: REVIEW-02.

Final: `All checks passed!`. Not touched: 1 long line in `scripts/smoke_week3.py` and 5 in `scripts/smoke_week4.py` (earlier weeks' files, not changed this week).

---

## E. Findings about the application (pinned by tests, not changed)

### FIND-01: deleting a role strands its requests permanently

Week 7 recorded that deleting a role silently removes it from every transition (Week 7 LATENT-07). This week's test shows it is worse: **re-creating a role with the same name does not repair anything**, because the new row has a new id and the transitions pointed at the old one. The pending request can never be approved again; the only way out is copying the workflow. New requests on that workflow are refused with a clean 400 (`needs at least one allowed role`), which is the one good part.

Pinned by `test_known_gap_deleting_a_role_in_use_strands_its_requests`. **Recommended fix at the start of Week 9:** refuse to delete a role while any transition uses it.

### FIND-02: changing a request directly in its table goes unnoticed

Shown live in Week 7; now a test (`test_known_limit_editing_a_request_in_its_own_table_goes_unnoticed`). The API says REJECTED, the last audit entry says APPROVED, verification says valid.

### FIND-03: DRF serves every route twice

The router also serves each of its 9 routes with a format suffix (`/api/requests.json`, `/api/audit/verify.json` and so on: 9 more URL patterns). They reach the same views with the same permission classes, so they are not a hole. The route table skips them on purpose; a future view that behaved differently by format would not be covered.

### FIND-04: two admin list pages have never been loaded by a test

Coverage, `accounts/admin.py` lines 17, 21 and 49: the member count on the Teams list and the Roles column on the Users list. If either crashed, no test would notice. Outside this week's scope.

---

## F. Performance (measured)

| Measured | Week 7 suite | Week 8 suite |
|---|---|---|
| Full suite, SQLite | 9.3 s (272 tests) | 8.6 to 9.9 s (252 tests) |
| Full suite, PostgreSQL | 15.6 s | 16.8 to 17.6 s |
| The action table (8 tests, 192 actions, 64 detail reads) | | 1.4 s |
| `scripts/mutation_check.py` (44 full-suite runs, 4 cores) | | 1 min 47 s |

Fewer tests, about the same time: each table test does more work than the tests it replaced.

---

## G. Latent issues (open)

| ID | Issue | Fix by |
|---|---|---|
| LATENT-01 | The 44 mutants are hand-written by the person who wrote the tests; they find the holes I thought to look for. A mechanical tool (mutmut) would generate hundreds. | One run before the final report (Week 12) |
| LATENT-02 | Both tables cover the leave workflow only. A new workflow's rules are not forced into them. | Week 9: add the expense workflow to `ACTION_TABLE` |
| LATENT-03 | The 3 PostgreSQL-only tests skip on SQLite, so a regression in the row lock or the chain lock passes a local run. | Week 10 (PostgreSQL becomes the default) |
| LATENT-04 | Admin list pages for teams and users untested (FIND-04). | When the admin site is next touched |
| LATENT-05 | The route table checks status codes, not response bodies; a field leak would pass it. | Accepted; visibility and `/api/me/` fields are tested elsewhere |
| LATENT-06 | The tables undo each action with a savepoint. Code run after commit (`on_commit`, a task queue) would never fire inside them. | When such code is added (report 8.2, notifications) |

### Carried over from Week 7

| From | Item | Status |
|---|---|---|
| Week 7 LATENT-01 | Tail deletion and full rewrite undetected | Unchanged; pinned by two tests |
| Week 7 LATENT-02 | The chain protects the log, not the data | Unchanged; **now pinned by a test** (FIND-02) |
| Week 7 LATENT-07 | Deleting a role breaks locked workflows | Unchanged; **now pinned by a test, and worse than recorded** (FIND-01) |
| Week 7 LATENT-03..06, 08..12 | Unkeyed hash, bulk updates bypass account audit, group permissions and admin workflow edits not audited, linear verification, ADMIN holds every key, names kept forever, no alerting, empty throttle rate | Unchanged |
