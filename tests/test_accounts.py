"""Week 2 model and seed-command tests."""

import pytest
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection

from accounts.checks import database_is_utf8
from accounts.models import Role, RoleName, Team, User

from .conftest import PASSWORD, run_python

pytestmark = pytest.mark.django_db


def test_project_uses_the_custom_user_model():
    assert get_user_model() is User


@pytest.mark.real_hasher
def test_password_is_stored_as_salted_pbkdf2_hash(make_user):
    first = make_user("u1", password=PASSWORD)
    second = make_user("u2", password=PASSWORD)

    assert first.password.startswith("pbkdf2_sha256$")
    assert PASSWORD not in first.password
    # Same password, different salt -> different stored hash.
    assert first.password != second.password
    assert first.check_password(PASSWORD)


def test_user_can_hold_several_roles(make_user):
    user = make_user("frank", role_names=[RoleName.EMPLOYEE, RoleName.FINANCE])

    assert user.has_role(RoleName.FINANCE)
    assert user.has_role(RoleName.MANAGER, RoleName.FINANCE)  # any-of
    assert not user.has_role(RoleName.MANAGER)


def test_deleting_a_team_keeps_its_members(make_user, team):
    user = make_user("bob", team=team)

    team.delete()

    user.refresh_from_db()
    assert user.team is None


@pytest.mark.parametrize("bad_name", ["manager", "Manager", "1ADMIN", "HR PARTNER", ""])
def test_role_name_must_be_upper_snake_case(bad_name):
    with pytest.raises(ValidationError):
        Role(name=bad_name).full_clean()


def test_custom_role_names_are_allowed_without_code_changes():
    Role(name="HR_PARTNER").full_clean()  # does not raise


def test_built_in_role_names_cannot_change(roles):
    """Week 10 (week09 LATENT-01): ROLE_SCOPE and ESCALATE_TO know MANAGER by name,
    so renaming it would silently take its team scope away."""
    manager = roles[RoleName.MANAGER]
    manager.name = "MGR"

    with pytest.raises(ValidationError, match="MANAGER is a built-in role"):
        manager.save()

    manager.refresh_from_db()
    manager.description = "Team lead"
    manager.save()  # its other fields stay editable
    custom = Role.objects.create(name="HR")
    custom.name = "HR_PARTNER"
    custom.save()  # and custom roles can be renamed
    assert set(Role.objects.values_list("name", flat=True)) == {*RoleName.ALL, "HR_PARTNER"}


def test_seed_demo_is_idempotent():
    call_command("seed_demo", password="Seed-Pass-123")
    counts = (Role.objects.count(), Team.objects.count(), User.objects.count())

    call_command("seed_demo", password="Seed-Pass-123")

    assert (Role.objects.count(), Team.objects.count(), User.objects.count()) == counts
    assert counts == (4, 3, 8)
    E, M, F = RoleName.EMPLOYEE, RoleName.MANAGER, RoleName.FINANCE
    people = {
        u.username: (u.team.name, u.role_names())
        for u in User.objects.filter(username__in=["bob", "fiona", "grace"])
    }
    assert people == {  # Week 10: Finance gets a manager and a second finance user
        "bob": ("Engineering", {E, M}), "fiona": ("Finance", {E, M, F}), "grace": ("Finance", {E, F}),
    }


def test_seed_demo_refuses_default_password_when_debug_is_off(settings, monkeypatch):
    settings.DEBUG = False
    monkeypatch.delenv("DEMO_PASSWORD", raising=False)

    with pytest.raises(CommandError):
        call_command("seed_demo")


@pytest.mark.parametrize("weak", ["1", "password", "12345678901"])
def test_seed_demo_refuses_a_weak_password(weak):
    """Week 12: the demo password is also the admin superuser's, and
    set_password() skips Django's password rules (week11_bugs latent 9)."""
    with pytest.raises(CommandError, match="The demo password is too weak"):
        call_command("seed_demo", password=weak)

    assert not User.objects.exists()


def test_an_unknown_database_setting_stops_the_project():
    """DATABASE=postgres (a typo) must fail loudly, not fall back to a SQLite
    file that a container loses on its next restart."""
    result = run_python("-c", "import django; django.setup()", DATABASE="postgres")

    assert result.returncode == 1
    assert "DATABASE must be postgresql or sqlite, not 'postgres'." in result.stderr


def test_an_empty_login_rate_means_the_default():
    """`LOGIN_THROTTLE_RATE=` (empty) in .env broke every login with a
    ValueError (week07_bugs LATENT-12)."""
    result = run_python("-c", "import django; django.setup(); from django.conf import settings;"
                        "print(settings.REST_FRAMEWORK['DEFAULT_THROTTLE_RATES']['login'])",
                        LOGIN_THROTTLE_RATE="")

    assert result.stdout.strip() == "10/min", result.stderr


@pytest.mark.skipif(connection.vendor != "postgresql", reason="checks a PostgreSQL setting")
def test_a_database_that_is_not_utf8_is_refused(monkeypatch):
    """Week 10: Django runs this before `migrate`; week08_bugs ENV-01 was a
    SQL_ASCII database failing on the first non-English text."""
    assert database_is_utf8(None, databases=["default"]) == []

    monkeypatch.setattr("django.db.backends.utils.CursorWrapper.fetchone", lambda self: ("SQL_ASCII",),
                        raising=False)

    assert [e.id for e in database_is_utf8(None, databases=["default"])] == ["flowguard.E001"]
