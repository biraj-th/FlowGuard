"""
python manage.py seed_demo [--password PASSWORD]

Creates the built-in roles, demo teams, demo users and the built-in
workflows. Safe to run repeatedly: a second run creates nothing.

Week 2: roles, teams, users.
Week 3: the leave-approval workflow (workflows/definitions.py), created through
       workflows.services.create_workflow, the same code path the API uses.
Week 9: the expense-approval workflow, the same way (report 7: "both workflows").
Week 10: fiona manages the Finance team and holds FINANCE (report 3.1's "finance
       manager"), and grace is a second finance user, so every demo user's
       claim can be completed: nobody reviews their own request or a request
       twice, so finance staff need each other (week09 FIND-01).
       An existing workflow with the same name is left untouched, never
       overwritten, because requests may already depend on it.

Passwords are set only when a user is first created, so re-running the
command never resets a password someone changed. Team and roles ARE
re-synced on every run, so the demo users always match the table below.
"""

import os

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.models import Role, RoleName, Team, User
from workflows import services as workflow_services
from workflows.definitions import BUILT_IN as BUILT_IN_WORKFLOWS
from workflows.models import Workflow

ROLE_DESCRIPTIONS = {
    RoleName.EMPLOYEE: "Creates and submits requests",
    RoleName.MANAGER: "Approves or rejects requests from their own team",
    RoleName.FINANCE: "Approves high-value expense requests",
    RoleName.ADMIN: "Manages users, teams, roles, workflows and the audit trail",
}

TEAMS = ["Engineering", "Sales", "Finance"]

# username, team, roles, is_staff/superuser
DEMO_USERS = [
    ("admin", None, [RoleName.ADMIN], True),
    ("alice", "Engineering", [RoleName.EMPLOYEE], False),
    ("bob", "Engineering", [RoleName.EMPLOYEE, RoleName.MANAGER], False),
    ("carol", "Sales", [RoleName.EMPLOYEE], False),
    ("dave", "Sales", [RoleName.EMPLOYEE, RoleName.MANAGER], False),
    ("frank", "Finance", [RoleName.EMPLOYEE, RoleName.FINANCE], False),
    ("fiona", "Finance", [RoleName.EMPLOYEE, RoleName.MANAGER, RoleName.FINANCE], False),
    ("grace", "Finance", [RoleName.EMPLOYEE, RoleName.FINANCE], False),
]

DEV_DEFAULT_PASSWORD = "FlowGuard!2026"


class Command(BaseCommand):
    help = "Create demo roles, teams, users and workflows. Idempotent."

    def add_arguments(self, parser):
        parser.add_argument(
            "--password",
            help="Password for newly created demo users. "
            "Defaults to $DEMO_PASSWORD, or a fixed dev password when DEBUG is on.",
        )

    def _resolve_password(self, cli_value: str | None) -> str:
        password = cli_value or os.environ.get("DEMO_PASSWORD")
        if not password:
            if settings.DEBUG:
                return DEV_DEFAULT_PASSWORD
            raise CommandError(
                "Refusing to create demo users with a well-known password while "
                "DEBUG is off. Pass --password or set DEMO_PASSWORD."
            )
        # set_password() skips Django's password rules, and this one also
        # guards the admin superuser (week11_bugs latent 9).
        try:
            validate_password(password)
        except ValidationError as error:
            raise CommandError("The demo password is too weak: " + " ".join(error.messages)) from error
        return password

    @transaction.atomic
    def handle(self, *args, **options):
        password = self._resolve_password(options.get("password"))
        created = {"roles": 0, "teams": 0, "users": 0, "workflows": 0}

        roles = {}
        for name in RoleName.ALL:
            role, was_created = Role.objects.get_or_create(
                name=name, defaults={"description": ROLE_DESCRIPTIONS[name]}
            )
            roles[name] = role
            created["roles"] += was_created

        teams = {}
        for name in TEAMS:
            team, was_created = Team.objects.get_or_create(name=name)
            teams[name] = team
            created["teams"] += was_created

        for username, team_name, role_names, is_admin in DEMO_USERS:
            user = User.objects.filter(username=username).first()
            if user is None:  # saved once below: one user.created entry, not created + changed
                user = User(username=username, email=f"{username}@flowguard.local")
                user.set_password(password)
                created["users"] += 1
            user.team = teams[team_name] if team_name else None
            user.is_staff = is_admin
            user.is_superuser = is_admin
            user.save()
            user.roles.set([roles[r] for r in role_names])

        for definition in BUILT_IN_WORKFLOWS:
            existing = Workflow.objects.filter(name=definition["name"]).first()
            if existing is None:
                workflow_services.create_workflow(definition)
                created["workflows"] += 1
            else:
                problems = workflow_services.workflow_problems(existing)
                if problems:
                    self.stdout.write(self.style.WARNING(
                        f"Workflow {existing.name!r} exists but is not usable: "
                        + "; ".join(problems)
                    ))

        self.stdout.write(
            self.style.SUCCESS(
                "seed_demo: created {roles} roles, {teams} teams, {users} users, "
                "{workflows} workflows (existing rows left in place).".format(**created)
            )
        )
        if created["users"] and password == DEV_DEFAULT_PASSWORD:
            self.stdout.write(
                self.style.WARNING(
                    f"Demo users use the dev password '{DEV_DEFAULT_PASSWORD}'. "
                    "Never run this against a real deployment."
                )
            )
