from django.contrib import admin

from .models import Block, MessageReport


@admin.register(MessageReport)
class MessageReportAdmin(admin.ModelAdmin):
    """The moderation queue for message reports.

    This is the only place reports are listed, so who reported a
    message never shows anywhere public.
    """

    list_display = ["message", "reporter", "status", "created_at"]
    list_filter = ["status", "created_at"]
    search_fields = ["message__body", "reporter__email", "reason"]
    readonly_fields = ["message", "reporter", "reason", "created_at"]
    ordering = ["-created_at"]
    actions = ["mark_reviewed"]

    @admin.action(description="Mark selected reports as reviewed")
    def mark_reviewed(self, request, queryset):
        updated = queryset.exclude(status="reviewed").update(
            status="reviewed"
        )
        self.message_user(
            request, f"Marked {updated} report(s) as reviewed."
        )


@admin.register(Block)
class BlockAdmin(admin.ModelAdmin):
    """Blocks are listed for support and moderation context.

    Read-only: blocks are created and removed by the users involved,
    from their profiles and threads, not from the admin.
    """

    list_display = ["blocker", "blocked", "created_at"]
    list_filter = ["created_at"]
    search_fields = ["blocker__email", "blocked__email"]
    readonly_fields = ["blocker", "blocked", "created_at"]
    ordering = ["-created_at"]

    def has_add_permission(self, request):
        return False
