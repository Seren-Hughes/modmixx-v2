from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.core.mail import send_mail
from django.core.paginator import Paginator
from django.db.models import BooleanField, Count, Exists, OuterRef, Value
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from messaging.models import Block
from tracks.models import Like, Track

from .forms import CustomUserCreationForm, ProfileForm
from .models import Follow, Profile


# Create your views here.
def signup(request):
    """
    Handle user registration with email and password.

    Creates new CustomUser and associated Profile via signals.
    Sends welcome email and logs user in automatically on success.

    Returns:
        - GET: Renders signup form
        - POST: Redirects to profile_setup on success
    """
    if request.method == "POST":
        form = CustomUserCreationForm(request.POST)
        if form.is_valid():
            try:
                user = form.save()
                login(
                    request,
                    user,
                    backend="django.contrib.auth.backends.ModelBackend",
                )

                # Send welcome email
                send_mail(
                    subject="Welcome to modmixx 🎉",
                    message=(
                        "Thanks for signing up to modmixx!\n\n"
                        "We're thrilled to have you in our collaborative "
                        "music community. "
                        "Dive in, explore, and start creating!"
                    ),
                    from_email="modmixx.platform@gmail.com",
                    recipient_list=[user.email],
                    fail_silently=True,
                )

            except Exception as e:
                # Log error but don't break signup process
                print(f"Signup error: {e}")

            return redirect("profile_setup")
    else:
        form = CustomUserCreationForm()
    return render(request, "accounts/signup.html", {"form": form})


@login_required
def profile_setup(request):
    """Handle initial profile setup for new users."""
    if not hasattr(request.user, "profile"):
        Profile.objects.create(user=request.user)

    if request.method == "POST":
        # Store reference to old profile image before form processing
        old_profile_image = (
            request.user.profile.profile_picture
            if request.user.profile.profile_picture
            else None
        )

        form = ProfileForm(
            request.POST, request.FILES, instance=request.user.profile
        )
        if form.is_valid():
            # Save the updated profile
            updated_profile = form.save()

            # Delete old profile image if a new one was uploaded
            if "profile_picture" in form.changed_data and old_profile_image:
                if old_profile_image != updated_profile.profile_picture:
                    old_profile_image.delete(save=False)

            messages.success(request, "Profile setup complete! 🎉")
            return redirect("profile", username=request.user.profile.username)
    else:
        form = ProfileForm(instance=request.user.profile)
    return render(request, "accounts/profile_setup.html", {"form": form})


@login_required
def profile_edit(request):
    """
    Handle profile editing for existing users.

    Includes profile picture moderation status handling and
    automatic cleanup of old profile images when replaced.

    Returns:
        - GET: Renders edit form with current profile data
        - POST: Saves changes and redirects to profile view
    """
    if request.method == "POST":
        # Store reference to old profile image before form processing
        old_profile_image = (
            request.user.profile.profile_picture
            if request.user.profile.profile_picture
            else None
        )

        form = ProfileForm(
            request.POST, request.FILES, instance=request.user.profile
        )
        if form.is_valid():
            profile = form.save()

            # Delete old profile image if a new one was uploaded
            if "profile_picture" in form.changed_data and old_profile_image:
                if old_profile_image != profile.profile_picture:
                    old_profile_image.delete(save=False)

            # Check moderation status and provide feedback
            if profile.moderation_status == "PENDING":
                messages.warning(
                    request,
                    "Profile updated! Your profile picture is pending "
                    "moderation and will be reviewed shortly.",
                )
            elif profile.moderation_status == "REJECTED":
                messages.error(
                    request,
                    "Profile updated but your profile picture was "
                    "flagged during moderation.",
                )
            else:
                messages.success(request, "Profile updated successfully!")

            return redirect("profile", username=profile.username)
    else:
        form = ProfileForm(instance=request.user.profile)
    return render(request, "accounts/profile_edit.html", {"form": form})


@login_required
def login_redirect(request):
    """
    Redirect users after login based on profile completion status.

    - New users (no profile or incomplete profile) -> profile setup
    - Existing users with complete profiles -> their profile page
    """
    user = request.user

    # Create profile if it doesn't exist
    try:
        profile = user.profile
        # Redirect to setup if username is missing
        if not profile.username:
            return redirect("profile_setup")
        # Redirect to user's profile
        return redirect("profile", username=profile.username)
    except Profile.DoesNotExist:
        # Create profile and redirect to setup
        Profile.objects.create(user=user)
        return redirect("profile_setup")


def profile(request, username):
    """Display a profile page.

    Logged-in members reach every profile, as before. Anonymous
    visitors only reach profiles the owner has made public; anyone
    else is sent to login, which is what this page did for everyone
    before public profiles existed.
    """
    profile = get_object_or_404(Profile, username=username)
    if not request.user.is_authenticated and not profile.is_public:
        return redirect_to_login(request.get_full_path())
    # Same annotation as the feed (_approved_feed_qs): Exists, not a
    # join plus a per-track query, so the like buttons on this page
    # stay at a constant query count. Anonymous viewers always get
    # False there, and the owner is no exception: track_like does not
    # stop anyone liking their own track, so neither does this.
    if request.user.is_authenticated:
        liked_by_me = Exists(
            Like.objects.filter(track_id=OuterRef("pk"), user=request.user)
        )
    else:
        liked_by_me = Value(False, output_field=BooleanField())
    tracks_qs = Track.objects.filter(user=profile.user)
    # Anonymous visitors on a public profile see only the tracks the
    # owner also made public and that cleared moderation. A public
    # pending track's page and stream deny them too (see
    # track_detail), so listing it here would lead nowhere. The
    # filter sits before pagination so the page count only counts
    # tracks this viewer can actually open. Logged-in viewers keep
    # the full listing.
    if not request.user.is_authenticated:
        tracks_qs = tracks_qs.filter(
            is_public=True, moderation_status="APPROVED"
        )
    tracks_qs = tracks_qs.annotate(
        like_count=Count("likes", distinct=True),
        liked_by_me=liked_by_me,
    ).order_by("-created_at")

    # Same page size as the feed, so a profile with many tracks does
    # not render them all at once. user_tracks stays in the context
    # (now a page) so existing template loops keep working.
    paginator = Paginator(tracks_qs, 5)
    page_obj = paginator.get_page(request.GET.get("page", 1))

    # Counts come from the Follow rows themselves, so they cannot
    # drift from what the toggle endpoint creates and deletes.
    is_following = (
        Follow.objects.filter(
            follower=request.user, followee=profile.user
        ).exists()
        if request.user.is_authenticated
        else False
    )
    # Whether this viewer has blocked the profile owner, so the
    # profile can offer Unblock instead of Block (see messaging).
    is_blocking = (
        Block.objects.filter(
            blocker=request.user, blocked=profile.user
        ).exists()
        if request.user.is_authenticated
        else False
    )

    context = {
        "profile": profile,
        "is_owner": request.user == profile.user,
        "is_following": is_following,
        "is_blocking": is_blocking,
        "followers_count": profile.user.followers.count(),
        "following_count": profile.user.following.count(),
        "user_tracks": page_obj,
        "page_obj": page_obj,
    }

    return render(request, "accounts/profile.html", context)


def _is_ajax(request):
    return request.headers.get("X-Requested-With") == "XMLHttpRequest"


@login_required
@require_POST
def profile_follow(request, username):
    """Toggle following the user behind a profile username.

    POST only, so a stray link cannot change who is followed. One
    button does both directions: a first press follows, a second
    unfollows. AJAX callers (fetch with X-Requested-With, as in the
    track like toggle) get JSON with the new state and count; a
    plain form POST redirects back to the profile.
    """
    profile = get_object_or_404(Profile, username=username)

    # The check constraint would refuse this row anyway, but a plain
    # IntegrityError would be a 500. Reject it here with a message
    # (or a 400 for AJAX) instead.
    if profile.user == request.user:
        if _is_ajax(request):
            return JsonResponse(
                {
                    "following": False,
                    "followers_count": profile.user.followers.count(),
                    "error": "You cannot follow yourself.",
                },
                status=400,
            )
        messages.error(request, "You cannot follow yourself.")
        return redirect("profile", username=profile.username)

    # get_or_create finds the existing row on the second press, so
    # toggling off is deleting that row rather than creating a
    # duplicate. The unique constraint on (follower, followee) is
    # what stops a raced double-press from storing two rows.
    follow, created = Follow.objects.get_or_create(
        follower=request.user, followee=profile.user
    )
    if created:
        following = True
    else:
        follow.delete()
        following = False

    followers_count = profile.user.followers.count()

    if _is_ajax(request):
        return JsonResponse(
            {"following": following, "followers_count": followers_count}
        )

    return redirect("profile", username=profile.username)


class CustomPasswordResetView(auth_views.PasswordResetView):
    """Custom password reset view with branded from_email."""

    from_email = "modmixx <modmixx.platform@gmail.com>"
    template_name = "accounts/password_reset.html"


@login_required
def account_delete(request):
    """Handle account deletion with confirmation."""
    if request.method == "POST":
        user = request.user
        user.delete()
        return redirect("home")
    return render(request, "accounts/account_delete_confirm.html")
