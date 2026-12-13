"""Day 6, step 1: users, teams and roles are audited (FR8; closes Day 5
LATENT-01). Every way they change through Django writes a chained entry, with
the person who did it when it happens in a web request."""

import pytest
from django.contrib.auth.models import Group, Permission
from django.core.management import call_command
from django.db import transaction
from django.test import Client

from accounts.models import Role, RoleName, Team, User
from audit.models import AuditEntry
from audit.services import canonical_json, verify_chain

from .conftest import PASSWORD

pytestmark = pytest.mark.django_db


def entries_since(before: int) -> list[tuple[str, str, dict]]:
    """(action, actor username or None, payload) of every entry after the first `before`."""
    return [
        (e.action, e.actor and e.actor.username, e.payload)
        for e in AuditEntry.objects.select_related("actor").filter(sequence__gt=before)
    ]


@pytest.fixture
def mark():
    """Number of entries so far; entries_since(mark) gives what a test added."""
    return AuditEntry.objects.count()


# --- Creation -------------------------------------------------------------------------


def test_creating_a_user_records_the_user_then_their_roles(roles, team, mark):
    user = User.objects.create_user("zoe", password="s3cret-Pass", email="zoe@example.com", team=team)
    user.roles.set([roles[RoleName.EMPLOYEE], roles[RoleName.MANAGER]])

    assert entries_since(mark) == [
        ("user.created", None, {"username": "zoe", "team": "Engineering", "is_active": True,
                                "is_staff": False, "is_superuser": False}),
        ("user.roles_added", None, {"name": "zoe", "roles": ["EMPLOYEE", "MANAGER"],
                                    "now": ["EMPLOYEE", "MANAGER"]}),
    ]


def test_email_and_password_never_enter_the_log(team, mark):
    user = User.objects.create_user("zoe", password="s3cret-Pass", email="zoe@example.com")
    user.email = "zoe@elsewhere.example"
    user.set_password("n3w-Pass")
    user.save()

    stored = canonical_json([e.payload for e in AuditEntry.objects.filter(sequence__gt=mark)])
    changes = {"email": "changed", "password": "changed"}
    assert entries_since(mark)[-1][2] == {"name": "zoe", "changes": changes}
    for secret in ("zoe@example.com", "zoe@elsewhere.example", "s3cret-Pass", "n3w-Pass", user.password):
        assert secret not in stored


def test_teams_and_roles_are_recorded_when_created_and_changed(mark):
    team = Team.objects.create(name="Legal")
    role = Role.objects.create(name="AUDITOR", description="Reads the trail")
    team.name = "Legal & Compliance"
    team.save()
    role.description = "Reads and verifies the trail"
    role.save()

    assert entries_since(mark) == [
        ("team.created", None, {"name": "Legal"}),
        ("role.created", None, {"name": "AUDITOR", "description": "Reads the trail"}),
        ("team.changed", None, {"name": "Legal & Compliance", "changes": {
            "name": ["Legal", "Legal & Compliance"]}}),
        ("role.changed", None, {"name": "AUDITOR", "changes": {
            "description": ["Reads the trail", "Reads and verifies the trail"]}}),
    ]


# --- Changes --------------------------------------------------------------------------


def test_moving_a_user_and_raising_their_powers_is_recorded(org, mark):
    org.bob.team = org.sales
    org.bob.is_staff = True
    org.bob.save()

    assert entries_since(mark) == [
        ("user.changed", None, {"name": "bob", "changes": {
            "team": ["Engineering", "Sales"], "is_staff": [False, True]}}),
    ]


def test_a_save_that_changes_nothing_writes_nothing(org, mark, django_assert_num_queries):
    org.bob.save()
    bob = User.objects.get(pk=org.bob.pk)  # as an admin sign-in loads it: team not fetched
    with django_assert_num_queries(1):  # last_login only: the UPDATE, nothing looked up, no entry
        bob.save(update_fields=["last_login"])

    assert entries_since(mark) == []


def test_signing_in_to_the_admin_writes_nothing(org, mark):
    """Django saves last_login at every admin sign-in."""
    assert Client().login(username="admin", password=PASSWORD)

    org.admin.refresh_from_db()
    assert org.admin.last_login is not None
    assert entries_since(mark) == []


# --- Role grants: both directions, add, remove, clear -----------------------------------


def test_a_role_granted_from_either_side_is_recorded_the_same_way(org, roles, mark):
    finance = roles[RoleName.FINANCE]
    org.alice.roles.add(finance)
    finance.users.add(org.carol)

    assert entries_since(mark) == [
        ("user.roles_added", None, {"name": "alice", "roles": ["FINANCE"], "now": ["EMPLOYEE", "FINANCE"]}),
        ("user.roles_added", None, {"name": "carol", "roles": ["FINANCE"], "now": ["EMPLOYEE", "FINANCE"]}),
    ]


def test_roles_removed_and_cleared_are_recorded(org, roles, mark):
    org.bob.roles.remove(roles[RoleName.MANAGER])
    org.frank.roles.clear()
    roles[RoleName.ADMIN].users.clear()

    assert entries_since(mark) == [
        ("user.roles_removed", None, {"name": "bob", "roles": ["MANAGER"], "now": ["EMPLOYEE"]}),
        ("user.roles_removed", None, {"name": "frank", "roles": ["EMPLOYEE", "FINANCE"], "now": []}),
        ("user.roles_removed", None, {"name": "admin", "roles": ["ADMIN"], "now": []}),
    ]


def test_removing_a_role_nobody_held_writes_nothing(org, roles, mark):
    org.alice.roles.remove(roles[RoleName.FINANCE])
    roles[RoleName.FINANCE].users.remove(org.carol)

    assert entries_since(mark) == []


def test_set_records_only_what_changed(org, roles, mark):
    org.bob.roles.set([roles[RoleName.EMPLOYEE], roles[RoleName.FINANCE]])  # MANAGER out, FINANCE in
    org.alice.roles.set([roles[RoleName.EMPLOYEE]])                          # no change

    assert [(action, payload["roles"]) for action, _, payload in entries_since(mark)] == [
        ("user.roles_removed", ["MANAGER"]),
        ("user.roles_added", ["FINANCE"]),
    ]


def test_django_admin_powers_are_recorded_too(org, mark):
    """Groups and permissions decide what a staff user may do in the admin site."""
    editors = Group.objects.create(name="User editors")
    org.bob.groups.add(editors)
    org.bob.user_permissions.add(Permission.objects.get(codename="change_user"))

    assert [(a, p.get("groups") or p.get("user_permissions")) for a, _, p in entries_since(mark)] == [
        ("user.groups_added", ["User editors"]),
        ("user.user_permissions_added", ["Accounts | user | Can change user"]),
    ]


# --- Deletion ---------------------------------------------------------------------------


def test_deleting_a_team_records_who_lost_it(org, mark):
    temp = Team.objects.create(name="Temp")
    for user in (org.carol, org.dave):
        user.team = temp
        user.save()
    mark = AuditEntry.objects.count()

    Team.objects.get(name="Temp").delete()

    org.carol.refresh_from_db()
    assert org.carol.team is None
    assert entries_since(mark) == [
        ("team.deleted", None, {"name": "Temp", "affected_users": ["carol", "dave"]}),
    ]


def test_deleting_a_role_records_who_held_it(org, mark):
    Role.objects.get(name=RoleName.FINANCE).delete()

    assert entries_since(mark) == [("role.deleted", None, {"name": "FINANCE", "affected_users": ["frank"]})]


def test_deleting_a_user_is_recorded(make_user, mark):
    make_user("temp").delete()

    assert entries_since(mark)[-1] == ("user.deleted", None, {"name": "temp"})


# --- Through the admin site: the signed-in admin is the actor ------------------------------


@pytest.fixture
def admin_client(org):
    client = Client()
    client.force_login(org.admin)
    return client


def test_admin_site_changes_record_the_admin(admin_client, org, roles, mark):
    response = admin_client.post(f"/admin/accounts/user/{org.bob.pk}/change/", {
        "username": "bob", "is_active": "on", "team": org.sales.pk,
        "roles": [roles[RoleName.EMPLOYEE].pk, roles[RoleName.FINANCE].pk],
        "date_joined_0": "2026-12-13", "date_joined_1": "09:00:00",
    })

    assert response.status_code == 302, response.context["adminform"].form.errors
    assert entries_since(mark) == [
        ("user.changed", "admin", {"name": "bob", "changes": {"team": ["Engineering", "Sales"]}}),
        ("user.roles_removed", "admin", {"name": "bob", "roles": ["MANAGER"], "now": ["EMPLOYEE"]}),
        ("user.roles_added", "admin", {"name": "bob", "roles": ["FINANCE"], "now": ["EMPLOYEE", "FINANCE"]}),
    ]


def test_admin_site_user_creation_and_password_change_record_the_admin(admin_client, org, roles, mark):
    created = admin_client.post("/admin/accounts/user/add/", {
        "username": "nina", "usable_password": "true",
        "password1": "Very-l0ng-pass", "password2": "Very-l0ng-pass",
        "team": org.eng.pk, "roles": [roles[RoleName.EMPLOYEE].pk],
    })
    nina = User.objects.get(username="nina")
    changed = admin_client.post(f"/admin/accounts/user/{nina.pk}/password/", {
        "usable_password": "true", "password1": "An0ther-l0ng-pass", "password2": "An0ther-l0ng-pass",
    })

    assert (created.status_code, changed.status_code) == (302, 302)
    assert [(action, actor) for action, actor, _ in entries_since(mark)] == [
        ("user.created", "admin"), ("user.roles_added", "admin"), ("user.changed", "admin"),
    ]
    assert entries_since(mark)[-1][2] == {"name": "nina", "changes": {"password": "changed"}}


# --- NFR4: a change and its entry are stored together or not at all ------------------------


def test_a_failed_audit_write_rolls_back_the_change(org, monkeypatch):
    monkeypatch.setattr("accounts.signals.write_entry", lambda **kw: 1 / 0)
    org.bob.is_superuser = True

    with pytest.raises(ZeroDivisionError), transaction.atomic():
        org.bob.save()

    org.bob.refresh_from_db()
    assert org.bob.is_superuser is False


@pytest.mark.django_db(transaction=True)
def test_changes_outside_any_transaction_are_still_atomic(monkeypatch):
    """createsuperuser, changepassword and the shell save without a
    transaction; SavedInTransaction opens one, so the entry can be written
    (write_entry refuses to run outside one) and a failure undoes the change."""
    User.objects.create_user("zoe")
    assert AuditEntry.objects.get().action == "user.created"

    monkeypatch.setattr("accounts.signals.write_entry", lambda **kw: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        User.objects.create_user("yan")
    assert not User.objects.filter(username="yan").exists()


# --- seed_demo, the chain, and the known gap -------------------------------------------


def test_seed_demo_is_audited_once_and_keeps_the_chain_intact(mark):
    call_command("seed_demo", password="Demo-pass-1", stdout=open("/dev/null", "w"))  # noqa: SIM115
    first_run = AuditEntry.objects.count()
    call_command("seed_demo", password="Demo-pass-1", stdout=open("/dev/null", "w"))  # noqa: SIM115

    actions = [action for action, _, _ in entries_since(mark)]
    users = {p["username"]: p for action, _, p in entries_since(mark) if action == "user.created"}
    assert actions.count("role.created") == len(RoleName.ALL)
    assert len(users) == User.objects.count() and users["alice"]["team"] == "Engineering"
    assert "user.changed" not in actions  # a new user is saved once, password and team included
    assert actions[-1] == "workflow.created"
    assert AuditEntry.objects.count() == first_run  # second run changed nothing
    assert verify_chain()["valid"]


@pytest.mark.parametrize(
    "move",
    [
        lambda org: User.objects.filter(pk=org.bob.pk).update(team=org.sales),
        lambda org: org.sales.members.add(org.bob),  # the reverse side of a foreign key uses update()
    ],
    ids=["queryset update", "team.members.add"],
)
def test_known_gap_bulk_updates_bypass_the_audit(org, mark, move):
    """Pinned on purpose: QuerySet.update() sends no signals, so these moves
    are NOT recorded. Same for bulk_create() and raw SQL. Nothing in the
    project or the admin site uses them on users (day06_walkthrough)."""
    move(org)

    org.bob.refresh_from_db()
    assert org.bob.team == org.sales
    assert entries_since(mark) == []
