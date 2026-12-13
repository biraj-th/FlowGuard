"""Admin site registration (FR2: the admin creates teams and roles and
assigns users to them)."""

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin
from django.db.models import Count

from workflows.services import transitions_allowing

from .models import Role, RoleName, Team, User


@admin.register(Team)
class TeamAdmin(admin.ModelAdmin):
    list_display = ("name", "member_count", "created_at")
    search_fields = ("name",)

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_member_count=Count("members"))

    @admin.display(description="Members", ordering="_member_count")
    def member_count(self, obj):
        return obj._member_count


@admin.register(Role)
class RoleAdmin(admin.ModelAdmin):
    list_display = ("name", "description")
    search_fields = ("name",)

    def get_readonly_fields(self, request, obj=None):
        return ("name",) if obj and obj.name in RoleName.ALL else ()  # Role.save() refuses it anyway

    def get_deleted_objects(self, objs, request):
        """A role that a transition allows cannot be deleted (workflows/signals.py).
        Listing those transitions as protected makes Django show its "cannot
        delete" page, for one role or the bulk action, instead of a server error."""
        deleted, counts, perms, protected = super().get_deleted_objects(objs, request)
        in_use = [f"Transition: {t.workflow.name}: {t}" for t in transitions_allowing(objs)]
        return deleted, counts, perms, [*protected, *in_use]


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    # Add the FlowGuard fields to Django's stock user admin.
    fieldsets = DjangoUserAdmin.fieldsets + (
        ("FlowGuard", {"fields": ("team", "roles")}),
    )
    add_fieldsets = DjangoUserAdmin.add_fieldsets + (
        ("FlowGuard", {"fields": ("team", "roles")}),
    )
    list_display = ("username", "email", "team", "role_list", "is_active", "is_staff")
    list_filter = DjangoUserAdmin.list_filter + ("team", "roles")
    filter_horizontal = DjangoUserAdmin.filter_horizontal + ("roles",)
    list_select_related = ("team",)

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("roles")

    @admin.display(description="Roles")
    def role_list(self, obj):
        return ", ".join(sorted(obj.role_names())) or "-"
