from django.contrib import admin
from django.utils import timezone

from .models import Like, Report, Track
from .services.moderation import scan_image_bytes


# Register your models here.
@admin.register(Track)
class TrackAdmin(admin.ModelAdmin):
    """
    Admin interface for Track model with moderation capabilities.

    Provides track management and bulk moderation actions for
    community content review. Includes AWS Rekognition re-scanning
    functionality for manual content review workflow.

    Features:
        - List view with moderation status filtering
        - Search across track metadata and user information
        - Bulk re-scanning action for image moderation
        - Read-only moderation fields to preserve audit trail
    """

    list_display = ["title", "user", "created_at", "moderation_status"]
    list_filter = ["moderation_status", "created_at"]
    # The user logs in by email; the username lives on their profile.
    search_fields = [
        "title",
        "description",
        "user__email",
        "user__profile__username",
    ]
    readonly_fields = ["moderation_labels", "moderated_at"]
    ordering = ["-created_at"]
    actions = ["rescan_moderation"]

    @admin.action(description="Re-scan image moderation")
    def rescan_moderation(self, request, queryset):
        """
        Bulk action to re-scan track images using AWS Rekognition.
        Updates moderation status and labels for selected tracks.
        """
        updated = 0
        for track in queryset:
            if not track.track_image:
                continue

            f = track.track_image.open("rb")
            try:
                allowed, labels, failed = scan_image_bytes(f.read())
            except Exception:
                # Fail-open on admin action: mark pending
                track.moderation_status = "PENDING"
                track.moderation_labels = None
            else:
                if failed:
                    track.moderation_status = "PENDING"
                    track.moderation_labels = None
                else:
                    track.moderation_status = (
                        "APPROVED" if allowed else "REJECTED"
                    )
                    track.moderation_labels = labels
            finally:
                f.close()

            track.moderated_at = timezone.now()
            track.save(
                update_fields=[
                    "moderation_status",
                    "moderation_labels",
                    "moderated_at",
                ]
            )
            updated += 1

        self.message_user(request, f"Re-scanned {updated} track(s).")


@admin.register(Like)
class LikeAdmin(admin.ModelAdmin):
    """Likes are only ever created by the toggle on a track page."""

    list_display = ["user", "track", "created_at"]
    list_filter = ["created_at"]
    search_fields = ["user__email", "track__title"]
    readonly_fields = ["user", "track", "created_at"]
    ordering = ["-created_at"]

    def has_add_permission(self, request):
        return False


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    """The moderation queue for track reports.

    This is the only place reports are listed, so who reported a
    track never shows anywhere public.
    """

    list_display = ["track", "reporter", "reason", "status", "created_at"]
    list_filter = ["status", "created_at"]
    search_fields = ["track__title", "user__email", "reason"]
    readonly_fields = ["track", "user", "reason", "created_at"]
    ordering = ["-created_at"]
    actions = ["mark_reviewed"]

    def reporter(self, obj):
        return obj.user

    reporter.short_description = "Reporter"

    @admin.action(description="Mark selected reports as reviewed")
    def mark_reviewed(self, request, queryset):
        updated = queryset.exclude(status="reviewed").update(
            status="reviewed"
        )
        self.message_user(
            request, f"Marked {updated} report(s) as reviewed."
        )
