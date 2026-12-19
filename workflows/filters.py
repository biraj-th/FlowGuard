"""
Filters for GET /api/requests/ (FR11, Week 10): by status, workflow and date.

They narrow the requests the caller may already see (visible_requests() in
the view); they can never widen it. A well-formed value that names nothing
(status=NOPE, workflow=999) matches nothing, as a search would; a malformed
one (workflow=1.5, created_after=10/01/2026) is a 400.
"""

import django_filters
from django import forms


class WholeNumberFilter(django_filters.NumberFilter):
    """An id: a plain NumberFilter reads 1.5 as 1 and quietly answers for workflow 1."""

    field_class = forms.IntegerField


def created_on_or(side: str, lookup: str) -> django_filters.DateFilter:
    # ISO dates only: Django would also read 10/01/2026, as 1 October (US order).
    return django_filters.DateFilter(
        field_name="created_at", lookup_expr=f"date__{lookup}", input_formats=["%Y-%m-%d"],
        help_text=f"Created on or {side} this day, YYYY-MM-DD (UTC).",
    )


class RequestFilter(django_filters.FilterSet):
    status = django_filters.CharFilter(
        field_name="current_state__name", help_text="Current state, e.g. PENDING_FINANCE."
    )
    # workflow__id, not workflow_id: the schema then types it as an integer;
    # Django still filters on the column, without a join.
    workflow = WholeNumberFilter(field_name="workflow__id", help_text="Workflow id.")
    created_after = created_on_or("after", "gte")
    created_before = created_on_or("before", "lte")
