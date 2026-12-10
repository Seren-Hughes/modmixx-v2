from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import Profile
from tracks.models import Track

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


# These tests lock in the feed rules: logged in only, approved tracks only
@override_settings(STORAGES=TEST_STORAGES)
class TrackFeedApiTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            "listener@example.com", "test-password-123"
        )
        profile, _ = Profile.objects.get_or_create(user=self.user)
        profile.username = "listener"
        profile.display_name = "Listener"
        profile.save()
        # Keep the cached profile in sync. Login saves it again and
        # would otherwise wipe the username and display name set above.
        self.user.profile = profile

        # One track per moderation status, so any leak is easy to spot
        self.approved = Track.objects.create(
            title="Approved Track",
            user=self.user,
            audio_file="tracks/approved.mp3",
            moderation_status="APPROVED",
        )
        self.pending = Track.objects.create(
            title="Pending Track",
            user=self.user,
            audio_file="tracks/pending.mp3",
            moderation_status="PENDING",
        )
        self.rejected = Track.objects.create(
            title="Rejected Track",
            user=self.user,
            audio_file="tracks/rejected.mp3",
            moderation_status="REJECTED",
        )

    # Anonymous users should be sent to login, not handed track data
    def test_anonymous_is_redirected_to_login(self):
        response = self.client.get(reverse("track_feed_api"))

        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response.url)

    # Pending and rejected tracks must stay out of the API response
    def test_logged_in_user_only_sees_approved_tracks(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("track_feed_api"))

        self.assertEqual(response.status_code, 200)
        titles = [track["title"] for track in response.json()["tracks"]]
        self.assertEqual(titles, ["Approved Track"])
        self.assertNotIn("Pending Track", titles)
        self.assertNotIn("Rejected Track", titles)
        self.assertEqual(
            response.json()["tracks"][0]["audio_url"],
            self.approved.audio_file.url,
        )

    # The API only reads the feed, so POST should be refused
    def test_logged_in_user_post_is_not_allowed(self):
        self.client.force_login(self.user)

        response = self.client.post(reverse("track_feed_api"))

        self.assertEqual(response.status_code, 405)

    # No audio file, so the form fails and the feed is re-rendered.
    # Mock the moderation services so tests never call the real APIs.
    def test_upload_error_renders_only_approved_tracks(self):
        self.client.force_login(self.user)

        with mock.patch(
            "tracks.forms.get_toxicity_score", return_value=0.0
        ), mock.patch(
            "tracks.forms.scan_image_bytes"
        ) as mock_scan:
            response = self.client.post(
                reverse("track_upload"),
                {"title": "Valid Title", "description": ""},
            )

        mock_scan.assert_not_called()
        self.assertEqual(response.status_code, 200)
        titles = [track.title for track in response.context["tracks"]]
        self.assertEqual(titles, ["Approved Track"])
        self.assertContains(response, "Approved Track")
        self.assertNotContains(response, "Pending Track")
        self.assertNotContains(response, "Rejected Track")

    # The navbar and profile share buttons land here, so ?share=1
    # must switch the upload modal on.
    def test_share_param_opens_upload_modal(self):
        self.client.force_login(self.user)

        response = self.client.get("/?share=1")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["show_upload_modal"])
        self.assertContains(response, 'data-show-modal="true"')

    # The profile button points at the same entry point. The navbar
    # renders one such link too, so the profile adds a second one.
    def test_profile_share_button_links_to_share_param(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("profile", args=["listener"]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'href="/?share=1"', count=2)
