import logging

from core.utils import get_toxicity_score
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, F, Max, Prefetch, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.models import Profile

from .forms import MessageForm
from .models import Conversation, Message

logger = logging.getLogger(__name__)


def _participant_conversations(user):
    return Conversation.objects.filter(
        Q(user1=user) | Q(user2=user)
    )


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
    # not part of looks exactly like one that does not exist.
    conversation = get_object_or_404(
        _participant_conversations(request.user).select_related(
            "user1__profile", "user2__profile"
        ),
        pk=pk,
    )
    # Opening the thread reads the incoming messages, whether this
    # request shows it or re-renders it with a rejected send.
    conversation.mark_messages_read(request.user)

    if request.method == "POST":
        form = MessageForm(request.POST)
        if form.is_valid():
            # Same 0.7 threshold and fail-open handling as comments:
            # a moderation outage should not block messages, and the
            # log carries only the exception type, never the keyed
            # API call. Rejection is a form error, so the thread
            # re-renders below with the usual validation styling.
            toxic = False
            try:
                toxic = (
                    get_toxicity_score(form.cleaned_data["body"]) > 0.7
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
                # Touching updated_at keeps the conversation sorting
                # by recent activity in the inbox too.
                conversation.save(update_fields=["updated_at"])
                return redirect(
                    "messaging:thread", pk=conversation.pk
                )
    else:
        form = MessageForm()

    context = {
        "conversation": conversation,
        "other_user": conversation.other_participant(request.user),
        "thread_messages": conversation.messages.select_related(
            "sender__profile"
        ).order_by("created_at", "id"),
        "form": form,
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
