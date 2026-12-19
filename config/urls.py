from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from .views import demo_client

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("accounts.urls")),
    path("api/", include("workflows.urls")),
    path("api/", include("audit.urls")),
    # Open to anyone, as report 4.5 says for /api/docs/; the page needs the schema.
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="docs"),
    # The demo client (report 7: "the demo client at the site root"), Week 12.
    path("", demo_client, name="demo-client"),
]
