"""Who may reach each route, and who may perform each action on a request.

NFR2 (deny by default), NFR9 (tests cover every permission rule) and report
6.1, "Security: every forbidden role and action combination returns 403 or
404". Two tables are the specification; the tests hold the running API to
them, cell by cell:

ROUTES   every /api/ route x every kind of caller. A route or method missing
         from the table fails test_every_api_route_has_an_access_rule, so no
         endpoint ships without a decision about who may use it.
ACTIONS  every action x every state x every caller, on an employee's request
         and on a manager's own request (which ADMIN reviews, Week 6).

The cases that need their own users or workflows follow the tables.
"""

import re

import pytest
from django.db import transaction
from django.urls import URLResolver, get_resolver

from accounts.models import Role, RoleName, Team
from audit.models import AuditEntry
from workflows.models import Request, RequestHistory
from workflows.permissions import creator_roles
from workflows.services import NotPermittedOnRequest, create_request, create_workflow, perform_transition

from .conftest import REQUESTS, act

pytestmark = pytest.mark.django_db

@pytest.fixture
def people(org, make_user):
    """The org fixture plus three callers who probe the edges of the rules:
    fiona manages the Finance team AND holds FINANCE (report 3.1's "finance
    manager"); grace is a second FINANCE holder, as in seed_demo (Week 10);
    root has Django's superuser flag and no role at all."""
    return {
        "anon": None,
        **{name: getattr(org, name) for name in ("alice", "bob", "carol", "dave", "frank", "admin")},
        "fiona": make_user("fiona", team=Team.objects.get(name="Finance"),
                           role_names=[RoleName.EMPLOYEE, RoleName.MANAGER, RoleName.FINANCE]),
        "grace": make_user("grace", team=Team.objects.get(name="Finance"),
                           role_names=[RoleName.EMPLOYEE, RoleName.FINANCE]),
        "root": make_user("root", is_staff=True, is_superuser=True),
    }


# --- Table 1: every route ----------------------------------------------------------------

CALLERS = ("anon", "alice", "bob", "carol", "dave", "frank", "admin", "root")
ACTORS = ("alice", "bob", "carol", "dave", "frank", "grace", "fiona", "admin", "root")  # Table 2 adds 2

# {id} is alice's submitted leave request, the leave workflow, or audit entry #1.
# POST rows send an EMPTY body, so 400 means "got past authentication and
# permissions, then the body was refused". What a body may do is Table 2's job.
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
    ("GET", "/api/schema/"):                      (200, 200, 200, 200, 200, 200, 200, 200),  # report 4.5:
    ("GET", "/api/docs/"):                        (200, 200, 200, 200, 200, 200, 200, 200),  # "Anyone"
}
HTTP_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")


def api_routes() -> set[tuple[str, str]]:
    """(method, path) for every route Django serves under /api/, written the
    way ROUTES writes them. DRF also serves each route with a format suffix
    (/api/requests.json); those reach the same view and are skipped."""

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
            # A viewset lists its methods in `actions` (where DRF adds "head" at the first
            # GET, so only the 5 above count); a plain view offers a method by defining it.
            offered = getattr(view, "actions", None) or dir(view.cls)
            found |= {(m, path) for m in HTTP_METHODS if m.lower() in offered}
    return found


def test_every_api_route_has_an_access_rule():
    """A new endpoint, or a new method on an old one (say PATCH on requests),
    fails here until someone adds its row to ROUTES and decides who may use it."""
    assert api_routes() == set(ROUTES)


@pytest.fixture
def ids(org, leave_request):
    perform_transition(leave_request, "submit", org.alice)
    return {"workflows": leave_request.workflow_id, "requests": leave_request.pk, "audit": 1}


def url(path: str, ids: dict) -> str:
    return path.replace("{id}", str(ids.get(path.split("/")[2], "")))


@pytest.mark.parametrize("route", ROUTES, ids=" ".join)
def test_route_access(as_user, people, ids, route):
    """The anonymous column is TC03 for every route; the 404s are report 4.6
    (a request you may not see does not exist for you)."""
    method, path = route
    observed = {}
    for name in CALLERS:
        send = getattr(as_user(people[name]), method.lower())
        observed[name] = send(url(path, ids), {}, format="json").status_code

    assert observed == dict(zip(CALLERS, ROUTES[route], strict=True))


@pytest.mark.parametrize("path", sorted({path for _, path in ROUTES}))
def test_methods_missing_from_the_table_are_405(as_user, people, ids, path):
    """Includes TC17 (an audit entry cannot be updated or deleted) and report
    4.5's key rule (no PATCH {"current_state": "APPROVED"} on a request). Sent
    as admin, who passes every permission check, so 405 is the method itself."""
    client = as_user(people["admin"])
    missing = [m for m in HTTP_METHODS if (m, path) not in ROUTES]

    observed = {m: getattr(client, m.lower())(url(path, ids), {}, format="json").status_code for m in missing}

    assert observed == dict.fromkeys(missing, 405)


# --- Table 2: every action, in every state, by every caller ---------------------------------

BAD, HIDDEN = 400, 404
ROLE, OBJECT = "403 role", "403 object"  # wrong role / right role, but not on THIS request
REFUSED = {BAD, HIDDEN, ROLE, OBJECT}  # any other cell is the state the action reached (200)
ACTIONS = ("submit", "approve", "reject")
PENDING_FINANCE, APPROVED, REJECTED = "PENDING_FINANCE", "APPROVED", "REJECTED"
AMOUNT = {"leave": None, "expense 12,000": 12000, "expense 85,000": 85000}

# Who moves each creator's request on from each review state, to set up a row.
REVIEWERS = {
    "alice": {"PENDING": "bob", "PENDING_MANAGER": "bob", "PENDING_FINANCE": "frank"},
    "bob": {"PENDING": "admin", "PENDING_MANAGER": "admin", "PENDING_FINANCE": "frank"},  # bob is MANAGER
    "frank": {"PENDING_MANAGER": "fiona", "PENDING_FINANCE": "grace"},
}

# Callers missing from a table cannot see that request: 404 for every action
# (alice cannot see her manager's request; carol, dave and root see neither).
ACTION_TABLE = {
    ("leave", "alice", "DRAFT"): {        # approve/reject do not leave DRAFT: 400 before roles (4.3)
        #        submit     approve   reject
        "alice": ("PENDING", BAD,      BAD),
        "bob":   (OBJECT,    BAD,      BAD),       # holds EMPLOYEE, but only a draft's creator moves it on
        "frank": (OBJECT,    BAD,      BAD),
        "grace": (OBJECT,    BAD,      BAD),
        "fiona": (OBJECT,    BAD,      BAD),
        "admin": (ROLE,      BAD,      BAD),       # holds no EMPLOYEE
    },
    ("leave", "alice", "PENDING"): {
        "alice": (BAD,       ROLE,     ROLE),      # TC05
        "bob":   (BAD,       APPROVED, REJECTED),  # TC06: her team's manager
        "frank": (BAD,       ROLE,     ROLE),      # FINANCE is not on leave approval
        "grace": (BAD,       ROLE,     ROLE),
        "fiona": (BAD,       OBJECT,   OBJECT),    # FINANCE lets her see it; her MANAGER reaches Finance only
        "admin": (BAD,       ROLE,     ROLE),      # ADMIN manages; it does not approve employees
    },
    ("leave", "bob", "DRAFT"): {
        "bob":   ("PENDING", BAD,      BAD),
        "frank": (OBJECT,    BAD,      BAD),
        "grace": (OBJECT,    BAD,      BAD),
        "fiona": (OBJECT,    BAD,      BAD),
        "admin": (ROLE,      BAD,      BAD),
    },
    ("leave", "bob", "PENDING"): {        # a manager's own request: its MANAGER steps need ADMIN
        "bob":   (BAD,       ROLE,     ROLE),
        "frank": (BAD,       ROLE,     ROLE),
        "grace": (BAD,       ROLE,     ROLE),
        "fiona": (BAD,       ROLE,     ROLE),
        "admin": (BAD,       APPROVED, REJECTED),
    },
    # Expense approval (Week 9): the same rules, plus the amount picking the route.
    ("expense 85,000", "alice", "DRAFT"): {
        "alice": ("PENDING_MANAGER", BAD, BAD),
        "bob":   (OBJECT,    BAD,      BAD),
        "frank": (OBJECT,    BAD,      BAD),
        "grace": (OBJECT,    BAD,      BAD),
        "fiona": (OBJECT,    BAD,      BAD),
        "admin": (ROLE,      BAD,      BAD),
    },
    ("expense 12,000", "alice", "PENDING_MANAGER"): {
        "alice": (BAD,       ROLE,     ROLE),
        "bob":   (BAD,       APPROVED, REJECTED),  # TC09: at or below the limit
        "frank": (BAD,       ROLE,     ROLE),      # finance acts after the manager, never instead
        "grace": (BAD,       ROLE,     ROLE),
        "fiona": (BAD,       OBJECT,   OBJECT),
        "admin": (BAD,       ROLE,     ROLE),
    },
    ("expense 85,000", "alice", "PENDING_MANAGER"): {
        "alice": (BAD,       ROLE,     ROLE),
        "bob":   (BAD,  PENDING_FINANCE, REJECTED),  # TC10: above the limit
        "frank": (BAD,       ROLE,     ROLE),
        "grace": (BAD,       ROLE,     ROLE),
        "fiona": (BAD,       OBJECT,   OBJECT),
        "admin": (BAD,       ROLE,     ROLE),
    },
    ("expense 85,000", "alice", "PENDING_FINANCE"): {
        "alice": (BAD,       ROLE,     ROLE),
        "bob":   (BAD,       ROLE,     ROLE),      # his step is done
        "frank": (BAD,       APPROVED, REJECTED),  # report 3.4: finance, whatever the team
        "grace": (BAD,       APPROVED, REJECTED),
        "fiona": (BAD,       APPROVED, REJECTED),
        "admin": (BAD,       ROLE,     ROLE),
    },
    ("expense 85,000", "bob", "PENDING_MANAGER"): {  # a manager's own claim: ADMIN takes the manager step
        "bob":   (BAD,       ROLE,     ROLE),
        "frank": (BAD,       ROLE,     ROLE),
        "grace": (BAD,       ROLE,     ROLE),
        "fiona": (BAD,       ROLE,     ROLE),
        "admin": (BAD,  PENDING_FINANCE, REJECTED),
    },
    ("expense 85,000", "bob", "PENDING_FINANCE"): {  # ... and finance still follows
        "bob":   (BAD,       ROLE,     ROLE),
        "frank": (BAD,       APPROVED, REJECTED),
        "grace": (BAD,       APPROVED, REJECTED),
        "fiona": (BAD,       APPROVED, REJECTED),
        "admin": (BAD,       ROLE,     ROLE),
    },
    ("expense 85,000", "frank", "PENDING_MANAGER"): {  # fiona manages the Finance team
        "frank": (BAD,       ROLE,     ROLE),
        "grace": (BAD,       ROLE,     ROLE),
        "fiona": (BAD,  PENDING_FINANCE, REJECTED),
        "admin": (BAD,       ROLE,     ROLE),
    },
    ("expense 85,000", "frank", "PENDING_FINANCE"): {
        "frank": (BAD,       OBJECT,   OBJECT),    # holds FINANCE, but nobody reviews their own claim
        "grace": (BAD,       APPROVED, REJECTED),  # so a finance office needs two FINANCE holders
        "fiona": (BAD,       OBJECT,   OBJECT),    # she took the manager step: two steps, two people (Week 10)
        "admin": (BAD,       ROLE,     ROLE),
    },
}
# No action leaves a final state (TC08), for anyone who can see the request.
ACTION_TABLE |= {
    (kind, creator, final): dict.fromkeys(row, (BAD, BAD, BAD))
    for (kind, creator, state), row in list(ACTION_TABLE.items()) if state == "DRAFT"
    for final in (APPROVED, REJECTED)
}


def request_in(workflow, kind: str, creator: str, state: str, people) -> Request:
    """creator's request, moved on from DRAFT by REVIEWERS until it is in `state`."""
    approval = create_request(workflow=workflow, created_by=people[creator], title=kind, amount=AMOUNT[kind])
    while (now := approval.current_state.name) != state:
        action = "submit" if now == "DRAFT" else "reject" if state == REJECTED else "approve"
        approval = perform_transition(approval, action, people[REVIEWERS[creator].get(now, creator)])
    return approval


def outcome(client, approval: Request, action: str):
    """Try the action, then undo it, so every caller meets the request in the
    same state. A success returns the state reached; a refusal must leave the
    state, the history and the audit trail exactly as they were."""

    def snapshot():
        return (Request.objects.get(pk=approval.pk).current_state_id,
                RequestHistory.objects.count(), AuditEntry.objects.count())

    before = snapshot()
    with transaction.atomic():
        response = act(client, approval, action)
        if response.status_code != 200:
            assert snapshot() == before
        transaction.set_rollback(True)
    if response.status_code == 403:
        return ROLE if response.data["code"] == "role_not_permitted" else OBJECT
    return response.data["current_state"] if response.status_code == 200 else response.status_code


@pytest.mark.parametrize(
    "kind, creator, state", ACTION_TABLE, ids=[f"{c}'s {k} in {s}" for k, c, s in ACTION_TABLE]
)
def test_action_table(as_user, people, leave_workflow, expense_workflow, kind, creator, state):
    workflow = leave_workflow if kind == "leave" else expense_workflow
    approval = request_in(workflow, kind, creator, state, people)
    table = ACTION_TABLE[kind, creator, state]
    expected = {name: table.get(name, (HIDDEN,) * 3) for name in ACTORS}
    observed, offered = {}, {}

    for name in expected:
        client = as_user(people[name])
        observed[name] = tuple(outcome(client, approval, action) for action in ACTIONS)
        detail = client.get(f"{REQUESTS}{approval.pk}/")
        offered[name] = detail.data["available_transitions"] if detail.status_code == 200 else HIDDEN

    assert observed == expected
    # Report 5.4: the server-side action list offers exactly what would succeed.
    assert offered == {
        name: [a for a, r in zip(ACTIONS, row, strict=True) if r not in REFUSED] if name in table else HIDDEN
        for name, row in expected.items()
    }


# --- Listing (TC15) ---------------------------------------------------------------------------


def test_tc15_employee_lists_only_own_requests(as_user, org, leave_workflow):
    create_request(workflow=leave_workflow, created_by=org.alice, title="alice's")
    create_request(workflow=leave_workflow, created_by=org.carol, title="carol's")

    titles = [r["title"] for r in as_user(org.carol).get(REQUESTS).data["results"]]

    assert titles == ["carol's"]


@pytest.mark.parametrize(
    "who, sees",
    [
        ("alice", {"alice"}),
        ("bob", {"alice", "bob"}),       # Engineering manager
        ("carol", {"carol"}),
        ("dave", {"carol", "dave"}),     # Sales manager
        ("frank", {"alice", "bob", "carol", "dave", "frank"}),  # FINANCE: all
        ("admin", {"alice", "bob", "carol", "dave", "frank"}),  # ADMIN: all
    ],
)
def test_visibility_matrix(as_user, org, leave_workflow, who, sees):
    for creator in ("alice", "bob", "carol", "dave", "frank"):
        create_request(workflow=leave_workflow, created_by=getattr(org, creator), title=creator)

    titles = {r["title"] for r in as_user(getattr(org, who)).get(REQUESTS).data["results"]}

    assert titles == sees


# --- Creating requests ----------------------------------------------------------------------


def test_creator_roles_come_from_the_workflow_data(leave_workflow):
    # Leave approval: 'submit' leaves DRAFT and allows EMPLOYEE.
    assert creator_roles(leave_workflow) == {RoleName.EMPLOYEE}


def test_user_without_a_starting_role_cannot_create(as_user, make_user, roles, leave_workflow):
    manager_only = make_user("mona", role_names=[RoleName.MANAGER])

    response = as_user(manager_only).post(
        REQUESTS, {"workflow": leave_workflow.pk, "title": "x"}, format="json"
    )

    assert response.status_code == 403


def test_a_workflow_started_by_managers_needs_no_code_change(as_user, make_user, org, leave_definition):
    """Week 4 decision D3. Only MANAGER may start it; its creator submits their
    own draft, a teammate manager may not; and as mona holds MANAGER, the
    review step goes to ADMIN (Week 6)."""
    leave_definition["name"] = "Hiring request"
    leave_definition["transitions"][0]["allowed_roles"] = [RoleName.MANAGER]
    hiring = create_workflow(leave_definition)
    mona = make_user("mona", team=org.eng, role_names=[RoleName.MANAGER])
    body = {"workflow": hiring.pk, "title": "Hire a tester"}

    assert as_user(org.alice).post(REQUESTS, body, format="json").status_code == 403
    created = as_user(mona).post(REQUESTS, body, format="json")
    assert created.status_code == 201
    draft = Request.objects.get(pk=created.data["id"])
    assert act(as_user(org.bob), draft, "submit").status_code == 403
    assert act(as_user(mona), draft, "submit").status_code == 200
    assert act(as_user(org.bob), draft, "approve").status_code == 403
    assert act(as_user(org.admin), draft, "approve").status_code == 200


def test_cannot_create_on_inactive_workflow(as_user, org, leave_workflow):
    leave_workflow.is_active = False
    leave_workflow.save()

    response = as_user(org.alice).post(REQUESTS, {"workflow": leave_workflow.pk, "title": "x"}, format="json")

    assert response.status_code == 400


WF = object()  # placeholder for "the leave workflow's real id"


@pytest.mark.parametrize(
    "payload, bad_field",
    [
        ({"title": "no workflow"}, "workflow"),
        ({"workflow": 999999, "title": "x"}, "workflow"),
        ({"workflow": None, "title": "x"}, "workflow"),
        ({"workflow": WF, "title": ""}, "title"),
        ({"workflow": WF, "title": "x", "amount": "-5"}, "amount"),
        ({"workflow": WF, "title": "x", "data": "not an object"}, "data"),
    ],
)
def test_bad_create_payloads_are_400(as_user, org, leave_workflow, payload, bad_field):
    body = {k: (leave_workflow.pk if v is WF else v) for k, v in payload.items()}

    response = as_user(org.alice).post(REQUESTS, body, format="json")

    assert response.status_code == 400
    assert set(response.data) == {bad_field}  # rejected for the RIGHT reason


def test_client_cannot_choose_the_starting_state_or_owner(as_user, org, leave_workflow):
    approved = leave_workflow.states.get(name="APPROVED")

    response = as_user(org.alice).post(
        REQUESTS,
        {"workflow": leave_workflow.pk, "title": "x", "current_state": approved.pk, "created_by": org.bob.pk},
        format="json",
    )

    assert response.status_code == 201
    assert response.data["current_state"] == "DRAFT"
    assert response.data["created_by"]["username"] == "alice"


# --- Object-level rules that need their own users or workflows --------------------------------


def test_tc07_manager_from_another_team_gets_404(as_user, org, leave_request):
    """Week 5 'done when': cross-team approval is blocked."""
    perform_transition(leave_request, "submit", org.alice)  # alice is Engineering
    client = as_user(org.dave)  # dave manages Sales

    assert act(client, leave_request, "approve").status_code == 404
    assert client.get(f"{REQUESTS}{leave_request.pk}/").status_code == 404
    assert client.get(REQUESTS).data["results"] == []
    leave_request.refresh_from_db()
    assert leave_request.current_state.name == "PENDING"


def test_admin_approves_a_managers_own_request(as_user, org, leave_workflow):
    """Decided after Week 5: each team has one manager, so the role above
    (ADMIN) reviews a manager's own request, and the refusal says so."""
    own = create_request(workflow=leave_workflow, created_by=org.bob, title="bob's leave")
    perform_transition(own, "submit", org.bob)

    refused = act(as_user(org.bob), own, "approve")
    response = act(as_user(org.admin), own, "approve", comment="Enjoy")

    assert (refused.status_code, refused.data["code"]) == (403, "role_not_permitted")
    assert "ADMIN" in refused.data["detail"]
    assert response.status_code == 200
    assert response.data["current_state"] == "APPROVED"
    assert own.history.last().actor == org.admin


def test_an_admin_still_never_reviews_their_own_request(make_user, org, leave_workflow):
    boss = make_user("bo", team=org.eng, role_names=[RoleName.EMPLOYEE, RoleName.MANAGER, RoleName.ADMIN])
    own = create_request(workflow=leave_workflow, created_by=boss, title="bo's leave")
    perform_transition(own, "submit", boss)

    with pytest.raises(NotPermittedOnRequest, match="own request"):
        perform_transition(own, "approve", boss)


def test_creator_who_lost_the_role_is_offered_nothing(as_user, org, leave_request):
    """Owning the draft is not enough: the role check still applies, and the
    action list must never offer what the engine would refuse."""
    org.alice.roles.clear()
    client = as_user(org.alice)

    assert client.get(f"{REQUESTS}{leave_request.pk}/").data["available_transitions"] == []
    assert act(client, leave_request, "submit").data["code"] == "role_not_permitted"


def test_manager_without_a_team_does_not_see_every_teamless_request(
    as_user, make_user, org, leave_workflow
):
    """The NULL trap: filtering on created_by__team=None would match ALL users
    who have no team. A teamless manager must reach nobody."""
    loner = make_user("lou", role_names=[RoleName.EMPLOYEE, RoleName.MANAGER])
    drifter = make_user("dina", role_names=[RoleName.EMPLOYEE])
    theirs = create_request(workflow=leave_workflow, created_by=drifter, title="dina's")
    perform_transition(theirs, "submit", drifter)

    assert as_user(loner).get(REQUESTS).data["results"] == []
    with pytest.raises(NotPermittedOnRequest):
        perform_transition(theirs, "approve", loner)


def test_moving_teams_moves_the_request_to_the_new_manager(as_user, org, leave_request):
    """Scopes use CURRENT teams: the request follows its creator."""
    perform_transition(leave_request, "submit", org.alice)
    org.alice.team = org.sales
    org.alice.save()

    assert act(as_user(org.bob), leave_request, "approve").status_code == 404
    assert act(as_user(org.dave), leave_request, "approve").status_code == 200


def test_an_all_scope_reviewer_reaches_every_team_but_not_their_own(org, roles, leave_definition):
    leave_definition["name"] = "Finance sign-off"
    for t in leave_definition["transitions"][1:]:
        t["allowed_roles"] = [RoleName.FINANCE]
    wf = create_workflow(leave_definition)
    alices = create_request(workflow=wf, created_by=org.alice, title="alice's")
    franks = create_request(workflow=wf, created_by=org.frank, title="frank's")
    perform_transition(alices, "submit", org.alice)
    perform_transition(franks, "submit", org.frank)

    assert perform_transition(alices, "approve", org.frank).current_state.name == "APPROVED"
    with pytest.raises(NotPermittedOnRequest, match="own request"):
        perform_transition(franks, "approve", org.frank)


def test_a_new_approver_role_fails_closed(as_user, make_user, org, leave_definition):
    """HR is not in ROLE_SCOPE, so it reaches its holder's own requests only,
    until someone decides its scope. Deny by default (NFR2)."""
    hr_role = Role.objects.create(name="HR")
    leave_definition["name"] = "HR leave"
    leave_definition["transitions"][1]["allowed_roles"] = ["HR"]
    wf = create_workflow(leave_definition)
    hr = make_user("hana", team=org.eng)
    hr.roles.add(hr_role)
    approval = create_request(workflow=wf, created_by=org.alice, title="x")
    perform_transition(approval, "submit", org.alice)

    assert act(as_user(hr), approval, "approve").status_code == 404
    with pytest.raises(NotPermittedOnRequest):
        perform_transition(approval, "approve", hr)
