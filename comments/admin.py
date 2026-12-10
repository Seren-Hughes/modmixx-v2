from django.contrib import admin
from .models import Comment


# Register your models here.
@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    """
    Admin interface for Comment model with moderation capabilities.

    Provides filtering and search functionality for comment management.
    Supports bulk moderation actions for content review workflow.
    """

    list_display = (
        "user",
        "track",
        "created_at",
        "is_approved",
        "needs_review",
    )
    list_filter = ("is_approved", "needs_review")
    # The user logs in by email; the username lives on their profile.
    search_fields = ("content", "user__email", "user__profile__username")
