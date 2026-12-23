from django.apps import AppConfig, apps
from django.db.models.signals import post_migrate


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.core"
    verbose_name = "Core security and shared services"

    def ready(self):
        from .supabase import protect_after_migrate

        # Django only sends post_migrate for apps with models, which core has none of.
        post_migrate.connect(
            protect_after_migrate, sender=apps.get_app_config("accounts"), dispatch_uid="protect_supabase_tables"
        )
