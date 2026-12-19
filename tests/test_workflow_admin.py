"""Week 3 'done when', admin-site route: an admin defines the leave-approval
workflow by filling in the Django admin forms, exactly as a person would."""

import pytest
from django.test import Client

from accounts.models import Role
from workflows.definitions import LEAVE_APPROVAL
from workflows.models import Workflow
from workflows.services import create_request, definition_from_workflow, workflow_problems

pytestmark = pytest.mark.django_db

ADD_URL = "/admin/workflows/workflow/add/"


def management(prefix, total, initial=0):
    return {
        f"{prefix}-TOTAL_FORMS": str(total),
        f"{prefix}-INITIAL_FORMS": str(initial),
        f"{prefix}-MIN_NUM_FORMS": "0",
        f"{prefix}-MAX_NUM_FORMS": "1000",
    }


def state_rows(states, existing=None):
    data = {}
    for i, s in enumerate(states):
        data[f"states-{i}-name"] = s["name"]
        if s.get("is_initial"):
            data[f"states-{i}-is_initial"] = "on"
        if s.get("is_final"):
            data[f"states-{i}-is_final"] = "on"
        if existing:
            data[f"states-{i}-id"] = str(existing[s["name"]])
    return data


@pytest.fixture
def admin_client(admin_user) -> Client:
    client = Client()
    client.force_login(admin_user)
    return client


def test_admin_defines_leave_workflow_in_the_admin_site(admin_client, roles, employee):
    # Step 1: name + states, "Save and continue editing".
    step1 = {
        "name": "Leave approval",
        "description": "Built by hand in the admin",
        "is_active": "on",
        "_continue": "Save and continue editing",
        **management("states", 4),
        **state_rows(LEAVE_APPROVAL["states"]),
    }
    response = admin_client.post(ADD_URL, step1)
    assert response.status_code == 302, response.context["errors"] if response.context else ""
    workflow = Workflow.objects.get(name="Leave approval")
    change_url = f"/admin/workflows/workflow/{workflow.pk}/change/"

    # The transitions section only appears now, with this workflow's states.
    page = admin_client.get(change_url)
    assert "transitions-TOTAL_FORMS" in page.content.decode()

    # Step 2: add the three transitions.
    ids = {s.name: s.pk for s in workflow.states.all()}
    role_ids = {r.name: r.pk for r in Role.objects.all()}
    step2 = {
        "name": "Leave approval",
        "description": "Built by hand in the admin",
        "is_active": "on",
        **management("states", 4, initial=4),
        **state_rows(LEAVE_APPROVAL["states"], existing=ids),
        **management("transitions", 3),
    }
    for i, t in enumerate(LEAVE_APPROVAL["transitions"]):
        step2[f"transitions-{i}-name"] = t["name"]
        step2[f"transitions-{i}-from_state"] = str(ids[t["from_state"]])
        step2[f"transitions-{i}-to_state"] = str(ids[t["to_state"]])
        step2[f"transitions-{i}-allowed_roles"] = [str(role_ids[r]) for r in t["allowed_roles"]]
        step2[f"transitions-{i}-condition"] = "null"
    response = admin_client.post(change_url, step2)
    assert response.status_code == 302, response.context["errors"] if response.context else ""

    # Result: identical to the built-in definition, usable, and requests can start.
    assert workflow_problems(workflow) == []
    stored = definition_from_workflow(workflow)
    assert {(t["from_state"], t["name"], t["to_state"], tuple(t["allowed_roles"]))
            for t in stored["transitions"]} == {
        ("DRAFT", "submit", "PENDING", ("EMPLOYEE",)),
        ("PENDING", "approve", "APPROVED", ("MANAGER",)),
        ("PENDING", "reject", "REJECTED", ("MANAGER",)),
    }
    req = create_request(workflow=workflow, created_by=employee, title="Leave")
    assert req.current_state.name == "DRAFT"


def test_two_initial_states_in_admin_is_a_form_error_not_a_crash(admin_client, roles):
    states = [dict(s) for s in LEAVE_APPROVAL["states"]]
    states[1]["is_initial"] = True
    data = {"name": "Broken", "is_active": "on", **management("states", 4), **state_rows(states)}

    response = admin_client.post(ADD_URL, data)

    assert response.status_code == 200  # form re-displayed, not a 500
    assert "Exactly one state must be marked initial (found 2)" in response.content.decode()
    assert not Workflow.objects.filter(name="Broken").exists()


def test_transition_dropdowns_only_offer_this_workflows_states(
    admin_client, leave_workflow, leave_definition
):
    from workflows.services import create_workflow

    leave_definition["name"] = "Expense approval"
    leave_definition["states"][1]["name"] = "PENDING_MANAGER"
    for t in leave_definition["transitions"]:
        t["from_state"] = t["from_state"].replace("PENDING", "PENDING_MANAGER")
        t["to_state"] = t["to_state"].replace("PENDING", "PENDING_MANAGER")
    create_workflow(leave_definition)

    page = admin_client.get(f"/admin/workflows/workflow/{leave_workflow.pk}/change/").content.decode()

    assert "Leave approval: PENDING" in page
    assert "PENDING_MANAGER" not in page


def test_requests_are_read_only_in_admin(admin_client, leave_workflow, employee):
    req = create_request(workflow=leave_workflow, created_by=employee, title="Leave")

    assert admin_client.get("/admin/workflows/request/add/").status_code == 403
    assert admin_client.get(f"/admin/workflows/request/{req.pk}/delete/").status_code == 403
    page = admin_client.get(f"/admin/workflows/request/{req.pk}/change/").content.decode()
    assert 'name="current_state"' not in page  # shown as text, not as an editable field


def test_admin_page_lists_definition_problems(admin_client, leave_workflow):
    # An admin deletes PENDING's exits by hand: requests would get stuck there.
    leave_workflow.transitions.exclude(name="submit").delete()

    page = admin_client.get(f"/admin/workflows/workflow/{leave_workflow.pk}/change/").content.decode()

    assert "State PENDING is not final but has no outgoing transitions" in page


def test_admin_workflow_list_query_count_is_constant(admin_client, leave_workflow, leave_definition):
    """Regression test for week03_bugs.md BUG-05 (5 extra queries per row)."""
    from django.db import connection
    from django.test.utils import CaptureQueriesContext

    from workflows.services import create_workflow

    def queries():
        with CaptureQueriesContext(connection) as ctx:
            assert admin_client.get("/admin/workflows/workflow/").status_code == 200
        return len(ctx.captured_queries)

    with_one = queries()
    for i in range(5):
        leave_definition["name"] = f"Leave copy {i}"
        create_workflow(leave_definition)

    assert queries() == with_one


# --- Week 4: lock and copy in the admin ------------------------------------------


def test_locked_workflow_shows_read_only_states_and_transitions(admin_client, leave_workflow, employee):
    create_request(workflow=leave_workflow, created_by=employee, title="in flight")

    page = admin_client.get(f"/admin/workflows/workflow/{leave_workflow.pk}/change/").content.decode()

    assert "Locked: 1 request(s) use this workflow" in page
    assert 'name="states-0-name"' not in page        # shown as text, not inputs
    assert 'name="transitions-0-name"' not in page
    assert 'name="is_active"' in page                 # can still be deactivated


def test_copy_action_in_admin(admin_client, leave_workflow):
    response = admin_client.post(
        "/admin/workflows/workflow/",
        {"action": "copy_as_new_workflow", "_selected_action": [str(leave_workflow.pk)]},
    )

    assert response.status_code == 302
    assert Workflow.objects.filter(name="Leave approval v2", is_active=False).exists()


def test_admin_refuses_to_delete_a_role_in_use_and_names_its_transitions(admin_client, leave_workflow):
    """Week 9: Django's "cannot delete" page, for one role and for the bulk
    action, instead of a server error; a role no transition allows still goes."""
    manager = Role.objects.get(name="MANAGER")
    bulk = {"action": "delete_selected", "_selected_action": [manager.pk], "post": "yes"}

    pages = [admin_client.post(f"/admin/accounts/role/{manager.pk}/delete/", {"post": "yes"}),
             admin_client.post("/admin/accounts/role/", bulk)]

    for page in pages:
        assert page.status_code == 200
        assert "Leave approval: PENDING --approve--&gt; APPROVED" in page.content.decode()
    assert Role.objects.filter(pk=manager.pk).exists()
    unused = Role.objects.create(name="HR_PARTNER")
    assert admin_client.post(f"/admin/accounts/role/{unused.pk}/delete/", {"post": "yes"}).status_code == 302
    assert not Role.objects.filter(pk=unused.pk).exists()


def test_admin_shows_built_in_role_names_read_only(admin_client, roles):
    custom = Role.objects.create(name="HR_PARTNER")

    pages = {name: admin_client.get(f"/admin/accounts/role/{role.pk}/change/").content.decode()
             for name, role in (("MANAGER", roles["MANAGER"]), ("HR_PARTNER", custom))}

    assert 'name="name"' not in pages["MANAGER"]
    assert 'name="name"' in pages["HR_PARTNER"]
