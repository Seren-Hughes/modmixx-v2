from django.db.models import Q

from .models import Message


def unread_message_count(request):
    """Total incoming unread messages, for the nav badge."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {"unread_message_count": 0}
    count = (
        Message.objects.filter(read_at__isnull=True)
        .exclude(sender=user)
        .filter(
            Q(conversation__user1=user) | Q(conversation__user2=user)
        )
        .count()
    )
    return {"unread_message_count": count}
