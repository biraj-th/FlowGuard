import copy
import os
import secrets
import subprocess
import sys
from types import SimpleNamespace

import pytest
from django.conf import settings
from django.core.cache import cache
from rest_framework.test import APIClient

from accounts.models import Role, RoleName, Team, User
from workflows.definitions import EXPENSE_APPROVAL, LEAVE_APPROVAL

PASSWORD = "Correct-Horse-42"
STRONG_KEY = secrets.token_urlsafe(50)


def run_python(*args: str, **env: str) -> subprocess.CompletedProcess:
    """Run Python in a new process, as the container would: DEBUG off, a
    strong key, plus `env`. Settings are read once per process, so other
    settings need a new one. SQLite, because nothing here needs a database."""
    env = {**os.environ, "DATABASE": "sqlite", "DJANGO_DEBUG": "False", "DJANGO_SECRET_KEY": STRONG_KEY, **env}
    return subprocess.run([sys.executable, *args], env=env, cwd=settings.BASE_DIR,
                          capture_output=True, text=True, timeout=60, check=False)


@pytest.fixture(autouse=True)
def _fast_password_hashing(request, settings):
    """PBKDF2 at 1,000,000 iterations costs ~0.2 s per user created or login
    (Week 2 review item 7). Tests use Django's fast test hasher instead, except
    tests marked @pytest.mark.real_hasher, which check the real one."""
    if "real_hasher" not in request.keywords:
        settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]


@pytest.fixture(autouse=True)
def _clear_cache():
    """The login throttle stores its counters in the cache. Without this,
    login attempts from one test count against the next test's limit."""
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def api_client() -> APIClient:
    return APIClient()


@pytest.fixture
def roles(db) -> dict[str, Role]:
    return {name: Role.objects.create(name=name) for name in RoleName.ALL}


@pytest.fixture
def team(db) -> Team:
    return Team.objects.create(name="Engineering")


@pytest.fixture
def make_user(db, roles):
    def _make(username="alice", password=PASSWORD, team=None, role_names=(), **extra):
        user = User.objects.create_user(username=username, password=password, team=team, **extra)
        user.roles.set([roles[name] for name in role_names])
        return user

    return _make


@pytest.fixture
def employee(make_user, team) -> User:
    return make_user("alice", team=team, role_names=[RoleName.EMPLOYEE])


def login(client: APIClient, username: str, password: str = PASSWORD):
    return client.post(
        "/api/auth/token/", {"username": username, "password": password}, format="json"
    )


REQUESTS = "/api/requests/"


def act(client: APIClient, approval, transition: str, **extra):
    """POST /api/requests/{id}/transition/."""
    return client.post(
        f"{REQUESTS}{approval.pk}/transition/", {"transition": transition, **extra}, format="json"
    )


# --- Week 3 ------------------------------------------------------------------


@pytest.fixture
def admin_user(make_user) -> User:
    """ADMIN role for the API, plus is_staff/is_superuser for /admin/."""
    return make_user("admin", role_names=[RoleName.ADMIN], is_staff=True, is_superuser=True)


@pytest.fixture
def leave_definition() -> dict:
    """A fresh, mutable copy of the built-in leave-approval definition."""
    return copy.deepcopy(LEAVE_APPROVAL)


@pytest.fixture
def leave_workflow(roles, leave_definition):
    from workflows.services import create_workflow

    return create_workflow(leave_definition)


@pytest.fixture
def expense_workflow(roles):
    """The built-in expense workflow (Week 9): claims above 50,000 go on to FINANCE."""
    from workflows.services import create_workflow

    return create_workflow(copy.deepcopy(EXPENSE_APPROVAL))


# --- Week 4 ------------------------------------------------------------------


@pytest.fixture
def org(make_user):
    """The seed_demo organisation: two teams with a manager each, plus finance
    and admin. bob and dave are EMPLOYEE + MANAGER, like the demo data."""
    eng, _ = Team.objects.get_or_create(name="Engineering")
    sales, _ = Team.objects.get_or_create(name="Sales")
    fin, _ = Team.objects.get_or_create(name="Finance")
    E, M, F, A = RoleName.EMPLOYEE, RoleName.MANAGER, RoleName.FINANCE, RoleName.ADMIN
    return SimpleNamespace(
        alice=make_user("alice", team=eng, role_names=[E]),
        bob=make_user("bob", team=eng, role_names=[E, M]),
        carol=make_user("carol", team=sales, role_names=[E]),
        dave=make_user("dave", team=sales, role_names=[E, M]),
        frank=make_user("frank", team=fin, role_names=[E, F]),
        admin=make_user("admin", role_names=[A], is_staff=True, is_superuser=True),
        eng=eng,
        sales=sales,
    )


@pytest.fixture
def leave_request(leave_workflow, org):
    """alice's leave request, in DRAFT."""
    from workflows.services import create_request

    return create_request(workflow=leave_workflow, created_by=org.alice, title="Leave 2-3 Jan")


@pytest.fixture
def as_user(api_client):
    """as_user(user) -> the api_client authenticated as that user."""

    def _as(user):
        api_client.force_authenticate(user)
        return api_client

    return _as
