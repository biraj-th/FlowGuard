from functools import cached_property

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Prefetch
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import OpenApiResponse, extend_schema, inline_serializer
from rest_framework import mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from accounts.models import RoleName
from accounts.permissions import IsAdminRoleOrReadOnly

from . import services
from .filters import RequestFilter
from .models import Request, Transition, Workflow
from .permissions import can_create_request, visible_requests
from .serializers import (
    RequestCreateSerializer,
    RequestHistorySerializer,
    RequestSerializer,
    TransitionInputSerializer,
    WorkflowSerializer,
)


class WorkflowViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    viewsets.GenericViewSet,
):
    """
    GET  /api/workflows/       list workflows (non-admins see active ones only)
    GET  /api/workflows/{id}/  one workflow with its states and transitions
    POST /api/workflows/       create a whole workflow in one call (ADMIN role)

    There is deliberately no PUT/PATCH/DELETE (405). Editing the rules of a
    workflow that already has requests in flight changes those requests'
    rules mid-way; see the Week 3 review for why that needs versioning first.
    """

    serializer_class = WorkflowSerializer
    permission_classes = [IsAdminRoleOrReadOnly]
    queryset = Workflow.objects.none()  # names the model for the schema; get_queryset() is the real one

    def get_queryset(self):
        qs = Workflow.objects.prefetch_related(
            "states",
            Prefetch(
                "transitions",
                queryset=Transition.objects.select_related(
                    "from_state", "to_state"
                ).prefetch_related("allowed_roles"),
            ),
        )
        if not self.request.user.has_role(RoleName.ADMIN):
            qs = qs.filter(is_active=True)
        return qs

    def perform_create(self, serializer):
        serializer.save(actor=self.request.user)  # recorded in the audit entry


# A refused transition's body, for the documentation only (the view builds it).
REFUSED = OpenApiResponse(
    inline_serializer("TransitionError", {
        "detail": serializers.CharField(),
        "code": serializers.ChoiceField(sorted(c.code for c in services.TransitionError.__subclasses__())),
    }),
    "Refused; nothing changed. `code` says why. A malformed body is also a 400, with errors per field.",
)


class RequestViewSet(
    mixins.ListModelMixin,
    mixins.RetrieveModelMixin,
    mixins.CreateModelMixin,
    viewsets.GenericViewSet,
):
    """
    GET  /api/requests/                   requests the caller may see, paginated, filtered
                                          by ?status=&workflow=&created_after=&created_before= (Week 10)
    POST /api/requests/                   create one; it starts in the initial state
    GET  /api/requests/{id}/              one request, with available_transitions
    POST /api/requests/{id}/transition/   {"transition": "approve", "comment": "..."}
    GET  /api/requests/{id}/history/      every transition it went through (Week 5)

    No PUT/PATCH/DELETE (405): state changes ONLY through /transition/, so no
    client can send {"current_state": "APPROVED"} past the state machine (4.5).
    Naming: `request` is always the HTTP request; a Request model instance is
    always `approval`.
    """

    serializer_class = RequestSerializer
    queryset = Request.objects.none()  # names the model for the schema; get_queryset() is the real one
    filter_backends = [DjangoFilterBackend]
    filterset_class = RequestFilter

    @cached_property
    def user_roles(self) -> set[str]:
        # One roles query per HTTP request, shared by every row (Week 2 review 9).
        return self.request.user.role_names()

    def get_queryset(self):
        return (
            visible_requests(self.request.user, self.user_roles)
            .select_related("workflow", "current_state", "created_by")
            .prefetch_related(
                "created_by__roles",  # escalation needs the creator's roles (Week 6)
                "history",  # who has already acted: nobody reviews a request twice (Week 10)
                Prefetch(
                    "current_state__outgoing",
                    queryset=Transition.objects.select_related("to_state").prefetch_related(
                        "allowed_roles"
                    ),
                )
            )
        )

    def filter_queryset(self, queryset):
        # The list's filters only. DRF would also apply them to get_object(),
        # so /api/requests/5/?status=APPROVED would be a 404 for a pending
        # request: "not found" must mean "not visible to you" (report 4.5).
        return super().filter_queryset(queryset) if self.action == "list" else queryset

    def get_serializer_context(self):
        return {**super().get_serializer_context(), "user_roles": self.user_roles}

    def _respond(self, approval, status_code=status.HTTP_200_OK):
        # Re-read through get_queryset() so available_transitions uses the prefetch.
        approval = self.get_queryset().get(pk=approval.pk)
        return Response(self.get_serializer(approval).data, status=status_code)

    @extend_schema(request=RequestCreateSerializer, responses={201: RequestSerializer})
    def create(self, request, *args, **kwargs):
        payload = RequestCreateSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        workflow = payload.validated_data["workflow"]
        if not can_create_request(request.user, workflow, self.user_roles):
            raise PermissionDenied(f"Your roles cannot start a {workflow.name!r} request.")
        try:
            approval = services.create_request(created_by=request.user, **payload.validated_data)
        except DjangoValidationError as exc:
            raise ValidationError({"detail": exc.messages}) from exc
        return self._respond(approval, status.HTTP_201_CREATED)

    @extend_schema(
        request=TransitionInputSerializer,
        responses={200: RequestSerializer, 400: REFUSED, 403: REFUSED, 409: REFUSED},
    )
    @action(detail=True, methods=["post"])
    def transition(self, request, pk=None):
        approval = self.get_object()  # 404 if the caller cannot see it
        payload = TransitionInputSerializer(data=request.data)
        payload.is_valid(raise_exception=True)
        data = payload.validated_data
        try:
            services.perform_transition(approval, data["transition"], request.user, comment=data["comment"])
        except services.TransitionError as exc:
            return Response({"detail": str(exc), "code": exc.code}, status=exc.status_code)
        return self._respond(approval)

    @extend_schema(responses=RequestHistorySerializer(many=True))
    @action(detail=True, methods=["get"], pagination_class=None, filter_backends=[])  # all rows, unfiltered
    def history(self, request, pk=None):
        approval = self.get_object()  # same visibility as the detail view (report 4.5)
        entries = approval.history.select_related("transition", "actor")
        return Response(RequestHistorySerializer(entries, many=True).data)
