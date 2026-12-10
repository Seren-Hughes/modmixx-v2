from django.contrib.admin.views.decorators import (
    staff_member_required,
)
from django.contrib.auth import get_user_model
from django.shortcuts import render

from accounts.models import Profile
from comments.models import Comment
from tracks.models import Track


# Same gate as the Django admin: staff only, so the dashboard never
# needs its own permission check to drift from the admin's.
@staff_member_required
def overview(request):
    """Show what needs attention: pending moderation and recent activity."""
    # Filtered counts, not loaded objects: the page only needs the
    # numbers, and pending rows stay in the database until staff
    # act on them in the admin.
    pending_track_count = Track.objects.filter(
        moderation_status="PENDING"
    ).count()
    pending_profile_count = Profile.objects.filter(
        moderation_status="PENDING"
    ).count()

    # The template reads each author through user__profile, so join
    # it here instead of querying once per row.
    recent_tracks = Track.objects.select_related(
        "user", "user__profile"
    ).order_by("-created_at")[:5]

    # Soft-deleted comments stay in the database to hold their place
    # in a thread, so they are not recent activity worth reviewing.
    recent_comments = (
        Comment.objects.filter(deleted=False)
        .select_related("user", "user__profile", "track")
        .order_by("-created_at")[:5]
    )

    context = {
        "pending_track_count": pending_track_count,
        "pending_profile_count": pending_profile_count,
        "total_track_count": Track.objects.count(),
        "total_user_count": get_user_model().objects.count(),
        "recent_tracks": recent_tracks,
        "recent_comments": recent_comments,
    }
    return render(request, "dashboard/overview.html", context)
