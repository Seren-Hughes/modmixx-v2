from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from ..models import Conversation, Message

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


@override_settings(STORAGES=TEST_STORAGES)
class MessagingTests(TestCase):
    def setUp(self):
        # Messages must never call the real moderation API in tests
        toxicity = mock.patch(
            "messaging.views.get_toxicity_score", return_value=0.0
        )
        toxicity.start()
        self.addCleanup(toxicity.stop)

        user_model = get_user_model()
        self.alice = self._make_user(
            user_model, "alice@example.com", "alice", "Alice"
        )
        self.bob = self._make_user(
            user_model, "bob@example.com", "bob", "Bob"
        )
        self.carol = self._make_user(
            user_model, "carol@example.com", "carol", "Carol"
        )
        self.outsider = self._make_user(
            user_model, "outsider@example.com", "outsider", "Outsider"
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

    def start_url(self, username):
        return reverse(
            "messaging:start_conversation",
            kwargs={"username": username},
        )

    # One pair, one conversation, whichever side starts it
    def test_pair_is_canonicalised_from_both_sides(self):
        first = Conversation.get_or_create_for(self.alice, self.bob)
        second = Conversation.get_or_create_for(self.bob, self.alice)

        self.assertEqual(first.pk, second.pk)
        self.assertEqual(Conversation.objects.count(), 1)
        self.assertLess(first.user1_id, first.user2_id)

    def test_starting_from_both_sides_reuses_the_conversation(self):
        self.client.force_login(self.alice)
        response = self.client.post(self.start_url("bob"))

        conversation = Conversation.objects.get()
        self.assertRedirects(response, self.thread_url(conversation))

        self.client.force_login(self.bob)
        response = self.client.post(self.start_url("alice"))

        self.assertEqual(Conversation.objects.count(), 1)
        self.assertRedirects(response, self.thread_url(conversation))

    # Writes that bypass the helper still cannot store a reversed pair
    def test_reversed_pair_is_rejected_by_the_database(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Conversation.objects.create(
                    user1=self.bob, user2=self.alice
                )

    def test_self_conversation_is_rejected(self):
        with self.assertRaises(ValueError):
            Conversation.get_or_create_for(self.alice, self.alice)

        self.client.force_login(self.alice)
        response = self.client.post(self.start_url("alice"), follow=True)

        self.assertEqual(Conversation.objects.count(), 0)
        self.assertContains(response, "cannot message yourself.")
        self.assertRedirects(
            response,
            reverse("messaging:inbox"),
            fetch_redirect_response=False,
        )

    def test_starting_a_conversation_with_an_unknown_user_404s(self):
        self.client.force_login(self.alice)
        response = self.client.post(self.start_url("ghost"))
        self.assertEqual(response.status_code, 404)

    def test_starting_a_conversation_needs_post(self):
        self.client.force_login(self.alice)
        response = self.client.get(self.start_url("bob"))
        self.assertEqual(response.status_code, 405)

    def test_anonymous_users_are_redirected_to_login(self):
        conversation = Conversation.get_or_create_for(
            self.alice, self.bob
        )
        for url in (
            reverse("messaging:inbox"),
            self.thread_url(conversation),
            self.start_url("bob"),
        ):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302)
            self.assertIn("/login/", response.url)

    def test_sender_can_send_a_message(self):
        conversation = Conversation.get_or_create_for(
            self.alice, self.bob
        )
        before = conversation.updated_at
        self.client.force_login(self.alice)

        response = self.client.post(
            self.thread_url(conversation), {"body": "Hi Bob"}
        )

        self.assertRedirects(response, self.thread_url(conversation))
        message = Message.objects.get()
        self.assertEqual(message.conversation, conversation)
        self.assertEqual(message.sender, self.alice)
        self.assertEqual(message.body, "Hi Bob")
        self.assertIsNone(message.read_at)
        conversation.refresh_from_db()
        self.assertGreaterEqual(conversation.updated_at, before)

    # The same 0.7 bar as comments, applied before anything is saved
    def test_toxic_message_is_rejected(self):
        conversation = Conversation.get_or_create_for(
            self.alice, self.bob
        )
        self.client.force_login(self.alice)

        with mock.patch(
            "messaging.views.get_toxicity_score", return_value=0.9
        ):
            response = self.client.post(
                self.thread_url(conversation), {"body": "Not okay"}
            )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)
        self.assertContains(response, "toxic language")
        self.assertEqual(Message.objects.count(), 0)

    # A moderation outage fails open, as it does for comments
    def test_moderation_outage_does_not_block_sending(self):
        conversation = Conversation.get_or_create_for(
            self.alice, self.bob
        )
        self.client.force_login(self.alice)

        with mock.patch(
            "messaging.views.get_toxicity_score",
            side_effect=RuntimeError("down"),
        ):
            response = self.client.post(
                self.thread_url(conversation), {"body": "Still sends"}
            )

        self.assertRedirects(response, self.thread_url(conversation))
        self.assertEqual(Message.objects.get().body, "Still sends")

    def test_empty_and_overlong_bodies_are_rejected(self):
        conversation = Conversation.get_or_create_for(
            self.alice, self.bob
        )
        self.client.force_login(self.alice)

        empty = self.client.post(
            self.thread_url(conversation), {"body": ""}
        )
        self.assertEqual(empty.status_code, 200)
        self.assertIn("body", empty.context["form"].errors)

        overlong = self.client.post(
            self.thread_url(conversation), {"body": "x" * 1001}
        )
        self.assertEqual(overlong.status_code, 200)
        self.assertIn("body", overlong.context["form"].errors)
        self.assertEqual(Message.objects.count(), 0)

    # A thread is visible only to the two people in it
    def test_non_participant_cannot_view_or_send(self):
        conversation = Conversation.get_or_create_for(
            self.alice, self.bob
        )
        Message.objects.create(
            conversation=conversation,
            sender=self.alice,
            body="Private",
        )
        self.client.force_login(self.outsider)

        view = self.client.get(self.thread_url(conversation))
        self.assertEqual(view.status_code, 404)

        send = self.client.post(
            self.thread_url(conversation), {"body": "Sneaking in"}
        )
        self.assertEqual(send.status_code, 404)
        self.assertEqual(Message.objects.count(), 1)

    # Opening a thread reads incoming mail, and only incoming mail
    def test_viewing_a_thread_marks_incoming_messages_read(self):
        conversation = Conversation.get_or_create_for(
            self.alice, self.bob
        )
        incoming = Message.objects.create(
            conversation=conversation,
            sender=self.bob,
            body="From Bob",
        )
        own = Message.objects.create(
            conversation=conversation,
            sender=self.alice,
            body="From Alice",
        )
        self.client.force_login(self.alice)

        inbox = self.client.get(reverse("messaging:inbox"))
        self.assertEqual(
            inbox.context["conversations"][0].unread_count, 1
        )
        self.assertEqual(inbox.context["unread_message_count"], 1)

        thread = self.client.get(self.thread_url(conversation))
        self.assertContains(thread, "From Bob")

        incoming.refresh_from_db()
        own.refresh_from_db()
        self.assertIsNotNone(incoming.read_at)
        self.assertIsNone(own.read_at)

        inbox = self.client.get(reverse("messaging:inbox"))
        self.assertEqual(
            inbox.context["conversations"][0].unread_count, 0
        )
        self.assertEqual(inbox.context["unread_message_count"], 0)

    # The inbox leads with whichever conversation moved most recently
    def test_inbox_orders_by_recent_activity(self):
        older = Conversation.get_or_create_for(self.alice, self.bob)
        newer = Conversation.get_or_create_for(self.alice, self.carol)
        empty = Conversation.get_or_create_for(
            self.alice, self.outsider
        )
        now = timezone.now()
        old_message = Message.objects.create(
            conversation=older, sender=self.bob, body="Earlier"
        )
        Message.objects.filter(pk=old_message.pk).update(
            created_at=now - timedelta(hours=2)
        )
        new_message = Message.objects.create(
            conversation=newer, sender=self.carol, body="Later"
        )
        Message.objects.filter(pk=new_message.pk).update(
            created_at=now - timedelta(hours=1)
        )
        self.client.force_login(self.alice)

        response = self.client.get(reverse("messaging:inbox"))

        ordered = [
            conversation.pk
            for conversation in response.context["conversations"]
        ]
        self.assertEqual(ordered, [newer.pk, older.pk, empty.pk])
        self.assertContains(response, "Carol")
        self.assertContains(response, "Later")

    def test_profile_offers_a_message_button_to_other_users(self):
        self.client.force_login(self.alice)

        other = self.client.get(reverse("profile", args=["bob"]))
        self.assertContains(
            other, f'action="{self.start_url("bob")}"'
        )

        own = self.client.get(reverse("profile", args=["alice"]))
        self.assertNotContains(
            own, f'action="{self.start_url("alice")}"'
        )
