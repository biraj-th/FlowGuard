from django.apps import AppConfig


class WorkflowsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "workflows"

    def ready(self):
        # Registers the "locked workflow" guards (Week 4). Imported here, not
        # at module level, because signal handlers need the app registry.
        from . import signals  # noqa: F401
