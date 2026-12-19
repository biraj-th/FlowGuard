"""GET /api/requests/: filtering by status, workflow and date, and pagination
(FR11, Week 10). Every list in the API is paginated the same way."""

from datetime import UTC, datetime

import pytest

from workflows.models import Request
from workflows.services import create_request, perform_transition

from .conftest import REQUESTS

pytestmark = pytest.mark.django_db


@pytest.fixture
def requests_(org, leave_workflow, expense_workflow):
    """Requests in several states, workflows and days. carol is in Sales, so
    her PENDING leave must never appear for bob, whatever he filters on."""

    def make(creator, workflow, title, day, submit=False, amount=None):
        approval = create_request(workflow=workflow, created_by=creator, title=title, amount=amount)
        if submit:
            perform_transition(approval, "submit", creator)
        Request.objects.filter(pk=approval.pk).update(created_at=datetime(2026, 1, day, 12, tzinfo=UTC))

    make(org.alice, leave_workflow, "leave draft", 5)
    make(org.alice, leave_workflow, "leave pending", 10, submit=True)
    make(org.alice, expense_workflow, "expense pending", 15, submit=True, amount=12000)
    make(org.carol, leave_workflow, "carol's leave", 10, submit=True)
    return {"leave": leave_workflow.pk, "expense": expense_workflow.pk}


@pytest.mark.parametrize(
    "query, titles",
    [
        ({}, {"leave draft", "leave pending", "expense pending"}),
        ({"status": "PENDING"}, {"leave pending"}),  # not carol's: filters never widen
        ({"status": "pending"}, set()),  # state names are exact
        ({"workflow": "expense"}, {"expense pending"}),
        ({"workflow": "leave", "status": "DRAFT"}, {"leave draft"}),
        ({"created_after": "2026-01-10"}, {"leave pending", "expense pending"}),  # inclusive
        ({"created_before": "2026-01-10"}, {"leave draft", "leave pending"}),  # inclusive
        ({"created_after": "2026-01-06", "created_before": "2026-01-14"}, {"leave pending"}),
        ({"workflow": 999}, set()),  # unknown: nothing, not an error
        ({"workflow": 10**20}, set()),  # beyond bigint: still nothing, not a 500
    ],
    ids=lambda v: "&".join(f"{k}={x}" for k, x in v.items()) or "none" if isinstance(v, dict) else None,
)
def test_filters_narrow_what_the_caller_sees(as_user, org, requests_, query, titles):
    query = {k: requests_.get(v, v) if k == "workflow" else v for k, v in query.items()}

    response = as_user(org.bob).get(REQUESTS, query)

    assert {r["title"] for r in response.data["results"]} == titles
    assert response.data["count"] == len(titles)


@pytest.mark.parametrize(
    "query", [{"created_after": "10/01/2026"}, {"workflow": "expense"}, {"workflow": "1.5"}]
)
def test_malformed_filters_are_400(as_user, org, query):
    """Dates are ISO only: Django's default formats would read 10/01/2026 as
    1 October. Ids are whole numbers: a plain number filter reads 1.5 as 1."""
    response = as_user(org.alice).get(REQUESTS, query)

    assert response.status_code == 400
    assert set(response.data) == set(query)


def test_filters_apply_to_the_list_only(as_user, org, leave_workflow):
    """A query string left on a detail or transition URL changes nothing:
    there, 404 means "not visible to you" and nothing else (report 4.5)."""
    approval = create_request(workflow=leave_workflow, created_by=org.alice, title="x")
    client, url = as_user(org.alice), f"{REQUESTS}{approval.pk}/"

    assert client.get(url, {"status": "APPROVED", "workflow": "abc"}).status_code == 200
    response = client.post(f"{url}transition/?status=APPROVED", {"transition": "submit"}, format="json")
    assert response.status_code == 200


def test_lists_are_paginated_newest_first(as_user, org, leave_workflow):
    initial = leave_workflow.initial_state
    Request.objects.bulk_create(
        Request(workflow=leave_workflow, current_state=initial, created_by=org.alice, title=f"#{i}")
        for i in range(101)
    )
    client = as_user(org.alice)
    newest_first = list(Request.objects.order_by("-created_at", "-id").values_list("id", flat=True))

    first, second = client.get(REQUESTS).data, client.get(REQUESTS, {"page": 2}).data
    small, huge = client.get(REQUESTS, {"page_size": 5}).data, client.get(REQUESTS, {"page_size": 500}).data

    assert (first["count"], len(first["results"]), first["previous"]) == (101, 20, None)
    assert "page=2" in first["next"]
    assert [r["id"] for r in first["results"] + second["results"]] == newest_first[:40]
    assert (len(small["results"]), len(huge["results"])) == (5, 100)  # 100 at most per page
    assert client.get(REQUESTS, {"page": 99}).status_code == 404
