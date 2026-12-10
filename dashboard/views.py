from django.contrib import messages
from django.contrib.admin.views.decorators import (
    staff_member_required,
)
from django.contrib.auth import get_user_model
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import Profile
from comments.models import Comment
from tracks.models import Track
from tracks.services.moderation import scan_image_bytes


# Same gate as the Django admin: staff only, so the dashboard never
# needs its own permission check to drift from the admin's.
@staff_member_required
def overview(request):
    """Show what needs attention: pending moderation and recent activity."""
    # Filtered counts, not loaded objects: the page only needs the
    # numbers, and pending rows stay in the database until staff
    # act on them.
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


# The queue groups tracks and profile pictures into separate sections
# instead of one mixed list: a track row is identified by its title
# while a profile row is identified by its owner, and profiles have
# no created_at to sort a combined list by. Tracks are newest first;
# profiles fall back to newest row first.
@staff_member_required
def moderation_queue(request):
    """List pending uploads so staff can act without the Django admin."""
    pending_tracks = (
        Track.objects.filter(moderation_status="PENDING")
        .select_related("user", "user__profile")
        .order_by("-created_at")
    )
    pending_profiles = (
        Profile.objects.filter(moderation_status="PENDING")
        .select_related("user")
        .order_by("-id")
    )
    context = {
        "pending_tracks": pending_tracks,
        "pending_profiles": pending_profiles,
    }
    return render(request, "dashboard/moderation_queue.html", context)


def _set_moderation_status(item, status):
    # Manual decisions stamp moderated_at the same way a rescan does,
    # so the audit trail does not depend on which screen staff used.
    # Labels stay as they are: no scan ran, so there is nothing new
    # to store.
    item.moderation_status = status
    item.moderated_at = timezone.now()
    item.save(update_fields=["moderation_status", "moderated_at"])


def _rescan_image(item, image_field):
    """Re-scan one image, mirroring the admin rescan actions.

    Allowed approves and stores the scan labels, blocked rejects,
    and a failed or broken scan goes back to PENDING with no labels
    so staff can try again. Returns False when there is no image to
    scan, matching the admin actions skipping those rows.
    """
    image = getattr(item, image_field)
    if not image:
        return False

    f = image.open("rb")
    try:
        try:
            allowed, labels, failed = scan_image_bytes(f.read())
        except Exception:
            item.moderation_status = "PENDING"
            item.moderation_labels = None
        else:
            if failed:
                item.moderation_status = "PENDING"
                item.moderation_labels = None
            else:
                item.moderation_status = "APPROVED" if allowed else "REJECTED"
                item.moderation_labels = labels
    finally:
        f.close()

    item.moderated_at = timezone.now()
    item.save(
        update_fields=[
            "moderation_status",
            "moderation_labels",
            "moderated_at",
        ]
    )
    return True


@staff_member_required
@require_POST
def moderation_action(request, item_type, item_id):
    """Apply an approve, reject or rescan action from the queue."""
    if item_type == "track":
        item = get_object_or_404(Track, pk=item_id)
        image_field = "track_image"
        label = f'track "{item.title}"'
    elif item_type == "profile":
        item = get_object_or_404(Profile, pk=item_id)
        image_field = "profile_picture"
        owner = item.display_name or item.username or item.user.email
        label = f"profile picture for {owner}"
    else:
        raise Http404("Unknown moderation item type")

    action = request.POST.get("action")
    if action == "approve":
        _set_moderation_status(item, "APPROVED")
        messages.success(request, f"Approved {label}.")
    elif action == "reject":
        _set_moderation_status(item, "REJECTED")
        messages.success(request, f"Rejected {label}.")
    elif action == "rescan":
        if _rescan_image(item, image_field):
            messages.success(
                request,
                f"Re-scanned {label}: "
                f"now {item.moderation_status.lower()}.",
            )
        else:
            messages.warning(request, f"No image to re-scan for {label}.")
    else:
        raise Http404("Unknown moderation action")

    return redirect("dashboard:moderation_queue")
