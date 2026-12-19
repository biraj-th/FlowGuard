"""
Workflow service layer (Week 3).

Business rules live here as plain functions so the API, the admin site,
seed_demo and the tests all go through the same code (SDLC report, 4.1).

    validate_definition(defn, role_names) -> list[str]
    create_workflow(defn)                  -> Workflow   (atomic)
    definition_from_workflow(workflow)     -> dict
    workflow_problems(workflow)            -> list[str]
    create_request(...)                    -> Request    (starts in the initial state, FR4)

    choose_transition(request, name, ...)  -> (Transition, acting roles)   (Week 9)
    perform_transition(request, name, user)  -> Request  (atomic)
    transitions_allowing(roles)              -> list[Transition]   (Week 9)

Week 4 adds perform_transition(); Week 5 adds the object-level check and
RequestHistory to it; Week 6 writes an audit entry for every workflow
created, request created and transition, in the same transaction as the
change itself (NFR4). Week 9 routes on conditions (conditions.py): of the
transitions with the asked name, the engine takes the one whose condition
the request meets, so "approve" can lead to different states (an expense
above the limit goes to finance).

A "definition" is a plain dict, the same shape the API accepts:

    {
      "name": "Leave approval",
      "description": "...",
      "is_active": true,
      "states": [{"name": "DRAFT", "is_initial": true}, ...],
      "transitions": [
        {"name": "submit", "from_state": "DRAFT", "to_state": "PENDING",
         "allowed_roles": ["EMPLOYEE"], "condition": null},
        ...
      ]
    }
"""

import json
import re
from collections import defaultdict, deque
from decimal import Decimal
from itertools import count

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from accounts.models import Role, User
from audit.services import sha256_json, write_entry

from .conditions import condition_errors, evaluate_condition, field_type_errors, input_errors, route_errors
from .models import (
    Request,
    RequestHistory,
    State,
    Transition,
    Workflow,
    state_name_validator,
    transition_name_validator,
)
from .permissions import effective_roles, refusal


class DefinitionError(ValidationError):
    """Raised when a workflow definition breaks one or more rules.
    `.messages` holds every problem found, not just the first."""


class RequestCreationError(ValidationError):
    pass


class WorkflowLockedError(ValidationError):
    """A workflow that requests already use cannot change (see signals.py)."""


def workflow_is_locked(workflow_id: int) -> bool:
    return Request.objects.filter(workflow_id=workflow_id).exists()


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def _regex_ok(validator, value) -> bool:
    try:
        validator(value)
        return True
    except ValidationError:
        return False


def validate_definition(defn: dict, role_names: set[str]) -> list[str]:
    """Check a whole workflow definition. Returns every problem found.

    Pure function: no database access, so it is cheap to unit-test.
    """
    errors: list[str] = []
    states = defn.get("states") or []
    transitions = defn.get("transitions") or []

    # --- states -----------------------------------------------------------
    if not states:
        return ["A workflow needs at least one state."]

    names = [s.get("name", "") for s in states]
    for i, name in enumerate(names):
        if not _regex_ok(state_name_validator, name):
            errors.append(f"states[{i}]: name {name!r} must be UPPER_SNAKE_CASE.")
    for name in sorted({n for n in names if names.count(n) > 1}):
        errors.append(f"State {name} is defined more than once.")

    initial = [s.get("name") for s in states if s.get("is_initial")]
    final = {s.get("name") for s in states if s.get("is_final")}
    if len(initial) != 1:
        errors.append(f"Exactly one state must be initial (found {len(initial)}).")
    if not final:
        errors.append("At least one state must be final.")
    for s in states:
        if s.get("is_initial") and s.get("is_final"):
            errors.append(f"State {s.get('name')} cannot be both initial and final.")

    state_set = set(names)

    # --- transitions ------------------------------------------------------
    seen = set()
    groups = defaultdict(list)  # (from_state, name) -> [their conditions]
    valid = []  # the conditions that passed condition_errors()
    outgoing = defaultdict(set)
    for i, t in enumerate(transitions):
        where = f"transitions[{i}] ({t.get('name', '?')})"
        tname, src, dst = t.get("name", ""), t.get("from_state"), t.get("to_state")

        if not _regex_ok(transition_name_validator, tname):
            errors.append(f"{where}: name {tname!r} must be lower_snake_case.")
        if src not in state_set:
            errors.append(f"{where}: from_state {src!r} is not a state of this workflow.")
        if dst not in state_set:
            errors.append(f"{where}: to_state {dst!r} is not a state of this workflow.")
        if src == dst:
            errors.append(f"{where}: from_state and to_state must differ.")
        if src in final:
            errors.append(f"{where}: final state {src} cannot have outgoing transitions.")

        roles = t.get("allowed_roles") or []
        if not roles:
            errors.append(f"{where}: needs at least one allowed role, or nobody can perform it.")
        unknown = sorted(set(roles) - role_names)
        if unknown:
            errors.append(f"{where}: unknown role(s) {', '.join(unknown)}.")

        condition = t.get("condition")
        problems = condition_errors(condition)
        errors += [f"{where}: {problem}" for problem in problems]
        if condition is not None and not problems:
            valid.append(condition)

        key = (src, tname, dst)
        if key in seen:
            errors.append(f"{where}: duplicate of an earlier transition {src} --{tname}--> {dst}.")
        seen.add(key)

        groups[(src, tname)].append(condition)
        if src in state_set and dst in state_set:
            outgoing[src].add(dst)

    # Same action name from the same state must be told apart by conditions,
    # otherwise the engine would have to guess which one applies; and every
    # value must fit exactly one of them (Week 9).
    errors += field_type_errors(valid)
    for (src, tname), twins in groups.items():
        if len(twins) < 2:
            continue
        if None in twins:
            errors.append(
                f"{len(twins)} transitions named {tname!r} leave {src}; "
                "each of them needs a condition, or the engine cannot choose."
            )
        elif all(c in valid for c in twins):
            errors += [f"Transitions named {tname!r} leaving {src}: {problem}; "
                       "every value needs exactly one route." for problem in route_errors(twins)]

    # --- graph shape --------------------------------------------------------
    if len(initial) == 1 and initial[0] in state_set:
        reachable, queue = {initial[0]}, deque([initial[0]])
        while queue:
            for nxt in outgoing[queue.popleft()]:
                if nxt not in reachable:
                    reachable.add(nxt)
                    queue.append(nxt)
        for name in names:
            if name not in reachable:
                errors.append(f"State {name} cannot be reached from the initial state.")

    for name in names:
        if name not in final and not outgoing[name]:
            errors.append(
                f"State {name} is not final but has no outgoing transitions; "
                "requests would get stuck there."
            )

    return errors


def known_roles() -> set[str]:
    return set(Role.objects.values_list("name", flat=True))


def transitions_allowing(roles) -> list[Transition]:
    """Transitions that any of `roles` may perform: those roles cannot be
    deleted while these exist (signals.py, Week 9)."""
    return list(
        Transition.objects.filter(allowed_roles__in=roles)
        .select_related("workflow", "from_state", "to_state")
        .order_by("workflow__name", "id")
        .distinct()
    )


# ---------------------------------------------------------------------------
# Workflows
# ---------------------------------------------------------------------------


@transaction.atomic
def create_workflow(defn: dict, actor: User | None = None) -> Workflow:
    """Validate a definition and create it in ONE transaction.

    Either the workflow, all its states, all its transitions and its audit
    entry are saved, or nothing is. `actor` is None for system actions
    (seed_demo).
    """
    errors = validate_definition(defn, known_roles())
    if Workflow.objects.filter(name=defn.get("name")).exists():
        errors.insert(0, f"A workflow named {defn.get('name')!r} already exists.")
    if errors:
        raise DefinitionError(errors)

    try:
        # Savepoint, so a lost race on the unique name leaves the outer
        # transaction usable and the caller gets a clean DefinitionError.
        with transaction.atomic():
            workflow = Workflow.objects.create(
                name=defn["name"],
                description=defn.get("description", ""),
                is_active=defn.get("is_active", True),
            )
    except IntegrityError as exc:
        # Two admins created the same name at the same moment; the
        # exists() check above cannot prevent that race, the unique index does.
        raise DefinitionError([f"A workflow named {defn.get('name')!r} already exists."]) from exc
    states = {
        s["name"]: State.objects.create(
            workflow=workflow,
            name=s["name"],
            is_initial=bool(s.get("is_initial")),
            is_final=bool(s.get("is_final")),
        )
        for s in defn["states"]
    }
    roles = {r.name: r for r in Role.objects.all()}
    for t in defn.get("transitions", []):
        transition = Transition.objects.create(
            workflow=workflow,
            name=t["name"],
            from_state=states[t["from_state"]],
            to_state=states[t["to_state"]],
            condition=t.get("condition"),
        )
        transition.allowed_roles.set([roles[r] for r in t["allowed_roles"]])
    write_entry(
        actor=actor, action="workflow.created", entity=workflow,
        payload=definition_from_workflow(workflow),
    )
    return workflow


def definition_from_workflow(workflow: Workflow) -> dict:
    """Turn stored rows back into a definition dict (used for validation of
    workflows edited through the admin site, and for the API response)."""
    states = list(workflow.states.all())
    transitions = (
        workflow.transitions.select_related("from_state", "to_state")
        .prefetch_related("allowed_roles")
        .order_by("id")
    )
    return {
        "name": workflow.name,
        "description": workflow.description,
        "is_active": workflow.is_active,
        "states": [
            {"name": s.name, "is_initial": s.is_initial, "is_final": s.is_final}
            for s in states
        ],
        "transitions": [
            {
                "name": t.name,
                "from_state": t.from_state.name,
                "to_state": t.to_state.name,
                "allowed_roles": sorted(r.name for r in t.allowed_roles.all()),
                "condition": t.condition,
            }
            for t in transitions
        ],
    }


def copy_workflow(workflow: Workflow, actor: User | None = None) -> Workflow:
    """Copy as a new, INACTIVE, editable "<name> vN" (first free N >= 2).
    This is how a locked workflow gets changed."""
    base = re.sub(r" v\d+$", "", workflow.name)
    n = next(n for n in count(2) if not Workflow.objects.filter(name=f"{base} v{n}").exists())
    return create_workflow(
        {**definition_from_workflow(workflow), "name": f"{base} v{n}", "is_active": False}, actor
    )


def workflow_problems(workflow: Workflow, defn: dict | None = None) -> list[str]:
    """Problems with a workflow as currently stored. Empty list = usable.
    Pass `defn` if the caller already built it, to save the queries."""
    problems = validate_definition(defn or definition_from_workflow(workflow), known_roles())
    # Rows written outside validation (raw ORM, shell) can point a transition
    # at another workflow's state. validate_definition cannot see that,
    # because it works on names, so check the foreign keys directly.
    crossed = workflow.transitions.exclude(from_state__workflow=workflow) | (
        workflow.transitions.exclude(to_state__workflow=workflow)
    )
    for t in crossed.select_related("from_state", "to_state"):
        problems.append(f"Transition {t.name} (id {t.pk}) uses a state from another workflow.")
    return problems


# ---------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------


@transaction.atomic
def create_request(
    *,
    workflow: Workflow,
    created_by: User,
    title: str,
    data: dict | None = None,
    amount: Decimal | None = None,
) -> Request:
    """Create a request in the workflow's initial state (FR4).

    WHO may create requests (role checks) is decided by the API in Week 4.
    This function only guarantees the request starts in a valid place.
    """
    if not workflow.is_active:
        raise RequestCreationError(f"Workflow {workflow.name!r} is not active.")
    defn = definition_from_workflow(workflow)
    problems = workflow_problems(workflow, defn)
    if problems:
        raise RequestCreationError(
            [f"Workflow {workflow.name!r} is not usable:"] + problems
        )
    request = Request(
        workflow=workflow,
        current_state=workflow.initial_state,
        created_by=created_by,
        title=title,
        data=data or {},
        amount=amount,
    )
    request.full_clean()
    # Data only, no code per workflow: the fields its conditions read (Week 9).
    missing = input_errors([t["condition"] for t in defn["transitions"]], request)
    if missing:
        raise RequestCreationError(missing)
    request.save()
    # The definition's fingerprint records the exact rules this request runs
    # under (workflows lock once used), even for one built in the admin site.
    write_entry(
        actor=created_by, action="request.created", entity=request,
        payload={
            "workflow_id": workflow.pk,
            "workflow": workflow.name,
            "workflow_definition_sha256": sha256_json(defn),
            "title": title,
            "amount": amount,
            "state": request.current_state.name,
        },
    )
    return request


# ---------------------------------------------------------------------------
# Transitions (Week 4)
# ---------------------------------------------------------------------------


class TransitionError(Exception):
    """Base class; the API turns `status_code` and `code` into the response."""

    status_code, code = 400, "transition_error"


class InvalidTransition(TransitionError):
    """No transition with that name leaves the current state."""

    code = "invalid_transition"


class RoleNotPermitted(TransitionError):
    """The transition exists, but the user holds none of its roles."""

    status_code, code = 403, "role_not_permitted"


class NotPermittedOnRequest(TransitionError):
    """The user holds an allowed role, but not for THIS request (FR5c, FR6):
    someone else's draft, their own submitted request, or out of scope."""

    status_code, code = 403, "not_permitted_on_request"


class NoConditionMatched(TransitionError):
    """Report 4.3: the action exists, but the request meets none of its conditions."""

    code = "no_condition_matched"


class AmbiguousTransition(TransitionError):
    """More than one route fits: rows written around validation."""

    status_code, code = 409, "workflow_misconfigured"


def choose_transition(
    request: Request, name: str, user: User, user_roles: set[str], outgoing
) -> tuple[Transition, set[str]]:
    """The transition that `name` takes `request` along when `user` asks, and
    the roles they act through; a TransitionError if there is none.
    `outgoing`: the transitions leaving the request's current state.

    perform_transition() and the action list (serializers.py) both decide
    here, so the API never offers an action the engine would refuse.

    Report 4.3's order, except that the ROUTE is chosen before the role
    check: the request's own data picks the route, and the user is judged on
    that route's roles alone. Otherwise, in a workflow where large amounts
    need a higher role, a manager approving a large amount would be told
    "no condition matched" (400) instead of "role not permitted" (403).
    """
    state = request.current_state
    # Both ends inside this request's workflow, so a corrupted row can never
    # move it into another workflow (Week 3 LATENT-02).
    candidates = [
        t for t in outgoing
        if t.name == name and t.workflow_id == request.workflow_id == t.to_state.workflow_id
    ]
    if not candidates:
        raise InvalidTransition(f"'{name}' is not a valid action from {state.name}.")

    routes = [t for t in candidates if evaluate_condition(t.condition, request)]
    if not routes:
        # sort_keys: PostgreSQL's jsonb does not keep the keys' order.
        rules = "; ".join(json.dumps(t.condition, sort_keys=True) for t in candidates)
        raise NoConditionMatched(f"'{name}' has no route for this request: it meets none of {rules}.")
    if len(routes) > 1:
        raise AmbiguousTransition(f"{len(routes)} '{name}' routes from {state.name} fit this request.")
    transition = routes[0]

    # Roles after escalation (a manager's own request -> ADMIN), then the
    # object-level check (FR5c, FR6): drafts are the creator's, nobody
    # reviews their own request, managers reach their own team only.
    allowed = effective_roles(request, {r.name for r in transition.allowed_roles.all()})
    acting = allowed & user_roles
    if not acting:
        raise RoleNotPermitted(f"'{name}' requires one of these roles: {', '.join(sorted(allowed))}.")
    if reason := refusal(user, request, acting):
        raise NotPermittedOnRequest(f"You cannot '{name}' this request: {reason}.")
    return transition, acting


def may_take(request: Request, name: str, user: User, user_roles: set[str], outgoing) -> bool:
    try:
        choose_transition(request, name, user, user_roles, outgoing)
    except TransitionError:
        return False
    return True


@transaction.atomic
def perform_transition(
    request: Request, transition_name: str, user: User, comment: str = ""
) -> Request:
    """Move `request` (the approval Request, not an HTTP request) along
    `transition_name` and record it in RequestHistory, in one transaction."""
    # Row lock: a second approver waits here, then sees the new state and
    # gets InvalidTransition below. (A no-op on SQLite; real on PostgreSQL.)
    # No select_related here: PostgreSQL re-checks a JOIN against the row the
    # first approver just changed, drops it, and .get() raises DoesNotExist
    # instead of the waiting approver seeing the new state (week04_bugs BUG-04).
    request = Request.objects.select_for_update().get(pk=request.pk)
    state = request.current_state
    outgoing = state.outgoing.select_related("to_state").prefetch_related("allowed_roles")
    transition, acting = choose_transition(request, transition_name, user, user.role_names(), outgoing)

    request.current_state = transition.to_state
    request.save(update_fields=["current_state", "updated_at"])
    history = RequestHistory.objects.create(
        request=request,
        transition=transition,
        actor=user,
        from_state=state.name,
        to_state=transition.to_state.name,
        comment=comment,
    )
    # Also records what history cannot prove later: the team and the roles
    # the actor acted through at this moment (week05 LATENT-03).
    write_entry(
        actor=user, action="request.transitioned", entity=request,
        payload={
            "transition": transition.name,
            "transition_id": transition.pk,
            "from_state": state.name,
            "to_state": transition.to_state.name,
            "comment": comment,
            "history_id": history.pk,
            "acting_roles": sorted(acting),
            "actor_team": user.team.name if user.team_id else None,
        },
    )
    return request
