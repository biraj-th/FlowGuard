# FlowGuard Week 6 walkthrough: ADMIN escalation and the hash-chained audit log

**Done when (from the plan):** every action creates a chained entry.

**Status: done and verified.**

- Creating a workflow, creating a request and every transition now append one `AuditEntry`. Each entry stores the SHA-256 hash of the one before it, back to a genesis value of 64 zeros.
- The action and its entry are saved in **one transaction**: if the audit write fails, the action is rolled back (TC16, NFR4).
- Only ADMIN can read the trail (`GET /api/audit/`, `GET /api/audit/{sequence}/`). Nobody can change it through the API (405, TC17) or through Django (`save`, `delete`, `update`, `bulk_update` all refuse).
- The live smoke script recomputed every hash on the **client side** (20 entries on a fresh database), using only Python's standard library, and every one matched.
- First, the decision taken after Week 5: **a manager's own request is reviewed by ADMIN**, because each team has exactly one manager.

**Test results on the final, shortened code:**

| Database | Result |
|---|---|
| SQLite (project default) | **220 passed**, 3 skipped (PostgreSQL-only concurrency tests) |
| PostgreSQL 16 (sandbox check, not a project change) | **223 passed** |

Week 5 ended at 182 tests; Week 6 ends at 223 (41 more: 39 in the new `tests/test_audit.py`, 2 in `tests/test_permissions.py`).

All 18 deliberate code breakages (mutations) were caught. The 5 smoke scripts (Weeks 2 to 6) passed 59 of 59 checks against a live server, with no 500s. The clean-room rebuild (fresh venv, `requirements.txt` only) gives the same 220/3.

**Code review result:** Week 6's application code went from **266 to 262 added lines (−2%)**, net **251 to 237 (−6%)**, with zero regressions. Creating a request went from **17 to 14 queries**. The review also closed a gap: `QuerySet.update()` on audit entries is now refused.

**The most important finding:** the report's own locking design for the chain (4.4) **lost 5 of 8 simultaneous writers on PostgreSQL**. It is replaced, with evidence (Step 6).

Every output quoted below was captured during the real build on 13 Dec 2026. The final test, mutation and smoke results were re-run once more on the final code just before writing this file.

---

## Contents

1. [Decisions taken this week (and how to reverse them)](#1-decisions-taken-this-week-and-how-to-reverse-them)
2. [Files added and changed](#2-files-added-and-changed)
3. [Step 1: ADMIN reviews a manager's own request](#step-1-admin-reviews-a-managers-own-request)
4. [Step 2: the audit app and the AuditEntry model](#step-2-the-audit-app-and-the-auditentry-model)
5. [Step 3: the hash](#step-3-the-hash-auditservicespy)
6. [Step 4: writing an entry, and the lock the report got wrong](#step-4-writing-an-entry-and-the-lock-the-report-got-wrong)
7. [Step 5: what gets audited](#step-5-what-gets-audited)
8. [Step 6: tests (baseline), including the PostgreSQL failure](#step-6-tests-baseline-including-the-postgresql-failure)
9. [Step 7: code review and shortening](#step-7-code-review-and-shortening)
10. [Step 8: full suite after the refactor, and mutation checks](#step-8-full-suite-after-the-refactor-and-mutation-checks)
11. [Step 9: live run and clean-room rebuild](#step-9-live-run-and-clean-room-rebuild)
12. [How to verify Week 6 yourself](#how-to-verify-week-6-yourself)
13. [Where this design will fail (tech-lead review)](#where-this-design-will-fail-tech-lead-review)
14. [What Week 7 builds on](#what-week-7-builds-on)

---

## 1. Decisions taken this week (and how to reverse them)

| # | Decision | Why | To reverse |
|---|---|---|---|
| D1 | **ADMIN reviews a manager's own request** once it is past the draft stage. Drafts are unaffected. | Your decision after Week 5: each team has one manager, and the role above a manager approves. There is no hierarchy model, so the role above is ADMIN. | Empty `ESCALATE_TO` in `workflows/permissions.py`. |
| D2 | **The hash covers the fields as one canonical JSON list**, not plain concatenation. | The report's `a \|\| b \|\| c`, taken literally, lets digits slide between fields (DESIGN-01 in the bug log). | Not recommended. |
| D3 | **A PostgreSQL advisory lock serialises chain writers**, not a lock on the latest row. | The report's row lock lost 5 of 8 concurrent writers (BUG-01). | Not recommended; the test would fail again. |
| D4 | **Payload values that are not plain JSON become strings** (`Decimal("85000.00")` → `"85000.00"`). | A stored payload must hash exactly as it did when written, on SQLite and PostgreSQL alike. PostgreSQL's `jsonb` rewrites numbers such as `1e20`. | Not recommended. |
| D5 | **Audited actions: workflow created, request created, every transition.** Users, teams and roles are not audited yet. | The report's FR8 names state changes and "creation of a key record". Role changes are the gap I flag as the top issue below. | Add calls to `write_entry()` where those changes happen. |
| D6 | **A request's free-form `data` is kept out of the audit log**; `title` and `comment` are kept. | An append-only log can never forget. `data` may hold things like medical reasons; the title and comment are needed to understand the decision. | Add or remove keys in the payload. |
| D7 | **`GET /api/audit/` and `GET /api/audit/{sequence}/` are added this week**, ADMIN only, looked up by sequence number. | The report lists them (4.5) without a day. They let you see this week's work, and TC17 needs a URL that can answer 405. `verify` stays in Week 7. | Remove the `audit` route. |
| D8 | **`actor` is empty for system actions** (`seed_demo` creating the leave workflow). | There is no person behind it. | Create a system user instead. |

---

## 2. Files added and changed

**New**

| File | What it holds |
|---|---|
| `audit/__init__.py`, `audit/apps.py` | The new Django app (report 5.2) |
| `audit/models.py` | `AuditEntry`, `AppendOnlyQuerySet`, `AuditImmutableError` |
| `audit/services.py` | `canonical_json`, `plain`, `sha256_json`, `entry_hash`, `write_entry` |
| `audit/serializers.py`, `audit/views.py`, `audit/urls.py` | Read-only ADMIN API |
| `audit/admin.py` | Read-only admin page |
| `audit/migrations/0001_initial.py` | Creates the `audit_auditentry` table |
| `tests/test_audit.py` | 39 tests (the report's file name, 5.2) |
| `scripts/smoke_week6.py` | Live check, including client-side hash recomputation |
| `docs/week06_walkthrough.md`, `docs/week06_bugs.md` | This week's docs |

**Changed**

| File | Change |
|---|---|
| `workflows/permissions.py` | `ESCALATE_TO`, `effective_roles()` |
| `workflows/services.py` | Escalation in the role check; `write_entry()` in `create_workflow`, `create_request` (now atomic), `perform_transition`; `workflow_problems(workflow, defn=None)` |
| `workflows/serializers.py` | `available_transitions` uses `effective_roles()`; `WorkflowSerializer.create` passes the actor |
| `workflows/views.py` | Prefetches creators' roles; `perform_create` passes the actor |
| `workflows/admin.py` | "Copy as new workflow" records who copied |
| `accounts/permissions.py` | `IsAdminRole`; `IsAdminRoleOrReadOnly` now extends it |
| `config/settings.py`, `config/urls.py` | `audit` app and its routes |
| `tests/test_permissions.py`, `test_history.py`, `test_transitions.py` | Escalation tests; 4 tests updated (CHANGE-01) |
| `scripts/smoke_week5.py` | One expectation updated for the escalation (BUG-04) |
| `docs/PROJECT_STATE.md` | Week 6 section; snapshot, routes and deviations refreshed |

**Migration added:** `audit.0001_initial`. `makemigrations --check`: `No changes detected`.

---

## Step 1: ADMIN reviews a manager's own request

**File:** `workflows/permissions.py`

```python
ESCALATE_TO = {RoleName.MANAGER: RoleName.ADMIN}

def effective_roles(approval, allowed):
    if approval.current_state.is_initial:
        return allowed
    owner = approval.created_by.role_names()
    return {ESCALATE_TO.get(r, r) if r in owner else r for r in allowed}
```

`allowed` is the set of roles a transition allows, for example `{"MANAGER"}` for `approve`. The function answers "who may do this **on this request**?":

- **Drafts are untouched.** Submitting stays the creator's job (Week 5's rule). Without this line, a manager-started workflow could never be submitted, because `submit` would move to ADMIN (mutation M2 proves a test catches that).
- **Past the draft,** each allowed role that the creator also holds is replaced by the role above it. bob holds MANAGER, so on bob's request `{"MANAGER"}` becomes `{"ADMIN"}`. On alice's request (EMPLOYEE only) nothing changes, so ADMIN still **cannot** approve an ordinary employee's request.

Both the engine and `available_transitions` call it, so the action list and the engine never disagree.

| Who | Action | On | Result |
|---|---|---|---|
| bob | approve | bob's own pending request | 403 `role_not_permitted`: "requires one of these roles: ADMIN" |
| dave | approve | bob's request | 404 (other team) |
| frank | approve | bob's request | 403 (FINANCE is not allowed) |
| admin | approve | bob's request | **200** |
| admin | approve | alice's request | 403 (no escalation for employees; the Week 5 role matrix test `admin-approve-403` still holds) |
| bo (EMPLOYEE + MANAGER + ADMIN) | approve | bo's own request | 403 `not_permitted_on_request`: nobody reviews their own request |

**Cost:** the list endpoint needs every creator's roles. One prefetch (`created_by__roles`) keeps it constant: 5 queries for any number of requests (was 4).

---

## Step 2: the audit app and the AuditEntry model

A new Django app, as the report's module structure says (5.2): `config/`, `accounts/`, `workflows/`, **`audit/`**. `"audit"` is added to `INSTALLED_APPS`, its routes to `config/urls.py`, and its table is created by:

```
$ python manage.py makemigrations audit
Migrations for 'audit':
  audit/migrations/0001_initial.py
    + Create model AuditEntry
```

**File:** `audit/models.py`, against the report's table (4.2: `id, sequence (unique), actor_id, action, entity_type, entity_id, payload (JSON), timestamp, prev_hash, hash`):

| Field | Type | Why |
|---|---|---|
| `sequence` | `PositiveBigIntegerField(unique=True)` | Position in the chain: 1, 2, 3... `unique` is the last line of defence against a fork. |
| `actor` | `ForeignKey(User, PROTECT, null=True)` | Who did it; empty for system actions. PROTECT: a user with audit entries cannot be deleted. |
| `action` | `CharField` | `workflow.created`, `request.created`, `request.transitioned` |
| `entity_type`, `entity_id` | `CharField` | What it happened to: `request` / `"7"`. Text, so any kind of id fits. Indexed together. |
| `payload` | `JSONField` | The details (Step 5). |
| `timestamp` | `DateTimeField` | Set by the writer **before** hashing, never by the database afterwards. |
| `prev_hash`, `hash` | `CharField(64)` | 64 hex characters = 256 bits of SHA-256. `hash` is unique. |

### Append-only in Django

```python
class AppendOnlyQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise AuditImmutableError("Audit entries cannot be changed.")

    def delete(self):
        raise AuditImmutableError("Audit entries cannot be deleted.")

class AuditEntry(models.Model):
    ...
    objects = AppendOnlyQuerySet.as_manager()

    def save(self, *args, **kwargs):
        if not self._state.adding:          # adding = this row is not in the database yet
            raise AuditImmutableError(...)
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AuditImmutableError(...)
```

| Attempt | Blocked by |
|---|---|
| `entry.save()` on an existing entry | `save()` |
| `entry.delete()` | `delete()` |
| `AuditEntry.objects.filter(...).update(...)` | `AppendOnlyQuerySet.update` |
| `AuditEntry.objects.bulk_update(...)` | same (Django calls `update()` inside it) |
| `AuditEntry.objects.all().delete()` | `AppendOnlyQuerySet.delete` |
| Raw SQL (`UPDATE audit_auditentry ...`) | **Nothing in Django.** The hash no longer matches, and Week 7's verifier reports it. |

The last row is the point of the whole design: Django can refuse its own code paths, but anyone with database access can bypass Django. The chain does not **prevent** that; it makes it **detectable**.

---

## Step 3: the hash (`audit/services.py`)

```python
def canonical_json(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))

def sha256_json(value) -> str:
    return hashlib.sha256(canonical_json(value).encode()).hexdigest()

def entry_hash(entry) -> str:
    return sha256_json([
        entry.prev_hash, entry.sequence, entry.actor_id, entry.action,
        entry.entity_type, entry.entity_id, entry.payload,
        entry.timestamp.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
    ])
```

**`canonical_json`** is the report's definition (4.4). `sort_keys=True` fixes the order of keys; `separators=(",", ":")` removes spaces. `{"b": 2, "a": 1}` and `{"a": 1, "b": 2}` both become `{"a":1,"b":2}`, so equal data always hashes equally.

**One JSON list, not concatenation (D2).** With plain concatenation, sequence 1 + actor 23 and sequence 12 + actor 3 are both `...123...`. As a JSON list they are `[...,1,23,...]` and `[...,12,3,...]`. A test proves the two hashes differ.

**The timestamp is written out in one fixed format:** UTC, always 6 microsecond digits, `Z`. Python's `isoformat()` drops the microseconds when they are zero, which would make one entry in a million hash differently after a round trip.

**`plain()` makes payloads safe to store and hash (D4):**

```python
def plain(value):
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    if value is None or isinstance(value, (bool, int, str)):
        return value
    return str(value)          # Decimal, float, datetime, ...
```

Why: `json.dumps` cannot handle `Decimal` (the request's `amount`) at all, and PostgreSQL's `jsonb` stores `1e20` and gives back `100000000000000000000`: same number, different text, different hash. A test writes awkward payloads (accents, nesting, `Decimal`, `1e20`, `0.1`, a `datetime`), reads them back and re-hashes, **on both databases**.

---

## Step 4: writing an entry, and the lock the report got wrong

```python
def write_entry(*, actor, action, entity, payload) -> AuditEntry:
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("write_entry() must run inside the caller's transaction (NFR4).")
    _lock_chain()
    last = AuditEntry.objects.last()
    sequence, prev_hash = (last.sequence + 1, last.hash) if last else (1, GENESIS_HASH)
    entry = AuditEntry(sequence=sequence, actor=actor, action=action,
                       entity_type=entity._meta.model_name, entity_id=str(entity.pk),
                       payload=plain(payload), timestamp=timezone.now(), prev_hash=prev_hash)
    entry.hash = entry_hash(entry)
    entry.save()
    return entry
```

Line by line:

1. **Refuse to run outside a transaction.** NFR4 says a transition and its audit entry are saved together or not at all. That only holds if the caller's transaction contains both. A caller who forgets `@transaction.atomic` gets an error, not a silent half-save.
2. **Lock the chain** (below).
3. **Read the latest entry.** `Meta.ordering = ["sequence"]`, so `.last()` is the highest sequence.
4. **Link:** the new entry's `prev_hash` is the latest entry's `hash`, or 64 zeros for the very first entry (the genesis value, report 4.4).
5. **Hash, then save.**

### The lock

The report (4.4): "If two writers read the same latest entry at once, the chain would fork. The writer therefore locks the latest audit row inside the transaction."

I built exactly that first, then raced 8 writers on PostgreSQL. **5 of 8 failed**, every run (BUG-01 in the bug log). The reason: a writer waiting on a row lock in PostgreSQL gets **that same row** back when the lock frees. It never sees the entry that the first writer just added after it, so it reuses the same sequence number. The unique constraint stops a fork, but each loser's whole action is rolled back and the user gets an error. And on an empty chain there is no row to lock at all (6 of 8 failed).

The fix:

```python
CHAIN_LOCK_ID = 0x464C4F57  # "FLOW"

def _lock_chain() -> None:
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [CHAIN_LOCK_ID])
```

An **advisory lock** is a lock on a number, not on a row. Every writer asks for the same number, so they queue up. `_xact_` means it is released automatically when the transaction ends. The lock is taken **before** reading the latest entry, so once a writer holds it, its read sees everything committed before it. SQLite takes no lock here: it only lets one writer in at a time anyway.

---

## Step 5: what gets audited

All three calls go through `write_entry()`, inside the same transaction as the change itself.

| Action | Written by | Actor | Payload |
|---|---|---|---|
| `workflow.created` | `create_workflow()` (API, admin copy, `seed_demo`) | the admin, or empty for `seed_demo` | the full stored definition: states, transitions, roles, conditions |
| `request.created` | `create_request()` (now `@transaction.atomic`) | the creator | `workflow_id`, `workflow`, **`workflow_definition_sha256`**, `title`, `amount` (as text), `state` |
| `request.transitioned` | `perform_transition()` | the actor | `transition`, `transition_id`, `from_state`, `to_state`, `comment`, `history_id`, **`acting_roles`**, **`actor_team`** |

Three details worth understanding:

- **`workflow_definition_sha256`** is the hash of the workflow's rules at that moment. Workflows lock once they have requests (Week 4), so this records the exact rules each request runs under, **even for a workflow built by hand in the admin site**, which does not go through `create_workflow()`.
- **`acting_roles` and `actor_team`** record what history cannot prove later (Week 5 LATENT-03): bob approved **as MANAGER**, while in **Engineering**. If bob moves teams next year, the entry still says what was true then.
- **Not in the payload:** the request's `data` (D6).

A real entry from the live run, bob approving alice's request (hashes shortened here to their first 12 characters):

```json
{"sequence": 5, "action": "request.transitioned", "entity_type": "request", "entity_id": "1",
 "actor": {"id": 3, "username": "bob"},
 "payload": {"transition": "approve", "transition_id": 2, "from_state": "PENDING",
             "to_state": "APPROVED", "comment": "", "history_id": 2,
             "acting_roles": ["MANAGER"], "actor_team": "Engineering"},
 "prev_hash": "8f4f96a08123…", "hash": "5fa4a293c28d…"}
```

### The API

```python
class AuditEntryViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = AuditEntry.objects.select_related("actor")
    serializer_class = AuditEntrySerializer
    permission_classes = [IsAdminRole]
    lookup_field = "sequence"
```

- `ReadOnlyModelViewSet` gives only `list` and `retrieve`. POST, PUT, PATCH and DELETE are **405** (NFR3, TC17).
- `IsAdminRole` (new in `accounts/permissions.py`): anyone without the ADMIN role gets 403; no token gets 401.
- `lookup_field = "sequence"`: `/api/audit/4/` is entry 4 in the chain, not database row 4 (BUG-03).
- `select_related("actor")`: the whole list is **2 queries** (the admin's roles, then the entries with their actors), tested.

The admin site lists entries read-only under **Audit entries**.

---

## Step 6: tests (baseline), including the PostgreSQL failure

**Starting point:** Week 5's suite, unchanged: `181 passed, 1 skipped`.

**After the ADMIN rule:** 4 tests failed exactly as predicted (CHANGE-01): two query counts went up by one, and two outcomes changed because the step now belongs to ADMIN. Updated with comments; two new tests added. `183 passed, 1 skipped`.

**After the audit app, SQLite:** `215 passed, 2 skipped` at first, then `215 passed, 3 skipped` once the empty-chain race test was added.

**PostgreSQL, with the report's row lock:**

```
E       Left contains 5 more items, first extra item: 'IntegrityError(\'duplicate key value violates
        unique constraint "audit_auditentry_sequence_key"\nDETAIL:  Key (sequence)=(2) already exists.\')'
FAILED tests/test_audit.py::test_concurrent_writers_never_fork_or_lose_the_chain
1 failed, 216 passed in 9.33s
```

```
3 runs:            RESULT errors=5 entries=4   (x3)
empty chain:       RESULT empty-chain errors=6 entries=2
```

**PostgreSQL, with the advisory lock:**

```
with the fix, 5 runs:                      1 passed (x5)
whole suite on PostgreSQL:                 218 passed
mutation M17 (advisory lock removed):      2 failed
```

### What `tests/test_audit.py` covers

| Area | Tests |
|---|---|
| Week 6 "done when": workflow, request, submit, approve give 4 linked entries | `test_every_action_creates_a_chained_entry` |
| TC11: one transition, exactly one entry | `test_tc11_each_transition_creates_exactly_one_entry` |
| Transition payload: who, how (acting roles, team), why (comment) | `test_transition_entry_records_who_how_and_why` |
| Request payload: amount as text, rules fingerprint, no `data` | `test_request_entry_pins_the_rules_and_keeps_out_free_form_data` |
| Workflow created over the API records the admin | `test_workflow_created_through_the_api_records_the_admin` |
| TC16 / NFR4: audit failure rolls back the transition and the request creation | 2 tests |
| Refused actions write nothing | `test_refused_actions_write_no_entry` |
| `write_entry` outside a transaction is refused | `test_write_entry_refuses_to_run_outside_a_transaction` |
| Every one of the 8 fields changes the hash | 8 cases |
| Fields cannot run into each other; key order does not matter | 2 tests |
| Awkward payloads survive a database round trip | `test_awkward_payloads_hash_the_same_after_a_database_round_trip` |
| Append-only: save, delete, update, bulk_update, queryset delete | 5 cases |
| Raw SQL gets past Django, not past the hash | `test_raw_sql_gets_past_django_but_not_past_the_hash` |
| API: ADMIN reads in order (2 queries); others 403; no token 401; lookup by sequence | 6 tests |
| TC17: PUT, PATCH, DELETE are 405; POST is 405 | 4 tests |
| Admin site read-only | `test_admin_site_shows_the_trail_read_only` |
| Concurrency (PostgreSQL only): 8 writers, and 8 first writers on an empty chain | 2 tests |

---

## Step 7: code review and shortening

| # | Finding | Change |
|---|---|---|
| 1 | The 8 hashed fields were listed 3 times (REVIEW-01) | One function, `entry_hash(entry)` |
| 2 | `create_request` built the definition twice: 17 queries (REVIEW-02) | Built once: 14 queries |
| 3 | Two permission classes each checked "holds ADMIN" (REVIEW-03) | `IsAdminRoleOrReadOnly` extends `IsAdminRole` |
| 4 | A signals module and app hook just to refuse deletes, while `update()` stayed open (REVIEW-04) | `AppendOnlyQuerySet`; also blocks `update()` and `bulk_update()` |
| 5 | `hashlib` used in two apps | `sha256_json()` shared |
| 6 | Three admin permission methods | One method plus aliases |
| 7 | Two conditional expressions in `write_entry` | One tuple |

### How much was simplified

Non-blank application lines added since Week 5 (`accounts`, `workflows`, `audit`, `config`; migrations, tests, scripts and docs not counted):

| | Before review | After review |
|---|---|---|
| Lines added | 266 | **262 (−2%)** |
| Lines removed | 15 | 25 |
| **Net** | **251** | **237 (−6%)** |
| Queries to create a request | 17 | **14** |
| Files in `audit/` | 9 | 8 (`signals.py` gone) |

**Harsh read:** −2% is small, again. Most of this week's code is new and necessary (a model, a service, an API), and the review traded a few lines for a real gain: the model grew by 7 lines to block `QuerySet.update()`, which the first version left open. The −6% net comes mostly from removing duplication in Week 3's permission class.

### What was deliberately NOT shortened

- **The long docstring on `_lock_chain()`.** It explains why the report's design is not used. Without it, the next person "fixes" it back to a row lock.
- **`plain()`'s explicit `bool` in the type check.** `bool` is a kind of `int` in Python, so it is redundant, but it tells the reader booleans were considered.

---

## Step 8: full suite after the refactor, and mutation checks

| Database | Result |
|---|---|
| SQLite | **220 passed, 3 skipped** in 5.24s |
| PostgreSQL 16.15 | **223 passed** in 9.23s |

`makemigrations --check`: no changes. `ruff`: all checks passed.

**Mutations** (each breaks one rule in a throwaway copy; the full suite runs; the number is how many tests failed):

| # | Mutation | Result |
|---|---|---|
| M1 | No escalation | Caught (3) |
| M2 | Escalation also on drafts | Caught (1) |
| M3 | Action list ignores escalation | Caught (1) |
| M4 | Hash leaves out the payload | Caught (2) |
| M5 | Every entry points at genesis | Caught (9) |
| M6 | Plain concatenation instead of a JSON list | Caught (2) |
| M7 | Keys not sorted | Caught (1) |
| M8 | Floats kept as floats in payloads | Caught (1) |
| M9 | No transaction check in `write_entry` | Caught (1) |
| M10 | Transitions not audited | Caught (5) |
| M11 | Request creation not audited | Caught (6) |
| M12 | `create_request` not atomic | Caught (1) |
| M13 | `QuerySet.update()` allowed | Caught (2) |
| M14 | Anyone may read the audit trail | Caught (5) |
| M15 | Audit API writable | Caught (4) |
| M16 | `acting_roles` records all roles, not the acting ones | Caught (1) |
| M17 | No chain lock (run on PostgreSQL) | Caught (2) |
| M18 | Workflow creation not audited | Caught (4) |

18 of 18 caught.

---

## Step 9: live run and clean-room rebuild

Fresh SQLite database, `migrate`, `seed_demo`, dev server, then all 5 smoke scripts in order (Weeks 2 to 5 create the 19 entries after `seed_demo`'s first one). Week 6's output:

```
[PASS] create, submit, approve -> 3 new entries, each by the right person  ([('request.created', 'alice'), ('request.transitioned', 'alice'), ('request.transitioned', 'bob')])
[PASS] approve entry records acting role and team at that moment  (['MANAGER'], Engineering)
[PASS] entry 1 (seed_demo's workflow) starts from the genesis hash, system actor  (#1 workflow.created)
[PASS] all 20 entries numbered 1..n and each points at the one before
[PASS] every hash recomputed HERE, outside the server, matches  (mismatches: [])
[PASS] alice reads the audit trail -> 403  (HTTP 403)
[PASS] bob reads the audit trail -> 403  (HTTP 403)
[PASS] frank reads the audit trail -> 403  (HTTP 403)
[PASS] no token -> 401  (HTTP 401)
[PASS] GET /api/audit/20/ -> that entry  (HTTP 200)
[PASS] admin PUT an audit entry -> 405 (TC17)  (HTTP 405)
[PASS] admin PATCH an audit entry -> 405 (TC17)  (HTTP 405)
[PASS] admin DELETE an audit entry -> 405 (TC17)  (HTTP 405)
[PASS] admin POST a new audit entry -> 405  (HTTP 405)
[PASS] the trail is unchanged after those attempts
[PASS] bob approves their own request -> 403, needs ADMIN  (HTTP 403: 'approve' requires one of these roles: ADMIN.)
[PASS] dave (other team's manager) -> 404  (HTTP 404)
[PASS] admin is offered ['approve', 'reject'] on bob's request  (['approve', 'reject'])
[PASS] admin approves a manager's own request -> 200, APPROVED  (HTTP 200)
[PASS] that approval is audited as ADMIN acting as ADMIN  (admin, ['ADMIN'])

All checks passed.
```

The fifth check matters most: the script recomputes every hash **itself**, from the JSON the API returns, using only `hashlib` and `json`. Anyone can verify the chain without trusting the server's code.

The first live run caught BUG-04: Week 5's script still expected Week 5's error code for bob's own approval. After the fix, on a fresh database: Week 2 8/8, Week 3 7/7, Week 4 10/10, Week 5 14/14, Week 6 20/20 (59/59). Server log: no 500s.

**Clean-room:** empty directory, fresh venv from `requirements.txt` only (no new dependency this week), `migrate`, `makemigrations --check`, `check`, suite: `220 passed, 3 skipped`.

---

## How to verify Week 6 yourself

PowerShell, from the `FlowGuard` folder, with the venv active:

```powershell
python manage.py migrate      # applies audit.0001_initial
python manage.py seed_demo    # on an existing database: creates nothing new, so no new entries
python -m pytest              # expect: 220 passed, 3 skipped
python manage.py runserver
```

Second window:

```powershell
python scripts\smoke_week6.py  # expect: All checks passed
```

Note on an **existing** development database: workflows and requests created before this week have no audit entries, because the log starts this week. The chain still starts correctly from the first new action. For a clean demo, delete `db.sqlite3`, then `migrate` and `seed_demo`.

By hand, as admin:

```powershell
$t = (Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/auth/token/ -ContentType 'application/json' `
  -Body '{"username":"admin","password":"FlowGuard!2026"}').access
Invoke-RestMethod http://127.0.0.1:8000/api/audit/ -Headers @{Authorization="Bearer $t"} |
  Format-Table sequence, action, entity_type, entity_id, prev_hash, hash
```

Each row's `prev_hash` equals the `hash` of the row above it.

In the admin site: **Audit → Audit entries** is read-only. Open an entry: there is no Save or Delete button.

### Check your understanding

1. Why must `write_entry()` refuse to run outside a transaction, and what would TC16 look like without that check?
2. Why does the hash cover a JSON list rather than the fields glued together?
3. In your own words: why did locking the latest row fail on PostgreSQL, and why does an advisory lock not have that problem?
4. Why is `amount` stored as `"85000.00"` and not `85000.0`?
5. bob holds MANAGER. Why does bob's own **submit** still work, while bob's own **approve** goes to ADMIN?
6. Django refuses `update()` on audit entries. Why does that **not** make the log tamper-proof?

---

## Where this design will fail (tech-lead review)

1. **The most dangerous action in the system is not audited.** Giving a user the ADMIN or MANAGER role, moving them between teams, or creating a user happens in the admin site and `seed_demo`, and none of it writes an entry. An insider who grants themselves MANAGER, approves a friend's request and removes the role again leaves only the approval in the log: signed by a "manager", with nothing showing how they became one. The chain makes **recorded** events tamper-evident; it says nothing about events that were never recorded. **This is the biggest gap after this week, and it should be closed before the Week 7 demo claims "every action is audited".**
2. **Editing a workflow in the admin site is not audited** (renaming, activating, adding transitions before first use). Each request's fingerprint shows which rules it ran under, but not who changed them or when.
3. **ADMIN now holds every key.** ADMIN defines the workflows, approves managers' requests (this week's decision), reads the audit trail and, in Week 7, verifies it. A single admin account can approve its own team lead's leave and is also the only reader of the record of that approval. Real separation of duties would give "auditor" its own role. The report's four roles do not allow it.
4. **A complete rewrite is undetectable** (the report says so, 4.4). Someone with database access can rewrite every entry from the tampered one onwards and recompute every hash. Only anchoring (publishing the latest hash somewhere the attacker cannot reach) closes this.
5. **One lock for the whole system.** Every audited action, by every user, commits one after another while it holds the chain lock. At this project's scale that costs nothing. At hundreds of actions a second it becomes the ceiling, and a slow transaction holding the lock stalls everyone.
6. **Free text is stored forever.** `title` and `comment` go into an append-only log that, by design, can never forget. If someone writes "chemotherapy" in a leave comment, it is there for good. Keeping `data` out was deliberate; keeping comments in is a trade-off you should consciously accept.
7. **The database itself still allows UPDATE and DELETE** on the audit table. Week 10/11 should revoke those privileges from the application's database user, so that tampering needs a different, more privileged account.
8. **`/api/audit/` returns everything.** It grows with every action and is not paginated until Week 10.
9. **SQLite under concurrent use** can fail a request with "database is locked". It never forks the chain, but a demo with two people clicking at once can show an error.

### Harsh truth

The report's chain design had two flaws that would have reached production: a hash formula that is ambiguous if taken literally, and a lock that lost most simultaneous writers on the very database the report chose for its "row-level locking". Both are fixed, with tests. But this week's real limitation is **coverage, not cryptography**. A perfectly chained log of the wrong events proves nothing about the events that matter most. Until role changes are audited, "every action is recorded" is not true, and an examiner who asks "how would you detect an admin who promoted themselves?" will find the gap.

### Decision for you (not blocking Week 7)

Should Week 7 also audit **user, team and role changes** (adding a user to a role, changing a user's team, creating users)? It is about half a day: a `write_entry()` call in the admin site's save paths and in `seed_demo`, with tests. My recommendation: **yes, as the first step of Week 7**, because the tamper demonstration is much weaker if the most important events are missing from the chain.

---

## What Week 7 builds on

- `entry_hash(entry)` recomputes any stored entry's hash, and `GENESIS_HASH` is the first `prev_hash`. `verify_chain()` walks entries in `sequence` order and checks both, reporting the first broken entry (FR10).
- `test_raw_sql_gets_past_django_but_not_past_the_hash` already shows the tamper scenario that Week 7 turns into an endpoint (`GET /api/audit/verify/`) and a demonstration (TC13, TC14).
- The audit API is in place; `verify` becomes one more action on the same viewset.

Week 7 starts only when you say **continue for week 7**.
