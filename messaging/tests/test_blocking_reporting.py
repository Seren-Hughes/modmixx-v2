from unittest import mock

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse

from ..admin import BlockAdmin, MessageReportAdmin
from ..models import Block, Conversation, Message, MessageReport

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

AJAX = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}


@override_settings(STORAGES=TEST_STORAGES)
class BlockingTests(TestCase):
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

    def block_url(self, username):
        return reverse(
            "messaging:block_user", kwargs={"username": username}
        )

    def unblock_url(self, username):
        return reverse(
            "messaging:unblock_user", kwargs={"username": username}
        )

    def profile_url(self, username):
        return reverse("profile", args=[username])

    def test_block_creates_a_row_and_redirects_back(self):
        self.client.force_login(self.alice)
        referer = f"http://testserver{self.profile_url('bob')}"

        response = self.client.post(
            self.block_url("bob"), HTTP_REFERER=referer
        )

        self.assertRedirects(response, referer)
        block = Block.objects.get()
        self.assertEqual(block.blocker, self.alice)
        self.assertEqual(block.blocked, self.bob)

    def test_blocking_twice_creates_one_row(self):
        self.client.force_login(self.alice)

        self.client.post(self.block_url("bob"))
        response = self.client.post(self.block_url("bob"), follow=True)

        self.assertEqual(Block.objects.count(), 1)
        self.assertContains(response, "You blocked bob.")

    def test_off_site_referer_falls_back_to_the_profile(self):
        self.client.force_login(self.alice)

        response = self.client.post(
            self.block_url("bob"),
            HTTP_REFERER="https://evil.example/phish",
        )

        self.assertRedirects(response, self.profile_url("bob"))

    def test_unblock_removes_the_row(self):
        Block.objects.create(blocker=self.alice, blocked=self.bob)
        self.client.force_login(self.alice)
        referer = f"http://testserver{self.profile_url('bob')}"

        response = self.client.post(
            self.unblock_url("bob"), HTTP_REFERER=referer
        )

        self.assertRedirects(response, referer)
        self.assertEqual(Block.objects.count(), 0)

    def test_unblocking_someone_not_blocked_is_a_no_op(self):
        self.client.force_login(self.alice)

        response = self.client.post(
            self.unblock_url("bob"), follow=True
        )

        self.assertEqual(Block.objects.count(), 0)
        self.assertContains(response, "You unblocked bob.")

    # The check constraint would 500 without the view's own reject
    def test_self_block_is_rejected_with_a_message(self):
        self.client.force_login(self.alice)

        response = self.client.post(
            self.block_url("alice"), follow=True
        )

        self.assertEqual(Block.objects.count(), 0)
        self.assertContains(response, "You cannot block yourself.")

    def test_self_block_row_is_rejected_by_the_database(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Block.objects.create(
                    blocker=self.alice, blocked=self.alice
                )

    def test_duplicate_block_row_is_rejected_by_the_database(self):
        Block.objects.create(blocker=self.alice, blocked=self.bob)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Block.objects.create(
                    blocker=self.alice, blocked=self.bob
                )

    def test_blocking_an_unknown_user_404s(self):
        self.client.force_login(self.alice)
        self.assertEqual(
            self.client.post(self.block_url("ghost")).status_code, 404
        )
        self.assertEqual(
            self.client.post(self.unblock_url("ghost")).status_code,
            404,
        )

    def test_block_and_unblock_need_post(self):
        Block.objects.create(blocker=self.alice, blocked=self.bob)
        self.client.force_login(self.alice)

        self.assertEqual(
            self.client.get(self.block_url("bob")).status_code, 405
        )
        self.assertEqual(
            self.client.get(self.unblock_url("bob")).status_code, 405
        )
        self.assertEqual(Block.objects.count(), 1)

    def test_anonymous_users_are_redirected_to_login(self):
        for url in (self.block_url("bob"), self.unblock_url("bob")):
            response = self.client.post(url)
            self.assertEqual(response.status_code, 302)
            self.assertIn("/login/", response.url)

    # Blocker side: the conversation is gone, inbox and thread alike
    def test_blocked_conversation_is_hidden_from_the_blocker(self):
        conversation = Conversation.get_or_create_for(
            self.alice, self.bob
        )
        Message.objects.create(
            conversation=conversation, sender=self.bob, body="Hi Alice"
        )
        Block.objects.create(blocker=self.alice, blocked=self.bob)
        self.client.force_login(self.alice)

        inbox = self.client.get(reverse("messaging:inbox"))
        listed = [
            item.pk for item in inbox.context["conversations"]
        ]
        self.assertNotIn(conversation.pk, listed)

        thread = self.client.get(self.thread_url(conversation))
        self.assertEqual(thread.status_code, 404)

    # Blockee side: history stays readable, sending does not work
    def test_blocked_user_still_sees_the_thread_but_cannot_send(self):
        conversation = Conversation.get_or_create_for(
            self.alice, self.bob
        )
        Message.objects.create(
            conversation=conversation, sender=self.alice, body="Hi Bob"
        )
        Block.objects.create(blocker=self.alice, blocked=self.bob)
        self.client.force_login(self.bob)

        inbox = self.client.get(reverse("messaging:inbox"))
        listed = [
            item.pk for item in inbox.context["conversations"]
        ]
        self.assertIn(conversation.pk, listed)

        thread = self.client.get(self.thread_url(conversation))
        self.assertEqual(thread.status_code, 200)
        self.assertContains(thread, "Hi Bob")
        self.assertContains(thread, "You cannot message this user")
        self.assertNotContains(thread, "messaging-send-form")

        send = self.client.post(
            self.thread_url(conversation), {"body": "Still there?"}
        )
        self.assertEqual(send.status_code, 200)
        self.assertTrue(send.context["form"].errors)
        self.assertContains(send, "block is in place")
        self.assertEqual(Message.objects.count(), 1)

    # The freeze is either-direction, so the blocker cannot send either
    def test_blocker_cannot_send_to_the_blocked_user(self):
        conversation = Conversation.get_or_create_for(
            self.alice, self.bob
        )
        Block.objects.create(blocker=self.alice, blocked=self.bob)
        self.client.force_login(self.alice)

        send = self.client.post(
            self.thread_url(conversation), {"body": "Hello again"}
        )

        self.assertEqual(send.status_code, 404)
        self.assertEqual(Message.objects.count(), 0)

    def test_sending_works_again_after_unblock(self):
        conversation = Conversation.get_or_create_for(
            self.alice, self.bob
        )
        Block.objects.create(blocker=self.alice, blocked=self.bob)
        # Only the blocker's unblock lifts it.
        self.client.force_login(self.alice)
        self.client.post(self.unblock_url("bob"))
        self.client.force_login(self.bob)

        send = self.client.post(
            self.thread_url(conversation), {"body": "Back again"}
        )

        self.assertRedirects(send, self.thread_url(conversation))
        self.assertEqual(Message.objects.get().body, "Back again")

    def test_profile_offers_block_or_unblock_to_other_users(self):
        self.client.force_login(self.alice)

        other = self.client.get(self.profile_url("bob"))
        self.assertContains(
            other, f'action="{self.block_url("bob")}"'
        )
        self.assertNotContains(
            other, f'action="{self.unblock_url("bob")}"'
        )
        self.assertFalse(other.context["is_blocking"])

        Block.objects.create(blocker=self.alice, blocked=self.bob)
        blocked = self.client.get(self.profile_url("bob"))
        self.assertContains(
            blocked, f'action="{self.unblock_url("bob")}"'
        )
        self.assertNotContains(
            blocked, f'action="{self.block_url("bob")}"'
        )
        self.assertTrue(blocked.context["is_blocking"])

        own = self.client.get(self.profile_url("alice"))
        self.assertNotContains(
            own, f'action="{self.block_url("alice")}"'
        )
        self.assertNotContains(
            own, f'action="{self.unblock_url("alice")}"'
        )

    def test_thread_offers_block_for_the_other_participant(self):
        conversation = Conversation.get_or_create_for(
            self.alice, self.bob
        )
        self.client.force_login(self.alice)

        thread = self.client.get(self.thread_url(conversation))

        self.assertContains(
            thread, f'action="{self.block_url("bob")}"'
        )


@override_settings(STORAGES=TEST_STORAGES)
class MessageReportTests(TestCase):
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
        self.conversation = Conversation.get_or_create_for(
            self.alice, self.bob
        )
        self.bobs_message = Message.objects.create(
            conversation=self.conversation,
            sender=self.bob,
            body="From Bob",
        )
        self.alices_message = Message.objects.create(
            conversation=self.conversation,
            sender=self.alice,
            body="From Alice",
        )

    def _make_user(self, user_model, email, username, display_name):
        user = user_model.objects.create_user(email, "test-password-123")
        profile = user.profile
        profile.username = username
        profile.display_name = display_name
        profile.save()
        return user

    def thread_url(self, conversation):
        return reverse(
            "messaging:thread", kwargs={"pk": conversation.pk}
        )

    def report_url(self, conversation, message):
        return reverse(
            "messaging:report_message",
            kwargs={"pk": conversation.pk, "message_id": message.pk},
        )

    def test_post_creates_pending_report_with_reason(self):
        self.client.force_login(self.alice)

        response = self.client.post(
            self.report_url(self.conversation, self.bobs_message),
            {"reason": "  rude message  "},
        )

        self.assertRedirects(
            response, self.thread_url(self.conversation)
        )
        report = MessageReport.objects.get()
        self.assertEqual(report.reporter, self.alice)
        self.assertEqual(report.message, self.bobs_message)
        self.assertEqual(report.reason, "rude message")
        self.assertEqual(report.status, "pending")

    # A bare flag with no reason is still a valid report.
    def test_post_without_reason_creates_pending_report(self):
        self.client.force_login(self.alice)

        response = self.client.post(
            self.report_url(self.conversation, self.bobs_message),
            **AJAX,
        )

        self.assertTrue(response.json()["reported"])
        report = MessageReport.objects.get()
        self.assertEqual(report.reason, "")
        self.assertEqual(report.status, "pending")

    def test_reason_is_capped_at_500_characters(self):
        self.client.force_login(self.alice)

        self.client.post(
            self.report_url(self.conversation, self.bobs_message),
            {"reason": "x" * 600},
            **AJAX,
        )

        self.assertEqual(len(MessageReport.objects.get().reason), 500)

    def test_non_participant_report_404s(self):
        self.client.force_login(self.outsider)

        response = self.client.post(
            self.report_url(self.conversation, self.bobs_message),
            {"reason": "spam"},
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(MessageReport.objects.count(), 0)

    # The message must belong to the conversation in the URL
    def test_report_for_a_message_in_another_conversation_404s(self):
        other = Conversation.get_or_create_for(self.alice, self.carol)
        carols_message = Message.objects.create(
            conversation=other, sender=self.carol, body="From Carol"
        )
        self.client.force_login(self.alice)

        response = self.client.post(
            self.report_url(self.conversation, carols_message),
            {"reason": "spam"},
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(MessageReport.objects.count(), 0)

    # Own messages are not reportable; 404 keeps the participant-only
    # lookup uniform (see the view).
    def test_reporting_your_own_message_is_rejected(self):
        self.client.force_login(self.alice)

        response = self.client.post(
            self.report_url(self.conversation, self.alices_message),
            {"reason": "spam"},
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(MessageReport.objects.count(), 0)

    def test_report_needs_post_and_login(self):
        url = self.report_url(self.conversation, self.bobs_message)

        anonymous = self.client.post(url, {"reason": "spam"})
        self.assertEqual(anonymous.status_code, 302)
        self.assertIn("/login/", anonymous.url)

        self.client.force_login(self.alice)
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(MessageReport.objects.count(), 0)

    # The disclosure sits on other people's messages only
    def test_thread_renders_report_only_on_other_peoples_messages(self):
        self.client.force_login(self.alice)

        thread = self.client.get(
            self.thread_url(self.conversation)
        )

        bobs_report = self.report_url(
            self.conversation, self.bobs_message
        )
        alices_report = self.report_url(
            self.conversation, self.alices_message
        )
        self.assertContains(thread, f'action="{bobs_report}"')
        self.assertNotContains(thread, f'action="{alices_report}"')


@override_settings(STORAGES=TEST_STORAGES)
class MessageReportAdminTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.alice = self._make_user(
            user_model, "alice@example.com", "alice", "Alice"
        )
        self.bob = self._make_user(
            user_model, "bob@example.com", "bob", "Bob"
        )
        self.admin_user = user_model.objects.create_superuser(
            "admin@example.com", "test-password-123"
        )
        conversation = Conversation.get_or_create_for(
            self.alice, self.bob
        )
        message = Message.objects.create(
            conversation=conversation, sender=self.bob, body="From Bob"
        )
        self.report = MessageReport.objects.create(
            message=message, reporter=self.alice, reason="spammy"
        )
        self.block = Block.objects.create(
            blocker=self.alice, blocked=self.bob
        )

    def _make_user(self, user_model, email, username, display_name):
        user = user_model.objects.create_user(email, "test-password-123")
        profile = user.profile
        profile.username = username
        profile.display_name = display_name
        profile.save()
        return user

    def test_models_are_registered_in_admin(self):
        self.assertTrue(admin.site.is_registered(MessageReport))
        self.assertTrue(admin.site.is_registered(Block))
        self.assertIsInstance(
            admin.site._registry[MessageReport], MessageReportAdmin
        )
        block_admin = admin.site._registry[Block]
        self.assertIsInstance(block_admin, BlockAdmin)
        self.assertIn("blocker", block_admin.readonly_fields)
        self.assertIn("blocked", block_admin.readonly_fields)

    # The queue is for staff only; members are sent to admin login.
    def test_non_admin_cannot_open_report_queue(self):
        self.client.force_login(self.alice)

        response = self.client.get(
            reverse("admin:messaging_messagereport_changelist")
        )

        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response.url)

    def test_admin_can_find_report_by_search(self):
        self.client.force_login(self.admin_user)

        response = self.client.get(
            reverse("admin:messaging_messagereport_changelist"),
            {"q": "spammy"},
        )

        self.assertEqual(response.status_code, 200)
        result_ids = [
            report.pk for report in response.context["cl"].result_list
        ]
        self.assertIn(self.report.pk, result_ids)

    def test_mark_reviewed_action_updates_status(self):
        self.client.force_login(self.admin_user)

        response = self.client.post(
            reverse("admin:messaging_messagereport_changelist"),
            {
                "action": "mark_reviewed",
                "_selected_action": [str(self.report.pk)],
            },
        )

        self.assertEqual(response.status_code, 302)
        self.report.refresh_from_db()
        self.assertEqual(self.report.status, "reviewed")
