import logging

from core.utils import get_toxicity_score
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, F, Max, Prefetch, Q
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from accounts.models import Profile

from .forms import MessageForm
from .models import Block, Conversation, Message, MessageReport
from .notifications import send_message_notification

logger = logging.getLogger(__name__)


def _participant_conversations(user):
    # Conversations with someone the viewer has blocked are excluded
    # here, for the blocker only: their inbox does not list them, and
    # a thread lookup 404s exactly as it does for a non-participant,
    # so hidden means hidden and the blocker cannot tell a blocked
    # conversation from one that never existed. The blocked user runs
    # the same query with the block running the other way, so their
    # inbox and thread look untouched; only sending is frozen (see
    # _block_between in thread).
    blocked_ids = Block.objects.filter(
        blocker=user
    ).values("blocked_id")
    return Conversation.objects.filter(
        Q(user1=user) | Q(user2=user)
    ).exclude(
        Q(user1_id__in=blocked_ids) | Q(user2_id__in=blocked_ids)
    )


def _block_between(user_a, user_b):
    """True when either user has blocked the other."""
    # Deliberately either-direction: a block freezes the whole
    # conversation, so the blocked user learns nothing by trying to
    # send past it and the blocker cannot be messaged back either.
    # Storing the block one way and enforcing it both ways keeps the
    # pair's state to a single row.
    return Block.objects.filter(
        Q(blocker=user_a, blocked=user_b)
        | Q(blocker=user_b, blocked=user_a)
    ).exists()


def _is_ajax(request):
    return request.headers.get("X-Requested-With") == "XMLHttpRequest"


def _redirect_back(request, fallback_url):
    """Redirect to the Referer when it is same-site, else to fallback.

    The block form lives on both a profile and a thread, so the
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
def inbox(request):
    conversations = (
        _participant_conversations(request.user)
        .select_related("user1__profile", "user2__profile")
        .prefetch_related(
            Prefetch(
                "messages",
                queryset=Message.objects.order_by("-created_at"),
            )
        )
        .annotate(
            last_message_at=Max("messages__created_at"),
            unread_count=Count(
                "messages",
                filter=(
                    Q(messages__read_at__isnull=True)
                    & ~Q(messages__sender=request.user)
                ),
            ),
        )
        # Nulls last so brand-new conversations without messages do
        # not jump ahead of ones with actual activity.
        .order_by(
            F("last_message_at").desc(nulls_last=True),
            F("updated_at").desc(),
            F("id").desc(),
        )
    )
    for conversation in conversations:
        conversation.other_user = conversation.other_participant(
            request.user
        )
        # Prefetched newest first, so the first entry is the preview.
        prefetched = conversation.messages.all()
        conversation.latest_message = (
            prefetched[0] if prefetched else None
        )
    return render(
        request,
        "messaging/inbox.html",
        {"conversations": conversations},
    )


@login_required
def thread(request, pk):
    # Filtering by participant first means a conversation the user is
    # not part of looks exactly like one that does not exist. The
    # same filter also drops conversations the viewer has blocked, so
    # the blocker gets that same 404 here; the blocked user still
    # opens the thread and reads its history.
    conversation = get_object_or_404(
        _participant_conversations(request.user).select_related(
            "user1__profile", "user2__profile"
        ),
        pk=pk,
    )
    other_user = conversation.other_participant(request.user)
    # Either direction blocks sending (see _block_between); the two
    # flags just say which side of the block this viewer is on, so
    # the template can say why the send form is gone.
    viewer_has_blocked_other = Block.objects.filter(
        blocker=request.user, blocked=other_user
    ).exists()
    other_has_blocked_viewer = Block.objects.filter(
        blocker=other_user, blocked=request.user
    ).exists()
    # Opening the thread reads the incoming messages, whether this
    # request shows it or re-renders it with a rejected send.
    conversation.mark_messages_read(request.user)

    if request.method == "POST":
        form = MessageForm(request.POST)
        if form.is_valid():
            # A block in either direction freezes the conversation:
            # reject before the toxicity check so a blocked send
            # costs no moderation call and saves nothing. The form
            # error re-renders the thread, as a toxic send does.
            if _block_between(request.user, other_user):
                form.add_error(
                    "body",
                    "You cannot send a message while a block is "
                    "in place between you and this user.",
                )
            else:
                # Same 0.7 threshold and fail-open handling as
                # comments: a moderation outage should not block
                # messages, and the log carries only the exception
                # type, never the keyed API call. Rejection is a
                # form error, so the thread re-renders below with
                # the usual validation styling.
                toxic = False
                try:
                    toxic = (
                        get_toxicity_score(form.cleaned_data["body"])
                        > 0.7
                    )
                except Exception as e:
                    logger.warning(
                        "Moderation API error: %s", type(e).__name__
                    )
                if toxic:
                    form.add_error(
                        "body",
                        "Your message may contain toxic language. "
                        "Please revise.",
                    )
                else:
                    message = form.save(commit=False)
                    message.conversation = conversation
                    message.sender = request.user
                    message.save()
                    # Touching updated_at keeps the conversation
                    # sorting by recent activity in the inbox too.
                    conversation.save(update_fields=["updated_at"])
                    # Only a saved message notifies, so blocked and
                    # toxic sends reach nobody. The helper never
                    # raises; a failed email cannot undo this send.
                    send_message_notification(
                        message,
                        request.build_absolute_uri(
                            reverse(
                                "messaging:thread",
                                kwargs={"pk": conversation.pk},
                            )
                        ),
                    )
                    return redirect(
                        "messaging:thread", pk=conversation.pk
                    )
    else:
        form = MessageForm()

    context = {
        "conversation": conversation,
        "other_user": other_user,
        "thread_messages": conversation.messages.select_related(
            "sender__profile"
        ).order_by("created_at", "id"),
        "form": form,
        "viewer_has_blocked_other": viewer_has_blocked_other,
        "other_has_blocked_viewer": other_has_blocked_viewer,
    }
    return render(request, "messaging/thread.html", context)


@login_required
@require_POST
def start_conversation(request, username):
    profile = get_object_or_404(Profile, username=username)
    if profile.user_id == request.user.pk:
        messages.error(request, "You cannot message yourself.")
        return redirect("messaging:inbox")
    conversation = Conversation.get_or_create_for(
        request.user, profile.user
    )
    return redirect("messaging:thread", pk=conversation.pk)


@login_required
@require_POST
def block_user(request, username):
    """Block the user behind a profile username.

    POST only, with its own action separate from unblocking, so a
    stray link cannot change who is blocked and a press always does
    the one thing its button says. Blocking again is a no-op rather
    than an error, via get_or_create.
    """
    profile = get_object_or_404(Profile, username=username)
    fallback = reverse(
        "profile", kwargs={"username": profile.username}
    )
    # The check constraint would refuse this row anyway, but a plain
    # IntegrityError would be a 500. Reject it here with a message.
    if profile.user_id == request.user.pk:
        messages.error(request, "You cannot block yourself.")
        return _redirect_back(request, fallback)
    Block.objects.get_or_create(
        blocker=request.user, blocked=profile.user
    )
    messages.success(request, f"You blocked {profile.username}.")
    return _redirect_back(request, fallback)


@login_required
@require_POST
def unblock_user(request, username):
    """Remove the block on the user behind a profile username.

    Deleting a row that does not exist is a no-op, so unblocking
    someone who is not blocked just redirects back.
    """
    profile = get_object_or_404(Profile, username=username)
    fallback = reverse(
        "profile", kwargs={"username": profile.username}
    )
    if profile.user_id == request.user.pk:
        messages.error(request, "You cannot block yourself.")
        return _redirect_back(request, fallback)
    Block.objects.filter(
        blocker=request.user, blocked=profile.user
    ).delete()
    messages.success(request, f"You unblocked {profile.username}.")
    return _redirect_back(request, fallback)


@login_required
@require_POST
def report_message(request, pk, message_id):
    """File a report on one message for the admin moderation queue.

    Participant-only, like the thread itself: a conversation the
    user is not part of, and a message that does not belong to the
    conversation in the URL, both 404. Reporting your own message
    404s the same way, so the only reportable messages are the other
    participant's. The reason is optional (a bare flag is a valid
    report) and is trimmed and capped at the field length here,
    since this view takes the raw POST value instead of going
    through a form. Reports are only ever listed in the admin;
    there is no public endpoint that exposes who reported what.
    """
    conversation = get_object_or_404(
        _participant_conversations(request.user), pk=pk
    )
    message = get_object_or_404(
        Message, pk=message_id, conversation=conversation
    )
    if message.sender_id == request.user.pk:
        raise Http404

    reason = request.POST.get("reason", "").strip()[:500]
    report = MessageReport.objects.create(
        message=message, reporter=request.user, reason=reason
    )

    if _is_ajax(request):
        return JsonResponse(
            {"reported": True, "status": report.status}
        )

    messages.success(
        request, "Thanks, your report has been sent for review."
    )
    return redirect("messaging:thread", pk=conversation.pk)
