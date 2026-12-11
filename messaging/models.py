from django.conf import settings
from django.db import models
from django.utils import timezone


class Conversation(models.Model):
    """A private conversation between two users.

    user1 always has the smaller id. Storing the pair in one canonical
    order means a conversation can be looked up (and kept unique)
    however the pair is presented, instead of ending up with one row per
    direction through the "message this user" entry points.
    """

    user1 = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="first_conversations",
    )
    user2 = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="second_conversations",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user1", "user2"],
                name="unique_conversation_pair",
            ),
            # Backstop for writes that skip get_or_create_for: the pair
            # must be stored in the canonical order.
            models.CheckConstraint(
                condition=models.Q(
                    user1_id__lt=models.F("user2_id")
                ),
                name="conversation_users_in_order",
            ),
        ]

    def __str__(self):
        return f"Conversation {self.user1_id} and {self.user2_id}"

    @classmethod
    def get_or_create_for(cls, user_a, user_b):
        """Return the pair's conversation, creating it if needed."""
        if user_a == user_b:
            raise ValueError("A conversation needs two different users.")
        first, second = sorted(
            (user_a, user_b), key=lambda user: user.pk
        )
        conversation, _ = cls.objects.get_or_create(
            user1=first, user2=second
        )
        return conversation

    def other_participant(self, user):
        """Return the participant who is not ``user``."""
        return self.user2 if self.user1_id == user.pk else self.user1

    def mark_messages_read(self, user):
        """Mark everything sent by the other participant as read.

        Calls in one update: opening a thread is the only read receipt
        private messages have, and it should cover the whole thread.
        """
        self.messages.filter(
            read_at__isnull=True
        ).exclude(
            sender=user
        ).update(read_at=timezone.now())


class Message(models.Model):
    conversation = models.ForeignKey(
        Conversation, on_delete=models.CASCADE, related_name="messages"
    )
    sender = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="sent_messages",
    )
    # Same limit as comments, so both go through the same moderation.
    body = models.TextField(max_length=1000)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        # Threads read oldest first, unlike the comment feed.
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.sender}: {self.body[:30]}"


class Block(models.Model):
    """One user blocking another from direct messages.

    Only the blocker's row exists, but the send check treats a block
    in either direction as freezing the conversation: while a block
    stands neither side can send, and the blocker stops seeing the
    conversation in their inbox and thread list altogether. The
    blocked user still sees the conversation and its history; they
    just cannot add to it.
    """

    blocker = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="blocking",
    )
    blocked = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="blocked_by",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["blocker", "blocked"],
                name="unique_block_per_pair",
            ),
            # Same backstop as Follow: a self-block row must never be
            # storable, however it is written.
            models.CheckConstraint(
                condition=~models.Q(blocker=models.F("blocked")),
                name="block_not_self",
            ),
        ]

    def __str__(self):
        return f"{self.blocker} blocks {self.blocked}"


class MessageReport(models.Model):
    """A report on a single message, for the admin moderation queue."""

    STATUS_CHOICES = (
        ("pending", "Pending"),
        ("reviewed", "Reviewed"),
    )

    message = models.ForeignKey(
        Message,
        on_delete=models.CASCADE,
        related_name="reports",
    )
    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="message_reports",
    )
    # Optional detail from the reporter. The view trims and caps it at
    # the field length; admins read the rest in the moderation queue.
    reason = models.TextField(max_length=500, blank=True)
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default="pending"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return (
            f"Report of message {self.message_id} "
            f"by {self.reporter} ({self.status})"
        )
