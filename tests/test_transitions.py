"""What a transition DOES: the engine (Week 4), its history (Week 5, FR12), the
single transaction around both and the audit entry (NFR4), and the whole
lifecycle over HTTP. WHO may perform each action is test_permissions.py.
TC numbers refer to section 6.2 of the SDLC report."""

import copy
import re
import threading

import pytest
from django.db import connection, transaction
from django.db.models import ProtectedError
from django.test import Client
from django.utils.dateparse import parse_datetime

from accounts.models import Role, RoleName
from audit.models import AuditEntry
from workflows.definitions import EXPENSE_APPROVAL
from workflows.models import Request, RequestHistory, Transition
from workflows.services import (
    AmbiguousTransition,
    InvalidTransition,
    NotPermittedOnRequest,
    RoleNotPermitted,
    create_request,
    create_workflow,
    perform_transition,
)

from .conftest import REQUESTS, act, login

pytestmark = pytest.mark.django_db


# --- Integration (report 6.1): the whole lifecycle over HTTP, real JWT logins ---------------


def test_full_leave_lifecycle_over_http(api_client, org, leave_workflow):
    """Log in, create, submit, approve; then read the history and the audit
    trail and verify the chain. Week 4 'done when' (wrong role: 403) included."""

    def as_(username):
        token = login(api_client, username).data["access"]
        api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        return api_client

    body = {"workflow": leave_workflow.pk, "title": "Leave 2-3 Jan", "data": {"days": 2}}
    created = as_("alice").post(REQUESTS, body, format="json")
    assert (created.status_code, created.data["current_state"]) == (201, "DRAFT")
    assert created.data["available_transitions"] == ["submit"]
    approval = Request.objects.get(pk=created.data["id"])

    submitted = act(api_client, approval, "submit", comment="2 days")
    assert (submitted.data["current_state"], submitted.data["available_transitions"]) == ("PENDING", [])
    assert act(api_client, approval, "approve").data["code"] == "role_not_permitted"
    approved = act(as_("bob"), approval, "approve", comment="Enjoy")
    assert (approved.status_code, approved.data["current_state"]) == (200, "APPROVED")
    assert (approved.data["is_final"], approved.data["available_transitions"]) == (True, [])
    assert parse_datetime(approved.data["updated_at"]) > parse_datetime(submitted.data["updated_at"])

    history = as_("alice").get(f"{REQUESTS}{approval.pk}/history/").data  # FR12: the creator reads it
    assert [(h["transition"], h["actor"]["username"], h["from_state"], h["to_state"], h["comment"])
            for h in history] == [("submit", "alice", "DRAFT", "PENDING", "2 days"),
                                  ("approve", "bob", "PENDING", "APPROVED", "Enjoy")]
    assert set(history[0]) == {"id", "transition", "actor", "from_state", "to_state", "comment", "timestamp"}

    trail = as_("admin").get("/api/audit/", {"page_size": 100}).data["results"]
    mine = [e for e in trail if (e["entity_type"], e["entity_id"]) == ("request", str(approval.pk))]
    assert [e["action"] for e in mine] == ["request.created", "request.transitioned", "request.transitioned"]
    assert [e["payload"]["history_id"] for e in mine[1:]] == [h["id"] for h in history]
    verified = api_client.get("/api/audit/verify/").data
    assert verified == {"valid": True, "checked": len(trail), "last_hash": trail[-1]["hash"]}


# --- Report test cases --------------------------------------------------------------------


def test_tc04_employee_submits_own_draft(as_user, org, leave_request):
    response = act(as_user(org.alice), leave_request, "submit")

    assert response.status_code == 200
    assert response.data["current_state"] == "PENDING"


def test_tc05_employee_attempts_to_approve_gets_403(as_user, org, leave_request):
    perform_transition(leave_request, "submit", org.alice)

    response = act(as_user(org.alice), leave_request, "approve")

    assert response.status_code == 403
    assert "MANAGER" in response.data["detail"]
    leave_request.refresh_from_db()
    assert leave_request.current_state.name == "PENDING"  # nothing moved


def test_tc06_manager_approves_request_from_own_team(as_user, org, leave_request):
    perform_transition(leave_request, "submit", org.alice)

    response = act(as_user(org.bob), leave_request, "approve")

    assert response.status_code == 200
    assert response.data["current_state"] == "APPROVED"


def test_tc08_approving_an_approved_request_is_400(as_user, org, leave_request):
    perform_transition(leave_request, "submit", org.alice)
    perform_transition(leave_request, "approve", org.bob)

    response = act(as_user(org.bob), leave_request, "approve")

    assert response.status_code == 400
    assert response.data["code"] == "invalid_transition"


# --- Engine rules (report 6.1, unit level: the engine as a plain function) --------------------


@pytest.mark.parametrize(
    "submitted, who, error, message",
    [
        (False, "bob", InvalidTransition, "not a valid action from DRAFT"),      # 400: state first (4.3)
        (True, "frank", RoleNotPermitted, "requires one of these roles: MANAGER"),  # 403
        (True, "dave", NotPermittedOnRequest, "outside the reach of your role"),  # 403, no HTTP to hide it
    ],
)
def test_refusals_raise_typed_errors(org, leave_request, submitted, who, error, message):
    """The admin site and scripts call the engine without HTTP, so it refuses
    on its own; the API maps each class to its status code."""
    if submitted:
        perform_transition(leave_request, "submit", org.alice)

    with pytest.raises(error, match=message):
        perform_transition(leave_request, "approve", getattr(org, who))


def test_missing_transition_field_is_400(as_user, org, leave_request):
    response = as_user(org.alice).post(f"{REQUESTS}{leave_request.pk}/transition/", {}, format="json")

    assert response.status_code == 400
    assert "transition" in response.data


def test_overlong_comment_is_400_and_changes_nothing(as_user, org, leave_request):
    response = act(as_user(org.alice), leave_request, "submit", comment="x" * 1001)

    assert response.status_code == 400
    assert set(response.data) == {"comment"}
    leave_request.refresh_from_db()
    assert leave_request.current_state.name == "DRAFT"
    assert not RequestHistory.objects.exists()


def test_service_uses_fresh_state_not_the_callers_copy(org, leave_request):
    """The caller's object is stale after another actor moves the request.
    The engine re-reads the row, so a stale copy cannot replay a transition."""
    stale = Request.objects.get(pk=leave_request.pk)  # loaded while DRAFT
    perform_transition(leave_request, "submit", org.alice)

    with pytest.raises(InvalidTransition):
        perform_transition(stale, "submit", org.alice)


def test_ambiguous_rows_written_around_validation_are_refused(org, leave_workflow):
    """A second unconditional 'approve' from PENDING, inserted by raw ORM before
    any request existed. The engine must refuse to guess."""
    pending = leave_workflow.states.get(name="PENDING")
    twin = Transition.objects.create(
        workflow=leave_workflow, name="approve", from_state=pending,
        to_state=leave_workflow.states.get(name="REJECTED"),
    )
    twin.allowed_roles.set(leave_workflow.transitions.get(name="reject").allowed_roles.all())
    # create_request refuses broken workflows, so place the request directly.
    approval = Request.objects.create(
        workflow=leave_workflow, current_state=pending, created_by=org.alice, title="x"
    )

    with pytest.raises(AmbiguousTransition):
        perform_transition(approval, "approve", org.bob)


def test_transition_pointing_into_another_workflow_is_never_used(
    as_user, org, leave_workflow, leave_definition
):
    """Neither the engine nor the action list follows it."""
    leave_definition["name"] = "Other"
    other = create_workflow(leave_definition)
    draft = leave_workflow.states.get(name="DRAFT")
    sneak = Transition.objects.create(
        workflow=leave_workflow, name="sneak", from_state=draft,
        to_state=other.states.get(name="APPROVED"),
    )
    sneak.allowed_roles.set(leave_workflow.transitions.get(name="submit").allowed_roles.all())
    approval = Request.objects.create(
        workflow=leave_workflow, current_state=draft, created_by=org.alice, title="x"
    )

    assert as_user(org.alice).get(f"{REQUESTS}{approval.pk}/").data["available_transitions"] == ["submit"]
    with pytest.raises(InvalidTransition):
        perform_transition(approval, "sneak", org.alice)


def test_a_role_that_a_transition_allows_cannot_be_deleted(as_user, org, leave_request):
    """Week 8 FIND-01, fixed in Week 9: deleting MANAGER silently took it off
    'approve', stranding every pending leave for good. Now refused, by
    delete() and QuerySet.delete() alike, with nothing written; a role that
    no transition allows can still go."""
    perform_transition(leave_request, "submit", org.alice)
    entries = AuditEntry.objects.count()

    manager = Role.objects.filter(name=RoleName.MANAGER)
    for delete in (manager.get().delete, manager.delete):
        with pytest.raises(ProtectedError, match="role MANAGER: 2 transition"), transaction.atomic():
            delete()

    assert AuditEntry.objects.count() == entries
    assert act(as_user(org.bob), leave_request, "approve").data["current_state"] == "APPROVED"
    Role.objects.get(name=RoleName.FINANCE).delete()  # on no leave transition


# --- Expense approval (Week 9): routing on conditions, report 3.4 and 4.3 ----------------------


def test_expense_lifecycle_on_a_workflow_posted_as_json(as_user, org, roles):
    """Week 9 'done when': a second workflow runs on the same engine. It is
    POSTed as plain JSON, like any admin-made workflow; then report 3.4's
    NPR 85,000 claim goes manager, finance, APPROVED (TC10)."""
    posted = as_user(org.admin).post("/api/workflows/", EXPENSE_APPROVAL, format="json")
    body = {"workflow": posted.data["id"], "title": "Client visit", "amount": "85000.00"}
    approval = Request.objects.get(pk=as_user(org.alice).post(REQUESTS, body, format="json").data["id"])
    act(as_user(org.alice), approval, "submit")

    steps = [act(as_user(who), approval, "approve") for who in (org.bob, org.frank)]

    assert [(r.status_code, r.data["current_state"]) for r in steps] == [
        (200, "PENDING_FINANCE"), (200, "APPROVED"),
    ]
    assert [(h.transition.name, h.actor.username, h.to_state) for h in approval.history.all()] == [
        ("submit", "alice", "PENDING_MANAGER"),
        ("approve", "bob", "PENDING_FINANCE"),
        ("approve", "frank", "APPROVED"),
    ]
    assert as_user(org.admin).get("/api/audit/verify/").data["valid"] is True


@pytest.mark.parametrize(
    "amount, reached",
    [("50000.00", "APPROVED"), ("50000.01", "PENDING_FINANCE")],
    ids=["TC09 at the limit", "TC10 one paisa above"],
)
def test_tc09_tc10_the_limit_survives_the_database(as_user, org, expense_workflow, amount, reached):
    """Through the API and back out of the database: SQLite stores decimals
    as floating point, so the boundary must survive the round trip."""
    body = {"workflow": expense_workflow.pk, "title": "x", "amount": amount}
    approval = Request.objects.get(pk=as_user(org.alice).post(REQUESTS, body, format="json").data["id"])
    act(as_user(org.alice), approval, "submit")

    assert act(as_user(org.bob), approval, "approve").data["current_state"] == reached


def test_an_expense_without_an_amount_is_refused_at_creation(as_user, org, expense_workflow):
    """Otherwise it would stall at the manager: no 'approve' route fits it."""
    body = {"workflow": expense_workflow.pk, "title": "Taxi"}

    response = as_user(org.alice).post(REQUESTS, body, format="json")

    assert response.status_code == 400
    assert response.data["detail"] == ["amount is required, as a number: this workflow routes on it."]
    assert not Request.objects.exists()


def test_an_action_whose_conditions_the_request_misses_is_400(as_user, org, roles, leave_definition):
    """Report 4.3, "no condition matched". Here 'approve' exists for small
    amounts only, so a larger request can only be rejected."""
    leave_definition["transitions"][1]["condition"] = {"field": "amount", "op": "<=", "value": 1000}
    workflow = create_workflow(leave_definition)
    approval = create_request(workflow=workflow, created_by=org.alice, title="x", amount=5000)
    perform_transition(approval, "submit", org.alice)

    response = act(as_user(org.bob), approval, "approve")

    assert (response.status_code, response.data["code"]) == (400, "no_condition_matched")
    assert '{"field": "amount", "op": "<=", "value": 1000}' in response.data["detail"]
    assert as_user(org.bob).get(f"{REQUESTS}{approval.pk}/").data["available_transitions"] == ["reject"]


def test_the_route_is_chosen_before_the_role_check(as_user, org, roles):
    """Deviation from report 4.3's order (week09 walkthrough). Here only ADMIN
    passes a large claim on: bob approving one is told which role it needs
    (403), not "no condition matched" (400), and is offered reject only."""
    definition = copy.deepcopy(EXPENSE_APPROVAL)
    definition["transitions"][2]["allowed_roles"] = [RoleName.ADMIN]  # approve [amount > 50,000]
    workflow = create_workflow(definition)
    approval = create_request(workflow=workflow, created_by=org.alice, title="x", amount=85000)
    perform_transition(approval, "submit", org.alice)

    refused = act(as_user(org.bob), approval, "approve")

    assert (refused.status_code, refused.data["code"]) == (403, "role_not_permitted")
    assert refused.data["detail"] == "'approve' requires one of these roles: ADMIN."
    assert as_user(org.bob).get(f"{REQUESTS}{approval.pk}/").data["available_transitions"] == ["reject"]
    assert act(as_user(org.admin), approval, "approve").data["current_state"] == "PENDING_FINANCE"


# --- One transaction (NFR4, TC16) ------------------------------------------------------------


@pytest.mark.parametrize(
    "step",
    ["workflows.models.RequestHistory.save", "workflows.services.write_entry"],
    ids=["history", "audit"],
)
def test_tc16_a_failure_at_any_step_leaves_nothing_behind(org, leave_request, monkeypatch, step):
    """The state change, its history row and its audit entry are saved
    together or not at all. Each later step is made to fail in turn."""

    def boom(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr(step, boom)
    entries = AuditEntry.objects.count()

    with pytest.raises(RuntimeError):
        perform_transition(leave_request, "submit", org.alice)

    leave_request.refresh_from_db()
    assert leave_request.current_state.name == "DRAFT"
    assert not RequestHistory.objects.exists()
    assert AuditEntry.objects.count() == entries


# --- History (Week 5, FR12) ---------------------------------------------------------------------


def test_each_transition_writes_one_history_row(org, leave_request):
    perform_transition(leave_request, "submit", org.alice, comment="2 days")

    row = RequestHistory.objects.get()
    assert (row.request, row.transition.name, row.actor) == (leave_request, "submit", org.alice)
    assert (row.from_state, row.to_state, row.comment) == ("DRAFT", "PENDING", "2 days")


def test_history_protects_what_it_refers_to(org, leave_request):
    perform_transition(leave_request, "submit", org.alice)
    perform_transition(leave_request, "approve", org.bob)

    with pytest.raises(ProtectedError):
        org.bob.delete()  # the approver
    with pytest.raises(ProtectedError):
        leave_request.delete()


def test_admin_shows_history_read_only(org, leave_request):
    perform_transition(leave_request, "submit", org.alice, comment="see you in January")
    client = Client()
    client.force_login(org.admin)

    page = client.get(f"/admin/workflows/request/{leave_request.pk}/change/").content.decode()

    assert "see you in January" in page
    # One row, carrying only its hidden keys: no editable input, no blank row.
    assert re.findall(r'name="history-(\d+)-(\w+)"', page) == [("0", "id"), ("0", "request")]
    assert "history-__prefix__" not in page  # no "add another" template


# --- Query counts: constant, however many rows --------------------------------------------------


def test_request_list_query_count_is_constant(as_user, org, leave_workflow, django_assert_num_queries):
    for _ in range(10):
        create_request(workflow=leave_workflow, created_by=org.alice, title="x")
    client = as_user(org.bob)

    # roles + count (pagination) + requests (joined) + creators' roles (Week 6 escalation)
    # + history (who has acted) + outgoing transitions + their roles = 7, for 1 or 1,000 rows.
    with django_assert_num_queries(7):
        assert len(client.get(REQUESTS).data["results"]) == 10


def test_history_query_count_is_constant(as_user, org, leave_request, django_assert_num_queries):
    perform_transition(leave_request, "submit", org.alice)
    submit = leave_request.history.get().transition
    for _ in range(20):
        RequestHistory.objects.create(
            request=leave_request, transition=submit, actor=org.alice,
            from_state="DRAFT", to_state="PENDING",
        )
    client = as_user(org.bob)

    # roles + request + creator's roles + who has acted + outgoing transitions + their roles
    # + the history itself = 7
    with django_assert_num_queries(7):
        assert len(client.get(f"{REQUESTS}{leave_request.pk}/history/").data) == 21


# --- Concurrency: only meaningful on PostgreSQL ----------------------------------------------------


@pytest.mark.skipif(
    connection.vendor != "postgresql",
    reason="SQLite ignores SELECT ... FOR UPDATE; runs on PostgreSQL, the default since Week 10.",
)
@pytest.mark.django_db(transaction=True)
def test_two_managers_approving_at_once_only_one_wins(make_user, org, leave_workflow):
    """Report 4.3: the second approver waits for the row lock, then finds the
    request already APPROVED and gets an invalid-transition error. Both
    managers are on alice's team; since Week 5 a manager from another team
    would be refused for that reason instead, and prove nothing about the lock."""
    from django.db import connections

    erin = make_user("erin", team=org.eng, role_names=["EMPLOYEE", "MANAGER"])
    approval = create_request(workflow=leave_workflow, created_by=org.alice, title="race")
    perform_transition(approval, "submit", org.alice)
    barrier = threading.Barrier(2)
    results = []

    def approve(actor):
        try:
            barrier.wait()
            perform_transition(approval, "approve", actor)
            results.append("ok")
        except InvalidTransition:
            results.append("invalid")
        finally:
            connections.close_all()

    threads = [threading.Thread(target=approve, args=(u,)) for u in (org.bob, erin)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(results) == ["invalid", "ok"]
    assert [h.transition.name for h in approval.history.all()] == ["submit", "approve"]


@pytest.mark.skipif(
    connection.vendor != "postgresql",
    reason="SQLite ignores SELECT ... FOR UPDATE; runs on PostgreSQL, the default since Week 10.",
)
@pytest.mark.django_db(transaction=True)
def test_a_double_click_cannot_take_two_steps(make_user, org, expense_workflow):
    """Week 10's four-eyes rule under a race: a finance manager (MANAGER +
    FINANCE) sends "approve" twice at once on a large claim. The second call
    waits for the row lock, finds the request at PENDING_FINANCE, which her
    FINANCE role could take, and must still be refused: the engine re-reads
    the history under the lock instead of trusting the view's copy."""
    from django.db import connections

    fiona = make_user("fiona", team=org.frank.team, role_names=["EMPLOYEE", "MANAGER", "FINANCE"])
    approval = create_request(workflow=expense_workflow, created_by=org.frank, title="race", amount=90000)
    perform_transition(approval, "submit", org.frank)
    approval = Request.objects.prefetch_related("history").get(pk=approval.pk)  # the view's copy
    barrier = threading.Barrier(2)
    results = []

    def approve():
        try:
            barrier.wait()
            perform_transition(approval, "approve", fiona)
            results.append("ok")
        except NotPermittedOnRequest:
            results.append("refused")
        finally:
            connections.close_all()

    threads = [threading.Thread(target=approve) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(results) == ["ok", "refused"]
    approval.refresh_from_db()
    assert approval.current_state.name == "PENDING_FINANCE"
    assert [h.actor.username for h in approval.history.all()] == ["frank", "fiona"]
