from django.apps import AppConfig


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "core"
    verbose_name = "شؤون أعضاء هيئة التدريس"

    def ready(self):
        from . import audit, sync  # noqa: F401
