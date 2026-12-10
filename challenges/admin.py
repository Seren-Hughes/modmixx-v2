from django.contrib import admin

from .models import MonthlyChallenge


# Register your models here.
@admin.register(MonthlyChallenge)
class MonthlyChallengeAdmin(admin.ModelAdmin):
    """
    Admin interface for MonthlyChallenge.

    Challenges are created by admins ahead of their start date, so
    the list is ordered by start date to show what is coming up.
    """

    list_display = ("title", "start_date", "end_date", "created_at")
    list_filter = ("start_date", "end_date", "created_at")
    search_fields = ("title", "description", "rules")
    ordering = ("-start_date",)
    readonly_fields = ("created_at", "updated_at")
