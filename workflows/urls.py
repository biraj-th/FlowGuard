from rest_framework.routers import DefaultRouter

from .views import RequestViewSet, WorkflowViewSet

router = DefaultRouter(trailing_slash=True)
router.include_root_view = False
router.register("workflows", WorkflowViewSet, basename="workflow")
router.register("requests", RequestViewSet, basename="request")

urlpatterns = router.urls
