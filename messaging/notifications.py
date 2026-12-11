import logging

from django.conf import settings
from django.core.mail import send_mail

logger = logging.getLogger(__name__)


def _display_name(user):
    # Same fallback the inbox and thread templates use, so the
    # email names people the way the site does.
    profile = getattr(user, "profile", None)
    if profile is not None:
        return (
            profile.display_name
            or profile.username
            or user.email
        )
    return user.email


def send_message_notification(message, thread_url):
    """Email the other participant that a new message arrived.

    The message text stays out of the email on purpose: mail can
    sit in an inbox or on a lock screen where other people can
    see it, so the email only links back to the conversation.
    Returns True when the email was sent.
    """
    conversation = message.conversation
    if message.sender_id not in (
        conversation.user1_id,
        conversation.user2_id,
    ):
        return False
    recipient = conversation.other_participant(message.sender)
    if recipient is None or recipient.pk == message.sender_id:
        return False
    if not recipient.email:
        return False

    sender_name = _display_name(message.sender)
    recipient_name = _display_name(recipient)
    subject = f"New message from {sender_name}"
    body = (
        f"Hi {recipient_name},\n\n"
        f"{sender_name} sent you a message on modmixx.\n\n"
        f"View the conversation:\n{thread_url}\n"
    )
    # Fail-safe, like the moderation check: a broken mail server
    # must not lose the message, so log only the exception type
    # and let the send carry on.
    try:
        sent = send_mail(
            subject=subject,
            message=body,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=[recipient.email],
            fail_silently=False,
        )
    except Exception as e:
        logger.warning(
            "Message notification email failed: %s",
            type(e).__name__,
        )
        return False
    return bool(sent)
