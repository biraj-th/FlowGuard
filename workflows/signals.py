"""
Workflow lock (Week 4): once any request uses a workflow, its states,
transitions and allowed roles are frozen, so requests in flight keep the rules
they started under. To change a process in use, copy it (admin action "Copy as
new workflow"), edit the copy, and deactivate the original.

Enforced in the admin (read-only inlines) and here, for every code path that
sends signals: save(), delete(), QuerySet.delete() and m2m add/remove/set/clear.
NOT covered: QuerySet.update() and raw SQL, which send no signals; only a
database trigger could stop those.

Week 9: a role that any transition allows cannot be deleted (guard_role_in_use).
"""

from django.db.models import ProtectedError
from django.db.models.signals import m2m_changed, pre_delete, pre_save
from django.dispatch import receiver

from accounts.models import Role

from .models import State, Transition
from .services import WorkflowLockedError, transitions_allowing, workflow_is_locked


def _guard(workflow_id, what: str) -> None:
    if workflow_id and workflow_is_locked(workflow_id):
        raise WorkflowLockedError(
            f"Cannot {what}: requests already use this workflow. Copy it as a new workflow instead."
        )


@receiver([pre_save, pre_delete], sender=State)
@receiver([pre_save, pre_delete], sender=Transition)
def guard_structure(sender, instance, signal, **kwargs):
    verb = "delete" if signal is pre_delete else "save"
    _guard(instance.workflow_id, f"{verb} {sender.__name__} {instance.name!r}")


@receiver(m2m_changed, sender=Transition.allowed_roles.through)
def guard_allowed_roles(sender, instance, action, reverse, pk_set, **kwargs):
    if not action.startswith("pre_"):
        return
    if reverse:  # role.transitions.add(...): instance is the Role
        transitions = Transition.objects.filter(pk__in=pk_set) if pk_set else instance.transitions.all()
        workflow_ids = set(transitions.values_list("workflow_id", flat=True))
    else:  # transition.allowed_roles.add(...): instance is the Transition
        workflow_ids = {instance.workflow_id}
    for workflow_id in workflow_ids:
        _guard(workflow_id, "change a transition's allowed roles")


@receiver(pre_delete, sender=Role)
def guard_role_in_use(sender, instance, **kwargs):
    """Deleting a role would silently remove it from every transition that
    allows it, and requests waiting on those transitions could never move
    again, not even after re-creating the role: the new row has a new id
    (week08 FIND-01). Refused like an on_delete=PROTECT foreign key, for
    delete() and QuerySet.delete(); the admin lists the transitions instead
    (accounts/admin.py). Raw SQL is refused by the database's foreign key."""
    if used := transitions_allowing([instance]):
        workflows = ", ".join(sorted({t.workflow.name for t in used}))
        raise ProtectedError(
            f"Cannot delete role {instance.name}: {len(used)} transition(s) in {workflows} allow it. "
            "Remove it from those transitions first (a workflow in use keeps its roles).",
            used,
        )
