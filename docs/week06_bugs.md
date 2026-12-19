# FlowGuard Week 6 bug and error log

Every error, failure or surprise during Week 6, including the code review and refactor, with the real output, the cause and the fix. Nothing is invented. Items found by **reading the code** (no failing run) are labelled that way.

## Summary

| ID | Type | Found by | Status |
|---|---|---|---|
| CHANGE-01 | 4 tests changed because of the new ADMIN escalation rule | First test run (by design) | Tests updated |
| **BUG-01** | **The report's chain lock lost 5 of 8 concurrent writers on PostgreSQL** | **PostgreSQL concurrency test** | **Fixed; 5/5 runs pass** |
| BUG-02 | `bulk_update` refusal broke the test's transaction | Test run during refactor | Fixed in the test |
| BUG-03 | Smoke script addressed audit entries by a number the API never shows | Reading my own script before running it | Fixed: entries looked up by `sequence` |
| BUG-04 | Week 5 smoke script failed after the escalation change | Live run | Expectation updated |
| DESIGN-01 | The report's `\|\|` hash formula is ambiguous if taken literally | Reading the spec, before coding | Designed out; test pins it |
| REVIEW-01..05 | Duplicated field list, double query work, duplicated checks | Code review | Fixed |
| LINT-01 | 1 unused import, 7 long lines | ruff | Fixed |
| ENV-01 | PostgreSQL sandbox, login throttle | Build environment | Not a project bug |
| LATENT-01..10 | Design gaps | Review | Open, with target week |

The SQLite run was green from the start. As in Weeks 4 and 5, the most important finding (BUG-01) only appeared on PostgreSQL.

---

## A. Expected changes

### CHANGE-01: four tests changed because of the ADMIN rule

**Found:** first run after adding the rule decided after Week 5 (a manager's own request is reviewed by ADMIN). **These were predicted before the run.**

```
FAILED tests/test_history.py::test_history_query_count_is_constant - Failed: ...
FAILED tests/test_permissions.py::test_manager_cannot_approve_own_request - A...
FAILED tests/test_permissions.py::test_a_manager_started_workflow_can_still_be_submitted
FAILED tests/test_transitions.py::test_request_list_query_count_is_constant
4 failed, 177 passed, 1 skipped in 4.34s
```

| Test | Before | After | Why |
|---|---|---|---|
| List query count | 4 | 5 | The rule needs each creator's roles: one more prefetch query, still constant |
| History query count | 5 | 6 | Same prefetch |
| bob approves his own request | 403 `not_permitted_on_request` | 403 `role_not_permitted`, "requires ADMIN" | The step now belongs to ADMIN, so the role check refuses first |
| Manager-started "Hiring" workflow | bob approves mona's request | ADMIN approves it | mona holds MANAGER, so her request escalates |

Each test was updated with a comment saying why. Three new tests cover the rule itself (ADMIN approves bob's request; nobody else can; an ADMIN still never reviews their own request).

---

## B. Bugs

### BUG-01: the report's chain lock lost 5 of 8 concurrent writers on PostgreSQL

**Severity:** high. In production, 5 of 8 people acting at the same moment would get a 500, and their action would be rolled back.

**Found:** `test_concurrent_writers_never_fork_or_lose_the_chain` on the PostgreSQL sandbox. I suspected it from PostgreSQL's documented locking rules and built the report's design first, so that a test, not my opinion, would decide.

**The report's design (4.4):** "The writer therefore locks the latest audit row inside the transaction." First version:

```python
last = AuditEntry.objects.select_for_update().order_by("-sequence").first()
```

**Real output:**

```
E       Left contains 5 more items, first extra item: 'IntegrityError(\'duplicate key value violates
        unique constraint "audit_auditentry_sequence_key"\nDETAIL:  Key (sequence)=(2) already exists.\')'
FAILED tests/test_audit.py::test_concurrent_writers_never_fork_or_lose_the_chain
1 failed, 216 passed in 9.33s
```

Counted over 3 runs: `errors=5 entries=4` every time. Eight requests were created at once; only 3 survived.

**Cause:** under PostgreSQL's default isolation (read committed), writer B waits for writer A's lock on the latest row, entry 1. When A commits entry 2 and releases the lock, B gets **entry 1 back**: the row it waited for, re-checked, and still valid. B's query was planned before entry 2 existed, so B never sees it. B computes sequence 2 again and the unique constraint refuses it. The constraint prevented a **fork**, which is good. But every losing writer's whole action (the request, its history) is rolled back and the user gets an error.

A second case has no row to lock at all: the very first entry. A dedicated test (`test_concurrent_first_entries_on_an_empty_chain`) with the report's design: `errors=6 entries=2`.

**Fix:** one PostgreSQL **advisory lock** for the whole chain, taken **before** reading the latest entry:

```python
def _lock_chain() -> None:
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [CHAIN_LOCK_ID])
```

The lock is held until the transaction commits or rolls back. Once B holds it, B's **next** query starts a fresh snapshot and sees A's committed entry. SQLite takes no lock here: it allows one writer at a time.

**Evidence:**

```
with the fix, 5 runs:                      1 passed (x5)
whole suite on PostgreSQL:                 218 passed
report's row lock, both race tests:        2 failed
mutation M17 (advisory lock removed):      2 failed (221 passed on the final suite)
```

**Deviation from the report:** recorded in `PROJECT_STATE.md` (#12). The report's goal ("entries are appended strictly one after another") is met; its mechanism is not used, because it does not meet that goal on PostgreSQL.

**Lesson:** the same family as Week 4's BUG-04: PostgreSQL's re-check after a lock wait does not behave like "wait, then read the latest state". Three weeks running, the riskiest concurrency code passed SQLite and failed PostgreSQL.

---

### BUG-02: refusing `bulk_update` broke the test's transaction

**Found:** test run during the refactor, after adding `bulk_update` to the append-only checks.

**Real output:**

```
E           django.db.transaction.TransactionManagementError: An error occurred in the current transaction.
            You can't execute queries until the end of the 'atomic' block.
FAILED tests/test_audit.py::test_entries_cannot_be_changed_or_deleted_through_django[bulk_update]
1 failed, 218 passed, 3 skipped in 5.60s
```

**Cause:** the refusal **worked**. Django runs `bulk_update` inside its own `transaction.atomic(savepoint=False)`, so an exception there marks the surrounding transaction (the test's) as broken, and the next query fails. This is Week 4's BUG-02 again, with a different Django method.

**Fix:** each attempt runs in its own savepoint in the test: `with pytest.raises(AuditImmutableError), transaction.atomic():`.

---

### BUG-03: the smoke script asked for entries by a number the API never shows

**Found:** reading `scripts/smoke_week6.py` before its first run. **No failing run.**

The script built `PUT /api/audit/{sequence}/`, but the detail route used the database **id**, and the API output has no `id` field. In a fresh database id and sequence happen to be equal, so the check would have passed by luck and broken later.

**Fix:** `lookup_field = "sequence"` on the viewset. `/api/audit/26/` now means "entry 26 in the chain", which is how people refer to entries. New test: `test_one_entry_is_addressed_by_its_sequence`.

---

### BUG-04: the Week 5 smoke script failed after this week's rule change

**Found:** the live run. **The test suite did not catch it**, because the suite had already been updated (CHANGE-01) and smoke scripts are not part of it.

```
=== smoke_week5
[FAIL] bob approves their own request -> 403 not_permitted_on_request  (HTTP 403: 'approve' requires one of these roles: ADMIN.)
1 check(s) FAILED.
```

**Cause:** the Week 5 script expected the Week 5 error code. Since this week the step belongs to ADMIN, the role check answers first. Still a 403; the behaviour change is intended.

**Fix:** the check now asserts 403 only, with a comment, and the old `[GAP ]` line is now an `[INFO ]` line saying ADMIN approves since Week 6. Re-run: 14/14.

**Lesson:** smoke scripts are tests too, and nothing runs them automatically. Every week's live run re-runs all earlier scripts for this reason.

---

### DESIGN-01: the report's hash formula is ambiguous if taken literally

**Found:** reading the report (4.4) before writing any code. **No failing run.**

The report writes `hash(n) = SHA256(prev_hash || sequence || actor_id || ...)`. If `||` means plain concatenation, sequence 1 with actor 23 and sequence 12 with actor 3 both become `"...123..."`, and produce **the same hash**. Someone could move digits between neighbouring fields without breaking the chain.

**Design:** the fields are hashed as **one canonical JSON list** (`["...", 1, 23, ...]` versus `["...", 12, 3, ...]`), which cannot run together. Test `test_fields_cannot_run_into_each_other` pins it; mutation M6 (switch to plain concatenation) is caught. Recorded as deviation #11.

---

## C. Code-review findings (from the refactor step)

### REVIEW-01: the hashed field list written three times

`compute_hash()` took the 8 fields as keyword arguments, listed them again in its body, and `entry_hash()` copied all 8 from an entry. Three lists to keep in step; one forgotten field would make every stored hash disagree with the verifier. Now there is one function, `entry_hash(entry)`. Tests build an unsaved `AuditEntry(**fields)` instead.

### REVIEW-02: `create_request` built the workflow definition twice

`workflow_problems()` built it to validate, then `definition_sha256()` built it again to fingerprint. Measured with Django's query counter:

```
Week 5 final:          create_request = 10 queries
Week 6 before review:  create_request = 17 queries
Week 6 after review:   create_request = 14 queries
```

`workflow_problems()` now accepts a definition the caller already has. The remaining 4 over Week 5 are the audit write (latest entry, insert) and the savepoint pair of the new `@transaction.atomic`.

### REVIEW-03: the ADMIN check written twice

`IsAdminRole` (new) and `IsAdminRoleOrReadOnly` (Week 3) each tested "authenticated and holds ADMIN". `IsAdminRoleOrReadOnly` now extends `IsAdminRole` and only adds the read-only exception.

### REVIEW-04: a signals module just to refuse deletes, and `update()` left open

The first version used a `pre_delete` signal in `audit/signals.py`, registered from `AppConfig.ready()`. A custom QuerySet does the same with no extra module, **and** can refuse `QuerySet.update()` and `bulk_update()`, which send no signals. That closes the last Django back door. Raw SQL remains, and catching it is the hash chain's job. The tamper test now uses raw SQL, which is also more realistic.

### REVIEW-05: smaller items

- `hashlib` was imported in `workflows/services.py` only to hash a definition. Both apps now use `audit.services.sha256_json()`.
- Audit admin: three permission methods became one method plus aliases (the Week 5 inline pattern).
- `write_entry`: two conditional expressions became one tuple: `sequence, prev_hash = (...) if last else (1, GENESIS_HASH)`.

### LINT-01: ruff

`ruff check --select F,E,W,B,UP,DJ,SIM,I --line-length 110`: first pass found `F401` (unused `create_workflow` import in `tests/test_audit.py`) and 5 `E501` long lines; 2 more long lines came with the lookup change. All fixed. Final: `All checks passed!` on every file changed this week.

---

## D. Environment notes (not project bugs)

- The PostgreSQL check used the same sandbox as Week 5: local PostgreSQL 16.15 on port 54329 in `/tmp/pgfg4`, with a settings file outside the project. The project still uses SQLite until Week 10.
- Live run: the five smoke scripts make 19 logins (2 + 2 + 5 + 5 + 5), so the throttle was raised with `LOGIN_THROTTLE_RATE=100/min` in the environment. No project file changed.
- Final re-check before writing the docs (final code, nothing changed): SQLite `220 passed, 3 skipped in 5.24s`; PostgreSQL `223 passed in 9.23s`; 18 of 18 mutations caught again; fresh live run 59 of 59 smoke checks (Week 3's script has 7 checks), 0 server 500s. While checking the walkthrough's claim that ADMIN gains nothing on an employee's request, I wrote a new test for it, then removed it: the Week 5 role-matrix case `admin-approve-403` already proves it (a mutation that escalates for every creator fails that case and 2 others).
- The clean-room rebuild used a fresh venv from `requirements.txt` only. **No new dependency** was needed: hashing and JSON are Python's standard library (report 2.4).

---

## E. Latent issues (open)

Full reasoning is in `week06_walkthrough.md`, "Where this design will fail".

| ID | Issue | Fix by |
|---|---|---|
| LATENT-01 | **Role, team and user changes are not audited.** Granting someone ADMIN is the most security-relevant event in the system and leaves no entry. | Your decision; recommended as Week 7's first step |
| LATENT-02 | Workflow edits and activation in the admin site are not audited. Partly covered: each request's entry fingerprints the rules it ran under. | With LATENT-01 |
| LATENT-03 | A complete rewrite of the chain cannot be detected (report 4.4). | Future work: anchoring |
| LATENT-04 | One lock for the whole chain: every audited action in the system commits one after another. | Fine at this scale; future work |
| LATENT-05 | ADMIN defines workflows, approves managers' requests **and** reads the audit trail that records those approvals. | Your decision |
| LATENT-06 | `title` and `comment` are free text, stored forever in an append-only log. | Your decision (privacy) |
| LATENT-07 | `/api/audit/` is not paginated and grows forever. | Week 10 |
| LATENT-08 | On SQLite, simultaneous writes can fail with "database is locked" (never a fork). | Week 10 (PostgreSQL) |
| LATENT-09 | The database user can still `UPDATE` and `DELETE` audit rows; only Django refuses. | Week 10/11: revoke those privileges |
| LATENT-10 | Both concurrency tests run on PostgreSQL only. | Week 10 |

### Carried over from Week 5

| From | Item | Status |
|---|---|---|
| Week 5 LATENT-01 | A team's only manager cannot get their own request approved | **Closed**: ADMIN reviews it |
| Week 5 LATENT-03 | History does not record the acting team or roles | **Closed in the audit log**: `actor_team`, `acting_roles` |
| Week 5 LATENT-07 | History is editable | **Covered**: each transition's entry is chained; Week 7 detects edits |
| Week 5 LATENT-02, 04, 05, 06, 08, 09 | Teamless requests, `ROLE_SCOPE` in code, no withdraw, broad visibility, history paging, PostgreSQL-only tests | Unchanged |
