from django.apps import AppConfig


class BlogConfig(AppConfig):
    """
    Configuration for the blog Django app.

    Holds the news and articles feed. Posts are written by staff
    in the Django admin; this app only serves the published pages.
    """

    default_auto_field = "django.db.models.BigAutoField"
    name = "blog"
