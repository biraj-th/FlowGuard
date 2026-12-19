"""
Audit entries for users, teams and roles (Week 7; FR8: "every creation of a key
record"). Closes Week 6 LATENT-01: granting a role, moving someone to another
team or creating a user now writes a chained entry, whichever way it happens:
the admin site, seed_demo, createsuperuser or the shell.

Signals rather than calls in the admin, because these records change from many
places. The models save inside a transaction (SavedInTransaction), so a change
and its entry are stored together or not at all (NFR4). As everywhere in
Django, QuerySet.update(), bulk_create() and raw SQL send no signals.

    user.created / team.created / role.created     the new record's fields
    user.changed / team.changed / role.changed     {"name", "changes": {field: [before, after]}}
    user.deleted / team.deleted / role.deleted     {"name", "affected_users"} (teams, roles)
    user.roles_added / user.roles_removed          {"name", "roles", "now"}; the same for
                                                   groups_* and user_permissions_*
"""

from django.db.models.signals import m2m_changed, post_save, pre_delete, pre_save

from audit.middleware import current_actor
from audit.services import plain, write_entry

from .models import Role, Team, User

# Fields whose changes are recorded.
TRACKED = {
    User: ("username", "team", "is_active", "is_staff", "is_superuser", "email", "password"),
    Team: ("name",),
    Role: ("name", "description"),
}
# Recorded only as "changed": an append-only log can never forget a value.
SECRET = {"email", "password"}
# Who loses their team or role when one is deleted.
AFFECTED_USERS = {Team: "members", Role: "users"}
# User's many-to-many fields (groups and user_permissions: Django admin
# powers), by their link table, which is the m2m_changed sender.
LINKED = ("roles", "groups", "user_permissions")
LINKS = {f.remote_field.through: f for f in map(User._meta.get_field, LINKED)}


def _snapshot(obj) -> dict:
    return {field: plain(getattr(obj, field)) for field in TRACKED[type(obj)]}


def _write(action: str, obj, payload: dict) -> None:
    write_entry(actor=current_actor(), action=f"{obj._meta.model_name}.{action}", entity=obj, payload=payload)


def _remember(sender, instance, raw, update_fields, **kwargs):
    """Before an update, keep the stored values to compare against afterwards.
    Saves of untracked fields only (last_login at every admin login) are skipped."""
    tracked = update_fields is None or not set(update_fields).isdisjoint(TRACKED[sender])
    stored = None
    if tracked and not raw and not instance._state.adding:
        stored = sender._default_manager.filter(pk=instance.pk).first()
    instance._audit_before = stored and _snapshot(stored)


def _record_save(sender, instance, created, raw, **kwargs):
    """raw is loaddata, where related rows may not exist yet: not recorded."""
    if created and not raw:
        _write("created", instance, {f: v for f, v in _snapshot(instance).items() if f not in SECRET})
    elif before := instance._audit_before:
        after = _snapshot(instance)
        changed = [f for f in after if before[f] != after[f]]
        changes = {f: "changed" if f in SECRET else [before[f], after[f]] for f in changed}
        if changes:
            _write("changed", instance, {"name": str(instance), "changes": changes})


def _record_delete(sender, instance, **kwargs):
    """Before the delete: afterwards the team's members or role's holders are gone."""
    payload = {"name": str(instance)}
    if sender in AFFECTED_USERS:
        users = getattr(instance, AFFECTED_USERS[sender]).values_list("username", flat=True)
        payload["affected_users"] = sorted(users)
    _write("deleted", instance, payload)


def _record_links(sender, instance, action, reverse, model, pk_set, **kwargs):
    """user.roles.add(role) and role.users.add(user) both grant a role, so both
    directions are recorded the same way: one entry per user."""
    field = LINKS[sender]
    # Before a removal, note what is really held: clear() names nothing, and
    # remove() may name roles the user never had.
    if action in ("pre_remove", "pre_clear"):
        manager = getattr(instance, field.remote_field.get_accessor_name() if reverse else field.name)
        held = manager.values_list("pk", flat=True)
        instance._audit_going = set(held if pk_set is None else held.filter(pk__in=pk_set))
        return
    if action in ("post_remove", "post_clear"):
        action, pk_set = "post_remove", instance._audit_going
    if action not in ("post_add", "post_remove") or not pk_set:
        return
    others = model._default_manager.filter(pk__in=pk_set)
    users, items = (others, [instance]) if reverse else ([instance], others)
    names = sorted(map(str, items))
    verb = "added" if action == "post_add" else "removed"
    for user in users:
        now = sorted(map(str, getattr(user, field.name).all()))
        _write(f"{field.name}_{verb}", user, {"name": str(user), field.name: names, "now": now})


for _model in TRACKED:
    pre_save.connect(_remember, sender=_model)
    post_save.connect(_record_save, sender=_model)
    pre_delete.connect(_record_delete, sender=_model)
for _link in LINKS:
    m2m_changed.connect(_record_links, sender=_link)
