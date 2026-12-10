import tempfile
from datetime import timedelta
from io import BytesIO
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from accounts.models import Profile
from tracks.models import Track

TEST_STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": ("django.contrib.staticfiles.storage.StaticFilesStorage"),
    },
}


def png_upload(name="image.png"):
    buffer = BytesIO()
    Image.new("RGB", (1, 1), color="white").save(buffer, format="PNG")
    return SimpleUploadedFile(
        name, buffer.getvalue(), content_type="image/png"
    )


@override_settings(STORAGES=TEST_STORAGES)
class ModerationQueueTests(TestCase):
    def setUp(self):
        # Keep uploads off S3 and use a throwaway media folder.
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        override = override_settings(
            STORAGES=TEST_STORAGES,
            MEDIA_ROOT=self.temp_dir.name,
        )
        override.enable()
        self.addCleanup(override.disable)

        user_model = get_user_model()
        self.staff = user_model.objects.create_user(
            "staff@example.com",
            password="test-password-123",
            is_staff=True,
        )
        self.member = user_model.objects.create_user(
            "member@example.com", password="test-password-123"
        )
        self.pending_member = user_model.objects.create_user(
            "pending@example.com", password="test-password-123"
        )
        self.approved_member = user_model.objects.create_user(
            "approved@example.com", password="test-password-123"
        )

        # Set fields on the cached profile and save that instance,
        # as in the overview tests: logging in re-saves the cached
        # profile, which would undo a query-only update.
        self.staff.profile.username = "siteowner"
        self.staff.profile.moderation_status = "APPROVED"
        self.staff.profile.save()
        self.member.profile.username = "memberartist"
        self.member.profile.display_name = "Member Artist"
        self.member.profile.moderation_status = "APPROVED"
        self.member.profile.save()

        pending_profile = self.pending_member.profile
        pending_profile.username = "pendingmember"
        pending_profile.display_name = "Pending Member"
        pending_profile.moderation_status = "PENDING"
        pending_profile.moderation_labels = [
            {"Name": "Suggestive", "Confidence": 91.0}
        ]
        pending_profile.profile_picture.save(
            "pending-profile.png",
            png_upload("pending-profile.png"),
            save=True,
        )
        self.pending_profile = pending_profile

        approved_profile = self.approved_member.profile
        approved_profile.username = "approvedmember"
        approved_profile.moderation_status = "APPROVED"
        approved_profile.profile_picture.save(
            "approved-profile.png",
            png_upload("approved-profile.png"),
            save=True,
        )

        self.pending_track = Track.objects.create(
            title="Pending Track",
            user=self.member,
            audio_file="tracks/pending.mp3",
            moderation_status="PENDING",
            moderation_labels=[{"Name": "Suggestive", "Confidence": 91.0}],
        )
        self.pending_track.track_image.save(
            "pending-track.png",
            png_upload("pending-track.png"),
            save=True,
        )
        self.second_pending_track = Track.objects.create(
            title="Second Pending Track",
            user=self.member,
            audio_file="tracks/pending-two.mp3",
            moderation_status="PENDING",
        )
        self.no_image_track = Track.objects.create(
            title="Pending Track Without Image",
            user=self.member,
            audio_file="tracks/no-image.mp3",
            moderation_status="PENDING",
        )
        self.approved_track = Track.objects.create(
            title="Approved Track",
            user=self.member,
            audio_file="tracks/approved.mp3",
            moderation_status="APPROVED",
        )
        self.approved_track.track_image.save(
            "approved-track.png",
            png_upload("approved-track.png"),
            save=True,
        )

        # Pin the upload times so newest-first ordering is stable.
        now = timezone.now()
        Track.objects.filter(pk=self.pending_track.pk).update(created_at=now)
        Track.objects.filter(pk=self.second_pending_track.pk).update(
            created_at=now - timedelta(days=1)
        )
        Track.objects.filter(pk=self.no_image_track.pk).update(
            created_at=now - timedelta(days=2)
        )

    def queue_url(self):
        return reverse("dashboard:moderation_queue")

    def action_url(self, item_type, pk):
        return reverse("dashboard:moderation_action", args=[item_type, pk])

    def post_action(self, item_type, pk, action):
        return self.client.post(
            self.action_url(item_type, pk), {"action": action}
        )

    def test_anonymous_redirected_to_login(self):
        response = self.client.get(self.queue_url())

        self.assertRedirects(
            response,
            "/admin/login/?next=/dashboard/moderation/",
            fetch_redirect_response=False,
        )

    def test_non_staff_user_denied_queue_and_actions(self):
        self.client.force_login(self.member)

        response = self.client.get(self.queue_url())
        self.assertRedirects(
            response,
            "/admin/login/?next=/dashboard/moderation/",
            fetch_redirect_response=False,
        )

        response = self.post_action("track", self.pending_track.pk, "approve")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith("/admin/login/?next="))
        self.pending_track.refresh_from_db()
        self.assertEqual(self.pending_track.moderation_status, "PENDING")
        self.assertIsNone(self.pending_track.moderated_at)

    def test_staff_sees_pending_items_only(self):
        self.client.force_login(self.staff)

        response = self.client.get(self.queue_url())

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "dashboard/moderation_queue.html")
        track_ids = [track.pk for track in response.context["pending_tracks"]]
        self.assertEqual(track_ids[0], self.pending_track.pk)
        self.assertEqual(track_ids[1], self.second_pending_track.pk)
        self.assertNotIn(self.approved_track.pk, track_ids)
        profile_ids = [
            profile.pk for profile in response.context["pending_profiles"]
        ]
        self.assertIn(self.pending_profile.pk, profile_ids)

        self.assertContains(response, "Pending Track")
        self.assertContains(response, "pending-track.png")
        self.assertContains(response, "Suggestive (91.0%)")
        self.assertContains(response, "pendingmember")
        self.assertContains(response, "pending-profile.png")
        self.assertNotContains(response, "Approved Track")
        self.assertNotContains(response, "approved-track.png")
        self.assertNotContains(response, "approvedmember")
        self.assertNotContains(response, "approved-profile.png")

    def test_overview_links_to_queue(self):
        self.client.force_login(self.staff)

        response = self.client.get(reverse("dashboard:overview"))

        self.assertContains(response, 'href="/dashboard/moderation/"')
        self.assertContains(response, "Review moderation queue")

    def test_approve_track(self):
        self.client.force_login(self.staff)

        response = self.post_action("track", self.pending_track.pk, "approve")

        self.assertRedirects(response, self.queue_url())
        self.pending_track.refresh_from_db()
        self.assertEqual(self.pending_track.moderation_status, "APPROVED")
        self.assertIsNotNone(self.pending_track.moderated_at)
        # No scan ran, so the existing labels stay as they were.
        self.assertEqual(
            self.pending_track.moderation_labels,
            [{"Name": "Suggestive", "Confidence": 91.0}],
        )

    def test_reject_track(self):
        self.client.force_login(self.staff)

        response = self.post_action("track", self.pending_track.pk, "reject")

        self.assertRedirects(response, self.queue_url())
        self.pending_track.refresh_from_db()
        self.assertEqual(self.pending_track.moderation_status, "REJECTED")
        self.assertIsNotNone(self.pending_track.moderated_at)

    def test_approve_profile(self):
        self.client.force_login(self.staff)

        response = self.post_action(
            "profile", self.pending_profile.pk, "approve"
        )

        self.assertRedirects(response, self.queue_url())
        self.pending_profile.refresh_from_db()
        self.assertEqual(self.pending_profile.moderation_status, "APPROVED")
        self.assertIsNotNone(self.pending_profile.moderated_at)

    def test_reject_profile(self):
        self.client.force_login(self.staff)

        response = self.post_action(
            "profile", self.pending_profile.pk, "reject"
        )

        self.assertRedirects(response, self.queue_url())
        self.pending_profile.refresh_from_db()
        self.assertEqual(self.pending_profile.moderation_status, "REJECTED")
        self.assertIsNotNone(self.pending_profile.moderated_at)

    def test_rescan_allowed_track_approves_and_stores_labels(self):
        self.client.force_login(self.staff)
        labels = [{"Name": "Safe", "Confidence": 99.0}]

        with mock.patch(
            "dashboard.views.scan_image_bytes",
            return_value=(True, labels, False),
        ) as scan:
            response = self.post_action(
                "track", self.pending_track.pk, "rescan"
            )

        self.assertRedirects(response, self.queue_url())
        scan.assert_called_once()
        self.assertTrue(scan.call_args.args[0])
        self.pending_track.refresh_from_db()
        self.assertEqual(self.pending_track.moderation_status, "APPROVED")
        self.assertEqual(self.pending_track.moderation_labels, labels)
        self.assertIsNotNone(self.pending_track.moderated_at)

    def test_rescan_blocked_track_rejects_and_stores_labels(self):
        self.client.force_login(self.staff)
        labels = [{"Name": "Explicit Nudity", "Confidence": 99.0}]

        with mock.patch(
            "dashboard.views.scan_image_bytes",
            return_value=(False, labels, False),
        ):
            response = self.post_action(
                "track", self.pending_track.pk, "rescan"
            )

        self.assertRedirects(response, self.queue_url())
        self.pending_track.refresh_from_db()
        self.assertEqual(self.pending_track.moderation_status, "REJECTED")
        self.assertEqual(self.pending_track.moderation_labels, labels)
        self.assertIsNotNone(self.pending_track.moderated_at)

    def test_rescan_failed_track_stays_pending_without_labels(self):
        self.client.force_login(self.staff)

        with mock.patch(
            "dashboard.views.scan_image_bytes",
            return_value=(True, [], True),
        ):
            response = self.post_action(
                "track", self.pending_track.pk, "rescan"
            )

        self.assertRedirects(response, self.queue_url())
        self.pending_track.refresh_from_db()
        self.assertEqual(self.pending_track.moderation_status, "PENDING")
        self.assertIsNone(self.pending_track.moderation_labels)
        self.assertIsNotNone(self.pending_track.moderated_at)

    def test_rescan_exception_track_stays_pending_without_labels(self):
        self.client.force_login(self.staff)

        with mock.patch(
            "dashboard.views.scan_image_bytes",
            side_effect=RuntimeError("scan broke"),
        ):
            response = self.post_action(
                "track", self.pending_track.pk, "rescan"
            )

        self.assertRedirects(response, self.queue_url())
        self.pending_track.refresh_from_db()
        self.assertEqual(self.pending_track.moderation_status, "PENDING")
        self.assertIsNone(self.pending_track.moderation_labels)
        self.assertIsNotNone(self.pending_track.moderated_at)

    def test_rescan_profile_uses_same_outcomes(self):
        self.client.force_login(self.staff)
        labels = [{"Name": "Violence", "Confidence": 95.0}]

        with mock.patch(
            "dashboard.views.scan_image_bytes",
            return_value=(False, labels, False),
        ) as scan:
            response = self.post_action(
                "profile", self.pending_profile.pk, "rescan"
            )

        self.assertRedirects(response, self.queue_url())
        scan.assert_called_once()
        self.assertTrue(scan.call_args.args[0])
        self.pending_profile.refresh_from_db()
        self.assertEqual(self.pending_profile.moderation_status, "REJECTED")
        self.assertEqual(self.pending_profile.moderation_labels, labels)
        self.assertIsNotNone(self.pending_profile.moderated_at)

    def test_rescan_without_image_is_noop_with_warning(self):
        self.client.force_login(self.staff)

        with mock.patch("dashboard.views.scan_image_bytes") as scan:
            response = self.client.post(
                self.action_url("track", self.no_image_track.pk),
                {"action": "rescan"},
                follow=True,
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.redirect_chain, [(self.queue_url(), 302)])
        self.assertContains(response, "No image to re-scan")
        scan.assert_not_called()
        self.no_image_track.refresh_from_db()
        self.assertEqual(self.no_image_track.moderation_status, "PENDING")
        self.assertIsNone(self.no_image_track.moderated_at)

    def test_bad_id_returns_404(self):
        self.client.force_login(self.staff)

        response = self.post_action("track", 999999, "approve")

        self.assertEqual(response.status_code, 404)

    def test_bad_item_type_returns_404(self):
        self.client.force_login(self.staff)

        response = self.post_action("banana", 1, "approve")

        self.assertEqual(response.status_code, 404)

    def test_bad_action_returns_404(self):
        self.client.force_login(self.staff)

        response = self.post_action("track", self.pending_track.pk, "explode")

        self.assertEqual(response.status_code, 404)
        self.pending_track.refresh_from_db()
        self.assertEqual(self.pending_track.moderation_status, "PENDING")

    def test_action_get_method_not_allowed(self):
        self.client.force_login(self.staff)

        response = self.client.get(
            self.action_url("track", self.pending_track.pk)
        )

        self.assertEqual(response.status_code, 405)

    def test_empty_queue_message(self):
        Track.objects.filter(moderation_status="PENDING").update(
            moderation_status="APPROVED"
        )
        Profile.objects.filter(moderation_status="PENDING").update(
            moderation_status="APPROVED"
        )
        self.client.force_login(self.staff)

        response = self.client.get(self.queue_url())

        self.assertContains(response, "No tracks waiting for moderation.")
        self.assertContains(
            response, "No profile pictures waiting for moderation."
        )
