from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.core.files.storage import default_storage
from django.core.paginator import Paginator
from django.db.models import (
    BooleanField,
    Count,
    Exists,
    OuterRef,
    Prefetch,
    Q,
    Value,
)
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.timesince import timesince
from django.views.decorators.http import require_GET, require_POST

from accounts.models import Follow
from comments.forms import CommentForm
from comments.models import Comment

from .forms import TrackUploadForm
from .models import Like, Report, Track


# Create your views here.
# One shared queryset for the page, the API and the upload-error page.
# If these drift apart, pending or rejected tracks can leak into the feed.
def _approved_feed_qs(
    user=None, feedback_wanted_only=False, following_only=False
):
    """Approved tracks for the feed, newest first.

    The feedback and following filters live here rather than in each
    caller so the server-rendered page and the API apply exactly the
    same narrowing on top of the approved-only rule.

    ``user`` is the viewer, used only for the ``liked_by_me``
    annotation. Anonymous viewers (and callers with no user) always
    get False there.
    """
    # Exists, not a join plus a per-track query: the feed page would
    # otherwise ask "does this user like this track?" once per card.
    # As a subquery it rides along in the same annotated query, so
    # the page and the API both stay at a constant query count.
    if user is not None and user.is_authenticated:
        liked_by_me = Exists(
            Like.objects.filter(track_id=OuterRef("pk"), user=user)
        )
    else:
        liked_by_me = Value(False, output_field=BooleanField())

    qs = Track.objects.filter(moderation_status="APPROVED")
    if feedback_wanted_only:
        qs = qs.filter(feedback_wanted=True)
    # Guarded on is_authenticated like liked_by_me above: the feed
    # views are login_required, so an anonymous viewer never gets
    # here over HTTP, but a direct caller with AnonymousUser must
    # not have a Follow query built against them. Exists rather
    # than a join for the same reason as liked_by_me: it keeps one
    # row per track and the filter composes with feedback_wanted
    # without fanning the comment/like counts out.
    if following_only and user is not None and user.is_authenticated:
        qs = qs.filter(
            Exists(
                Follow.objects.filter(
                    follower=user, followee_id=OuterRef("user_id")
                )
            )
        )
    return (
        qs.select_related("user", "user__profile")
        # Count in the database instead of prefetching comments the feed
        # never shows. Deleted comments are soft-deleted, so they must
        # stay out of the count or the page, API and track page disagree.
        # distinct=True on both counts: joining comments and likes in
        # one annotation multiplies each count by the other relation
        # (3 comments x 2 likes would read as 6 and 6).
        .annotate(
            visible_comment_count=Count(
                "comments",
                filter=Q(comments__deleted=False),
                distinct=True,
            ),
            like_count=Count("likes", distinct=True),
            liked_by_me=liked_by_me,
        )
        .order_by("-created_at")
    )


def _is_ajax(request):
    return request.headers.get("X-Requested-With") == "XMLHttpRequest"


def _track_open_to_anonymous(track):
    """Whether a visitor without an account may open this track.

    Both halves matter: the owner has to tick public, and the track
    has to have cleared moderation. A public track that is still
    pending (or was rejected) stays hidden from anonymous visitors,
    so a shared link never surfaces unmoderated artwork or audio.
    Logged-in members are not subject to this rule at all.
    """
    return track.is_public and track.moderation_status == "APPROVED"


def _redirect_back(request, fallback_url):
    """Redirect to the Referer when it is same-site, else to fallback.

    The like form lives on both the feed and the track page, so the
    plain-POST path returns to wherever the user pressed it. Only a
    same-site Referer is honoured; anything off-site or malformed
    falls back rather than becoming an open redirect.
    """
    referer = request.headers.get("Referer", "")
    if referer and url_has_allowed_host_and_scheme(
        referer,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return redirect(referer)
    return redirect(fallback_url)


@login_required
def track_feed(request):
    """
    Server-render (SSR) the first page (5 newest tracks).
    Only show APPROVED tracks to maintain community standards.
    """
    feedback_wanted_only = request.GET.get("feedback_wanted") == "1"
    following_only = request.GET.get("following") == "1"
    tracks_qs = _approved_feed_qs(
        request.user,
        feedback_wanted_only=feedback_wanted_only,
        following_only=following_only,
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
            "following_only": following_only,
        },
    )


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
    # Logged-in members can see all tracks - moderation only affects
    # image display for them. Anonymous visitors are narrower: only
    # public, approved tracks open for them (a shared link should
    # work without an account). Anyone else goes to login, which is
    # what this page did for anonymous visitors before public tracks
    # existed, pending public tracks included.
    track = get_object_or_404(
        Track.objects.select_related("user", "user__profile"), slug=slug
    )
    if not request.user.is_authenticated and not _track_open_to_anonymous(
        track
    ):
        return redirect_to_login(request.get_full_path())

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

    like_count = track.likes.count()
    # AnonymousUser has no pk to match, so only ask for members,
    # as the feed queryset does.
    liked_by_me = (
        track.likes.filter(user=request.user).exists()
        if request.user.is_authenticated
        else False
    )

    # Handle comment submission with content moderation. Commenting
    # stays members-only even on a public track: an anonymous POST
    # (the template hides the form, but a hand-made one is possible)
    # goes to login instead of trying to save against AnonymousUser.
    if request.method == "POST" and not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())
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
            "like_count": like_count,
            "liked_by_me": liked_by_me,
            "form": form,
        },
    )


@login_required
@require_POST
def track_like(request, slug):
    """Toggle the current user's like on a track.

    POST only, so a stray link cannot change a like. AJAX callers
    (fetch with X-Requested-With, as in comments.js) get JSON with
    the new state and count; a plain form POST redirects back to
    the page the button was on, falling back to the track page.
    """
    track = get_object_or_404(Track, slug=slug)

    # get_or_create finds the existing row on the second press, so
    # toggling off is deleting that row rather than creating a
    # duplicate. The unique constraint on (user, track) is what
    # stops a raced double-press from storing two rows.
    like, created = Like.objects.get_or_create(
        user=request.user, track=track
    )
    if created:
        liked = True
    else:
        like.delete()
        liked = False

    like_count = track.likes.count()

    if _is_ajax(request):
        return JsonResponse({"liked": liked, "like_count": like_count})

    return _redirect_back(
        request, reverse("track_detail", args=[track.slug])
    )


@login_required
@require_POST
def track_report(request, slug):
    """File a report on a track for the admin moderation queue.

    The reason is optional (a bare flag is a valid report) and is
    trimmed and capped at the field length here, since this view
    takes the raw POST value instead of going through a form.
    Reports are only ever listed in the admin; there is no public
    endpoint that exposes who reported what.
    """
    track = get_object_or_404(Track, slug=slug)

    reason = request.POST.get("reason", "").strip()[:500]
    report = Report.objects.create(
        user=request.user, track=track, reason=reason
    )

    if _is_ajax(request):
        return JsonResponse(
            {
                "success": True,
                "reported": True,
                "status": report.status,
            }
        )

    messages.success(
        request, "Thanks, your report has been sent for review."
    )
    return redirect("track_detail", slug=track.slug)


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
            tracks = _approved_feed_qs(request.user)[:5]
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
    following_only = request.GET.get("following") == "1"
    tracks_qs = _approved_feed_qs(
        request.user,
        feedback_wanted_only=feedback_wanted_only,
        following_only=following_only,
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
                "like_count": t.like_count,
                "liked_by_me": bool(t.liked_by_me),
                "like_url": reverse("track_like", args=[t.slug]),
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
# file through Django itself; it never takes a path from the
# client, so storage credentials and other files stay unreachable here.
# Access mirrors the feed's rule with the owner's preview exception
# (as on the track page): logged-in non-owners only reach APPROVED
# tracks, while the owner can stream their own track at any moderation
# status. Anonymous visitors reach only public, approved tracks --
# the same rule as the track page, so the waveform on a shared link
# works without an account -- and are sent to login for anything
# else, as this endpoint did for all of them before.
@require_GET
def track_audio_stream(request, slug):
    """Stream a track's audio file from the default storage.

    Args:
        request: HTTP request object
        slug: Track slug identifier

    Returns:
        FileResponse streaming the stored audio inline, a redirect to
        login for anonymous visitors this track is not open to, or
        404 when the track does not exist, is not approved for this
        viewer, or has no stored file.
    """
    track = get_object_or_404(
        Track.objects.select_related("user"), slug=slug
    )
    if not request.user.is_authenticated:
        if not _track_open_to_anonymous(track):
            return redirect_to_login(request.get_full_path())
    elif track.moderation_status != "APPROVED" and (
        track.user_id != request.user.pk
    ):
        raise Http404("Track not found")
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
