from rest_framework import serializers

from accounts.serializers import UserSummarySerializer

from .models import AuditEntry


class AuditEntrySerializer(serializers.ModelSerializer):
    actor = UserSummarySerializer(read_only=True)

    class Meta:
        model = AuditEntry
        fields = (
            "sequence", "timestamp", "actor", "action", "entity_type", "entity_id",
            "payload", "prev_hash", "hash",
        )
        read_only_fields = fields
