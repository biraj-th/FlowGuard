"""OpenAPI documentation (NFR7, Week 10): /api/schema/ and the Swagger UI at
/api/docs/, both open to anyone (report 4.5)."""

import json
import re

import pytest
from django.core.management import call_command

from workflows.services import TransitionError

from .test_permissions import ROUTES

pytestmark = pytest.mark.django_db


@pytest.fixture
def schema(api_client) -> dict:
    return json.loads(api_client.get("/api/schema/", {"format": "json"}).content)


def test_documentation_page_works_and_lists_filter_by_status(api_client, schema):
    """Week 10 'done when', as far as a test can see it: the page loads Swagger
    UI from this server and points it at the schema, and the schema offers
    ?status= (with the other FR11 filters) on the request list."""
    page = api_client.get("/api/docs/").content.decode()
    assets = re.findall(r'(?:src|href)="([^"]+)"', page)

    assert "/api/schema/" in page
    assert "/static/drf_spectacular_sidecar/swagger-ui-dist/swagger-ui-bundle.js" in assets
    assert all(a.startswith("/static/") for a in assets)  # nothing from a CDN
    params = {p["name"] for p in schema["paths"]["/api/requests/"]["get"]["parameters"]}
    assert {"status", "workflow", "created_after", "created_before", "page", "page_size"} <= params


def test_schema_describes_what_the_api_does(schema):
    """workflow is typed as a whole number; history is a plain list with no
    page or filter parameters; a refused transition's `code` lists exactly
    the codes the engine can answer with."""
    paths = schema["paths"]
    params = {p["name"]: p["schema"] for p in paths["/api/requests/"]["get"]["parameters"]}
    history = paths["/api/requests/{id}/history/"]["get"]
    responses = paths["/api/requests/{id}/transition/"]["post"]["responses"]

    assert params["workflow"] == {"type": "integer"}
    assert [p["name"] for p in history["parameters"]] == ["id"]
    assert history["responses"]["200"]["content"]["application/json"]["schema"]["type"] == "array"
    assert set(responses) == {"200", "400", "403", "409"}
    assert schema["components"]["schemas"]["CodeEnum"]["enum"] == sorted(
        cls.code for cls in TransitionError.__subclasses__()
    ) == ["invalid_transition", "no_condition_matched", "not_permitted_on_request",
          "role_not_permitted", "workflow_misconfigured"]


def test_every_api_route_is_documented(schema):
    """The route table lists what is served; the schema must list the same."""
    documented = {
        (method.upper(), re.sub(r"\{\w+\}", "{id}", path))
        for path, operations in schema["paths"].items() for method in operations
    }

    assert documented == set(ROUTES) - {("GET", "/api/schema/"), ("GET", "/api/docs/")}


def test_schema_generates_without_warnings(tmp_path):
    """A warning means drf-spectacular had to guess (a body, a type, a
    response), so the page would document something the API does not do."""
    call_command("spectacular", "--validate", "--fail-on-warn", "--file", str(tmp_path / "schema.yml"))
