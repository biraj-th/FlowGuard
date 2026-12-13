from django.contrib import admin

from .models import AuditEntry


@admin.register(AuditEntry)
class AuditEntryAdmin(admin.ModelAdmin):
    """Read-only. Nobody edits the audit trail, including superusers."""

    list_display = ("sequence", "timestamp", "actor", "action", "entity_type", "entity_id", "short_hash")
    list_filter = ("action", "entity_type")
    list_select_related = ("actor",)

    @admin.display(description="Hash")
    def short_hash(self, obj):
        return obj.hash[:12]

    def has_add_permission(self, request, obj=None):
        return False

    has_change_permission = has_delete_permission = has_add_permission
