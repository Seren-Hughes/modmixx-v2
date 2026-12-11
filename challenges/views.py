from django.contrib.auth.decorators import login_required
from django.db.models import Count
from django.db.models.functions import Lower
from django.shortcuts import get_object_or_404, render
from django.utils import timezone

from .models import MonthlyChallenge

# The sort values the submissions form offers. Anything else in
# ?sort= is ignored in favour of newest, the order this list has
# always used.
_SUBMISSION_SORTS = ("newest", "oldest", "title", "most_liked")


# Create your views here.
def _approved_submissions(
    challenge, sort="newest", feedback_wanted_only=False
):
    """Approved tracks for this challenge, in the requested order.

    Shared by the current and detail pages so both narrow and
    order the list in exactly the same way: the approved-only
    rule and the feedback filter are applied before sorting, so
    no sort or filter combination can surface a pending track,
    and feedback_wanted means the same here as it does on the
    feed.
    """
    # Same approved-only rule as the feed: pending or rejected
    # entries stay out of this list for every viewer, owner
    # included, so the page only links tracks members can also
    # open from the feed. The profile is joined because the
    # template prints each artist's name.
    submissions = (
        challenge.tracks.filter(moderation_status="APPROVED")
        .select_related("user", "user__profile")
    )
    if feedback_wanted_only:
        submissions = submissions.filter(feedback_wanted=True)
    if sort == "oldest":
        return submissions.order_by("created_at")
    if sort == "title":
        # Lowered in the database: titles are member-typed, so a
        # plain ordering would put every capitalised title ahead
        # of a lowercase one instead of running A to Z.
        return submissions.order_by(Lower("title"))
    if sort == "most_liked":
        # Counted in the database, not by loading each track's
        # likes into the page. distinct keeps the count honest if
        # the query ever joins another relation, and newest
        # breaks ties so equally liked tracks keep a stable
        # order between requests.
        return submissions.annotate(
            like_count=Count("likes", distinct=True)
        ).order_by("-like_count", "-created_at")
    return submissions.order_by("-created_at")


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


def _challenge_context(
    challenge, sort="newest", feedback_wanted_only=False
):
    # A stale or mistyped ?sort= should not fail the page: fall
    # back to newest and let the form show that as the selection,
    # so the member can see which order they are looking at.
    if sort not in _SUBMISSION_SORTS:
        sort = "newest"
    status = _challenge_status(challenge)
    return {
        "challenge": challenge,
        "submissions": _approved_submissions(
            challenge,
            sort=sort,
            feedback_wanted_only=feedback_wanted_only,
        ),
        "current_sort": sort,
        "feedback_wanted_only": feedback_wanted_only,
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
            "current_sort": "newest",
            "feedback_wanted_only": False,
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
        _challenge_context(
            challenge,
            sort=request.GET.get("sort", "newest"),
            feedback_wanted_only=(
                request.GET.get("feedback_wanted") == "1"
            ),
        ),
    )


@login_required
def challenge_detail(request, pk):
    """Show any single challenge by id, past ones included."""
    challenge = get_object_or_404(MonthlyChallenge, pk=pk)
    return render(
        request,
        "challenges/challenge_detail.html",
        _challenge_context(
            challenge,
            sort=request.GET.get("sort", "newest"),
            feedback_wanted_only=(
                request.GET.get("feedback_wanted") == "1"
            ),
        ),
    )
