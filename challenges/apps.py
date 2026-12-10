from django.apps import AppConfig


class ChallengesConfig(AppConfig):
    """
    Configuration for the challenges Django app.

    Holds monthly challenges that tracks can be submitted to. The
    challenge page and track linking live in later work; this app is
    the model those views build on.
    """

    default_auto_field = "django.db.models.BigAutoField"
    name = "challenges"
