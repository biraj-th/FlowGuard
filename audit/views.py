from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from accounts.permissions import IsAdminRole

from .models import AuditEntry
from .serializers import AuditEntrySerializer
from .services import verify_chain


class AuditEntryViewSet(viewsets.ReadOnlyModelViewSet):
    """
    GET /api/audit/              every entry, in chain order (ADMIN role), paginated (Week 10)
    GET /api/audit/{sequence}/   one entry, by its place in the chain
    GET /api/audit/verify/       recompute the chain, report the first break (FR10)

    Read-only (NFR3, TC17): POST, PUT, PATCH and DELETE are 405.
    """

    queryset = AuditEntry.objects.select_related("actor")
    serializer_class = AuditEntrySerializer
    permission_classes = [IsAdminRole]
    lookup_field = "sequence"

    @extend_schema(responses=inline_serializer("ChainVerification", {
        "valid": serializers.BooleanField(),
        "checked": serializers.IntegerField(help_text="Entries found intact, from the first."),
        "last_hash": serializers.CharField(required=False, help_text="When valid: the hash to anchor."),
        "broken_at": serializers.IntegerField(required=False, help_text="When broken: the first bad entry."),
        "error": serializers.ChoiceField(
            ["sequence_gap", "prev_hash_mismatch", "hash_mismatch"], required=False
        ),
        "detail": serializers.CharField(required=False),
    }))
    @action(detail=False)
    def verify(self, request):
        """200 either way: a broken chain is a finding, not a failed request."""
        return Response(verify_chain())
