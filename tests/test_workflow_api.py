"""Week 3: /api/workflows/."""

import pytest

from workflows.models import Workflow

from .conftest import login

pytestmark = pytest.mark.django_db

URL = "/api/workflows/"


def test_admin_defines_leave_workflow_through_the_api(api_client, admin_user, leave_definition):
    """Week 3 'done when', API route: real JWT login, then one POST."""
    access = login(api_client, "admin").data["access"]
    api_client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")

    response = api_client.post(URL, leave_definition, format="json")

    assert response.status_code == 201, response.data
    body = response.data
    assert body["name"] == "Leave approval"
    assert [s["name"] for s in body["states"]] == ["DRAFT", "PENDING", "APPROVED", "REJECTED"]
    assert {(t["from_state"], t["name"], t["to_state"]) for t in body["transitions"]} == {
        ("DRAFT", "submit", "PENDING"),
        ("PENDING", "approve", "APPROVED"),
        ("PENDING", "reject", "REJECTED"),
    }
    # And it reads back identically.
    detail = api_client.get(f"{URL}{body['id']}/")
    assert detail.status_code == 200
    assert detail.data == body


def test_invalid_definition_returns_400_with_every_problem(api_client, admin_user, leave_definition):
    api_client.force_authenticate(admin_user)
    leave_definition["states"][0]["is_initial"] = False      # no initial state
    leave_definition["transitions"][1]["allowed_roles"] = ["BOSS"]  # unknown role

    response = api_client.post(URL, leave_definition, format="json")

    assert response.status_code == 400
    problems = response.data["definition"]
    assert any("Exactly one state must be initial" in p for p in problems)
    assert any("unknown role(s) BOSS" in p for p in problems)
    assert Workflow.objects.count() == 0


def test_malformed_payload_returns_400_not_500(api_client, admin_user):
    api_client.force_authenticate(admin_user)

    response = api_client.post(URL, {"name": "x", "states": "DRAFT", "transitions": 5}, format="json")

    assert response.status_code == 400


def test_duplicate_name_returns_400(api_client, admin_user, leave_workflow, leave_definition):
    api_client.force_authenticate(admin_user)

    response = api_client.post(URL, leave_definition, format="json")

    assert response.status_code == 400
    assert "already exists" in str(response.data["name"])


def test_non_admins_only_see_active_workflows(
    api_client, admin_user, employee, leave_workflow, leave_definition
):
    from workflows.services import create_workflow

    leave_definition["name"] = "Retired process"
    leave_definition["is_active"] = False
    create_workflow(leave_definition)

    api_client.force_authenticate(employee)
    assert [w["name"] for w in api_client.get(URL).data["results"]] == ["Leave approval"]

    api_client.force_authenticate(admin_user)
    assert api_client.get(URL).data["count"] == 2


def test_list_query_count_does_not_grow_with_workflows(
    api_client, employee, leave_workflow, leave_definition, django_assert_max_num_queries
):
    from workflows.services import create_workflow

    for i in range(5):
        leave_definition["name"] = f"Leave copy {i}"
        create_workflow(leave_definition)
    api_client.force_authenticate(employee)

    # 1 role check + 1 count (pagination) + 1 workflows + 1 states + 1 transitions
    # + 1 roles = 6, whether there is 1 workflow or 6.
    with django_assert_max_num_queries(6):
        response = api_client.get(URL)
    assert len(response.data["results"]) == 6


def test_service_error_after_serializer_validation_is_400_not_500(
    api_client, admin_user, leave_workflow, leave_definition, monkeypatch
):
    """If the service rejects a definition the serializer let through (e.g. a
    name taken in between), the client must get a 400, never a 500."""
    from workflows.serializers import WorkflowSerializer

    monkeypatch.setattr(WorkflowSerializer, "validate", lambda self, attrs: attrs)
    api_client.force_authenticate(admin_user)

    response = api_client.post(URL, leave_definition, format="json")

    assert response.status_code == 400
    assert "already exists" in str(response.data)
