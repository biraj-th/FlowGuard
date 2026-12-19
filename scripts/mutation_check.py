"""
Mutation check (Week 8; Week 9 adds C*, R*; Week 10 adds F*, L*, O*; Week 11 K*; Week 12 E*): does the test suite notice
when a rule is broken?

Coverage only says a line RAN during the tests. This script breaks one rule at
a time (a "mutant": one small edit, such as letting managers reach every team),
runs the whole suite against that broken copy, and reports whether at least
one test failed. A mutant that leaves every test green is a rule nobody tests.

    python scripts/mutation_check.py            all mutants (about 2 minutes on 4 cores)
    python scripts/mutation_check.py P11 V3     only these

Each mutant runs in a throwaway copy of the project, so the real files are
never touched. Exit status 1 if any mutant survives or no longer applies (the
code it targets was changed: update its text below).

Every copy runs on SQLite (DATABASE=sqlite, an in-memory test database), so
the parallel copies never fight over one PostgreSQL test database. So the
PostgreSQL-only rules are not in this list, because their tests skip on
SQLite: the request row lock and the audit chain lock (checked by hand on
Week 8), the UTF-8 database check and the double-click race (Week 10, by hand).
"""

import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP = shutil.ignore_patterns(".venv", "venv", ".git", "__pycache__", ".pytest_cache", ".ruff_cache",
                              "htmlcov", "staticfiles", "db.sqlite3*", ".coverage")

# file -> [(id, the rule it breaks, text to replace (must occur exactly once), replacement)]
MUTANTS = {
    "workflows/permissions.py": [  # who sees and who acts (report 4.6; FR5c, FR6)
        ("P1", "everyone sees every request", "    if ALL in scopes:\n", "    if True:\n"),
        ("P2", "a teamless manager sees every teamless request",
         "if TEAM in scopes and user.team_id is not None:", "if TEAM in scopes:"),
        ("P3", "employees see their whole team",
         "if TEAM in scopes and user.team_id is not None:", "if user.team_id is not None:"),
        ("P4", "escalation applies to drafts too",
         "    if approval.current_state.is_initial:\n        return allowed\n", ""),
        ("P5", "no escalation: a manager's own request has no reviewer",
         "return {ESCALATE_TO.get(r, r) if r in owner else r for r in allowed}", "return set(allowed)"),
        ("P6", "anyone moves someone else's draft",
         'return None if own else "a draft is moved on by its creator only"', "return None"),
        ("P7", "self-review allowed",
         '    if own:\n        return "nobody can review their own request"\n', ""),
        ("P8", "engine: a teamless manager reaches teamless creators",
         "(TEAM in scopes and team is not None and approval.created_by.team_id",
         "(TEAM in scopes and approval.created_by.team_id"),
        ("P9", "engine: a manager reaches every team",
         "(TEAM in scopes and team is not None and approval.created_by.team_id == team)", "(TEAM in scopes)"),
        ("P10", "a role with no declared scope fails open",
         "ROLE_SCOPE.get(name, OWN)", "ROLE_SCOPE.get(name, ALL)"),
        ("F1", "one person may review two steps of a request",
         "    if any(row.actor_id == user.pk for row in approval.history.all()):", "    if False:"),
    ],
    "workflows/services.py": [  # what a transition does, and which ones may exist (report 4.3; NFR4)
        ("P11", "engine judges ALL the user's roles, not the acting ones",
         "refusal(user, request, acting)", "refusal(user, request, user_roles)"),
        ("T1", "engine follows a transition into another workflow",
         "t.workflow_id == request.workflow_id == t.to_state.workflow_id",
         "t.workflow_id == request.workflow_id"),
        ("T2", "role check never fires", "    if not acting:\n", "    if False:\n"),
        ("T3", "object check ignored", "    if reason := refusal(user, request, acting):", "    if False:"),
        ("T4", "a transition does not stamp updated_at",
         'update_fields=["current_state", "updated_at"]', 'update_fields=["current_state"]'),
        ("T5", "a transition is not one transaction",
         "@transaction.atomic\ndef perform_transition(", "def perform_transition("),
        ("T6", "audit records every role held, not the ones acted through",
         '"acting_roles": sorted(acting),', '"acting_roles": sorted(user.role_names()),'),
        ("T7", "two routes fit: the engine picks the first silently",
         "    if len(routes) > 1:", "    if False:"),
        ("T8", "an unknown action is reported as 'no condition matched'",
         "    if not candidates:\n", "    if False:\n"),
        ("C5", "a request may lack a field its routes read", "    if missing:\n", "    if False:\n"),
        ("C6", "twins may leave a value with no route, or two",
         "        elif all(c in valid for c in twins):", "        elif False:"),
        ("D2", "a state may be initial and final",
         '        if s.get("is_initial") and s.get("is_final"):', "        if False:"),
        ("D3", "a transition may loop to itself", "        if src == dst:", "        if False:"),
        ("D4", "duplicate transitions allowed", "        if key in seen:", "        if False:"),
    ],
    "workflows/conditions.py": [  # routing on conditions (Week 9; report 3.4, 4.3; FR7)
        ("C1", "every condition holds",
         "    return not condition_errors(condition) and _holds(", "    return True or ("),
        ("C2", "a claim AT the limit goes to finance",
         '"<": operator.lt, "<=": operator.le,', '"<": operator.lt, "<=": operator.lt,'),
        ("C3", "true counts as the number 1",
         "    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):",
         "    if not isinstance(value, (int, float, Decimal)):"),
        ("C4", "conditions compare with float noise",
         "(number, Decimal(str(expected)))", "(number, Decimal(expected))"),
        ("C7", "negative amounts count as values needing a route",
         'if field != "amount" or p >= 0}', "if True}"),
        ("C8", "a field may be compared with text and numbers", "if len(both) > 1", "if False"),
    ],
    "workflows/signals.py": [  # a role in use stays (Week 8 FIND-01)
        ("R1", "a role that transitions allow can be deleted",
         "    if used := transitions_allowing([instance]):", "    if used := []:"),
    ],
    "accounts/admin.py": [
        ("R2", "the admin offers to delete a role in use (then fails)",
         "return deleted, counts, perms, [*protected, *in_use]", "return deleted, counts, perms, protected"),
        ("F3", "the admin offers to rename a built-in role (then fails)",
         'return ("name",) if obj and obj.name in RoleName.ALL else ()', "return ()"),
    ],
    "accounts/models.py": [  # names that code gives meaning to (Week 10)
        ("F2", "a built-in role can be renamed",
         "            if stored in RoleName.ALL and stored != self.name:", "            if False:"),
    ],
    "accounts/management/commands/seed_demo.py": [
        ("F4", "the demo's finance manager is not a manager",
         '("fiona", "Finance", [RoleName.EMPLOYEE, RoleName.MANAGER, RoleName.FINANCE], False)',
         '("fiona", "Finance", [RoleName.EMPLOYEE, RoleName.FINANCE], False)'),
        ("E8", "seed_demo accepts a weak demo password", "            validate_password(password)\n",
         "            pass\n"),
    ],
    "workflows/filters.py": [  # FR11 (Week 10)
        ("L1", "status matches in any letter case",
         'field_name="current_state__name",', 'field_name="current_state__name", lookup_expr="iexact",'),
        ("L2", "dates in US order are accepted", 'input_formats=["%Y-%m-%d"],', ""),
        ("L3", "date bounds leave out the day named",
         'lookup_expr=f"date__{lookup}"', 'lookup_expr=f"date__{lookup[:2]}"'),
        ("L4", "workflow=1.5 answers for workflow 1",
         "    field_class = forms.IntegerField\n", "    pass\n"),
    ],
    "config/pagination.py": [
        ("L5", "any page size, so the whole table in one response", "    max_page_size = 100\n", ""),
    ],
    "config/settings.py": [
        ("L6", "lists are not paginated",
         '    "DEFAULT_PAGINATION_CLASS": "config.pagination.PageNumberPagination",\n', ""),
        ("O1", "the documentation needs a login (report 4.5: anyone)",
         '    "SERVE_INCLUDE_SCHEMA": False,',
         '    "SERVE_PERMISSIONS": ["rest_framework.permissions.IsAuthenticated"],\n'
         '    "SERVE_INCLUDE_SCHEMA": False,'),
        ("O2", "Swagger UI is loaded from a CDN", '    "SWAGGER_UI_DIST": "SIDECAR",\n', ""),
        ("O3", "a typo in DATABASE falls back to SQLite",
         '    raise ImproperlyConfigured(f"DATABASE must be postgresql or sqlite, not {DATABASE!r}.")',
         '    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}'),
        ("K1", "nothing serves /static/ under gunicorn (week10 FIND-01)",
         '    "whitenoise.middleware.WhiteNoiseMiddleware",\n', ""),
        ("K2", "static files are not compressed", "whitenoise.storage.CompressedStaticFilesStorage",
         "django.contrib.staticfiles.storage.StaticFilesStorage"),
        ("K3", "a short secret key is accepted with DEBUG off",
         "if not DEBUG and len(SECRET_KEY) < 50:", "if not DEBUG and not SECRET_KEY:"),
        ("K4", "the CSRF cookie travels over plain HTTP behind HTTPS",
         "SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = HTTPS", "SESSION_COOKIE_SECURE = HTTPS"),
        ("K5", "no HSTS header behind HTTPS",
         'int(os.environ.get("DJANGO_HSTS_SECONDS", "3600")) if HTTPS else 0', "0"),
        ("E9", "an empty LOGIN_THROTTLE_RATE stops the project",
         'os.environ.get("LOGIN_THROTTLE_RATE") or "10/min"', 'os.environ.get("LOGIN_THROTTLE_RATE", "10/min")'),
        ("K6", "a 500 under gunicorn leaves no trace in the logs",
         '"loggers": {"django": {"handlers": ["console"]', '"loggers": {"django.x": {"handlers": ["console"]'),
    ],
    "config/urls.py": [
        ("K7", "the site root is a 404", '    path("", demo_client, name="demo-client"),\n', ""),
    ],
    "config/views.py": [  # the demo client (Week 12)
        ("E1", "the page runs any inline script", "script-src {_hash(script)};", "script-src 'unsafe-inline';"),
        ("E2", "a CRLF checkout breaks the page's own script", 'html = CLIENT.read_text(encoding="utf-8")',
         "html = CLIENT.read_bytes().decode()"),
        ("E3", "the site root accepts POST", "@require_safe\n", ""),
        ("E4", "the page may talk to any site", "connect-src 'self';", "connect-src *;"),
    ],
    "frontend/index.html": [
        ("E5", "the page parses API text as HTML", 'td.textContent = text ?? "";', 'td.innerHTML = text ?? "";'),
        ("E6", "the page keeps tokens in storage",
         "Object.assign(session, { access: tokens.access, refresh: tokens.refresh });",
         'Object.assign(session, { access: tokens.access, refresh: tokens.refresh }); '
         'localStorage.setItem("refresh", tokens.refresh);'),
    ],
    ".dockerignore": [
        ("E7", "the image leaves the demo client out", "!frontend/index.html\n", ""),
    ],
    "docker-compose.yml": [
        ("K8", "the database is published on the host",
         "    restart: unless-stopped\n\n  web:", '    ports: ["5432:5432"]\n    restart: unless-stopped\n\n  web:'),
        ("K9", "the container takes DEBUG from .env", '      DJANGO_DEBUG: "False"\n', ""),
    ],
    "Dockerfile": [
        ("K10", "the server runs as root", "USER flowguard\n", ""),
        ("K11", "two gunicorn processes double the login attempts", '"--workers", "1"', '"--workers", "2"'),
    ],
    "docker/entrypoint.sh": [
        ("K12", "CRLF line endings (a Windows checkout)", "set -e\n", "set -e\r\n"),
    ],
    "workflows/serializers.py": [  # the action list offers exactly what the engine allows (report 5.4)
        # P13-P16 retired in Week 9: the action list has no rules of its own any more, it asks
        # services.choose_transition(), so the engine's mutants above break both at once.
        ("P12", "action list offers every action leaving the state",
         "if services.may_take(obj, name, user, roles, outgoing)", "if True"),
    ],
    "audit/services.py": [  # tamper detection (report 4.4; FR10)
        ("V1", "verification allows gaps",
         "    if entry.sequence != sequence + 1:", "    if entry.sequence <= sequence:"),
        ("V2", "link check skipped", "    if entry.prev_hash != prev_hash:", "    if False:"),
        ("V3", "verification trusts stored hashes",
         "    if entry_hash(entry) != entry.hash:", "    if False:"),
        ("V4", "verification walks in insertion order",
         'AuditEntry.objects.order_by("sequence")', 'AuditEntry.objects.order_by("id")'),
        ("V5", "payload not hashed", "entry.entity_id, entry.payload,\n", "entry.entity_id,\n"),
        ("V6", "last hash not reported (nothing to anchor)",
         '"last_hash": prev_hash}', '"last_hash": GENESIS_HASH}'),
    ],
    "accounts/permissions.py": [  # routes, here and in the views (NFR2, NFR3; report 4.5)
        ("A1", "ADMIN-only routes let any user in",
         "user.is_authenticated and user.has_role(RoleName.ADMIN))", "user.is_authenticated)"),
    ],
    "workflows/views.py": [
        ("A2", "history ignores visibility",
         "        approval = self.get_object()  # same visibility",
         "        approval = self.get_queryset().model.objects.get(pk=pk)  #"),
        ("A3", "transition ignores visibility",
         "        approval = self.get_object()  # 404 if the caller",
         "        approval = self.get_queryset().model.objects.get(pk=pk)  #"),
        ("A5", "any role starts any workflow",
         "        if not can_create_request(request.user, workflow, self.user_roles):", "        if False:"),
        ("A6", "non-admins see inactive workflows",
         "        if not self.request.user.has_role(RoleName.ADMIN):", "        if False:"),
        ("A7", "an unusable workflow makes request creation a 500",
         "        except DjangoValidationError as exc:\n            raise ValidationError(",
         "        except ZeroDivisionError as exc:\n            raise ValidationError("),
        ("A9", "PUT/PATCH offered on requests",
         "class RequestViewSet(\n", "class RequestViewSet(\n    mixins.UpdateModelMixin,\n"),
        ("L7", "the request list ignores its filters",
         "    filter_backends = [DjangoFilterBackend]\n", ""),
        ("L9", "a stray ?status= on a detail URL turns it into a 404",
         'return super().filter_queryset(queryset) if self.action == "list" else queryset',
         "return super().filter_queryset(queryset)"),
        ("L8", "the action list costs a query per request (history not prefetched)",
         '                "history",  # who has already acted', "                # who has already acted"),
        ("O4", "refused transitions are undocumented",
         "responses={200: RequestSerializer, 400: REFUSED, 403: REFUSED, 409: REFUSED},",
         "responses={200: RequestSerializer},"),
        ("O5", "history documented as paginated and filterable",
         'methods=["get"], pagination_class=None, filter_backends=[])', 'methods=["get"])'),
        ("O6", "the schema cannot see the request model",
         "    queryset = Request.objects.none()  # names the model", "    # names the model"),
    ],
    "audit/views.py": [
        ("A4", "verify open to anyone",
         "    @action(detail=False)", "    @action(detail=False, permission_classes=[])"),
        ("A8", "a new route ships with no access rule",
         "    @action(detail=False)\n    def verify(",
         "    @action(detail=False, permission_classes=[])\n    def anchor(self, request):\n"
         "        return Response(verify_chain())\n\n    @action(detail=False)\n    def verify("),
    ],
    "workflows/models.py": [  # the admin site's own checks on a transition
        ("M1", "admin: a final state may have exits",
         "        if self.from_state_id and self.from_state.is_final:", "        if False:"),
        ("M2", "admin: a transition may loop to itself",
         "        if self.from_state_id and self.from_state_id == self.to_state_id:", "        if False:"),
    ],
}


def run(mutant) -> tuple[str, str]:
    mid, rel, _, old, new = mutant
    with tempfile.TemporaryDirectory(prefix=f"mutant_{mid}_") as tmp:
        copy = Path(tmp) / "project"
        shutil.copytree(ROOT, copy, ignore=SKIP)
        target = copy / rel
        text = target.read_text(encoding="utf-8")
        if text.count(old) != 1:
            return "STALE", f"its text occurs {text.count(old)} times in {rel}"
        target.write_text(text.replace(old, new), encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k != "LOGIN_THROTTLE_RATE"} | {"DATABASE": "sqlite"}
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-o", "addopts="],
            cwd=copy, env=env, capture_output=True, text=True,
        )
    verdict = {0: "SURVIVED", 1: "CAUGHT"}.get(result.returncode, "ERROR")  # 1: some test failed
    return verdict, (result.stdout.strip().splitlines() or ["(no output)"])[-1]


def main(wanted: list[str]) -> int:
    every = [(mid, rel, rule, old, new) for rel, group in MUTANTS.items() for mid, rule, old, new in group]
    ids = [m[0] for m in every]
    if duplicates := {i for i in ids if ids.count(i) > 1}:  # an id must name one mutant (week11_bugs)
        print(f"Duplicate mutant id(s): {', '.join(sorted(duplicates))}")
        return 2
    if unknown := set(wanted) - {m[0] for m in every}:
        print(f"Unknown mutant id(s): {', '.join(sorted(unknown))}")
        return 2
    chosen = [m for m in every if not wanted or m[0] in wanted]
    with ThreadPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
        results = list(pool.map(run, chosen))
    for (mid, _, rule, *_), (verdict, summary) in zip(chosen, results, strict=True):
        print(f"{verdict:8} {mid:4} {rule[:55]:55} {summary}")
    caught = sum(verdict == "CAUGHT" for verdict, _ in results)
    print(f"\n{caught} of {len(chosen)} mutants caught.")
    return 0 if caught == len(chosen) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
