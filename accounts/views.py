from rest_framework import generics, permissions
from rest_framework.throttling import ScopedRateThrottle
from rest_framework_simplejwt.views import TokenObtainPairView

from .models import User
from .serializers import MeSerializer


class LoginView(TokenObtainPairView):
    """POST /api/auth/token/ -> {"access": ..., "refresh": ...}

    simplejwt's view already allows anonymous callers. The only change is a
    per-IP rate limit so the endpoint cannot be used for unlimited password
    guessing. Rate comes from settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"].
    """

    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "login"


class MeView(generics.RetrieveAPIView):
    """GET /api/me/ -> the caller's profile, team and roles."""

    serializer_class = MeSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_object(self) -> User:
        # Re-read with related data in 2 queries instead of 1 + N.
        return (
            User.objects.select_related("team")
            .prefetch_related("roles")
            .get(pk=self.request.user.pk)
        )
