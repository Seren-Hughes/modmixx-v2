from unittest import mock

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from ..models import Block, Conversation, Message

# Keep file URLs local in tests so nothing talks to S3
TEST_STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.InMemoryStorage",
    },
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
        ),
    },
}


@override_settings(
    STORAGES=TEST_STORAGES,
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    DEFAULT_FROM_EMAIL="modmixx@example.com",
)
class MessageEmailNotificationTests(TestCase):
    def setUp(self):
        # Messages must never call the real moderation API in tests
        toxicity = mock.patch(
            "messaging.views.get_toxicity_score", return_value=0.0
        )
        toxicity.start()
        self.addCleanup(toxicity.stop)
        mail.outbox = []

        user_model = get_user_model()
        self.alice = self._make_user(
            user_model, "alice@example.com", "alice", "Alice"
        )
        self.bob = self._make_user(
            user_model, "bob@example.com", "bob", "Bob"
        )
        self.conversation = Conversation.get_or_create_for(
            self.alice, self.bob
        )

    def _make_user(self, user_model, email, username, display_name):
        user = user_model.objects.create_user(email, "test-password-123")
        # The post_save signal creates the profile; naming it here is
        # what the profile URLs and message buttons key off.
        profile = user.profile
        profile.username = username
        profile.display_name = display_name
        profile.save()
        return user

    def thread_url(self, conversation):
        return reverse(
            "messaging:thread", kwargs={"pk": conversation.pk}
        )

    def send(self, body="A very secret message body"):
        return self.client.post(
            self.thread_url(self.conversation), {"body": body}
        )

    # The email links back to the conversation; the message text
    # itself stays in modmixx, out of the recipient's inbox.
    def test_new_message_emails_the_recipient(self):
        self.client.force_login(self.alice)

        response = self.send()

        self.assertRedirects(
            response, self.thread_url(self.conversation)
        )
        message = Message.objects.get()
        self.assertEqual(message.body, "A very secret message body")
        self.assertEqual(len(mail.outbox), 1)
        email = mail.outbox[0]
        self.assertEqual(email.to, ["bob@example.com"])
        self.assertEqual(email.from_email, "modmixx@example.com")
        self.assertIn("Alice", email.subject)
        self.assertIn("Hi Bob", email.body)
        self.assertIn("Alice sent you a message on modmixx.",
                      email.body)
        self.assertIn(
            f"/messages/{self.conversation.pk}/", email.body
        )
        self.assertNotIn("A very secret message body", email.body)
        self.assertNotIn("A very secret message body", email.subject)

    def test_sender_gets_no_notification(self):
        self.client.force_login(self.alice)

        self.send()

        self.assertEqual(len(mail.outbox), 1)
        self.assertNotIn("alice@example.com", mail.outbox[0].to)

    # A dead mail server must not lose the message it was about.
    def test_failed_email_still_saves_the_message(self):
        self.client.force_login(self.alice)

        with mock.patch(
            "messaging.notifications.send_mail",
            side_effect=RuntimeError("SMTP down"),
        ):
            response = self.send()

        self.assertRedirects(
            response, self.thread_url(self.conversation)
        )
        self.assertEqual(Message.objects.count(), 1)
        self.assertEqual(len(mail.outbox), 0)

    # Rejected sends notify nobody: nothing was saved to read.
    def test_toxic_send_sends_no_email(self):
        self.client.force_login(self.alice)

        with mock.patch(
            "messaging.views.get_toxicity_score", return_value=0.9
        ):
            response = self.send()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(Message.objects.count(), 0)
        self.assertEqual(len(mail.outbox), 0)

    def test_blocked_send_sends_no_email(self):
        Block.objects.create(blocker=self.alice, blocked=self.bob)
        self.client.force_login(self.bob)

        response = self.send("Still there?")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)
        self.assertEqual(Message.objects.count(), 0)
        self.assertEqual(len(mail.outbox), 0)
