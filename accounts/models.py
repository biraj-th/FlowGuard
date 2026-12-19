"""
Identity models: Team, Role and the custom User.

Design notes (see docs/week02_walkthrough.md for the full reasoning):

* The custom User exists before the first migration. Swapping the user model
  after tables exist is one of the most painful migrations in Django.
* Role is its own model, not a Django Group. Transitions (Week 3) will point at
  roles directly through Transition.allowed_roles.
* Role.name is a validated code (e.g. "MANAGER"), NOT a hard-coded choices
  list. A choices list would force a code change and a migration every time a
  new workflow needs a new role, which contradicts NFR6 ("adding a new
  workflow requires no code change"). The four built-in roles live in
  RoleName as constants for code and seed data.
* Deleting a Team sets User.team to NULL instead of deleting users, so
  approval history survives re-organisations.
* Changes to all three are audited (Week 7, accounts/signals.py).
* The four built-in roles cannot be renamed (Week 10): code gives them meaning
  by name (workflows/permissions.py ROLE_SCOPE and ESCALATE_TO, seed_demo).
"""

from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.core.validators import RegexValidator
from django.db import models, transaction


class RoleName:
    """Codes of the built-in roles. Use these instead of string literals."""

    EMPLOYEE = "EMPLOYEE"
    MANAGER = "MANAGER"
    FINANCE = "FINANCE"
    ADMIN = "ADMIN"

    ALL = (EMPLOYEE, MANAGER, FINANCE, ADMIN)


role_code_validator = RegexValidator(
    regex=r"^[A-Z][A-Z0-9_]*$",
    message="Role name must be UPPER_SNAKE_CASE, e.g. MANAGER or HR_PARTNER.",
)


class SavedInTransaction:
    """Mixin, listed FIRST in a model's bases: save() runs in a transaction, so
    the audit entry that its post_save signal writes (accounts/signals.py) is
    stored with the change or not at all (NFR4), also from createsuperuser,
    changepassword or the shell."""

    def save(self, *args, **kwargs):
        with transaction.atomic(using=kwargs.get("using"), savepoint=False):
            super().save(*args, **kwargs)


class Team(SavedInTransaction, models.Model):
    name = models.CharField(max_length=100, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Role(SavedInTransaction, models.Model):
    name = models.CharField(
        max_length=50,
        unique=True,
        validators=[role_code_validator],
        help_text="UPPER_SNAKE_CASE code, e.g. MANAGER. Referenced by workflow transitions.",
    )
    description = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name

    def save(self, *args, **kwargs):
        """Renaming MANAGER would keep its transitions (they follow the row)
        but drop its team scope and escalation, which are keyed by name, and
        strand requests (week09 LATENT-01). The admin shows the name read-only."""
        if self.pk is not None:
            stored = Role.objects.filter(pk=self.pk).values_list("name", flat=True).first()
            if stored in RoleName.ALL and stored != self.name:
                raise ValidationError({"name": f"{stored} is a built-in role; its name cannot change."})
        super().save(*args, **kwargs)


class User(SavedInTransaction, AbstractUser):
    """Django's user plus a team and a set of business roles.

    A user may hold several roles (e.g. MANAGER and FINANCE), which is why
    roles is many-to-many. A user belongs to at most one team.
    """

    team = models.ForeignKey(
        Team,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="members",
    )
    roles = models.ManyToManyField(Role, blank=True, related_name="users")

    def role_names(self) -> set[str]:
        """Names of this user's roles.

        Uses the prefetch cache when the caller did
        `.prefetch_related("roles")`, otherwise runs one query.
        """
        return {role.name for role in self.roles.all()}

    def has_role(self, *names: str) -> bool:
        """True if the user holds at least one of the given roles."""
        return not self.role_names().isdisjoint(names)
