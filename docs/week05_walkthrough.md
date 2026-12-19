# FlowGuard Week 5 walkthrough: object-level checks and request history

**Done when (from the plan):** cross-team approval is blocked.

**Status: done and verified.**

- dave (Sales manager) tries to approve alice's Engineering request: **404**. dave cannot see it in a list, its detail or its history either (TC07).
- bob (Engineering manager) approves it: **200**.
- bob tries to approve bob's own request: **403** `not_permitted_on_request`. Nobody reviews their own request.
- bob tries to submit alice's draft: **403**. A draft belongs to its creator.
- Every transition now writes a `RequestHistory` row with its comment, and `GET /api/requests/{id}/history/` returns them, with the same visibility as the request itself.
- The two Week 4 strict-xfail tests pass without their markers.

**Test results on the final, shortened code:**

| Database | Result |
|---|---|
| SQLite (project default) | **181 passed**, 1 skipped (PostgreSQL-only race test), 0 xfailed |
| PostgreSQL 16 (sandbox check, not a project change) | **182 passed** |

Week 4 ended at 145 tests (142 passed, 1 skipped, 2 xfailed). Week 5 ends at 182: 37 more, and no expected failures left.

13 deliberate code breakages (mutations) were each caught, after one gap was found and closed. The 4 smoke scripts (Weeks 2 to 5) passed 38 of 38 checks against a live server, with no 500 in the server log. As a clean-room check, the delivered folder was rebuilt in an empty directory with a fresh venv from `requirements.txt`: migrations apply, `makemigrations --check` reports no changes, and the suite gives the same 181/1.

**Code review result:** Week 5's application code went from **174 to 168 added lines (−3%)**, net **137 to 131 (−4%)**, with zero regressions. The line count barely moved. The real gains were removing a second copy of the permission policy, two duplicated length limits and a duplicated JSON shape (Step 6).

Every output quoted below was captured during the real build on 13 Dec 2026.

---

## Contents

1. [Decisions taken this week (and how to reverse them)](#1-decisions-taken-this-week-and-how-to-reverse-them)
2. [Files added and changed](#2-files-added-and-changed)
3. [Step 1: the RequestHistory model and migration](#step-1-the-requesthistory-model-and-migration)
4. [Step 2: the object-level rules](#step-2-the-object-level-rules-workflowspermissionspy)
5. [Step 3: the engine](#step-3-the-engine-perform_transition)
6. [Step 4: the API and the admin site](#step-4-the-api-and-the-admin-site)
7. [Step 5: tests (baseline)](#step-5-tests-baseline)
8. [Step 6: code review and shortening](#step-6-code-review-and-shortening)
9. [Step 7: full suite after the refactor](#step-7-full-suite-after-the-refactor)
10. [Step 8: mutation checks](#step-8-mutation-checks)
11. [Step 9: live run and clean-room rebuild](#step-9-live-run-and-clean-room-rebuild)
12. [How to verify Week 5 yourself](#how-to-verify-week-5-yourself)
13. [Where this design will fail (tech-lead review)](#where-this-design-will-fail-tech-lead-review)
14. [What Week 6 builds on](#what-week-6-builds-on)

---

## 1. Decisions taken this week (and how to reverse them)

All of these can be reversed before Week 6 starts writing them into the hash-chained audit log.

| # | Decision | Why | To reverse |
|---|---|---|---|
| D1 | **Visibility follows the report's access column:** owner, the creator's team manager, finance, admin. It is one table, `ROLE_SCOPE`, not a data-driven rule. | Week 4 asked for this to be decided this week (Week 4 LATENT-02). The strict-report rule wins, as it did for the `Request` name. | Add a `scope` field to `Role` (one migration) and read it instead of `ROLE_SCOPE`. |
| D2 | **A draft belongs to its creator.** While a request is in its workflow's initial state, only the creator can move it on. | Without it, bob (who holds EMPLOYEE, the submit role, and can see alice's request) could submit alice's draft on alice's behalf. A role-based version of this rule broke manager-started workflows (DESIGN-01 in the bug log). | Remove the `is_initial` branch in `refusal()`. |
| D3 | **Nobody reviews their own request**, whatever their role: MANAGER, FINANCE or ADMIN. | Basic separation of duties; open since Week 2 (LATENT-02). The report does not say it, but approving your own leave makes the approval meaningless. | Remove the `if own` branch in `refusal()`. |
| D4 | **A role not listed in `ROLE_SCOPE` reaches its holder's own requests only.** | Deny by default (NFR2): a new approver role fails closed, never open. | Change the default in `scopes_of()`. |
| D5 | **Team scope uses current teams**, not the teams at the time the request was created. | The report's `Request` table has no team column. Snapshotting would be a schema deviation. | Add `Request.team`, filled on creation. |
| D6 | **Cross-team is 404 in the API, 403 in the engine.** | The report asks for both: TC07 expects 404 (query scoping, 4.6), and the engine's pseudocode (4.3) says 403. The API never lets a cross-team manager reach the engine. | Not recommended. |
| D7 | **History stores state names, not state ids.** | The report lists `from_state, to_state` without `_id`, unlike every foreign key it lists. A row then reads on its own. | Change both to `ForeignKey(State)`. |
| D8 | **History lists transitions only, not the creation.** | The report's history table needs a `transition_id`, and creating a request is not a transition. Creation time and creator are on the request itself. | Make `transition` nullable and write a row on creation. |

---

## 2. Files added and changed

**New**

| File | What it holds |
|---|---|
| `workflows/migrations/0002_requesthistory.py` | Creates the `workflows_requesthistory` table (generated by `makemigrations`) |
| `tests/test_history.py` | 21 tests for history: writing, reading, visibility, atomicity, read-only |
| `scripts/smoke_week5.py` | Live-server check for this week's rules |
| `docs/week05_walkthrough.md`, `docs/week05_bugs.md` | This week's docs |

**Changed**

| File | Change |
|---|---|
| `workflows/models.py` | `RequestHistory` model; `STATE_NAME_MAX_LENGTH` constant shared with `State.name` |
| `workflows/permissions.py` | `ROLE_SCOPE`, team-scoped `visible_requests()`, `refusal()` and `may_act()` |
| `workflows/services.py` | `perform_transition(..., comment="")`: object-level check, `NotPermittedOnRequest`, history row |
| `workflows/serializers.py` | `TransitionInputSerializer` now a `ModelSerializer`; `available_transitions` applies the object check; `RequestHistorySerializer` |
| `workflows/views.py` | Passes `comment` to the engine; new `history` action |
| `workflows/admin.py` | Read-only history table on the request page |
| `accounts/serializers.py` | `UserSummarySerializer` (`{id, username}`), shared by `created_by` and `actor` |
| `tests/test_permissions.py` | xfail markers removed; 16 more tests for the object-level rules |
| `tests/test_transitions.py` | Race test uses two managers from the **same** team (BUG-02) and checks history |
| `docs/PROJECT_STATE.md` | Week 5 section appended; snapshot, routes and deviations updated |

**Migration added:** `workflows.0002_requesthistory`. Nothing else in the schema changed: `makemigrations --check` reports `No changes detected` after the refactor too.

---

## Step 1: the RequestHistory model and migration

**File:** `workflows/models.py`

```python
class RequestHistory(models.Model):
    request = models.ForeignKey(Request, on_delete=models.PROTECT, related_name="history")
    transition = models.ForeignKey(Transition, on_delete=models.PROTECT, related_name="+")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    from_state = models.CharField(max_length=STATE_NAME_MAX_LENGTH)
    to_state = models.CharField(max_length=STATE_NAME_MAX_LENGTH)
    comment = models.CharField(max_length=1000, blank=True)
    timestamp = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
```

Field by field, against the report's table (4.2: `id, request_id, transition_id, actor_id, from_state, to_state, comment, timestamp`):

| Field | Why it looks like this |
|---|---|
| `request` | Which request moved. `related_name="history"` gives `approval.history.all()`. |
| `transition` | Which transition row was used. Lets you tell apart two transitions with the same name (from Week 9, conditional twins). |
| `actor` | Who did it. |
| `from_state`, `to_state` | State **names**, copied at the time (D7). The report writes `_id` for every foreign key, but not for these two. |
| `comment` | The optional comment from `/transition/`. Stored at last (Week 4 accepted it and threw it away). |
| `timestamp` | Set once on insert (`auto_now_add`). |

**`on_delete=models.PROTECT` on every foreign key.** Deleting a user who approved something, a transition that was used, or a request with history raises `ProtectedError` instead of silently deleting history. A test proves it for the approver and the request.

**`related_name="+"`** means "no reverse accessor". `user.requesthistory_set` would be noise. PROTECT still works without it: Django's delete checker looks at hidden relations too, and the test proves that.

**`ordering = ["id"]`, not timestamp.** Two transitions of the same request cannot overlap: the second waits for the first's row lock. So the id (handed out by the database in insert order) is the true order. Two app servers' clocks can disagree; the id sequence cannot.

**`STATE_NAME_MAX_LENGTH = 50`** is used by `State.name` and both history columns, so a longer state name can never be accepted by one and refused by the other (REVIEW-02).

**Command that created the migration:**

```
$ python manage.py makemigrations workflows -n requesthistory
Migrations for 'workflows':
  workflows/migrations/0002_requesthistory.py
    + Create model RequestHistory
```

`-n requesthistory` names the file. Without it Django picks a name like `0002_auto_...`. Apply it with `python manage.py migrate`.

**What this table is not:** evidence. Anyone with database access can edit a history row, and nothing would notice. Tamper detection is the audit chain's job (Week 6). The report keeps the two apart on purpose (4.2).

---

## Step 2: the object-level rules (`workflows/permissions.py`)

The report has two layers of authorisation (4.6): **role** checks ("what kind of user is this?", Week 4) and **object** checks ("is this request within the user's reach?", this week).

### 2a. Scopes

```python
OWN, TEAM, ALL = "own", "team", "all"

ROLE_SCOPE = {
    RoleName.EMPLOYEE: OWN,
    RoleName.MANAGER: TEAM,
    RoleName.FINANCE: ALL,
    RoleName.ADMIN: ALL,
}

def scopes_of(role_names: set[str]) -> set[str]:
    return {ROLE_SCOPE.get(name, OWN) for name in role_names}
```

This is the report's actors table (3.1) as data: employees reach their own requests, managers their own team's, finance and admin everyone's. `ROLE_SCOPE.get(name, OWN)` is D4: an unknown role reaches nothing beyond its holder's own requests.

### 2b. Who sees what: `visible_requests()`

```python
def visible_requests(user, user_roles):
    scopes = scopes_of(user_roles)
    if ALL in scopes:
        return Request.objects.all()
    visible = Q(created_by=user)
    if TEAM in scopes and user.team_id is not None:
        visible |= Q(created_by__team_id=user.team_id)
    return Request.objects.filter(visible)
```

- `Q(...)` builds a `WHERE` condition; `|` means OR. For bob this is `WHERE created_by = bob OR creator.team_id = Engineering`.
- Every endpoint that takes an id (`detail`, `/transition/`, `/history/`) starts with DRF's `get_object()`, which looks the id up **inside** this queryset. A request outside it is simply "not found": **404**, not 403, so the API never confirms it exists (report 4.6). That is how TC07 becomes a 404.

**The NULL trap.** Look at `and user.team_id is not None`. Without it, a manager with no team would run `created_by__team_id=None`, which Django turns into `WHERE team_id IS NULL`: **every teamless user's requests**. A manager with no team would see the people with no team, which is the opposite of what anyone intends. A test (`test_manager_without_a_team_does_not_see_every_teamless_request`) and two mutations (M2, M5) pin this.

### 2c. Who may act: `refusal()` and `may_act()`

```python
def refusal(user, approval, acting_roles) -> str | None:
    if not acting_roles:
        return "you hold none of the roles this action allows"
    own = approval.created_by_id == user.pk
    if approval.current_state.is_initial:
        return None if own else "a draft is moved on by its creator only"
    if own:
        return "nobody can review their own request"
    scopes = scopes_of(acting_roles)
    team = user.team_id
    if ALL in scopes or (TEAM in scopes and team is not None and approval.created_by.team_id == team):
        return None
    return "it is outside the reach of your role"


def may_act(user, approval, acting_roles) -> bool:
    return refusal(user, approval, acting_roles) is None
```

`refusal()` returns `None` when the action is allowed, and otherwise the reason it is not. Reading top to bottom:

1. **No role, no action.** Owning a draft is not enough if you no longer hold the role it needs (REVIEW-05).
2. **Drafts belong to their creator** (D2). While the request sits in its workflow's initial state, only the creator moves it on.
3. **No self-review** (D3). After the draft stage, the creator is out.
4. **Reach.** FINANCE and ADMIN reach everyone; a MANAGER reaches the creator's team (with the same NULL guard as above).

**`acting_roles` is the key idea.** It is not all of the user's roles: it is the roles the user holds **that this transition allows**. bob holds EMPLOYEE and MANAGER. For `approve` (allows MANAGER) bob's acting roles are `{MANAGER}`; for `submit` (allows EMPLOYEE) they are `{EMPLOYEE}`. So bob is judged as a manager when approving and as an employee when submitting, never as "whichever role helps".

**Why "draft" means "initial state".** Week 4 decided that the roles allowed on transitions leaving the initial state are the roles that **start** requests (`creator_roles()`). The same transitions are the creator's to perform. No transition name such as "submit" is hard-coded, so a new workflow needs no code change (NFR6).

### 2d. Worked examples (leave approval, demo users)

alice and bob are Engineering, carol and dave are Sales, frank is Finance. bob and dave are EMPLOYEE + MANAGER; frank is EMPLOYEE + FINANCE.

| Who | Action | On | API result | Which rule |
|---|---|---|---|---|
| alice | submit | alice's draft | 200 | the draft is alice's |
| bob | submit | alice's draft | 403 | draft belongs to its creator |
| frank | submit | alice's draft | 403 | draft belongs to its creator |
| bob | approve | alice's pending | 200 | MANAGER, same team |
| dave | approve | alice's pending | **404** | cannot see it (TC07) |
| bob | approve | bob's own pending | 403 | no self-review |
| frank | approve | alice's pending | 403 | role check: FINANCE is not on leave approval |
| carol | approve | alice's pending | 404 | cannot see it |

---

## Step 3: the engine (`perform_transition`)

**File:** `workflows/services.py`. New parts only; the row lock and candidate query are Week 4's.

```python
@transaction.atomic
def perform_transition(request, transition_name, user, comment=""):
    request = Request.objects.select_for_update().get(pk=request.pk)
    state = request.current_state
    candidates = [...]                                  # Week 4
    if not candidates:
        raise InvalidTransition(...)                    # 400

    user_roles = user.role_names()
    acting = {t: {r.name for r in t.allowed_roles.all()} & user_roles for t in candidates}
    if not any(acting.values()):
        raise RoleNotPermitted(...)                     # 403 role_not_permitted

    refusals = {t: refusal(user, request, roles) for t, roles in acting.items() if roles}
    permitted = [t for t, reason in refusals.items() if reason is None]
    if not permitted:
        reason = next(iter(refusals.values()))
        raise NotPermittedOnRequest(f"You cannot '{transition_name}' this request: {reason}.")  # 403

    ...                                                 # conditions (Week 9), ambiguity (Week 4)

    transition = permitted[0]
    request.current_state = transition.to_state
    request.save(update_fields=["current_state", "updated_at"])
    RequestHistory.objects.create(
        request=request, transition=transition, actor=user,
        from_state=state.name, to_state=transition.to_state.name, comment=comment,
    )
    return request
```

**Check order** follows the report's pseudocode (4.3): valid transition (400), then role (403 `role_not_permitted`), then object (403 `not_permitted_on_request`), then conditions. Each failure has its own `code`, so a client can tell "wrong role" from "wrong request".

**`acting`** maps each candidate transition to the user's acting roles for it (Step 2c). `& user_roles` is set intersection.

**One transaction.** `@transaction.atomic` wraps the state change and the history row. If writing history fails, the state change is rolled back too. `test_state_change_and_history_are_one_transaction` proves it by making `RequestHistory.save` raise "disk full": the request stays in DRAFT and no row exists. Week 6 adds the audit entry inside the same transaction (NFR4).

**Why the engine checks what the API already hid.** dave never reaches this code through the API (404 first). But the admin site, a management command or a shell session can call `perform_transition()` directly. `test_engine_blocks_cross_team_approval_without_http` shows the engine refuses dave on its own.

**Why the creator's team is read here, inside the lock.** `request.created_by.team_id` costs one small query. It is **not** joined into the locked query with `select_related`: Week 4's BUG-04 showed what a join inside `select_for_update()` does on PostgreSQL. It would also lock the creator's user row for the whole transition.

---

## Step 4: the API and the admin site

### `POST /api/requests/{id}/transition/` now stores the comment

```python
class TransitionInputSerializer(serializers.ModelSerializer):
    transition = serializers.CharField(max_length=50)

    class Meta:
        model = RequestHistory
        fields = ("transition", "comment")
        extra_kwargs = {"comment": {"default": ""}}
```

It is a `ModelSerializer` over `RequestHistory` so that `comment`'s limits (1000 characters, blank allowed) come from the model, where the comment is stored. A 1001-character comment is a 400 naming `comment`, and nothing moves. `transition` is declared by hand because the body carries a transition **name**, not an id.

### `available_transitions` applies the same object check

```python
return sorted({
    t.name
    for t in obj.current_state.outgoing.all()
    if t.workflow_id == wf == t.to_state.workflow_id
    and may_act(user, obj, roles & {r.name for r in t.allowed_roles.all()})
})
```

Week 4's version only checked roles, so bob would have been offered `approve` on bob's own request and `submit` on alice's draft, then refused on clicking. The server-side action list must never offer what the engine refuses (report 5.4). It still costs no extra queries: `created_by` and `current_state` are already joined, and the list endpoint stays at **4 queries** for any number of requests (Week 4's test still passes unchanged).

### `GET /api/requests/{id}/history/` (new)

```python
@action(detail=True, methods=["get"])
def history(self, request, pk=None):
    approval = self.get_object()  # same visibility as the detail view (report 4.5)
    entries = approval.history.select_related("transition", "actor")
    return Response(RequestHistorySerializer(entries, many=True).data)
```

- `@action(detail=True)` adds the route `/api/requests/{id}/history/` to the existing router. Only GET is allowed, so POST, PUT, PATCH and DELETE are **405**.
- `self.get_object()` reuses `visible_requests()`, so history is visible to exactly the people who can see the request (report 4.5: "Same as detail").
- `select_related("transition", "actor")` loads the transition names and usernames in the same query, so 21 rows cost the same as 1 (**5 queries** in total, tested).

Response:

```json
[
  {"id": 1, "transition": "submit", "actor": {"id": 2, "username": "alice"},
   "from_state": "DRAFT", "to_state": "PENDING", "comment": "Family visit",
   "timestamp": "2026-12-13T..."},
  {"id": 2, "transition": "approve", "actor": {"id": 3, "username": "bob"},
   "from_state": "PENDING", "to_state": "APPROVED", "comment": "Enjoy",
   "timestamp": "2026-12-13T..."}
]
```

`actor` and the request's `created_by` both use `UserSummarySerializer` (`accounts/serializers.py`), so both always have the same shape.

### Admin: read-only history on the request page

```python
class RequestHistoryInline(admin.TabularInline):
    model = RequestHistory
    fields = readonly_fields = ("timestamp", "transition", "actor", "from_state", "to_state", "comment")

    def has_add_permission(self, request, obj=None):
        return False

    has_change_permission = has_delete_permission = has_add_permission
```

The last line says "changing and deleting are refused the same way as adding": all three names point at the same method. With adding refused, Django renders no blank rows and no "add another" link; with deleting refused, no delete boxes. Open any request in `/admin/workflows/request/` to see its history table.

---

## Step 5: tests (baseline)

### Starting point

The Week 4 suite, rebuilt in a fresh Python 3.12 venv before any change:

```
142 passed, 1 skipped, 2 xfailed in 3.24s
```

### First run after building: the two xfail tests "fail"

```
[XPASS(strict)] Week 5: managers act on their own team only (FR6, TC07)
[XPASS(strict)] Week 5: nobody approves their own request (Week 2 LATENT-02)
2 failed, 142 passed, 1 skipped in 3.18s
```

This is the point of `strict=True`: once the gap is closed, the test fails until its marker is removed. Markers removed (EXPECTED-01 in the bug log).

### New tests, then one test bug

The first run of the new tests hit `KeyError: 'HR'`: the user fixture only knows the 4 built-in roles (BUG-01). Fixed in the test. SQLite baseline:

```
181 passed, 1 skipped in 3.92s
```

### The PostgreSQL run: green on SQLite, red on PostgreSQL

```
FAILED tests/test_transitions.py::test_two_managers_approving_at_once_only_one_wins
  workflows.services.NotPermittedOnRequest: You cannot 'approve' this request: ...
1 failed, 181 passed, 1 warning in 6.85s
```

The Week 4 race test made bob and **dave** approve at once. After this week, dave is refused for being on the wrong team, so the test no longer tests the lock at all. SQLite skips this test, so it said nothing. Fixed by racing bob against erin, a second Engineering manager, and checking that history holds exactly one approval (BUG-02).

```
5 runs:            1 passed, 19 deselected   (x5)
full suite:        182 passed in 6.26s
```

### What the new tests cover

| Area | Tests (file) |
|---|---|
| TC07 over HTTP: approve, detail and list all hide alice's request from dave | `test_tc07_manager_from_another_team_gets_404` (permissions) |
| Engine refuses cross-team without HTTP | `test_engine_blocks_cross_team_approval_without_http` |
| Self-approval: 403, and no actions offered | `test_manager_cannot_approve_own_request` |
| Drafts belong to their creator (bob and frank cannot submit alice's) | `test_a_draft_is_moved_on_by_its_creator_only` |
| A creator who lost the role is offered nothing | `test_creator_who_lost_the_role_is_offered_nothing` |
| Who sees whose requests, for all 6 demo users | `test_visibility_matrix` (6 cases) |
| The NULL trap | `test_manager_without_a_team_does_not_see_every_teamless_request` |
| Scope follows the creator's current team | `test_moving_teams_moves_the_request_to_the_new_manager` |
| ALL scope reaches every team, but not your own | `test_an_all_scope_reviewer_reaches_every_team_but_not_their_own` |
| A new role fails closed | `test_a_new_approver_role_fails_closed` |
| Manager-started workflows still work (DESIGN-01) | `test_a_manager_started_workflow_can_still_be_submitted` |
| Role matrix: dave approve/reject → 404 | 2 new cases in `test_role_matrix_on_pending_leave` |
| History rows, order, comments, JSON shape | `test_history.py` |
| Refused transitions write no history | `test_refused_transitions_write_no_history` (3 cases) |
| State change and history are one transaction | `test_state_change_and_history_are_one_transaction` |
| History visibility = detail visibility; 401; 405 | 6 + 1 + 4 cases |
| Over-long comment → 400, nothing moves | `test_overlong_comment_is_400_and_changes_nothing` |
| Constant query count for history | `test_history_query_count_is_constant` |
| PROTECT on approver and request | `test_history_protects_what_it_refers_to` |
| Admin shows history read-only | `test_admin_shows_history_read_only` |

---

## Step 6: code review and shortening

### What changed

| # | Finding | Change |
|---|---|---|
| 1 | The engine re-derived **why** an action was refused with its own copy of the three rules (REVIEW-01) | `refusal()` returns the reason; the engine prints it; `may_act()` wraps it |
| 2 | `comment` (1000) and state-name (50) limits written twice (REVIEW-02) | `TransitionInputSerializer` reads the model; `STATE_NAME_MAX_LENGTH` |
| 3 | `{id, username}` built by hand in two serializers (REVIEW-03) | `UserSummarySerializer` |
| 4 | `required=False` next to a default; admin `extra = 0` and `can_delete = False` did nothing (REVIEW-04) | Removed, after a probe proved Django already does it |
| 5 | `may_act` said "yes" for an empty role set on your own draft (REVIEW-05) | Empty roles refused first; the serializer's own guard dropped |
| 6 | Serializer loop with a temporary set | One set comprehension, as in Week 4 |
| 7 | View spread the engine call over 6 lines | 2 lines |
| 8 | A test's parametrization used an `if` on its own parameters, plus one redundant case | Clear `submitted` flag; redundant case removed |
| 9 | Admin test checked row 0 only (TEST-WEAK-01) | Checks every row input |

### How much was simplified

Counted as non-blank lines added to application code since Week 4 (`accounts/serializers.py` and the six `workflows/*.py` files; migrations, tests and docs not counted):

| File | Before review | After review |
|---|---|---|
| `workflows/models.py` | +30 | +28 |
| `workflows/permissions.py` | +57 | +61 |
| `workflows/services.py` | +37 | +34 |
| `workflows/serializers.py` | +24 | +23 |
| `workflows/views.py` | +13 | +9 |
| `workflows/admin.py` | +13 | +9 |
| `accounts/serializers.py` | 0 | +4 |
| **Total added** | **174** | **168 (−3%)** |
| **Net (added − removed)** | **137** | **131 (−4%)** |

**Harsh read of that number:** −3% is small next to Week 4's −15%, and I am not going to dress it up. The first version was already close to final, and two changes added lines on purpose: `refusal()` grew by the empty-role guard (a security fix) and `accounts/serializers.py` gained the shared serializer. The review's value this week was **removing duplicated rules**, which is what causes bugs later, not removing lines.

### What was deliberately NOT shortened

- **`history` uses `get_object()`**, which also runs the detail view's prefetch of outgoing transitions: 5 queries where 3 would do. Kept, so that visibility for history goes through exactly the same code as the detail view. Two constant queries are not worth a second visibility path.
- **The docstring at the top of `permissions.py`.** It is the written policy. Deleting it would shorten the file and make the rules harder to audit.
- **`may_act()`**, a one-line wrapper. `may_act(...)` reads better in the serializer than `refusal(...) is None`.

---

## Step 7: full suite after the refactor

| Database | Result |
|---|---|
| SQLite | **181 passed, 1 skipped** in 4.01s |
| PostgreSQL 16.15 | **182 passed** in 6.09s |

181 + 1 skipped is 182 tests: one redundant case was removed during the review and one test was added after the mutation check (Step 8). `ruff check --select F,E,W,B,UP,DJ,SIM,I --line-length 110` is clean on every file changed this week. `makemigrations --check`: `No changes detected`.

---

## Step 8: mutation checks

Each mutation breaks one rule in a throwaway copy, and the whole suite runs. "Caught" means at least one test failed.

| # | Mutation | Result | Caught by (examples) |
|---|---|---|---|
| M1 | Managers see every team | Caught (8 failed) | TC07, role matrix (dave), history visibility |
| M2 | Drop the NULL guard in `visible_requests` | Caught (1) | teamless-manager test |
| M3 | Allow self-review | Caught (2) | self-approval test, ALL-scope test |
| M4 | Anyone may submit a draft | Caught (2) | draft test, manager-started workflow test |
| M5 | Drop the NULL guard in `refusal` | Caught (1) | teamless-manager test |
| M6 | Engine skips the object check | Caught (8) | engine cross-team test, self-approval, draft |
| M7 | Serializer ignores the object check | Caught (2) | self-approval, draft (actions offered) |
| M8 | Engine writes no history | Caught (6) | history row, endpoint, transaction tests |
| M9 | Engine not atomic | Caught (1) | state change and history are one transaction |
| M10 | Unknown role defaults to ALL | Caught (1) | new role fails closed |
| M11 | History endpoint skips visibility | Caught (3) | history visibility (carol, dave) |
| M12 | Comment not stored | Caught (1) | history endpoint test |
| M13 | Drop the empty-role guard | **Missed at first**, then caught (1) | `test_creator_who_lost_the_role_is_offered_nothing`, added for it |

M13 is TEST-GAP-01 in the bug log: the guard mattered, and no test knew.

---

## Step 9: live run and clean-room rebuild

A real dev server on a fresh SQLite file, with `migrate` and `seed_demo`, driven over HTTP by all 4 smoke scripts. Week 5's script:

```
[PASS] bob submits alice's draft -> 403 not_permitted_on_request  (HTTP 403: You cannot 'submit' this request: a draft is moved on by its creator only.)
[PASS] alice submits with a comment -> 200, PENDING  (HTTP 200)
[PASS] dave (Sales manager) GET detail of alice's request -> 404  (HTTP 404)
[PASS] dave (Sales manager) GET history of alice's request -> 404  (HTTP 404)
[PASS] dave approves alice's request -> 404 (TC07, cross-team blocked)  (HTTP 404)
[PASS] bob (Engineering manager) is offered ['approve', 'reject']  (['approve', 'reject'])
[PASS] bob approves -> 200, APPROVED  (HTTP 200)
[PASS] alice reads the history: submit then approve, with comments  ([('submit', 'alice', 'DRAFT', 'PENDING', 'Family visit'), ('approve', 'bob', 'PENDING', 'APPROVED', 'Enjoy')])
[PASS] frank (FINANCE, sees all teams) reads it -> 200  (HTTP 200)
[PASS] carol (other employee) reads it -> 404  (HTTP 404)
[PASS] POST to history -> 405 (read-only)  (HTTP 405)
[PASS] bob is offered nothing on their own pending request  ([])
[PASS] bob approves their own request -> 403 not_permitted_on_request  (HTTP 403: You cannot 'approve' this request: nobody can review their own request.)
[PASS] dave approves carol's request (own team) -> 200  (HTTP 200)
[GAP ] who can approve bob's own request? dave -> HTTP 404, frank -> HTTP 403. Engineering has no second manager, so it stays PENDING.

All checks passed.
```

Week 4's script still passes 10 of 10, and its two old gap lines now print the closed result:

```
[GAP ] dave (Sales manager) approves alice's Engineering request -> HTTP 404 (Week 5 makes this 404)
[GAP ] bob approves his own request -> HTTP 403 (Week 5 makes this 403)
```

Weeks 2 and 3: 8 of 8 and 6 of 6. Server log: no 500s.

**Clean-room:** the final folder copied into an empty directory, a fresh venv from `requirements.txt` only, then `migrate`, `makemigrations --check`, `check` and the suite: `181 passed, 1 skipped`.

---

## How to verify Week 5 yourself

PowerShell, from the `FlowGuard` folder, with the venv active:

```powershell
python manage.py migrate      # applies workflows.0002_requesthistory
python manage.py seed_demo
python -m pytest              # expect: 181 passed, 1 skipped
python manage.py runserver
```

Second window:

```powershell
python scripts\smoke_week5.py  # expect: All checks passed (plus 1 GAP line)
```

The script makes 5 logins. With the Week 4 script right before it, that is 10 in a minute, the limit. Wait a minute between runs, or set `LOGIN_THROTTLE_RATE=100/min` in `.env` for local testing.

By hand (cross-team approval blocked):

```powershell
function Token($u) { (Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/auth/token/ `
  -ContentType 'application/json' -Body "{`"username`":`"$u`",`"password`":`"FlowGuard!2026`"}").access }
$a = Token alice; $b = Token bob; $d = Token dave
$r = Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/requests/ -Headers @{Authorization="Bearer $a"} `
  -ContentType 'application/json' -Body '{"workflow": 1, "title": "My leave"}'
Invoke-RestMethod -Method Post "http://127.0.0.1:8000/api/requests/$($r.id)/transition/" `
  -Headers @{Authorization="Bearer $a"} -ContentType 'application/json' `
  -Body '{"transition":"submit","comment":"Family visit"}'
try { Invoke-RestMethod -Method Post "http://127.0.0.1:8000/api/requests/$($r.id)/transition/" `
  -Headers @{Authorization="Bearer $d"} -ContentType 'application/json' -Body '{"transition":"approve"}' }
catch { $_.Exception.Response.StatusCode }        # NotFound (404): dave manages Sales
Invoke-RestMethod -Method Post "http://127.0.0.1:8000/api/requests/$($r.id)/transition/" `
  -Headers @{Authorization="Bearer $b"} -ContentType 'application/json' `
  -Body '{"transition":"approve","comment":"Enjoy"}'
Invoke-RestMethod "http://127.0.0.1:8000/api/requests/$($r.id)/history/" -Headers @{Authorization="Bearer $a"}
```

In the admin site, open **Requests**, then any request: the **Request history** table at the bottom is read-only.

### Check your understanding

1. Why does dave get **404** from the API, but `NotPermittedOnRequest` (**403**) when the same approval is attempted by calling `perform_transition()` directly?
2. What would a manager with no team see if the line `and user.team_id is not None` were removed, and why?
3. bob holds EMPLOYEE, the role `submit` allows, and can see alice's draft. Which line stops bob from submitting it?
4. Why is a draft defined as "in the workflow's initial state" rather than "the transition is named submit"?
5. Why did the race test pass on SQLite and fail on PostgreSQL this week, and what would have happened if nobody had run PostgreSQL?
6. Why is `RequestHistory` ordered by `id` and not by `timestamp`?

---

## Where this design will fail (tech-lead review)

1. **A team's only manager can never get their own request approved.** bob is Engineering's only manager. The no-self-review rule (correctly) stops bob, the team rule (correctly) stops dave, and FINANCE is not on leave approval. bob's leave sits in PENDING forever, and the system gives no warning. This is not a coding bug: the report's flat team model has no "manager's manager". Every real organisation has this case, and the Week 12 demo will hit it the moment someone demonstrates a manager's leave. **This needs your decision** (see the end of this document).
2. **Teamless requests are orphans.** Delete a team and its users get `team = NULL` (Week 2 design). Their pending requests are now reachable by no manager. Failing closed is right for security and wrong for operations: nobody is told.
3. **Scope follows the current team, and history does not say through which role or team someone acted.** Move alice from Engineering to Sales and alice's pending request moves to dave. If bob approved something last week and has since moved teams, the history row says "bob approved" and nothing proves bob was Engineering's manager then. Week 6's audit payload should record the actor's team and acting roles at that moment.
4. **`ROLE_SCOPE` is code.** NFR6 says a new **workflow** needs no code change, and that holds. A new **role** (say HR approving leave) fails closed until a developer adds one line. That is safe, but it is a code change. The fix is a `scope` field on `Role`: one migration, and it contradicts the strict reading of the report's `Role` table.
5. **After submitting, the creator can do nothing.** "Withdraw my request" cannot be expressed, because the creator is locked out once the request leaves the initial state. The report's workflows do not need it; real users will ask for it on day one.
6. **FINANCE and ADMIN see every request; managers see their team's drafts.** That is the report's access column, but leave requests carry free-form `data`, which in practice means medical reasons. Least privilege would let finance see only requests that reach a finance step, and nobody see a draft but its creator. This is a privacy decision, not a technical one.
7. **History is editable.** It looks authoritative in the API, and anyone with database access can rewrite it undetected until Week 6. Do not present `/history/` as proof of anything before the audit chain exists.
8. **History is unpaginated.** Fine for a leave request with 2 rows; it becomes a problem only for long-lived requests. Week 10 adds pagination.
9. **The race test is still PostgreSQL-only, and this week it broke without SQLite noticing.** Week 4 warned about exactly this. Until Week 10, every claim that "the lock works" rests on someone remembering to run PostgreSQL by hand.

### Harsh truth

Week 5 meets its "done when" exactly: cross-team approval is blocked, in the API and in the engine, and the tests prove it. But the requirement it implements (FR6, "a manager acts only on their own team") is incomplete as written. Combined with the self-approval rule that any serious reviewer will demand, it produces a system in which **managers cannot take leave**. The report never says who approves a manager's request. That gap was in the requirements from the start; Week 5 is simply the first week the code is strict enough to expose it.

### Decision needed from you

How should a manager's own request get approved?

| Option | What it means | Cost |
|---|---|---|
| A. Document it as a known limitation | No change. A team's only manager cannot get approval. | Free now; the demo must avoid that case, and the viva will ask. |
| B. Seed a second manager per team | `seed_demo` adds one more manager to Engineering and Sales. Each covers the other. | Data only, no model change. Fixes the demo, not the model. |
| C. Escalate to a higher approver | For example a parent team or a "head of" role whose scope covers managers' requests. | A schema change the report does not have, plus a day of work. |

**My recommendation: B, plus documenting A's limitation in the report.** It keeps the report's model, makes the demo honest, and leaves C as future work.

**Decided after Week 5:** a variant of C. Each team has exactly one manager, so a manager's own request is escalated to ADMIN, the role above them; B is dropped. It is built in Week 6 (see `PROJECT_STATE.md`).

---

## What Week 6 builds on

- `perform_transition()` already writes the state change and the history row in one transaction. Week 6 adds `audit.services.write_entry()` inside the same transaction (NFR4).
- The audit payload should include what history cannot prove later: the actor's team and acting roles at that moment (point 3 above).
- `RequestHistory` stays business history; the audit log becomes the evidence.

Week 6 starts only when you say **continue for week 6**.
