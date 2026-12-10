import contextlib
import tempfile
from datetime import timedelta
from io import BytesIO, StringIO
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from accounts.models import CustomUser, Profile

from .forms import TrackUploadForm
from .models import Track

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

# The moderation tests upload real files, so they need a temp folder
MODERATION_TEST_STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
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


def png_upload(name="new.png"):
    buffer = BytesIO()
    Image.new("RGB", (1, 1), color="white").save(
        buffer, format="PNG"
    )
    return SimpleUploadedFile(
        name, buffer.getvalue(), content_type="image/png"
    )


class TrackModerationPreservationTests(TestCase):
    def setUp(self):
        # Keep uploads off S3 and use a throwaway media folder.
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        override = override_settings(
            STORAGES=MODERATION_TEST_STORAGES,
            MEDIA_ROOT=self.temp_dir.name,
        )
        override.enable()
        self.addCleanup(override.disable)

        toxicity = mock.patch(
            "tracks.forms.get_toxicity_score", return_value=0.0
        )
        toxicity.start()
        self.addCleanup(toxicity.stop)

        user = CustomUser.objects.create_user(
            email="bob@example.com", password="test-pass-123"
        )
        self.track = Track.objects.create(
            title="Old title",
            description="About this track",
            audio_file="tracks/old.mp3",
            track_image="track_images/old.png",
            user=user,
        )
        self.moderated_at = timezone.now() - timedelta(days=1)
        Track.objects.filter(pk=self.track.pk).update(
            moderation_status="REJECTED",
            moderation_labels=[{"Name": "Violence"}],
            moderated_at=self.moderated_at,
        )
        self.track.refresh_from_db()
        self.moderated_at = self.track.moderated_at

        # No audio file on disk: the form handles a missing file when
        # working out duration, and an open handle blocks temp cleanup.
        media = Path(self.temp_dir.name)
        (media / "track_images").mkdir(parents=True, exist_ok=True)
        (media / "track_images" / "old.png").write_bytes(b"old image")

    def form_data(self, **overrides):
        data = {
            "title": "Old title",
            "description": "About this track",
        }
        data.update(overrides)
        return data

    # A title-only edit should not approve an image rejected by a reviewer.
    def test_title_only_edit_keeps_rejected_status(self):
        with mock.patch("tracks.forms.scan_image_bytes") as scan:
            form = TrackUploadForm(
                self.form_data(title="New title"),
                instance=self.track,
            )
            self.assertTrue(form.is_valid(), form.errors)
            form.save()
            scan.assert_not_called()

        self.track.refresh_from_db()
        self.assertEqual(self.track.title, "New title")
        self.assertEqual(self.track.moderation_status, "REJECTED")
        self.assertEqual(
            self.track.moderation_labels, [{"Name": "Violence"}]
        )
        self.assertEqual(self.track.moderated_at, self.moderated_at)

    # Uploading a replacement image should still apply the scan result.
    def test_new_image_applies_moderation_result(self):
        with mock.patch(
            "tracks.forms.scan_image_bytes",
            return_value=(True, [], False),
        ) as scan:
            form = TrackUploadForm(
                self.form_data(),
                {"track_image": png_upload()},
                instance=self.track,
            )
            self.assertTrue(form.is_valid(), form.errors)
            form.save()
            scan.assert_called_once()

        self.track.refresh_from_db()
        self.assertEqual(self.track.moderation_status, "APPROVED")
        self.assertEqual(self.track.moderation_labels, [])
        self.assertGreater(self.track.moderated_at, self.moderated_at)


# Direct links to the delete URL used to hit a missing template,
# so the confirmation page and the POST behind it both need cover.
@override_settings(STORAGES=TEST_STORAGES)
class TrackDeleteTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.owner = user_model.objects.create_user(
            "owner@example.com", "test-password-123"
        )
        profile, _ = Profile.objects.get_or_create(user=self.owner)
        profile.username = "owner"
        profile.save()
        self.owner.profile = profile

        self.other = user_model.objects.create_user(
            "other@example.com", "test-password-123"
        )
        other_profile, _ = Profile.objects.get_or_create(user=self.other)
        other_profile.username = "other"
        other_profile.save()
        self.other.profile = other_profile

        self.track = Track.objects.create(
            title="Delete Me",
            user=self.owner,
            audio_file="tracks/delete-me.mp3",
            moderation_status="APPROVED",
        )

    # The owner opening the delete URL gets a working confirmation page.
    def test_owner_get_shows_confirmation_page(self):
        self.client.force_login(self.owner)

        response = self.client.get(
            reverse("track_delete", args=[self.track.slug])
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response, "tracks/track_delete_confirm.html"
        )
        self.assertContains(response, "Delete Me")
        self.assertContains(response, "<form")
        self.assertTrue(Track.objects.filter(pk=self.track.pk).exists())

    # Someone else's track looks like it is not there at all.
    def test_non_owner_get_is_404(self):
        self.client.force_login(self.other)

        response = self.client.get(
            reverse("track_delete", args=[self.track.slug])
        )

        self.assertEqual(response.status_code, 404)

    # The modal forms POST here, so that path must keep deleting.
    def test_owner_post_deletes_track(self):
        self.client.force_login(self.owner)

        response = self.client.post(
            reverse("track_delete", args=[self.track.slug])
        )

        self.assertEqual(response.status_code, 302)
        self.assertRedirects(response, reverse("track_feed"))
        self.assertFalse(Track.objects.filter(pk=self.track.pk).exists())

    # A non-owner POST must not be able to delete the track.
    def test_non_owner_post_is_404_and_keeps_track(self):
        self.client.force_login(self.other)

        response = self.client.post(
            reverse("track_delete", args=[self.track.slug])
        )

        self.assertEqual(response.status_code, 404)
        self.assertTrue(Track.objects.filter(pk=self.track.pk).exists())


# A Perspective failure should fail open, and the log must not carry the
# keyed URL that requests puts in exception messages.
class PerspectiveFailureLoggingTests(SimpleTestCase):
    def setUp(self):
        self.form = TrackUploadForm()
        self.secret_url = (
            "https://commentanalyzer.googleapis.com/"
            "v1alpha1/comments:analyze?key=fake-perspective-key"
        )

    def test_title_failure_fails_open_without_logging_key(self):
        self.form.cleaned_data = {"title": "Good title"}
        error = RuntimeError(f"request failed for {self.secret_url}")
        with mock.patch(
            "tracks.forms.get_toxicity_score", side_effect=error
        ):
            with self.assertLogs("tracks.forms", level="WARNING") as logs:
                result = self.form.clean_title()

        self.assertEqual(result, "Good title")
        output = "\n".join(logs.output)
        self.assertIn("RuntimeError", output)
        self.assertNotIn("fake-perspective-key", output)
        self.assertNotIn("commentanalyzer.googleapis.com", output)

    def test_description_failure_fails_open_without_logging_key(self):
        self.form.cleaned_data = {"description": "Some good details"}
        error = RuntimeError(f"request failed for {self.secret_url}")
        with mock.patch(
            "tracks.forms.get_toxicity_score", side_effect=error
        ):
            with self.assertLogs("tracks.forms", level="WARNING") as logs:
                result = self.form.clean_description()

        self.assertEqual(result, "Some good details")
        output = "\n".join(logs.output)
        self.assertIn("RuntimeError", output)
        self.assertNotIn("fake-perspective-key", output)


# Rekognition gets bounded timeouts too, and a failed scan still fails open.
@override_settings(
    REKOGNITION_ACCESS_KEY="fake-rekognition-key",
    REKOGNITION_SECRET="fake-rekognition-secret",
)
class RekognitionFailureTests(SimpleTestCase):
    def test_failed_scan_fails_open_without_logging_key(self):
        from .services.moderation import scan_image_bytes

        client = mock.Mock()
        client.detect_moderation_labels.side_effect = RuntimeError(
            "scan failed for fake-rekognition-key"
        )
        stdout = StringIO()
        with mock.patch(
            "tracks.services.moderation.boto3.client",
            return_value=client,
        ) as boto_client:
            with contextlib.redirect_stdout(stdout):
                with self.assertLogs(
                    "tracks.services.moderation", level="WARNING"
                ) as logs:
                    result = scan_image_bytes(b"image bytes")

        self.assertEqual(result, (True, [], True))
        output = "\n".join(logs.output)
        self.assertIn("RuntimeError", output)
        self.assertNotIn("fake-rekognition-key", output)
        self.assertNotIn("fake-rekognition-key", stdout.getvalue())

        # The client is created with timeouts, so calls cannot hang.
        config = boto_client.call_args.kwargs["config"]
        self.assertEqual(config.connect_timeout, 3)
        self.assertEqual(config.read_timeout, 5)
