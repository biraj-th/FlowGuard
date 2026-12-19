"""
Who may see, create and act on requests (SDLC report 3.1, 4.5, 4.6; FR5c, FR6).

Each role reaches a SCOPE of other people's requests, from the report's
actors table (3.1):

    EMPLOYEE  own   nobody else's requests
    MANAGER   team  requests created by members of the manager's own team
    FINANCE   all   escalated requests from any team
    ADMIN     all   everything (manages workflows and the audit trail)

A role missing from ROLE_SCOPE reaches its holder's own requests only: a new
approver role fails closed, never open (deny by default, NFR2).

Acting on a request (FR5c) also depends on who created it:

* While a request is in its workflow's INITIAL state (a draft), it belongs to
  its creator. Only the creator moves it on (submit), whatever roles others
  hold. This matches creator_roles(): the roles on transitions leaving the
  initial state are the roles that START requests.
* Once it has left the initial state, the creator never acts on it again (no
  self-approval), and a reviewer needs a role whose scope reaches it.
* Each review step is a different person (Week 10, week09 FIND-02): whoever has
  already moved a request on cannot act on it again. Without this, a finance
  manager (MANAGER + FINANCE) would approve the same claim twice, as its
  manager and again as finance.

Each team has exactly one manager, so a manager's own request has nobody at
manager level to review it. Past the draft stage, a review step that allows
MANAGER goes to ADMIN instead when the creator holds MANAGER (ESCALATE_TO,
decided after Week 5). The no-self-review rule still applies to the ADMIN.

Scopes use the CURRENT teams of the caller and of the creator, not the teams
at the time the request was created.

The API hides what a user cannot see (404, report 4.6), so a manager from
another team never reaches the engine's 403. The engine checks anyway,
because the admin site, scripts and tests call it without HTTP.
"""

from django.db.models import Q, QuerySet

from accounts.models import Role, RoleName, User

from .models import Request, Workflow

OWN, TEAM, ALL = "own", "team", "all"

ROLE_SCOPE = {
    RoleName.EMPLOYEE: OWN,
    RoleName.MANAGER: TEAM,
    RoleName.FINANCE: ALL,
    RoleName.ADMIN: ALL,
}


# A creator holding the key role is reviewed by the value role instead.
ESCALATE_TO = {RoleName.MANAGER: RoleName.ADMIN}


def scopes_of(role_names: set[str]) -> set[str]:
    return {ROLE_SCOPE.get(name, OWN) for name in role_names}


def visible_requests(user: User, user_roles: set[str]) -> QuerySet:
    """Requests the user may see: own, plus own team's for managers, plus
    everything for finance and admin. Anything else is a 404, not a 403, so
    the API never confirms that a request id exists (report 4.6)."""
    scopes = scopes_of(user_roles)
    if ALL in scopes:
        return Request.objects.all()
    visible = Q(created_by=user)
    # A manager with NO team reaches no team. Without this guard the filter
    # would be created_by__team=None, i.e. every teamless user's requests.
    if TEAM in scopes and user.team_id is not None:
        visible |= Q(created_by__team_id=user.team_id)
    return Request.objects.filter(visible)


def effective_roles(approval: Request, allowed: set[str]) -> set[str]:
    """The roles that may perform a transition allowing `allowed` on THIS
    request. Past the draft stage, a role the creator holds is replaced by
    the role above it, so a manager's own leave goes to ADMIN."""
    if approval.current_state.is_initial:
        return allowed
    owner = approval.created_by.role_names()
    return {ESCALATE_TO.get(r, r) if r in owner else r for r in allowed}


def refusal(user: User, approval: Request, acting_roles: set[str]) -> str | None:
    """Object-level check (FR5c, FR6), run after the role check. None if
    `user` may act on `approval` through `acting_roles` (the roles they hold
    that the transition allows), otherwise the reason they may not. So bob
    (EMPLOYEE + MANAGER) approving is judged as a MANAGER only."""
    if not acting_roles:
        return "you hold none of the roles this action allows"
    own = approval.created_by_id == user.pk
    if approval.current_state.is_initial:
        return None if own else "a draft is moved on by its creator only"
    if own:
        return "nobody can review their own request"
    # Only the creator acts on a draft, so any other history row is a review.
    # Uses the view's prefetch of history; one query from the engine.
    if any(row.actor_id == user.pk for row in approval.history.all()):
        return "you already acted on an earlier step of this request"
    scopes = scopes_of(acting_roles)
    team = user.team_id
    if ALL in scopes or (TEAM in scopes and team is not None and approval.created_by.team_id == team):
        return None
    return "it is outside the reach of your role"


def creator_roles(workflow: Workflow) -> set[str]:
    """Roles that may START a request: those allowed on a transition leaving
    the initial state (leave approval: submit -> EMPLOYEE). Derived from data,
    so a workflow with different starters needs no code change (NFR6)."""
    return set(
        Role.objects.filter(
            transitions__workflow=workflow, transitions__from_state__is_initial=True
        ).values_list("name", flat=True)
    )


def can_create_request(user: User, workflow: Workflow, user_roles: set[str]) -> bool:
    return bool(user_roles & creator_roles(workflow))
