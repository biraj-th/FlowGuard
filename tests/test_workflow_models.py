"""Week 3: database constraints, model validation and the services."""

from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError

from accounts.models import Role, RoleName
from workflows.models import Request, State, Transition, Workflow
from workflows.services import (
    DefinitionError,
    RequestCreationError,
    WorkflowLockedError,
    copy_workflow,
    create_request,
    create_workflow,
    definition_from_workflow,
    workflow_problems,
)

pytestmark = pytest.mark.django_db


def test_create_workflow_builds_the_leave_graph(leave_workflow, leave_definition):
    assert leave_workflow.initial_state.name == "DRAFT"
    assert workflow_problems(leave_workflow) == []
    # Round trip: what was stored is exactly what was defined.
    stored = definition_from_workflow(leave_workflow)
    assert stored["states"] == [
        {"name": s["name"], "is_initial": s.get("is_initial", False), "is_final": s.get("is_final", False)}
        for s in leave_definition["states"]
    ]
    approve = next(t for t in stored["transitions"] if t["name"] == "approve")
    assert approve == {
        "name": "approve",
        "from_state": "PENDING",
        "to_state": "APPROVED",
        "allowed_roles": ["MANAGER"],
        "condition": None,
    }


def test_invalid_definition_creates_nothing(roles, leave_definition):
    leave_definition["transitions"][2]["allowed_roles"] = ["NO_SUCH_ROLE"]

    with pytest.raises(DefinitionError):
        create_workflow(leave_definition)

    assert Workflow.objects.count() == State.objects.count() == Transition.objects.count() == 0


def test_database_refuses_a_second_initial_state(leave_workflow):
    with pytest.raises(IntegrityError), transaction.atomic():
        State.objects.create(workflow=leave_workflow, name="ALSO_START", is_initial=True)


def test_database_refuses_initial_and_final_state(db):
    # A bare workflow with no states, so the ONLY rule this row can break is
    # the check constraint (see week03_bugs.md, BUG-04).
    bare = Workflow.objects.create(name="Bare")

    with pytest.raises(IntegrityError, match="state_not_both_initial_and_final"), transaction.atomic():
        State.objects.create(workflow=bare, name="BOTH", is_initial=True, is_final=True)


def test_two_workflows_may_reuse_state_names(leave_workflow, leave_definition):
    leave_definition["name"] = "Half-day leave"
    other = create_workflow(leave_definition)

    assert other.states.filter(name="DRAFT").exists()


def test_transition_cannot_use_another_workflows_state(leave_workflow, leave_definition):
    leave_definition["name"] = "Other"
    other = create_workflow(leave_definition)
    foreign_state = other.states.get(name="PENDING")
    t = Transition(
        workflow=leave_workflow,
        name="sneak",
        from_state=leave_workflow.states.get(name="DRAFT"),
        to_state=foreign_state,
    )

    with pytest.raises(ValidationError) as exc:
        t.full_clean()
    assert "to_state" in exc.value.message_dict


@pytest.mark.parametrize(
    "src, dst, field", [("APPROVED", "PENDING", "from_state"), ("PENDING", "PENDING", "to_state")],
    ids=["out of a final state", "to itself"],
)
def test_transition_clean_refuses_impossible_moves(leave_workflow, src, dst, field):
    """The admin site's form runs these model checks, the same rules as the validator."""
    states = {s.name: s for s in leave_workflow.states.all()}
    move = Transition(workflow=leave_workflow, name="reopen", from_state=states[src], to_state=states[dst])

    with pytest.raises(ValidationError) as exc:
        move.full_clean()
    assert field in exc.value.message_dict


def test_workflow_problems_catches_rows_written_around_validation(leave_workflow, leave_definition):
    """Raw ORM writes skip clean(). workflow_problems must still notice."""
    leave_definition["name"] = "Other"
    other = create_workflow(leave_definition)
    Transition.objects.create(
        workflow=leave_workflow,
        name="sneak",
        from_state=leave_workflow.states.get(name="DRAFT"),
        to_state=other.states.get(name="APPROVED"),
    )

    assert any("another workflow" in p for p in workflow_problems(leave_workflow))


def test_create_request_starts_in_the_initial_state(leave_workflow, employee):
    req = create_request(
        workflow=leave_workflow, created_by=employee, title="Leave 2-3 Jan", data={"days": 2}
    )

    assert req.current_state.name == "DRAFT"
    assert req.created_by == employee
    assert req.data == {"days": 2}


def test_create_request_refuses_inactive_workflow(leave_workflow, employee):
    leave_workflow.is_active = False
    leave_workflow.save()

    with pytest.raises(RequestCreationError):
        create_request(workflow=leave_workflow, created_by=employee, title="x")


def test_create_request_refuses_broken_workflow(leave_workflow, employee):
    # Break it the way an admin could: delete PENDING's exits.
    leave_workflow.transitions.exclude(name="submit").delete()

    with pytest.raises(RequestCreationError) as exc:
        create_request(workflow=leave_workflow, created_by=employee, title="x")
    assert "no outgoing transitions" in str(exc.value)


def test_request_state_must_belong_to_request_workflow(leave_workflow, leave_definition, employee):
    leave_definition["name"] = "Other"
    other = create_workflow(leave_definition)
    req = Request(
        workflow=leave_workflow,
        current_state=other.initial_state,
        created_by=employee,
        title="x",
    )

    with pytest.raises(ValidationError):
        req.full_clean()


def test_negative_amount_is_rejected(leave_workflow, employee):
    with pytest.raises(ValidationError):
        create_request(
            workflow=leave_workflow, created_by=employee, title="x", amount=Decimal("-1")
        )


def test_state_with_requests_cannot_be_deleted(leave_workflow, employee):
    create_request(workflow=leave_workflow, created_by=employee, title="x")

    with pytest.raises(ProtectedError):
        leave_workflow.initial_state.delete()


def test_user_with_requests_cannot_be_deleted(leave_workflow, employee):
    create_request(workflow=leave_workflow, created_by=employee, title="x")

    with pytest.raises(ProtectedError):
        employee.delete()


def test_seed_demo_creates_both_workflows_once():
    from django.core.management import call_command

    call_command("seed_demo", password="Seed-Pass-123")
    call_command("seed_demo", password="Seed-Pass-123")

    assert sorted(Workflow.objects.values_list("name", flat=True)) == ["Expense approval", "Leave approval"]
    for wf in Workflow.objects.all():
        assert workflow_problems(wf) == []
        submit = wf.transitions.get(name="submit")
        assert [r.name for r in submit.allowed_roles.all()] == [RoleName.EMPLOYEE]


def test_lost_race_on_workflow_name_is_a_clean_error(leave_workflow, leave_definition, monkeypatch):
    """Two admins submit the same name at once: both pass the exists() check,
    the unique index stops the second. Simulated by making exists() lie."""
    monkeypatch.setattr("django.db.models.query.QuerySet.exists", lambda self: False)

    with pytest.raises(DefinitionError, match="already exists"):
        create_workflow(leave_definition)
    assert Workflow.objects.filter(name="Leave approval").count() == 1


# --- Week 4: workflow lock ------------------------------------------------------


@pytest.fixture
def locked_workflow(leave_workflow, employee):
    create_request(workflow=leave_workflow, created_by=employee, title="in flight")
    return leave_workflow


def test_unused_workflow_can_still_be_edited(leave_workflow):
    state = leave_workflow.states.get(name="PENDING")
    state.name = "WAITING"
    state.save()  # no error: no request uses it yet


@pytest.mark.parametrize(
    "edit",
    [
        lambda wf: wf.states.get(name="PENDING").save(),
        lambda wf: State.objects.create(workflow=wf, name="EXTRA"),
        lambda wf: wf.transitions.get(name="reject").delete(),
        lambda wf: wf.transitions.filter(name="reject").delete(),  # queryset delete
        lambda wf: wf.transitions.get(name="approve").allowed_roles.clear(),
        lambda wf: Role.objects.get(name="FINANCE").transitions.add(wf.transitions.get(name="approve")),
    ],
    ids=[
        "save state", "add state", "delete transition",
        "queryset delete", "clear roles", "reverse add role",
    ],
)
def test_locked_workflow_refuses_structural_changes(locked_workflow, edit):
    # The savepoint matters: delete() and m2m changes raise from INSIDE
    # Django's own atomic block, which poisons any outer transaction
    # (here, the test's). See week04_bugs.md BUG-03.
    with pytest.raises(WorkflowLockedError), transaction.atomic():
        edit(locked_workflow)
    assert workflow_problems(locked_workflow) == []  # nothing changed


def test_locked_workflow_can_still_be_deactivated(locked_workflow):
    locked_workflow.is_active = False
    locked_workflow.save()  # Workflow row itself is not frozen


def test_copy_workflow_makes_an_editable_inactive_v2(locked_workflow):
    copy = copy_workflow(locked_workflow)

    assert copy.name == "Leave approval v2"
    assert copy.is_active is False
    original = definition_from_workflow(locked_workflow)
    assert definition_from_workflow(copy)["transitions"] == original["transitions"]
    copy.states.get(name="PENDING").save()  # editable: no requests use it
    assert copy_workflow(locked_workflow).name == "Leave approval v3"
