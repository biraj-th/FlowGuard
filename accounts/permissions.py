"""Role-based DRF permission classes.

Decision recorded in Week 3 (Week 2 review, item 3): for the API, the ADMIN
*role* is the single source of truth for "is an administrator". Django's
is_staff / is_superuser only control access to the /admin/ site.
"""

from rest_framework.permissions import SAFE_METHODS, BasePermission

from .models import RoleName


class IsAdminRole(BasePermission):
    """Only ADMIN-role users, for reading and writing alike (audit trail, Week 6)."""

    message = "Only users with the ADMIN role can do this."

    def has_permission(self, request, view) -> bool:
        user = request.user
        return bool(user and user.is_authenticated and user.has_role(RoleName.ADMIN))


class IsAdminRoleOrReadOnly(IsAdminRole):
    """Any authenticated user may read; only ADMIN-role users may write."""

    message = "Only users with the ADMIN role can change this."

    def has_permission(self, request, view) -> bool:
        if request.method in SAFE_METHODS:
            return bool(request.user and request.user.is_authenticated)
        return super().has_permission(request, view)
