from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/", include("accounts.urls")),
    path("api/", include("workflows.urls")),
    path("api/", include("audit.urls")),
    # Open to anyone, as report 4.5 says for /api/docs/; the page needs the schema.
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="docs"),
    # The site root opens the documentation until the demo client takes it over (report 7).
    path("", RedirectView.as_view(pattern_name="docs")),
]
