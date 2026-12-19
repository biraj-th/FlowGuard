# FlowGuard Week 7 walkthrough: account auditing, chain verification and the tamper demo

**Done when (from the plan):** editing a database row makes verification report the broken link.

**Status: done and verified.**

- `GET /api/audit/verify/` (ADMIN only) recomputes the whole chain and names the **first** broken entry and why: `hash_mismatch` (an entry was edited), `prev_hash_mismatch` (it no longer points at the entry before), or `sequence_gap` (entries were deleted or renumbered).
- A live demonstration edits and deletes audit rows **directly in the database**, bypassing Django, on SQLite and on PostgreSQL. Every attack was reported at the right entry, and the chain was put back exactly as it was.
- First step, as recommended in Week 6: **user, team and role changes are now audited**, including who made the change in the admin site. Emails and passwords are recorded only as "changed", never their values.
- `python manage.py verify_audit_chain` runs the same check from the command line and exits with status 1 when the chain is broken, so a scheduled job can raise the alarm.

**Test results on the final, shortened code:**

| Database | Result |
|---|---|
| SQLite (project default) | **269 passed**, 3 skipped (PostgreSQL-only concurrency tests) |
| PostgreSQL 16 (sandbox check, not a project change) | **272 passed** |

Week 6 ended at 223 tests; Week 7 ends at 272 (49 more: 28 in `tests/test_tamper.py`, 21 in `tests/test_audit_accounts.py`). The report's TC12, TC13 and TC14 are covered.

All 19 deliberate breakages (mutations) were caught. On a fresh database, the Week 2 to 5 smoke scripts passed 59 of 59 checks and the tamper demo 8 of 8, with no server errors. The clean-room rebuild (fresh venv, `requirements.txt` only) gives the same 269/3.

**Code review result, honestly:** the review did **not** shorten this week's code. Application lines added went from **183 to 188 (+3%)**, net 172 to 177. The review's value was elsewhere: it removed a wasted query at **every** admin sign-in, found that the log recorded role removals that never happened, removed a line a mutation proved useless, and found a rule no test covered.

**The finding that matters most:** the chain works exactly as designed, and the demo shows two things it **cannot** see: deleting the newest entries, and changing a request directly in its own table. Both are pinned by tests or the demo so nobody overclaims (Step 7).

Every output quoted below was captured during the real build on 13 Dec 2026.

---

## Contents

1. [Decisions taken this week (and how to reverse them)](#1-decisions-taken-this-week-and-how-to-reverse-them)
2. [Files added and changed](#2-files-added-and-changed)
3. [Step 1: auditing users, teams and roles](#step-1-auditing-users-teams-and-roles)
4. [Step 2: who did it, and saving in a transaction](#step-2-who-did-it-and-saving-in-a-transaction)
5. [Step 3: verify_chain()](#step-3-verify_chain)
6. [Step 4: the API and the command](#step-4-the-api-and-the-command)
7. [Step 5: tests (baseline)](#step-5-tests-baseline)
8. [Step 6: the live tamper demonstration](#step-6-the-live-tamper-demonstration)
9. [Step 7: what the chain cannot see](#step-7-what-the-chain-cannot-see)
10. [Step 8: code review](#step-8-code-review)
11. [Step 9: re-test, mutations, clean-room](#step-9-re-test-mutations-clean-room)
12. [How to verify Week 7 yourself](#how-to-verify-week-7-yourself)
13. [Where this design will fail (tech-lead review)](#where-this-design-will-fail-tech-lead-review)
14. [What Week 8 builds on](#what-week-8-builds-on)

---

## 1. Decisions taken this week (and how to reverse them)

| # | Decision | Why | To reverse |
|---|---|---|---|
| D1 | **Users, teams and roles are audited**, plus a user's Django groups and permissions | Week 6's top gap. FR8: "every creation of a key record". Groups and permissions decide what a staff user may do in the admin site. | Remove `accounts/signals.py` and the line in `accounts/apps.py` |
| D2 | **Signals, not calls in the admin** | These records change from the admin site, `seed_demo`, `createsuperuser` and the shell. One place covers all of them. | Not recommended |
| D3 | **Email and password: only "changed"**, never the value | An append-only log can never forget. A password hash in an audit log is an offline-cracking target. | Remove the name from `SECRET` |
| D4 | **The person acting comes from the web request** (middleware), and is empty outside one | Signals do not see the request. | Remove the middleware; every account entry then has no actor |
| D5 | **Verification stops at the first break** | The report says "reports the first broken entry". After one break, everything later is suspect anyway. | Collect all breaks in `verify_chain()` |
| D6 | **A broken chain is HTTP 200** with `valid: false` | The request worked; the finding is data. A 500 would look like a server bug, and a 4xx like a client mistake. | Return 409 when `valid` is false |
| D7 | **A command for scheduled checks** (`verify_audit_chain`, exit status 1 when broken) | The report wants the service usable from "a command-line tool" (4.1). An endpoint nobody calls detects nothing. | Delete the command |
| D8 | **The tamper demo is a script** in `scripts/`, never a command or an endpoint | A built-in "corrupt the audit log" feature would be a gift to an attacker. The script refuses to run unless DEBUG is on. | — |

---

## 2. Files added and changed

**New**

| File | What it holds |
|---|---|
| `accounts/signals.py` | The audit handlers for users, teams, roles and their links |
| `audit/middleware.py` | `audit_actor_middleware` and `current_actor()` |
| `audit/management/__init__.py`, `audit/management/commands/__init__.py` | Package files |
| `audit/management/commands/verify_audit_chain.py` | The command-line check |
| `tests/test_audit_accounts.py` | 21 tests |
| `tests/test_tamper.py` | 28 tests (TC12, TC13, TC14) |
| `scripts/tamper_demo.py` | The live demonstration |
| `docs/week07_walkthrough.md`, `docs/week07_bugs.md` | This week's docs |

**Changed**

| File | Change |
|---|---|
| `accounts/models.py` | `SavedInTransaction` mixin on `Team`, `Role`, `User` |
| `accounts/apps.py` | `ready()` connects the signal handlers |
| `accounts/management/commands/seed_demo.py` | A new user is saved once (BUG-02) |
| `audit/services.py` | `verify_chain()`, `_link_problem()` |
| `audit/views.py` | The `verify` action |
| `config/settings.py` | Middleware registered |
| `tests/test_audit.py` | 5 tests adjusted for account entries (CHANGE-01) |
| `tests/test_auth.py` | The throttle test pins its own rate (BUG-05) |
| `scripts/smoke_week6.py` | Entry 1 may now be `role.created` |
| `docs/PROJECT_STATE.md` | Week 7 section; snapshot, routes and deviations refreshed |

**Migrations added:** none. `makemigrations --check`: `No changes detected`.

---

## Step 1: auditing users, teams and roles

**File:** `accounts/signals.py`. A **signal** is Django's way of saying "this just happened": before and after a save (`pre_save`, `post_save`), before a delete (`pre_delete`), and when a many-to-many link changes (`m2m_changed`). A function connected to a signal runs every time, whatever code caused it.

### What is recorded

| Action | When | Payload |
|---|---|---|
| `user.created`, `team.created`, `role.created` | A new row | The tracked fields, without secrets |
| `user.changed`, `team.changed`, `role.changed` | A tracked field changed | `{"name", "changes": {field: [before, after]}}` |
| `user.deleted`, `team.deleted`, `role.deleted` | Before the delete | `{"name"}`, plus `affected_users` for a team or role |
| `user.roles_added`, `user.roles_removed` | A role was granted or taken away | `{"name", "roles", "now"}` |
| `user.groups_*`, `user.user_permissions_*` | The same for Django admin powers | Same shape |

```python
TRACKED = {
    User: ("username", "team", "is_active", "is_staff", "is_superuser", "email", "password"),
    Team: ("name",),
    Role: ("name", "description"),
}
SECRET = {"email", "password"}
```

`is_staff` and `is_superuser` matter as much as roles: they open the admin site. First name and last name are not tracked: they carry no power and would only add personal data to a log that can never forget it.

### Comparing before and after

```python
def _remember(sender, instance, raw, update_fields, **kwargs):
    tracked = update_fields is None or not set(update_fields).isdisjoint(TRACKED[sender])
    stored = None
    if tracked and not raw and not instance._state.adding:
        stored = sender._default_manager.filter(pk=instance.pk).first()
    instance._audit_before = stored and _snapshot(stored)


def _record_save(sender, instance, created, raw, **kwargs):
    if created and not raw:
        _write("created", instance, {f: v for f, v in _snapshot(instance).items() if f not in SECRET})
    elif before := instance._audit_before:
        after = _snapshot(instance)
        changed = [f for f in after if before[f] != after[f]]
        changes = {f: "changed" if f in SECRET else [before[f], after[f]] for f in changed}
        if changes:
            _write("changed", instance, {"name": str(instance), "changes": changes})
```

- **Before** an update (`pre_save`), the stored row is read back and kept on the object. **After** it (`post_save`), the two are compared. Only real differences are written; a save that changes nothing writes nothing.
- **`update_fields`:** Django saves only `last_login` at every admin sign-in. `_remember` sees that none of those fields are tracked and does no work: one query (the UPDATE itself), tested.
- **`raw`** is `loaddata` (fixtures), where related rows may not exist yet. Not recorded (LATENT-04).
- **`SECRET`:** the value becomes the word `"changed"`. A test checks that neither old nor new email, nor either password, nor the stored hash appears anywhere in the payloads.

Example: an admin moves bob to Sales and gives them staff access:

```json
{"action": "user.changed", "actor": "admin",
 "payload": {"name": "bob", "changes": {"team": ["Engineering", "Sales"], "is_staff": [false, true]}}}
```

### Role grants, from either side

```python
def _record_links(sender, instance, action, reverse, model, pk_set, **kwargs):
    field = LINKS[sender]
    if action in ("pre_remove", "pre_clear"):
        manager = getattr(instance, field.remote_field.get_accessor_name() if reverse else field.name)
        held = manager.values_list("pk", flat=True)
        instance._audit_going = set(held if pk_set is None else held.filter(pk__in=pk_set))
        return
    if action in ("post_remove", "post_clear"):
        action, pk_set = "post_remove", instance._audit_going
    if action not in ("post_add", "post_remove") or not pk_set:
        return
    others = model._default_manager.filter(pk__in=pk_set)
    users, items = (others, [instance]) if reverse else ([instance], others)
    ...
    for user in users:
        now = sorted(map(str, getattr(user, field.name).all()))
        _write(f"{field.name}_{verb}", user, {"name": str(user), field.name: names, "now": now})
```

Three subtleties, each with a test:

1. **Both directions grant a role.** `alice.roles.add(finance)` and `finance.users.add(carol)` do the same thing. In the second, Django calls the role the `instance` and the users `pk_set` (`reverse=True`). Both are recorded as one entry **per user**.
2. **`remove()` may name roles the user never had**, and `clear()` names nothing. So before any removal the handler reads what is **really held**, and records only that (BUG-03: the first version logged a removal that never happened).
3. **`now`** is the user's full role set after the change. An auditor reading one entry sees what the person could do from that moment on, without replaying the history.

### Deletions

```python
AFFECTED_USERS = {Team: "members", Role: "users"}
```

Deleting a team moves its members to "no team" **without saving them** (Django updates them in bulk, no signal). So the entry is written **before** the delete and lists who is affected:

```json
{"action": "team.deleted", "payload": {"name": "Temp", "affected_users": ["carol", "dave"]}}
```

---

## Step 2: who did it, and saving in a transaction

### The actor: `audit/middleware.py`

```python
_request = ContextVar("audit_request", default=None)

def current_actor():
    user = getattr(_request.get(), "user", None)
    return user if user is not None and user.is_authenticated else None

def audit_actor_middleware(get_response):
    def middleware(request):
        token = _request.set(request)
        try:
            return get_response(request)
        finally:
            _request.reset(token)
    return middleware
```

Middleware runs around every request. It keeps the request in a **context variable**: a value private to the request being handled, so two requests at once never see each other's user. The signal handlers ask `current_actor()`.

- The **request** is stored, not the user, so the user is read when the entry is written. That also works for API calls, where DRF identifies the JWT user only inside the view.
- Outside a request (`seed_demo`, `createsuperuser`, the shell) the actor is empty, like Week 6's system entries.
- `finally: reset` guarantees one request's user never leaks into the next one handled by the same worker.

Registered in `config/settings.py` right after `AuthenticationMiddleware`, which provides `request.user`.

### Saving in a transaction: `SavedInTransaction`

```python
class SavedInTransaction:
    def save(self, *args, **kwargs):
        with transaction.atomic(using=kwargs.get("using"), savepoint=False):
            super().save(*args, **kwargs)

class Team(SavedInTransaction, models.Model): ...
class Role(SavedInTransaction, models.Model): ...
class User(SavedInTransaction, AbstractUser): ...
```

Week 6's `write_entry()` refuses to run outside a transaction (NFR4: the change and its entry are stored together or not at all). The admin's add, change and delete pages run in one; `createsuperuser`, `changepassword`, the admin's **password** page and the shell do not. Wrapping `save()` closes that gap everywhere:

- **Already inside a transaction?** `savepoint=False` adds nothing: no extra queries, the same behaviour as Django's own `save()`.
- **Outside one?** It opens one, so the user row and its audit entry commit together.
- **Why listed first?** Python looks up `save()` from left to right. As the first base, the mixin's `save()` runs before Django's.

Two tests prove it: a failing audit write undoes a change made inside a transaction, and one made outside any transaction.

---

## Step 3: `verify_chain()`

**File:** `audit/services.py`. The report (4.4): "Verification reads the entries in sequence order, recomputes each hash, and compares it with both the stored hash and the next entry's prev_hash. The first mismatch identifies exactly where the chain was broken."

```python
def verify_chain() -> dict:
    sequence, prev_hash = 0, GENESIS_HASH
    for entry in AuditEntry.objects.order_by("sequence").iterator(chunk_size=2000):
        if problem := _link_problem(entry, sequence, prev_hash):
            error, detail = problem
            return {"valid": False, "checked": sequence, "broken_at": entry.sequence,
                    "error": error, "detail": detail}
        sequence, prev_hash = entry.sequence, entry.hash
    return {"valid": True, "checked": sequence, "last_hash": prev_hash}


def _link_problem(entry, sequence, prev_hash):
    if entry.sequence != sequence + 1:
        return "sequence_gap", f"Expected entry #{sequence + 1}, found #{entry.sequence}."
    if entry.prev_hash != prev_hash:
        points_at = f"entry #{sequence}" if sequence else "the genesis hash"
        return "prev_hash_mismatch", f"Entry #{entry.sequence} does not point at {points_at}."
    if entry_hash(entry) != entry.hash:
        return "hash_mismatch", f"Entry #{entry.sequence} no longer matches its hash."
    return None
```

Walk through it with entries 1, 2, 3:

| Reading | Expected sequence | Expected `prev_hash` | Checks |
|---|---|---|---|
| entry 1 | 1 | 64 zeros (genesis) | number, link, own hash |
| entry 2 | 2 | entry 1's stored hash | number, link, own hash |
| entry 3 | 3 | entry 2's stored hash | number, link, own hash |

What each attack looks like:

| Attack (raw SQL) | First check that fails | Reported at |
|---|---|---|
| Edit any column of entry k (payload, action, actor, entity, timestamp, stored hash) | `hash_mismatch` | k |
| Edit entry k's `prev_hash` | `prev_hash_mismatch` | k |
| Edit entry k **and** store its new correct hash | entry k+1 still points at the old hash: `prev_hash_mismatch` | k+1 |
| Delete entry k | k+1 arrives where k was expected: `sequence_gap` | k+1 |
| Delete entry k, then renumber everything after it to close the gap | the renumbered entry points at the deleted one: `prev_hash_mismatch` | k |
| Insert a forged entry after k (correct link, correct own hash), shifting the rest | the shifted entry points at k, not at the forgery: `prev_hash_mismatch` | k+2 |
| Change entry 1's `prev_hash` and re-hash it | `prev_hash_mismatch`, "does not point at the genesis hash" | 1 |

Why each line of the loop is there:

- **`order_by("sequence")`** although the model is ordered by sequence anyway: a security check should not depend on a default someone could change.
- **`.iterator(chunk_size=2000)`** reads entries in batches instead of loading the whole table into memory. It is one SELECT, so entries added while it runs are not seen: no false alarms mid-write.
- **`checked`** is how many entries were verified before the break: entries 1 to `checked` are intact.
- **`last_hash`** is the hash of the newest entry: the value to write down somewhere else (Step 7).

**One query** for the whole chain, tested. Measured speed (`week07_bugs.md`, section D): about **15 microseconds per entry** on both databases, 1.4 seconds for 100,000 entries.

---

## Step 4: the API and the command

```python
class AuditEntryViewSet(viewsets.ReadOnlyModelViewSet):
    ...
    permission_classes = [IsAdminRole]
    lookup_field = "sequence"

    @action(detail=False)
    def verify(self, request):
        """200 either way: a broken chain is a finding, not a failed request."""
        return Response(verify_chain())
```

- `@action(detail=False)` adds `GET /api/audit/verify/` to Week 6's viewset. It inherits `IsAdminRole`: others get 403, no token 401. POST is 405.
- DRF's router matches `verify` **before** the entry route `/api/audit/{sequence}/`, so it is never mistaken for an entry. Any other word there is 404, not 500 (tested; REVIEW-04).

Response shapes, with the values from the final live run:

```json
{"valid": true, "checked": 45, "last_hash": "b138df477a7c1f900ed365fa504210b1099584a79c47b96b5a27a86ffe519404"}
```

```json
{"valid": false, "checked": 42, "broken_at": 43, "error": "hash_mismatch",
 "detail": "Entry #43 no longer matches its hash."}
```

**The command** (`audit/management/commands/verify_audit_chain.py`):

```
$ python manage.py verify_audit_chain
Audit chain intact: 45 entries, last hash b138df477a7c1f900ed365fa504210b1099584a79c47b96b5a27a86ffe519404
```

When broken it raises `CommandError`, which prints the reason and exits with status 1, so `cron` or a CI job notices. Nothing schedules it yet (LATENT-11).

---

## Step 5: tests (baseline)

**Starting point:** Week 6's suite, unchanged: `220 passed, 3 skipped` (SQLite), `223 passed` (PostgreSQL).

**After the account signals:** 3 Week 6 tests failed on SQLite and 2 more on PostgreSQL, as expected, because the `org` fixture's accounts now come first in the chain (CHANGE-01). Adjusted.

**Baseline after building:** `267 passed, 3 skipped` (SQLite), `270 passed` (PostgreSQL).

### `tests/test_tamper.py` (28 tests)

| Area | Tests |
|---|---|
| TC12: a fresh chain verifies, in 1 query; an empty chain verifies | 2 |
| Done when / TC13: editing payload, action, entity id, entity type, timestamp or stored hash is reported **at that entry** | 6 (one per column) |
| Editing who acted; editing the link; the first entry's link to genesis | 3 |
| Edit and re-hash: reported at the next entry | 1 |
| TC14: delete from the middle; delete the first; delete and renumber; insert a forgery | 4 |
| **Known limits, pinned:** deleting the newest entries, and a rewrite with every hash recomputed, both still verify | 2 |
| API: admin verifies; the API reports the break; only admin (3 users); 401; POST 405; a word is 404 | 8 |
| Command: passes on intact, fails with the right message on broken | 2 |

### `tests/test_audit_accounts.py` (21 tests)

| Area | Tests |
|---|---|
| Creation: user then roles; teams and roles created and changed | 2 |
| Secrets never stored (old and new email, both passwords, the hash) | 1 |
| Changes: team and staff flag; a no-change save and a `last_login` save write nothing (1 query); admin sign-in writes nothing | 3 |
| Roles from both sides; remove and clear from both sides; removing a role nobody held; `set()` records only differences; groups and permissions | 5 |
| Deleting a team, a role, a user | 3 |
| Through the admin site: the admin is the actor (change form, add form, password page) | 2 |
| NFR4: failed audit write undoes the change, inside and outside a transaction | 2 |
| `seed_demo`: audited once (one entry per user), re-run adds nothing, chain intact | 1 |
| **Known gap, pinned:** `QuerySet.update()` and `team.members.add()` are not recorded | 2 |

---

## Step 6: the live tamper demonstration

**File:** `scripts/tamper_demo.py`. It plays an attacker with database access: it changes audit rows with SQL **while the server is running**, then asks the server's endpoint what it sees. Each change is put back, and the last check proves the chain ended exactly as it started.

Final run on a fresh SQLite database, after the Week 2 to 5 smoke scripts:

```
[PASS] the chain verifies before we touch it (TC12)  (valid, 42 entries)

Target: entry #43, alice's request.created. Anchor written down: last_hash b138df477a7c1f90...

[PASS] edit entry #43's payload in SQL -> reported at #43 (TC13)  (broken at #43: hash_mismatch, Entry #43 no longer matches its hash.)
[PASS] put back -> valid again  (valid, 45 entries)
[PASS] edit AND re-hash entry #43 -> reported at #44, which still points at the old hash  (broken at #44: prev_hash_mismatch, Entry #44 does not point at entry #43.)
[PASS] delete entry #43 -> reported at #44 (TC14)  (broken at #44: sequence_gap, Expected entry #43, found #44.)
[PASS] put back -> valid again  (valid, 45 entries)
[PASS] alice asks to verify -> 403  (HTTP 403)

What the chain cannot see (report 4.4, 8.1):
[INFO] delete the NEWEST entry #45 -> valid, 44 entries. Not detected; only the anchor shows it (last_hash now 1b1817092c3e9bde...).
[INFO] set request 9 to REJECTED in SQL -> chain valid, 45 entries. The chain protects the log, not the business tables.
[PASS] everything put back: same entries, same last hash as the anchor  (valid, 45 entries)

All checks passed.
```

The same run against the PostgreSQL sandbox (all five smoke scripts, then the demo): every smoke check passed and the demo 8 of 8, with `jsonb` payloads and timestamps put back exactly (`Audit chain intact: 45 entries`). Server logs: no 500s.

How it puts a row back: before an attack it reads the row's raw columns, and afterwards deletes whatever is there and inserts the original. The final "same last hash as the anchor" check proves nothing was lost or altered on the way.

Safety: it refuses to run unless `DEBUG` is on (`Refusing to run: DEBUG is off.`), and it lives in `scripts/`, not in the app.

---

## Step 7: what the chain cannot see

These are not bugs in this week's code; they are limits of the design the report chose (4.4, 8.1). Two tests and two demo lines pin them so that nobody, including an examiner, is told more than is true.

1. **Deleting the newest entries.** Each entry vouches for the one before it, so the last entry has nobody vouching for it. Delete it and the chain is shorter but valid. Only someone who wrote down the old `last_hash` notices.
2. **A rewrite from any point onwards.** The hash has no secret in it. Anyone who can write to the database and has read this code can change entry k and recompute every hash after it. `test_known_limit_a_rewrite_with_every_hash_recomputed_goes_unnoticed` does exactly that; the result is `valid: true` with a different `last_hash`.
3. **The business tables.** The demo sets a request to REJECTED directly in `workflows_request`. The API shows REJECTED and the chain is still valid, because the chain protects **its own entries**. The truth is in the log (the last transition says APPROVED), but nothing compares the two yet.

All three have known remedies, listed below as decisions for you.

---

## Step 8: code review

| # | Finding | Change |
|---|---|---|
| 1 | Every admin sign-in paid a query for the user's team, for nothing (REVIEW-01) | Snapshot only when there is something to compare. Strict test: failed on the old code with `Expected to perform 1 queries but 2 were done` |
| 2 | Removing a role nobody held was logged (BUG-03) | Record only what is really held; `clear()` merged into the same branch |
| 3 | An abstract base class leaked its `Meta` into `User` (BUG-01) and triggered a false lint warning | A plain mixin, 3 lines shorter |
| 4 | The verification loop used `if/elif/else` with `continue` | A small `_link_problem()` function |
| 5 | `lookup_value_regex` on the viewset did nothing (mutation M17 survived) | Removed |
| 6 | No test tied entry #1 to the genesis hash | Test added; mutation M14 now caught |
| 7 | Middleware written as a class | A function, Django's style for simple middleware |
| 8 | A test used Django's private `_raw_delete()` | Plain SQL |

### How much was simplified

Non-blank application lines added since Week 6 (`accounts`, `workflows`, `audit`, `config`; migrations, tests, scripts and docs not counted):

| | Before review | After review |
|---|---|---|
| Lines added | 183 | **188 (+3%)** |
| Lines removed | 11 | 11 |
| **Net** | **172** | **177 (+3%)** |
| Queries for an admin sign-in (`last_login` save) | 2 | **1** |
| False "roles removed" entries | possible | **none** |

**Harsh read:** the rule says "shorten", and the code got 5 lines longer. Cutting lines was possible (drop the `_link_problem` helper, drop the comments that explain `remove()` and `clear()`), but each cut would have made a security check harder to read or reintroduced a false entry. I chose correctness over the line count and am reporting it as such. Most of this week's lines are one new module, `accounts/signals.py` (90 lines, a quarter of them its docstring and comments).

### What was deliberately NOT shortened

- **The module docstring of `accounts/signals.py`**, with the table of actions. It is the only place that lists what the log contains.
- **`return None` at the end of `_link_problem()`.** PEP 8 asks for it when other branches return a value.
- **The explicit `order_by("sequence")`** in `verify_chain()` (see Step 3).

---

## Step 9: re-test, mutations, clean-room

| Check | Result |
|---|---|
| SQLite | **269 passed, 3 skipped** |
| PostgreSQL 16.15 | **272 passed** |
| `makemigrations --check` | No changes detected |
| ruff (app code and this week's files) | No findings outside generated migrations |
| Clean-room (fresh venv, `requirements.txt` only, `LOGIN_THROTTLE_RATE` unset) | **269 passed, 3 skipped** |
| Live, SQLite: smoke Weeks 2 to 6 | 8 + 7 + 10 + 14 + 20 = **59/59** |
| Live, SQLite: tamper demo | **8/8**, 2 limits shown |
| Live, PostgreSQL: smoke Weeks 2 to 6, tamper demo | all passed (demo 8/8) |
| Server errors (500) in all live runs | **0** |

The first clean-room run failed one test. The cause was my shell, not the code (BUG-05); the test now pins its own rate.

**Mutations** (each breaks one rule in a throwaway copy; the full suite runs; the number is how many tests failed):

| # | Mutation | Result |
|---|---|---|
| M1 | Account signals never connected | Caught (13) |
| M2 | Email and password values logged | Caught (3) |
| M3 | `last_login` saves look up old values | Caught (1) |
| M4 | Creation not recorded | Caught (5) |
| M5 | Grants from the role's side ignored | Caught (2) |
| M6 | `clear()` ignored | Caught (1) |
| M7 | Saves not wrapped in a transaction | Caught (1 failed, 1 error) |
| M8 | Actor never known | Caught (2) |
| M9 | Django admin powers not tracked | Caught (1) |
| M10 | Deletions not recorded | Caught (3) |
| M11 | Verification skips the sequence check | Caught (3) |
| M12 | Verification skips the link check | Caught (5) |
| M13 | Verification trusts stored hashes | Caught (8) |
| M14 | First entry not tied to genesis | Caught (1) |
| M15 | Anyone signed in may verify | Caught (3) |
| M16 | Command exits 0 on a broken chain | Caught (1) |
| M17 | A save that changes nothing still writes | Caught (2) |
| M18 | `seed_demo` saves new users twice | Caught (1) |
| M19 | `remove()` records roles never held | Caught (1) |

19 of 19 caught. In the first round, M17 was "the entry route accepts any text"; it survived, which proved the line redundant (Step 8, item 5), so it was replaced.

---

## How to verify Week 7 yourself

PowerShell, from the `FlowGuard` folder, with the venv active. No migration this week.

```powershell
python -m pytest                       # expect: 269 passed, 3 skipped
python manage.py verify_audit_chain    # "Audit chain intact: ..." on your database
python manage.py runserver
```

Second window (same folder, same `.env`, because the demo opens the database itself):

```powershell
python scripts\tamper_demo.py          # expect: All checks passed
```

By hand, as admin:

```powershell
$t = (Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/auth/token/ -ContentType 'application/json' `
  -Body '{"username":"admin","password":"FlowGuard!2026"}').access
Invoke-RestMethod http://127.0.0.1:8000/api/audit/verify/ -Headers @{Authorization="Bearer $t"}
```

Then break it yourself with the `sqlite3` tool or a DB browser (`UPDATE audit_auditentry SET payload = '{}' WHERE sequence = 3;`), call verify again, and see entry 3 reported. **Do this on a copy of `db.sqlite3`**: there is no undo except restoring the file.

In the admin site: change a user's team or roles, then look at **Audit → Audit entries**: the newest entries show your change, with you as the actor.

**Note on an existing database:** accounts created before this week have no `user.created` entry, because the log only starts recording them this week. Their next change is recorded normally.

### Check your understanding

1. Why does `_remember` read the row back from the database instead of trusting the object in memory?
2. `team.members.add(bob)` moves bob without an audit entry. Why, and why is that accepted?
3. Why is the request, not the user, stored in the context variable?
4. Entry 43 was edited and correctly re-hashed. Why is entry 44 the one reported?
5. Why can deleting the **newest** entry never be detected by the chain alone? What would detect it?
6. Why does a broken chain return HTTP 200?

---

## Where this design will fail (tech-lead review)

1. **Tail deletion and full rewrites pass verification.** This is the report's own limitation (4.4), now proven by tests. The fix is cheap and not code-heavy: write `last_hash` somewhere the database administrator cannot change (a daily email, a separate machine, a signed file) and compare. Until then, "tamper-evident" means "evident to anyone who did not also edit everything after the change".
2. **The hash has no key.** SHA-256 alone proves consistency, not authorship. An HMAC keyed with a secret kept outside the database (environment variable or a secrets manager) would force an attacker to steal the key as well as reach the database. It is a deviation from the report's plain SHA-256, so it is your call.
3. **Business data is not protected.** The demo changed a request's state directly in SQL and the chain stayed valid. A reconciliation check (each request's current state equals the target of its last audited transition; each history row has its audit entry) would catch it. It is O(number of requests), the same order as verification.
4. **Nobody is alerted.** Verification only detects tampering when someone runs it. The command exists; scheduling it belongs with deployment (Week 11).
5. **Verification grows linearly:** about 15 s per million entries. A web worker with a 30-second timeout fails around 2 million entries. The command has no timeout; checkpoints (verify from the last trusted hash, report 8.2) fix both.
6. **ADMIN verifies the trail that records ADMIN's own actions** (Week 6 LATENT-05). An admin who tampers can also choose not to verify. Separate auditor role, or the external anchor from point 1.
7. **Signals have blind spots:** bulk updates, `bulk_create`, `loaddata` and raw SQL (pinned by a test). This week nothing in the project uses them on users, but nothing stops tomorrow's code from doing so.
8. **Deleting a role breaks locked workflows silently.** Probe: deleting MANAGER left `approve` with no allowed role on a workflow that has requests. It is now in the log; it should be **blocked** (Week 4's lock does not cover it).
9. **Test cost:** creating a user went from 3 to 10 queries, and the suite runs 60 to 100% longer (SQLite 5.5 s to 8.4 to 11.5 s). Irrelevant in production (accounts change rarely), noticeable in CI as the suite grows.

### Harsh truth

The report's Week 7 goal is met literally: edit a row, verification names it. But the demonstration is only convincing against a **naive** attacker. Someone who knows the algorithm can delete the newest entries or rewrite a suffix, and someone who only cares about the outcome can edit the request table and leave the log alone. This week's chain is a strong **consistency** check and a weak **security** control until it has an external anchor. Saying "the audit log cannot be tampered with" in a demo or a report would be false. "Tampering with any entry except the newest is detected, unless every later hash is recomputed" is what the evidence supports.

### Decisions for you (none blocks Week 8)

1. **Anchor `last_hash` externally?** Cheapest first step: the scheduled `verify_audit_chain` writes the last hash to a file outside the database, and the next run compares. Recommended, as part of Week 11 (deployment).
2. **Key the hash (HMAC)?** A deviation from the report. It raises the bar from "has database access" to "has database access and the key". Recommended if the examiners care about insider threats; otherwise record it as future work.
3. **Reconciliation check for requests?** Catches edits to the business tables. About half a day. Recommended for Week 12's demo, where "change the request directly" is the obvious question.
4. **Block deleting a role that a workflow uses?** A small change. Recommended for Week 8 or 8.

---

## What Week 8 builds on

Week 8 in the plan (the SDLC report's Day 7): "Tests for permissions, transitions and tampering; about 15 to 20 tests pass". The suite already has 272, including every tampering case the report lists (TC12 to TC14) and the known limits. Week 8 can therefore spend its time on what is **not** yet tested: coverage measurement (`pytest --cov`, report 6.3, never run so far), the gaps above if you choose any, and an end-to-end test of a whole leave lifecycle through the API with the chain verified at the end.

Week 8 starts only when you say **continue for week 8**.
