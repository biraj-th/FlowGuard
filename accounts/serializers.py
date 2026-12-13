from rest_framework import serializers

from .models import Team, User


class TeamSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = Team
        fields = ("id", "name")


class UserSummarySerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ("id", "username")


class MeSerializer(serializers.ModelSerializer):
    """Read-only profile of the logged-in user, returned by GET /api/me/."""

    team = TeamSummarySerializer(read_only=True)
    roles = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ("id", "username", "email", "first_name", "last_name", "team", "roles")
        read_only_fields = fields

    def get_roles(self, obj: User) -> list[str]:
        return sorted(obj.role_names())
