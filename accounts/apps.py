from django.apps import AppConfig


class AccountsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "accounts"

    def ready(self):
        from . import checks, signals  # noqa: F401  (registers the UTF-8 check, connects the audit handlers)
