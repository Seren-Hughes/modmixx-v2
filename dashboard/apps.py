from django.apps import AppConfig


class DashboardConfig(AppConfig):
    """
    Configuration for the dashboard app.

    Staff-only overview pages. The dashboard has no models of its
    own; model editing stays in the Django admin.
    """

    default_auto_field = "django.db.models.BigAutoField"
    name = "dashboard"
