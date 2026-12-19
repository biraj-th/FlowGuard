# FlowGuard Week 7 bug and error log

Every error, failure or surprise during Week 7, including the code review and refactor, with the real output, the cause and the fix. Nothing is invented. Items found by **reading the code** (no failing run) are labelled that way.

## Summary

| ID | Type | Found by | Status |
|---|---|---|---|
| CHANGE-01 | 5 Week 6 tests assumed the chain starts with the workflow | First test runs (by design) | Tests updated |
| **BUG-01** | **A new base class silently changed `User`'s Meta and asked for a migration** | `makemigrations --check` | **Fixed** |
| **BUG-02** | **`seed_demo` wrote two entries per new user, one claiming a password change** | **Live run** | **Fixed; test + mutation M18** |
| **BUG-03** | **Removing a role a user never held was logged as "removed"** | **Checking a claim while writing the docs** | **Fixed; test + mutation M19** |
| BUG-04 | Three mistakes in my own new tests | Test runs | Fixed in the tests |
| BUG-05 | Clean-room run failed 1 test: a variable leaked from my shell | Clean-room rebuild | Test now pins its own rate |
| REVIEW-01..06 | Wasted query at every admin sign-in, a redundant line, an untested rule, and smaller items | Code review, mutation checks | Fixed |
| LINT-01 | Long lines, 1 false-positive model warning | ruff | Fixed |
| PERF-01 | Creating a user now costs 10 queries instead of 3; the suite runs 60 to 100% longer | Measurement | Accepted, see below |
| ENV-01 | Sandbox database role name | Build environment | Not a project bug |
| LATENT-01..12 | Design gaps | Review | Open, with target week |

The headline: both real audit bugs (BUG-02, BUG-03) made the log **say something false**: a password change that never happened, a role removal that never happened. A tamper-evident log that records false events is evidence against the wrong person. Neither was caught by the first set of tests; one came from the live run, the other from refusing to write an unverified sentence in the walkthrough.

---

## A. Expected changes

### CHANGE-01: Week 6 tests assumed the chain starts with the workflow

Since this week, creating the `org` fixture's teams, roles and users writes about 19 entries **before** the workflow. Three Week 6 tests counted from entry 1:

```
E       AssertionError: assert [('role.creat...', None), ...] == [('workflow.c... <User: bob>)]
E         At index 0 diff: ('role.created', None) != ('workflow.created', None)
E         Left contains 19 more items, first extra item: ('team.created', None)
FAILED tests/test_audit.py::test_every_action_creates_a_chained_entry - Asser...
FAILED tests/test_audit.py::test_admin_reads_the_chain_in_order - assert [1, ...
FAILED tests/test_audit.py::test_one_entry_is_addressed_by_its_sequence - Ass...
3 failed, 217 passed, 3 skipped in 7.82s
```

And on PostgreSQL, the two race tests:

```
E       assert 28 == (1 + 8)
E       assert 27 == 8
FAILED tests/test_audit.py::test_concurrent_writers_never_fork_or_lose_the_chain
FAILED tests/test_audit.py::test_concurrent_first_entries_on_an_empty_chain
```

**Fix:** the tests now look at the **last** entries, count relative to a starting point, or (empty-chain test) delete the account entries with plain SQL first. Every assertion about the chain itself (`assert_chain_intact`) still covers the whole chain.

`scripts/smoke_week6.py` checked "entry 1 is seed_demo's workflow". I updated that line **before** the live run, because the cause was the same: entry 1 is now `role.created` (or `workflow.created` on a database older than this week).

---

## B. Bugs

### BUG-01: a new base class silently changed `User`'s Meta

**What I did:** made `User` inherit from a new abstract model, `SavedInTransaction`, listed first: `class User(SavedInTransaction, AbstractUser)`.

**Real output:**

```
$ python manage.py makemigrations --check --dry-run
Migrations for 'accounts':
  accounts/migrations/0002_alter_user_options.py
    ~ Change Meta options on user
```

**Cause:** a Django model without its own `Meta` inherits the `Meta` of its **first** abstract parent. `SavedInTransaction.Meta` (only `abstract = True`) replaced `AbstractUser.Meta`, which carries `verbose_name = "user"` and friends. Nothing would have failed at runtime; the admin labels would have changed and an unwanted migration would have been generated.

**Fix:** first, the base order (`AbstractUser` first). Then, in the review (REVIEW-02), `SavedInTransaction` became a plain mixin that is not a model at all, so it has no `Meta` to leak. Result: `No changes detected`.

**Lesson:** always run `makemigrations --check` after touching a model's bases, even when no field changed.

### BUG-02: `seed_demo` wrote two entries per new user, one claiming a password change

**Found by:** the first live run. Reading the trail afterwards:

```
12 user.changed None {'name': 'alice', 'changes': {'team': [None, 'Engineering'], 'password': 'changed'}}
13 user.roles_added None {'name': 'alice', 'roles': ['EMPLOYEE'], 'now': ['EMPLOYEE']}
```

alice was **created** a moment earlier (entry 11, with no team), then "changed": team set and "password changed". Every test passed, because the entries were technically correct.

**Cause:** Week 2's `seed_demo` created each user with `get_or_create()` (one save, no password, no team), then set the password and team and saved again.

**Why it matters:** an auditor reading "password changed" right after creation would reasonably ask who reset it. The log was accurate about the code, and misleading about what happened.

**Fix:** a new user is built in memory, given its password, team and flags, and saved **once**. One `user.created` entry with the team in it. The test `test_seed_demo_is_audited_once_and_keeps_the_chain_intact` now asserts there is no `user.changed`. Mutation M18 (back to two saves) is caught.

### BUG-03: removing a role a user never held was logged as "removed"

**Found by:** checking a sentence before putting it in the walkthrough. I ran a probe:

```python
org.alice.roles.remove(roles[RoleName.FINANCE])  # alice never held FINANCE
```

```
PROBE [('user.roles_removed', {'name': 'alice', 'roles': ['FINANCE'], 'now': ['EMPLOYEE']})]
```

**Cause:** Django's `remove()` sends the IDs it was **asked** to remove, whether or not they were linked. The handler wrote them as they came.

**Fix:** before any removal (`pre_remove`, and `pre_clear` as before), the handler reads which of them are **actually held**, and records only those. This also merged the separate `clear()` handling into the same branch. New test `test_removing_a_role_nobody_held_writes_nothing` (both directions). It fails on the earlier code (`assert [('user.roles...'EMPLOYEE']})] == []`); mutation M19 is caught.

### BUG-04: three mistakes in my own new tests

All three were wrong expectations in a test, not wrong code:

```
E       AssertionError: assert False
E        +  where False = login(username='admin', password='pass-1234!')
```
The test used a made-up password instead of the fixtures' `PASSWORD`.

```
E         At index 1 diff: ('user.user_permissions_added', ['Accounts | user | Can change user'])
                        != ('user.user_permissions_added', ['accounts | user | Can change user'])
```
Django names a permission with the app's display name ("Accounts"), not its label.

```
E       AssertionError: assert None == 'Engineering'
```
The seed test read the **first** `user.created`, which is admin (no team), not alice. It now looks users up by name.

### BUG-05: the clean-room run failed one test because of my shell

**Real output** (first clean-room run):

```
1 failed, 268 passed, 3 skipped in 9.17s
```

Three re-runs passed. The failing test was `test_login_is_throttled_after_ten_attempts_per_minute`. **Cause:** the same shell had just run the live server with `LOGIN_THROTTLE_RATE=100/min` exported. With that variable, Week 6's code fails exactly the same way:

```
FAILED tests/test_auth.py::test_login_is_throttled_after_ten_attempts_per_minute
1 failed, 219 passed, 3 skipped in 5.81s
```

So it was not a Week 7 regression. It was still a real weakness: **the suite depended on the developer's environment.** A `.env` with a different rate would make a correct project look broken.

**Fix:** the test pins the rate it tests (`monkeypatch.setitem(ScopedRateThrottle.THROTTLE_RATES, "login", "10/min")`). It now passes with the variable unset (14 passed) and with `100/min` (14 passed). The final clean-room run was done with the variable removed: `269 passed, 3 skipped`.

While checking this I found LATENT-12: an **empty** `LOGIN_THROTTLE_RATE=` breaks every login:

```
     11 E       ValueError: not enough values to unpack (expected 2, got 1)
```

---

## C. Code-review findings (from the refactor step)

### REVIEW-01: a wasted query at every admin sign-in

`_record_save` built a snapshot of the user (which loads their **team**) **before** checking whether anything needed recording. Django saves `last_login` at every admin sign-in, so each sign-in paid one query for nothing. I made the test strict (user loaded fresh, as a sign-in loads it) and ran it on the pre-refactor code:

```
E               Failed: Expected to perform 1 queries but 2 were done (add -v option to show queries)
```

**Fix:** the snapshot is taken only when there is something to compare. Mutation M3 confirms the test guards it.

### REVIEW-02: abstract model base replaced by a plain mixin

`SavedInTransaction` was an abstract model. That caused BUG-01 and a ruff false positive:

```
accounts/models.py:82:7: DJ008 Model does not define `__str__` method
```

(`User` gets `__str__` from Django's `AbstractBaseUser`.) As a plain class listed first in the bases, it does the same job, has no `Meta` to leak, and is three lines shorter.

### REVIEW-03: the verification loop

The first version used an `if/elif/else` with `continue` and a tuple assigned in each branch. It now asks a small function, `_link_problem()`, "why can this entry not follow the previous one?", and the loop reads in three lines. Three lines longer; easier to read, and each check is a plain `if` that a mutation can target.

### REVIEW-04: a redundant line, found by a surviving mutation

Mutation M17 (first round) removed `lookup_value_regex = r"\d+"` from the audit viewset, expecting `/api/audit/latest/` to become a 500. It **survived**:

```
MISSED  M17 entry route takes any text: 268 passed, 3 skipped in 9.09s
```

DRF's `get_object_or_404` already turns a non-numeric lookup into a 404, and the router matches `verify` before the entry route. The line did nothing, so it was removed. The test stays, renamed `test_a_word_where_an_entry_number_belongs_is_404_not_500`.

### REVIEW-05: an untested rule

Planning the mutations showed that **no test checked that entry #1 points at the genesis hash**. A verifier that skipped that check would have passed every test. Added `test_the_first_entry_must_start_from_the_genesis_hash`; mutation M14 is caught.

### REVIEW-06: smaller items

- The middleware became a function (Django's documented style for simple middleware), one line shorter.
- A PostgreSQL test emptied the chain with Django's **private** `QuerySet._raw_delete()`. Replaced by a plain `DELETE` statement.
- A tamper test rebuilt a whole `AuditEntry` from its fields to re-hash it; it now edits the loaded entry and hashes that.

### LINT-01: ruff

Long lines (E501): 2 in application code and 12 in this week's tests and demo script at the first count, plus a few that appeared while editing during the review; and the DJ008 warning above. All fixed. Final: no findings outside generated migrations.

---

## D. Performance (measured, accepted)

### PERF-01: auditing accounts makes user creation and the tests slower

| Measured | Week 6 | Week 7 |
|---|---|---|
| Queries to create one user with 2 roles | 3 | **10** |
| Queries to build the `org` test fixture (6 users, 3 teams, 4 roles) | 27 | **73** |
| Full suite, SQLite | 5.5 s | 8.4 to 11.5 s |
| Full suite, PostgreSQL | 10.3 s | 18 to 22 s |

Where the 7 extra queries go: each audit entry reads the latest entry and inserts one row (2), plus the advisory lock on PostgreSQL; a role grant names the roles and reads the user's roles afterwards for the `now` field (2); and Django stops using its fast path for `add()` once anyone listens to the signal (1).

**Accepted**, because in production users and roles change rarely and by hand. The cost lands on tests that create many users. Reducing it would mean dropping the `now` field or caching, neither worth the complexity.

### Verification speed (benchmark, not a test)

A valid chain built with `bulk_create`, then `verify_chain()` timed, on this machine (4 CPUs):

```
SQLite:      BENCH n=10000: verify 0.14s = 14.3 us/entry
             BENCH n=100000: verify 1.43s = 14.3 us/entry
PostgreSQL:  BENCH n=10000: verify 0.18s = 18.5 us/entry
             BENCH n=100000: verify 1.64s = 16.4 us/entry
```

Linear, as the report says (8.1): about **15 seconds per million entries**. A web worker with a 30-second timeout (Gunicorn's default, likely in Week 11) fails at roughly 2 million entries. LATENT-08.

---

## E. Environment notes (not project bugs)

- **ENV-01:** creating the sandbox database as role `postgres` failed: `FATAL: role "postgres" does not exist`. The sandbox cluster's superuser is `fg`. Because my command chained steps with `&&` and a pipe, `migrate` then ran against a missing database and printed a traceback (`database "flowguard" does not exist`). Re-run with `-U fg`; the PostgreSQL live demo then passed.
- The live runs export `LOGIN_THROTTLE_RATE=100/min` (19 logins across five smoke scripts, plus 3 in the demo). BUG-05 shows why that must not leak into test runs.

---

## F. Latent issues (open)

Full reasoning is in `week07_walkthrough.md`, "Where this design will fail".

| ID | Issue | Fix by |
|---|---|---|
| LATENT-01 | **Removing the newest entries, or rewriting the chain from any point with recomputed hashes, is not detected** (pinned by two tests). Needs an anchor outside the database. | Your decision: anchoring (report 8.2) |
| LATENT-02 | **The chain protects the log, not the data.** Setting a request to REJECTED directly in SQL leaves the chain valid (shown live). | Your decision: a reconciliation check (history and requests against the log) |
| LATENT-03 | The hash has no secret key. Anyone who can write to the database and read this code can forge valid entries. An HMAC with a key held outside the database would require stealing that key too. | Your decision |
| LATENT-04 | `QuerySet.update()`, `team.members.add()` (it uses `update()`), `bulk_create()`, `loaddata` and raw SQL change users without an entry (pinned by a test). Nothing in the project or the admin site uses them on users. | Accepted; recorded |
| LATENT-05 | Changes to a **group's** permissions are not audited (only a user's groups and permissions). Django admin's own `LogEntry` table is not chained. | With LATENT-06 |
| LATENT-06 | Workflow edits in the admin site are still not audited (Week 6 LATENT-02). | Your decision |
| LATENT-07 | Deleting a role silently removes it from every transition, including those of locked workflows (a hole in Week 4's lock). Probe: `approve allowed_roles before=['MANAGER'] after=[]; workflow has requests: True`, so nobody can approve any more. It is now **audited** (`role.deleted`), not **prevented**. | Week 8 or 8 |
| LATENT-08 | Verification takes about 15 s per million entries; an HTTP worker timeout ends it around 2 million. Use `manage.py verify_audit_chain` for big logs. | Future work: checkpoints (report 8.2) |
| LATENT-09 | ADMIN reads, verifies **and** is recorded in the trail (Week 6 LATENT-05). | Your decision |
| LATENT-10 | Usernames and team names stay in the log forever (emails and passwords do not). | Accepted (privacy note) |
| LATENT-11 | Nobody is alerted when verification fails unless someone runs it. The command exits 1 for cron, but nothing schedules it yet. | Week 11 (deployment) |
| LATENT-12 | An empty `LOGIN_THROTTLE_RATE=` in the environment breaks every login with a `ValueError` (Week 2 setting). | Week 11 (`.env`) |

### Carried over from Week 6

| From | Item | Status |
|---|---|---|
| Week 6 LATENT-01 | Role, team and user changes not audited | **Closed** (this week's first step) |
| Week 6 LATENT-02 | Workflow edits in the admin site not audited | Open, now Week 7 LATENT-06 |
| Week 6 LATENT-03 | A complete rewrite is undetectable | Open, now pinned by a test (LATENT-01) |
| Week 6 LATENT-04, 06, 07, 08, 10 | One chain lock, free text kept forever, `/api/audit/` unpaginated, SQLite "database is locked", PostgreSQL-only tests | Unchanged |
| Week 6 LATENT-05 | ADMIN holds every key | Unchanged (LATENT-09) |
| Week 6 LATENT-09 | The database user can still UPDATE/DELETE audit rows | Unchanged; this week's demo is exactly that attack |
