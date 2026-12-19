"""
Serializers for /api/workflows/.

Input and output use the same JSON shape, so what you POST is what you GET
back. States and transitions refer to each other by NAME in the payload,
because on creation the states have no ids yet.

Two layers of checking, on purpose:
  * these serializers check TYPES and SHAPE (is it a list, is it a string);
  * services.validate_definition() checks the RULES (one initial state,
    reachable states, known roles, ...), so the admin site, seed_demo and the
    API all apply exactly the same rules.
"""

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from accounts.serializers import UserSummarySerializer

from . import services
from .models import Request, RequestHistory, Workflow


class StateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=50)
    is_initial = serializers.BooleanField(default=False)
    is_final = serializers.BooleanField(default=False)


class TransitionSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=50)
    from_state = serializers.CharField(max_length=50)
    to_state = serializers.CharField(max_length=50)
    allowed_roles = serializers.ListField(child=serializers.CharField(max_length=50))
    condition = serializers.JSONField(required=False, allow_null=True, default=None)


class WorkflowSerializer(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(max_length=100)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    is_active = serializers.BooleanField(default=True)
    states = StateSerializer(many=True)
    transitions = TransitionSerializer(many=True)

    def validate(self, attrs):
        if Workflow.objects.filter(name=attrs["name"]).exists():
            raise serializers.ValidationError(
                {"name": [f"A workflow named {attrs['name']!r} already exists."]}
            )
        problems = services.validate_definition(attrs, services.known_roles())
        if problems:
            # One flat list of human-readable problems, all at once.
            raise serializers.ValidationError({"definition": problems})
        return attrs

    def create(self, validated_data) -> Workflow:
        actor = validated_data.pop("actor", None)  # from serializer.save(actor=...)
        try:
            return services.create_workflow(validated_data, actor)
        except DjangoValidationError as exc:
            # A Django ValidationError escaping a DRF view becomes a 500.
            # Convert it so the client gets a 400 with the reasons.
            raise serializers.ValidationError({"definition": exc.messages}) from exc

    def to_representation(self, workflow: Workflow) -> dict:
        prefetched = getattr(workflow, "_prefetched_objects_cache", {})
        if "states" in prefetched and "transitions" in prefetched:
            # Built from the prefetch cache: no extra queries per workflow.
            states = list(workflow.states.all())
            transitions = sorted(workflow.transitions.all(), key=lambda t: t.id)
            defn = {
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
        else:
            defn = services.definition_from_workflow(workflow)
        return {
            "id": workflow.id,
            "name": workflow.name,
            "description": workflow.description,
            "is_active": workflow.is_active,
            "states": defn["states"],
            "transitions": defn["transitions"],
        }


# ---------------------------------------------------------------------------
# Requests (Week 4)
# ---------------------------------------------------------------------------


class RequestCreateSerializer(serializers.ModelSerializer):
    """POST /api/requests/ body. Field limits come from the model; only ACTIVE
    workflows can be chosen, and `data` must be a JSON object."""

    workflow = serializers.PrimaryKeyRelatedField(queryset=Workflow.objects.filter(is_active=True))
    data = serializers.DictField(required=False, default=dict)

    class Meta:
        model = Request
        fields = ("workflow", "title", "data", "amount")


class TransitionInputSerializer(serializers.ModelSerializer):
    """POST /api/requests/{id}/transition/ body. The optional `comment` is
    stored on RequestHistory, so its limits come from that model."""

    transition = serializers.CharField(max_length=50)

    class Meta:
        model = RequestHistory
        fields = ("transition", "comment")
        extra_kwargs = {"comment": {"default": ""}}


class RequestSerializer(serializers.ModelSerializer):
    """A request plus the actions the CALLER may take now. Clients display
    available_transitions; only the server decides them."""

    workflow = serializers.SerializerMethodField()
    current_state = serializers.SlugRelatedField(slug_field="name", read_only=True)
    is_final = serializers.BooleanField(source="current_state.is_final", read_only=True)
    created_by = UserSummarySerializer(read_only=True)
    available_transitions = serializers.SerializerMethodField()

    class Meta:
        model = Request
        fields = (
            "id", "workflow", "title", "data", "amount", "current_state", "is_final",
            "created_by", "created_at", "updated_at", "available_transitions",
        )
        read_only_fields = fields

    def get_workflow(self, obj) -> dict:
        return {"id": obj.workflow_id, "name": obj.workflow.name}

    def get_available_transitions(self, obj) -> list[str]:
        # The engine's own decision (services.choose_transition), per action
        # name, on the prefetched transitions: no extra queries per row.
        # context["user_roles"] is required: a missing key must fail loudly,
        # not silently show nobody any actions.
        roles, user = self.context["user_roles"], self.context["request"].user
        outgoing = obj.current_state.outgoing.all()
        names = {t.name for t in outgoing}
        return sorted(name for name in names if services.may_take(obj, name, user, roles, outgoing))


class RequestHistorySerializer(serializers.ModelSerializer):
    """One row of GET /api/requests/{id}/history/ (FR12)."""

    transition = serializers.SlugRelatedField(slug_field="name", read_only=True)
    actor = UserSummarySerializer(read_only=True)

    class Meta:
        model = RequestHistory
        fields = ("id", "transition", "actor", "from_state", "to_state", "comment", "timestamp")
        read_only_fields = fields
