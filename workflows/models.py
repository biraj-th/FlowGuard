"""
Workflow engine data model (Week 3).

A workflow is a finite state machine stored as rows, not code:

    Workflow --< State
       |          ^   ^
       |          |   | from_state / to_state
       +--< Transition >--< Role (allowed_roles)
       |
       +--< Request (sits in exactly one State at a time)
               |
               +--< RequestHistory (one row per transition, Week 5)

What the DATABASE enforces (cannot be bypassed, even by the admin site or a
raw ORM call):
  * workflow names are unique
  * state names are unique within a workflow
  * at most one initial state per workflow (partial unique index)
  * a state cannot be both initial and final
  * no duplicate (from_state, name, to_state) transitions
  * states, workflows and users that requests point at cannot be deleted

What only VALIDATION enforces (model.clean(), the admin forms and
services.validate_definition()):
  * a transition's states belong to the transition's workflow
  * a request's current state belongs to the request's workflow
  * whole-graph rules: exactly one initial state, at least one final state,
    every state reachable, no dead ends, no exits from final states, every
    transition has at least one role, ambiguous transitions need conditions.
  A raw ORM call can still break these. Week 4's engine must not trust them
  blindly.
"""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Q

from accounts.models import Role

from .conditions import validate_condition

# RequestHistory copies state names, so both use this one limit.
STATE_NAME_MAX_LENGTH = 50

state_name_validator = RegexValidator(
    r"^[A-Z][A-Z0-9_]*$", "State name must be UPPER_SNAKE_CASE, e.g. PENDING_MANAGER."
)
transition_name_validator = RegexValidator(
    r"^[a-z][a-z0-9_]*$", "Transition name must be lower_snake_case, e.g. approve."
)


class Workflow(models.Model):
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name

    @property
    def initial_state(self):
        return self.states.filter(is_initial=True).first()


class State(models.Model):
    workflow = models.ForeignKey(Workflow, on_delete=models.CASCADE, related_name="states")
    name = models.CharField(max_length=STATE_NAME_MAX_LENGTH, validators=[state_name_validator])
    is_initial = models.BooleanField(default=False)
    is_final = models.BooleanField(default=False)

    class Meta:
        ordering = ["workflow", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["workflow", "name"], name="state_name_unique_per_workflow"
            ),
            models.UniqueConstraint(
                fields=["workflow"],
                condition=Q(is_initial=True),
                name="one_initial_state_per_workflow",
                violation_error_message="This workflow already has an initial state.",
            ),
            models.CheckConstraint(
                condition=~(Q(is_initial=True) & Q(is_final=True)),
                name="state_not_both_initial_and_final",
                violation_error_message="A state cannot be both initial and final.",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.workflow.name}: {self.name}" if self.workflow_id else self.name


class Transition(models.Model):
    workflow = models.ForeignKey(
        Workflow, on_delete=models.CASCADE, related_name="transitions"
    )
    name = models.CharField(max_length=50, validators=[transition_name_validator])
    from_state = models.ForeignKey(State, on_delete=models.CASCADE, related_name="outgoing")
    to_state = models.ForeignKey(State, on_delete=models.CASCADE, related_name="incoming")
    allowed_roles = models.ManyToManyField(Role, related_name="transitions", blank=True)
    condition = models.JSONField(
        null=True,
        blank=True,
        validators=[validate_condition],
        help_text='Optional rule, e.g. {"field": "amount", "op": ">", "value": 50000}.',
    )

    class Meta:
        ordering = ["workflow", "from_state_id", "name", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["from_state", "name", "to_state"],
                name="transition_unique_per_state_pair",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.from_state.name} --{self.name}--> {self.to_state.name}"

    def clean(self):
        super().clean()
        errors = {}
        if self.workflow_id:
            for field in ("from_state", "to_state"):
                state = getattr(self, field, None) if getattr(self, f"{field}_id") else None
                if state is not None and state.workflow_id != self.workflow_id:
                    errors[field] = f"State {state.name} belongs to a different workflow."
        if self.from_state_id and self.from_state.is_final:
            errors["from_state"] = "A final state cannot have outgoing transitions."
        if self.from_state_id and self.from_state_id == self.to_state_id:
            errors["to_state"] = "A transition must move to a different state."
        if errors:
            raise ValidationError(errors)


class Request(models.Model):
    """One instance of a workflow, e.g. alice's leave request.

    current_state must only ever change through the transition engine
    (Week 4). Nothing else, including the admin site, may write it.
    """

    workflow = models.ForeignKey(Workflow, on_delete=models.PROTECT, related_name="requests")
    current_state = models.ForeignKey(
        State, on_delete=models.PROTECT, related_name="requests"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="requests"
    )
    title = models.CharField(max_length=200)
    data = models.JSONField(default=dict, blank=True)
    amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
        validators=[MinValueValidator(0)],
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["workflow", "current_state"])]

    def __str__(self) -> str:
        return f"#{self.pk} {self.title}"

    def clean(self):
        super().clean()
        if (
            self.workflow_id
            and self.current_state_id
            and self.current_state.workflow_id != self.workflow_id
        ):
            raise ValidationError(
                {"current_state": "State belongs to a different workflow than the request."}
            )


class RequestHistory(models.Model):
    """One row per transition (FR12), written by perform_transition() in the
    same transaction as the state change. from_state/to_state are state NAMES,
    as the report lists them (no _id), so a row reads on its own. Every
    foreign key is PROTECT. Business history, not evidence: anyone with
    database access can edit it; tamper detection is Week 6's audit chain."""

    request = models.ForeignKey(Request, on_delete=models.PROTECT, related_name="history")
    transition = models.ForeignKey(Transition, on_delete=models.PROTECT, related_name="+")
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    from_state = models.CharField(max_length=STATE_NAME_MAX_LENGTH)
    to_state = models.CharField(max_length=STATE_NAME_MAX_LENGTH)
    comment = models.CharField(max_length=1000, blank=True)
    timestamp = models.DateTimeField(auto_now_add=True)

    class Meta:
        # id, not timestamp: transitions of one request are serialised by the
        # row lock, so id order IS the order they happened in. Clocks on two
        # app servers can disagree; the sequence cannot.
        ordering = ["id"]
        verbose_name_plural = "request history"

    def __str__(self) -> str:
        return f"#{self.request_id}: {self.from_state} --{self.transition.name}--> {self.to_state}"
