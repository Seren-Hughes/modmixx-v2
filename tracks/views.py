from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.files.storage import default_storage
from django.core.paginator import Paginator
from django.db.models import Count, Prefetch, Q
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.timesince import timesince
from django.views.decorators.http import require_GET

from comments.forms import CommentForm
from comments.models import Comment

from .forms import TrackUploadForm
from .models import Track


# Create your views here.
# One shared queryset for the page, the API and the upload-error page.
# If these drift apart, pending or rejected tracks can leak into the feed.
def _approved_feed_qs(feedback_wanted_only=False):
    """Approved tracks for the feed, newest first.

    The feedback filter lives here rather than in each caller so the
    server-rendered page and the API apply exactly the same narrowing
    on top of the approved-only rule.
    """
    qs = Track.objects.filter(moderation_status="APPROVED")
    if feedback_wanted_only:
        qs = qs.filter(feedback_wanted=True)
    return (
        qs.select_related("user", "user__profile")
        # Count in the database instead of prefetching comments the feed
        # never shows. Deleted comments are soft-deleted, so they must
        # stay out of the count or the page, API and track page disagree.
        .annotate(
            visible_comment_count=Count(
                "comments", filter=Q(comments__deleted=False)
            )
        )
        .order_by("-created_at")
    )


@login_required
def track_feed(request):
    """
    Server-render (SSR) the first page (5 newest tracks).
    Only show APPROVED tracks to maintain community standards.
    """
    feedback_wanted_only = request.GET.get("feedback_wanted") == "1"
    tracks_qs = _approved_feed_qs(
        feedback_wanted_only=feedback_wanted_only
    )

    # Paginate first page to match AJAX API
    paginator = Paginator(tracks_qs, 5)
    page_obj = paginator.get_page(1)  # Always get page 1 for server render

    upload_form = TrackUploadForm()
    # Check for ?share=1 in the URL
    show_upload_modal = request.GET.get("share") == "1"
    return render(
        request,
        "tracks/feed.html",
        {
            "tracks": page_obj,
            "upload_form": upload_form,
            "show_upload_modal": show_upload_modal,
            "feedback_wanted_only": feedback_wanted_only,
        },
    )


@login_required
def track_detail(request, slug):
    """
    Display individual track page with full details and comment functionality.

    This view provides comprehensive track information including audio
    playback, user comments, and interaction capabilities. Handles
    both GET requests for viewing and POST requests for comment submission
    with automated content moderation.

    Features:
        - Full track metadata display with audio player
        - Approved comments display in chronological order
        - Comment submission form with validation and toxicity detection
        - Perspective API integration for automated content moderation
        - User profile integration and track ownership verification
        - Social interaction elements (comments, user profiles)
        - Moderation-aware access (users can see own pending tracks)

    Content Moderation:
        - Integrates Google Perspective API for toxic language detection
        - Blocks comments with toxicity score above 0.7 threshold
        - Displays user-friendly error messages for flagged content
        - Graceful fallback if moderation API is unavailable
        - Maintains comment quality and community safety standards
        - AWS Rekognition image moderation status display

    Args:
        request (HttpRequest): The HTTP request object
        slug (str): Unique URL slug identifier for the track

    Returns:
        HttpResponse: Rendered track detail template with track data
        and comments

    Raises:
        Http404: If track with specified slug does not exist
        or user lacks access

    Template: tracks/track_detail.html
    Context:
        track: Track object with full metadata
        comments: QuerySet of approved Comment objects
        form: CommentForm for new comment submission with validation errors
    """
    # All users can see all tracks - moderation only affects image display
    track = get_object_or_404(
        Track.objects.select_related("user", "user__profile"), slug=slug
    )

    # The comment partial recurses into replies and reads each author's
    # profile, so load reply authors up front instead of querying per
    # reply. Built deepest level first because the partial recurses.
    # The main queryset also joins parent, because the template checks
    # comment.parent on every comment to find the top-level ones.
    # Deleted comments stay in the queryset: they render as a
    # placeholder so their replies keep their place in the thread.
    deep_replies = Comment.objects.select_related("user", "user__profile")
    mid_replies = Comment.objects.select_related(
        "user", "user__profile"
    ).prefetch_related(Prefetch("replies", queryset=deep_replies))
    replies = Comment.objects.select_related(
        "user", "user__profile"
    ).prefetch_related(Prefetch("replies", queryset=mid_replies))

    comments = (
        Comment.objects.filter(track=track)
        .select_related("user", "user__profile", "parent")
        .prefetch_related(Prefetch("replies", queryset=replies))
        .order_by("created_at")
    )

    # Only count non-deleted comments
    visible_comment_count = comments.filter(deleted=False).count()

    # Handle comment submission with content moderation
    if request.method == "POST":
        form = CommentForm(request.POST)
        if form.is_valid():
            # Save valid comment
            comment = form.save(commit=False)
            comment.user = request.user
            comment.track = track
            comment.save()
            messages.success(request, "Comment added successfully!")
            return redirect("track_detail", slug=track.slug)
        else:
            # Form is invalid (e.g., toxic content detected)
            # Fall through to re-render page with validation errors
            pass
    else:
        form = CommentForm()

    return render(
        request,
        "tracks/track_detail.html",
        {
            "track": track,
            "comments": comments,
            "visible_comment_count": visible_comment_count,
            "form": form,
        },
    )


@login_required
def track_upload(request):
    """
    Handle track upload with comprehensive form validation and security
    measures.

    This view processes track uploads through a modal form interface,
    implementing multiple layers of validation for security and data
    integrity. On validation errors, maintains modal state and provides
    detailed user feedback.

    Security Features:
        - XSS prevention through input validation
        - File type and size validation
        - MIME type verification
        - Filename sanitization
        - User authentication verification
        - AWS Rekognition image moderation with fail-open policy

    User Experience:
        - Modal state preservation on validation errors
        - Detailed error messaging for field-specific issues
        - Seamless integration with track feed interface
        - Automatic redirect to track detail on success
        - User notification for pending moderation status

    Args:
        request (HttpRequest): The HTTP request object with form data
        and files

    Returns:
        HttpResponse: Redirect to track detail on success,
        or rendered feed with errors

    Template: tracks/feed.html (on validation errors)
    Context (on errors):
        tracks: Latest tracks for feed display
        upload_form: Form instance with validation errors
        show_upload_modal: Boolean flag to keep modal open
    """
    if request.method == "POST":
        form = TrackUploadForm(request.POST, request.FILES)

        if form.is_valid():
            # Save track with user association
            track = form.save(commit=False)
            track.user = request.user
            track.save()

            # Check moderation status and provide appropriate feedback
            if track.moderation_status == "PENDING":
                messages.warning(
                    request,
                    f'Track "{track.title}" uploaded successfully! '
                    "Your artwork is pending moderation "
                    "and will be reviewed shortly.",
                )
            elif track.moderation_status == "REJECTED":
                messages.error(
                    request,
                    f'Track "{track.title}" was uploaded but the artwork '
                    "was flagged during moderation.",
                )
            else:
                messages.success(
                    request, f'Track "{track.title}" uploaded successfully!'
                )

            return redirect("track_detail", slug=track.slug)
        else:
            # Handle validation errors with user-friendly messaging
            error_messages = {
                "audio_file": "Please upload a valid audio file "
                "(MP3, WAV, FLAC, M4A, AAC, or OGG)",
                "track_image": "Please upload a valid image file "
                "(JPG, PNG, or WebP)",
                "title": "Please check your track title",
                "description": "Please check your track description",
            }

            # Provide detailed error feedback for each field
            for field, errors in form.errors.items():
                field_name = error_messages.get(
                    field, field.replace("_", " ").title()
                )
                for error in errors:
                    messages.error(request, f"{field_name}: {error}")

            # Render feed with modal state preserved for error correction
            # Use the approved feed here too, not every track in the database
            tracks = _approved_feed_qs()[:5]
            return render(
                request,
                "tracks/feed.html",
                {
                    "tracks": tracks,
                    "upload_form": form,
                    "show_upload_modal": True,
                },
            )

    # Redirect GET requests to main feed
    return redirect("track_feed")


@login_required
def track_edit(request, slug):
    """
    Handle track editing with file preservation and validation.

    This view allows track owners to modify their track metadata and
    optionally replace audio or image files. Implements ownership verification
    and preserves existing files when not replaced during editing.

    Features:
        - Track ownership verification for security
        - Optional file replacement (preserves existing when not uploaded)
        - Full form validation with security measures
        - Seamless user experience with pre-populated form data
        - Success messaging and proper redirects

    File Handling:
        - Preserves existing audio file if no new file uploaded
        - Preserves existing track image if no new image uploaded
        - Validates new files with same security measures as upload
        - Maintains file integrity throughout edit process

    Args:
        request (HttpRequest): The HTTP request object
        slug (str): Unique URL slug identifier for the track to edit

    Returns:
        HttpResponse: Rendered edit form on GET,
        redirect to track detail on success

    Raises:
        Http404: If track does not exist or user is not the owner

    Template: tracks/edit_track.html
    Context:
        form: TrackUploadForm instance with current track data
        track: Track object being edited
    """
    track = get_object_or_404(Track, slug=slug)

    # Verify track ownership for security
    if track.user != request.user:
        raise Http404("Track not found")

    if request.method == "POST":
        # Store references to old files before form processing
        old_audio_file = track.audio_file if track.audio_file else None
        old_image_file = track.track_image if track.track_image else None

        # Process edit form with existing track instance
        form = TrackUploadForm(request.POST, request.FILES, instance=track)

        if form.is_valid():
            # Save the updated track
            updated_track = form.save()

            # Delete old audio file if a new one was uploaded
            if "audio_file" in form.changed_data and old_audio_file:
                if old_audio_file != updated_track.audio_file:
                    old_audio_file.delete(save=False)

            # Delete old image file if a new one was uploaded
            if "track_image" in form.changed_data and old_image_file:
                if old_image_file != updated_track.track_image:
                    old_image_file.delete(save=False)

            messages.success(
                request, f'Track "{track.title}" updated successfully!'
            )
            return redirect("track_detail", slug=track.slug)
        else:
            # Handle validation errors during edit
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(
                        request, f"{field.replace('_', ' ').title()}: {error}"
                    )
    else:
        # Pre-populate form with existing track data
        form = TrackUploadForm(instance=track)

    return render(
        request, "tracks/edit_track.html", {"form": form, "track": track}
    )


@login_required
def track_delete(request, slug):
    """
    Handle track deletion with ownership verification and confirmation.

    This view provides secure track deletion functionality, requiring POST
    requests from confirmation modals and verifying track ownership before
    allowing deletion. Implements proper cleanup and user feedback.

    Security Features:
        - Track ownership verification
        - POST-only deletion (prevents CSRF and accidental deletion)
        - Proper error handling and user feedback
        - Secure redirect patterns

    User Experience:
        - Confirmation modal integration
        - Success messaging with deleted track title
        - Proper redirect to community feed
        - Graceful handling of invalid requests

    Args:
        request (HttpRequest): The HTTP request object
        slug (str): Unique URL slug identifier for the track to delete

    Returns:
        HttpResponse: Redirect to feed on successful deletion,
        track detail on invalid request

    Raises:
        Http404: If track does not exist or user is not the owner

    Security Notes:
        - Only accepts POST requests from confirmation forms
        - Verifies user ownership before allowing deletion
        - Prevents unauthorized access through proper error handling
    """
    track = get_object_or_404(Track, slug=slug, user=request.user)

    if request.method == "POST":
        username = track.user.profile.username
        track_title = track.title
        track.delete()

        messages.success(
            request, f'Track "{track_title}" has been deleted successfully.'
        )

        # Check redirect preference from hidden input
        redirect_to = request.POST.get("redirect_to", "feed")
        if redirect_to == "profile":
            return redirect("profile", username=username)
        else:
            return redirect("track_feed")

    # For GET requests, show confirmation page
    return render(
        request, "tracks/track_delete_confirm.html", {"track": track}
    )


# Members only, like the feed page. Anonymous users must not get
# audio URLs, and this endpoint only reads the feed so POST is refused.
@login_required
@require_GET
def track_feed_api(request):
    """
    JSON API endpoint for infinite scroll track feed pagination.

    Returns paginated track data with moderation-aware media URLs.
    Used by frontend JavaScript for seamless content loading.

    Args:
        request: HTTP request with optional 'page' parameter

    Returns:
        JsonResponse: Paginated tracks with metadata and navigation info
    """
    # Same approved-only feed as the page. The shared queryset already
    # annotates the visible comment count, so the API cannot drift from
    # what the page shows. The JSON key stays comment_count because
    # feed.js reads that name.
    feedback_wanted_only = request.GET.get("feedback_wanted") == "1"
    tracks_qs = _approved_feed_qs(
        feedback_wanted_only=feedback_wanted_only
    )

    # Paginate (5 items per page for infinite scroll)
    paginator = Paginator(tracks_qs, 5)
    page_number = request.GET.get("page", 1)
    page_obj = paginator.get_page(page_number)

    # Build JSON data for each track
    items = []
    for t in page_obj:
        items.append(
            {
                "id": t.id,
                "title": t.title,
                "slug": t.slug,
                "description": t.description or "",
                "audio_url": t.audio_file.url,
                "audio_mime_type": t.audio_mime_type,
                "image_url": (
                    t.track_image.url
                    if (t.track_image and t.moderation_status == "APPROVED")
                    else None
                ),
                "detail_url": reverse("track_detail", args=[t.slug]),
                "created_ago": timesince(t.created_at) + " ago",
                "feedback_wanted": bool(t.feedback_wanted),
                "comment_count": t.visible_comment_count,
                "duration": getattr(t, "duration", None),
                "duration_display": (
                    t.get_duration_display()
                    if hasattr(t, "get_duration_display") and t.duration
                    else None
                ),
                "profile": {
                    "username": t.user.profile.username,
                    "display_name": t.user.profile.display_name
                    or t.user.profile.username,
                    "url": reverse("profile", args=[t.user.profile.username]),
                    "avatar": (
                        t.user.profile.profile_picture.url
                        if (
                            t.user.profile.profile_picture
                            and t.user.profile.moderation_status == "APPROVED"
                        )
                        else None
                    ),
                },
            }
        )

    return JsonResponse(
        {
            "tracks": items,
            "has_next": page_obj.has_next(),
            "page": page_obj.number,
            "total_pages": paginator.num_pages,
        }
    )


@login_required
def track_audio_api(request, slug):
    """
    JSON endpoint providing track audio data for JavaScript audio players.

    Returns track metadata and secure audio URLs for client-side playback.
    Includes moderation-aware image URLs and user profile data.

    Args:
        request: HTTP request object
        slug: Track slug identifier

    Returns:
        JsonResponse: Track data optimized for audio player integration
    """
    track = get_object_or_404(
        Track.objects.select_related("user", "user__profile"), slug=slug
    )

    return JsonResponse(
        {
            "id": track.id,
            "title": track.title,
            "slug": track.slug,
            "audio_url": track.audio_file.url,
            "image_url": (
                track.track_image.url
                if (
                    track.track_image and track.moderation_status == "APPROVED"
                )
                else None
            ),
            "duration": track.duration,
            "artist": {
                "username": track.user.profile.username,
                "display_name": track.user.profile.display_name
                or track.user.profile.username,
                "profile_url": reverse(
                    "profile", args=[track.user.profile.username]
                ),
                "avatar": (
                    track.user.profile.profile_picture.url
                    if (
                        track.user.profile.profile_picture
                        and track.user.profile.moderation_status == "APPROVED"
                    )
                    else None
                ),
            },
        }
    )


# Same-origin audio for client-side decoding (the waveform in player.js).
# The stored file lives on S3, which sends no CORS headers, so a browser
# fetch() of the media URL fails before decodeAudioData ever runs -- the
# <audio> element plays it fine, but Web Audio analysis needs the bytes
# served from our own origin. This endpoint re-serves the track's own
# file through members-only Django; it never takes a path from the
# client, so storage credentials and other files stay unreachable here.
# Access mirrors the feed's rule with the owner's preview exception
# (as on the track page): non-owners only reach APPROVED tracks, while
# the owner can stream their own track at any moderation status.
@login_required
@require_GET
def track_audio_stream(request, slug):
    """Stream a track's audio file from the default storage.

    Args:
        request: HTTP request object (logged-in member)
        slug: Track slug identifier

    Returns:
        FileResponse streaming the stored audio inline, or 404 when the
        track does not exist, is not approved for this viewer, or has
        no stored file.
    """
    track = get_object_or_404(
        Track.objects.filter(
            Q(moderation_status="APPROVED") | Q(user=request.user)
        ),
        slug=slug,
    )
    if not track.audio_file:
        raise Http404("Track not found")
    try:
        audio = default_storage.open(track.audio_file.name, "rb")
    except (FileNotFoundError, OSError):
        raise Http404("Track not found") from None
    response = FileResponse(
        audio,
        content_type=track.audio_mime_type,
        as_attachment=False,
    )
    response["Content-Disposition"] = "inline"
    return response
