from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, render
from django.utils import timezone

from .models import MonthlyChallenge


# Create your views here.
def _approved_submissions(challenge):
    """Approved tracks entered for this challenge, newest first."""
    # Same approved-only rule as the feed: pending or rejected
    # entries stay out of this list for every viewer, owner
    # included, so the page only links tracks members can also
    # open from the feed. The profile is joined because the
    # template prints each artist's name.
    return (
        challenge.tracks.filter(moderation_status="APPROVED")
        .select_related("user", "user__profile")
        .order_by("-created_at")
    )


def _challenge_status(challenge):
    """Active, Upcoming or Past for the challenge window."""
    # Same whole-day boundaries as MonthlyChallenge.current(): the
    # first and last dates both count as active.
    today = timezone.localdate()
    if today < challenge.start_date:
        return "Upcoming"
    if today > challenge.end_date:
        return "Past"
    return "Active"


def _challenge_context(challenge):
    status = _challenge_status(challenge)
    return {
        "challenge": challenge,
        "submissions": _approved_submissions(challenge),
        "challenge_status": status,
        # Only a running challenge can take entries. Upcoming and
        # past ones render for reading, with no upload prompt.
        "is_active": status == "Active",
        "next_challenge": None,
    }


@login_required
def current_challenge(request):
    """Show the challenge running today, if there is one."""
    challenge = MonthlyChallenge.current()
    if challenge is None:
        # The gap between monthly windows is a normal state, not
        # an error: answer 200 with the empty state plus the next
        # challenge coming up, so members still see what is next.
        today = timezone.localdate()
        next_challenge = (
            MonthlyChallenge.objects.filter(start_date__gt=today)
            .order_by("start_date", "id")
            .first()
        )
        context = {
            "challenge": None,
            "submissions": [],
            "challenge_status": None,
            "is_active": False,
            "next_challenge": next_challenge,
        }
        return render(
            request, "challenges/current_challenge.html", context
        )

    return render(
        request,
        "challenges/current_challenge.html",
        _challenge_context(challenge),
    )


@login_required
def challenge_detail(request, pk):
    """Show any single challenge by id, past ones included."""
    challenge = get_object_or_404(MonthlyChallenge, pk=pk)
    return render(
        request,
        "challenges/challenge_detail.html",
        _challenge_context(challenge),
    )
