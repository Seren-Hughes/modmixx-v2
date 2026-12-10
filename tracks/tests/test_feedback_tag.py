import tempfile
import wave
from io import BytesIO
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import CustomUser, Profile

from ..forms import TrackUploadForm
from ..models import Track

# Uploading real files needs a throwaway media folder, as in the
# challenge link tests.
TEST_STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": ("django.contrib.staticfiles.storage.StaticFilesStorage"),
    },
}

FEEDBACK_BADGE = '<span class="badge bg-primary">Feedback wanted</span>'


def wav_bytes():
    # A real one-second WAV, so the upload path parses actual audio.
    buffer = BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(8000)
        wav.writeframes(b"\x00\x00" * 8000)
    return buffer.getvalue()


def wav_upload(name="song.wav"):
    return SimpleUploadedFile(name, wav_bytes(), content_type="audio/wav")


class FeedbackTagTests(TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        override = override_settings(
            STORAGES=TEST_STORAGES,
            MEDIA_ROOT=self.temp_dir.name,
        )
        override.enable()
        self.addCleanup(override.disable)

        # Moderation is not under test and must never call the
        # real Perspective or Rekognition services.
        toxicity = mock.patch(
            "tracks.forms.get_toxicity_score", return_value=0.0
        )
        toxicity.start()
        self.addCleanup(toxicity.stop)
        scan = mock.patch(
            "tracks.forms.scan_image_bytes",
            return_value=(True, [], False),
        )
        scan.start()
        self.addCleanup(scan.stop)

        self.user = CustomUser.objects.create_user(
            email="owner@example.com", password="test-pass-123"
        )
        profile, _ = Profile.objects.get_or_create(user=self.user)
        profile.username = "owner"
        profile.display_name = "Owner"
        profile.save()
        # Keep the cached profile in sync. Login saves the user
        # again and would otherwise wipe the values set above.
        self.user.profile = profile

    def make_track(
        self,
        title="A track",
        feedback_wanted=False,
        moderation_status="APPROVED",
    ):
        return Track.objects.create(
            title=title,
            description="About this track",
            audio_file="tracks/old.wav",
            user=self.user,
            feedback_wanted=feedback_wanted,
            moderation_status=moderation_status,
        )

    def upload_form(self, feedback_wanted=False, title="New track"):
        data = {
            "title": title,
            "description": "About this track",
            "challenge": "",
        }
        # A browser sends the key only when the box is ticked.
        if feedback_wanted:
            data["feedback_wanted"] = "true"
        return TrackUploadForm(data, {"audio_file": wav_upload()})

    def save_upload(self, form):
        # The upload view sets the user this way before saving.
        track = form.save(commit=False)
        track.user = self.user
        track.save()
        return track

    def edit_form(self, track, feedback_wanted):
        data = {
            "title": track.title,
            "description": track.description,
            "challenge": "",
        }
        if feedback_wanted:
            data["feedback_wanted"] = "true"
        return TrackUploadForm(data, instance=track)

    # Ticking the box on upload stores True.
    def test_upload_with_feedback_wanted_saves_true(self):
        form = self.upload_form(feedback_wanted=True)

        self.assertTrue(form.is_valid(), form.errors)
        track = self.save_upload(form)

        track.refresh_from_db()
        self.assertTrue(track.feedback_wanted)

    # Leaving it unticked on upload stores False.
    def test_upload_without_feedback_wanted_saves_false(self):
        form = self.upload_form(feedback_wanted=False)

        self.assertTrue(form.is_valid(), form.errors)
        track = self.save_upload(form)

        track.refresh_from_db()
        self.assertFalse(track.feedback_wanted)

    # The same tick survives a real POST through the upload view.
    def test_upload_view_saves_feedback_wanted(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("track_upload"),
            {
                "title": "Posted track",
                "description": "About this track",
                "challenge": "",
                "feedback_wanted": "true",
                "audio_file": wav_upload(),
            },
        )

        self.assertEqual(response.status_code, 302)
        track = Track.objects.get(title="Posted track")
        self.assertTrue(track.feedback_wanted)

    # Ticking the box on edit switches the flag on.
    def test_edit_can_turn_feedback_wanted_on(self):
        track = self.make_track(feedback_wanted=False)
        form = self.edit_form(track, feedback_wanted=True)

        self.assertTrue(form.is_valid(), form.errors)
        form.save()

        track.refresh_from_db()
        self.assertTrue(track.feedback_wanted)

    # Unticking it on edit clears the flag again, rather than
    # leaving the old value in place.
    def test_edit_can_turn_feedback_wanted_off(self):
        track = self.make_track(feedback_wanted=True)
        form = self.edit_form(track, feedback_wanted=False)

        self.assertTrue(form.is_valid(), form.errors)
        form.save()

        track.refresh_from_db()
        self.assertFalse(track.feedback_wanted)

    def test_feed_badges_tagged_track_only(self):
        self.make_track(title="Tagged track", feedback_wanted=True)
        self.make_track(title="Plain track")
        self.client.force_login(self.user)

        response = self.client.get(reverse("track_feed"))

        self.assertContains(response, FEEDBACK_BADGE, count=1)
        # The upload modal offers the checkbox with its help text.
        self.assertContains(response, 'name="feedback_wanted"')
        self.assertContains(response, "Feedback Wanted")
        self.assertContains(response, "constructive feedback")

    def test_feed_without_tag_shows_no_badge(self):
        self.make_track(title="Plain track")
        self.client.force_login(self.user)

        response = self.client.get(reverse("track_feed"))

        self.assertNotContains(response, FEEDBACK_BADGE)

    def test_track_detail_badges_tagged_track(self):
        track = self.make_track(feedback_wanted=True)
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("track_detail", kwargs={"slug": track.slug})
        )

        self.assertContains(response, FEEDBACK_BADGE)

    def test_track_detail_without_tag_shows_no_badge(self):
        track = self.make_track()
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("track_detail", kwargs={"slug": track.slug})
        )

        self.assertNotContains(response, FEEDBACK_BADGE)

    # The filter only ever narrows the approved feed: a pending
    # track asking for feedback stays out just like an untagged one.
    def test_feed_filter_shows_only_tagged_approved_tracks(self):
        self.make_track(title="Tagged track", feedback_wanted=True)
        self.make_track(title="Plain track")
        self.make_track(
            title="Pending tagged track",
            feedback_wanted=True,
            moderation_status="PENDING",
        )
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("track_feed"), {"feedback_wanted": "1"}
        )

        titles = [track.title for track in response.context["tracks"]]
        self.assertEqual(titles, ["Tagged track"])
        self.assertNotContains(response, "Plain track")
        self.assertNotContains(response, "Pending tagged track")
        # The active filter is shown with a way back to the full feed.
        self.assertContains(response, "Feedback wanted only")
        self.assertContains(response, "Clear filter")
        self.assertContains(response, 'aria-current="true"')

    def test_feed_without_filter_shows_every_approved_track(self):
        self.make_track(title="Tagged track", feedback_wanted=True)
        self.make_track(title="Plain track")
        self.client.force_login(self.user)

        response = self.client.get(reverse("track_feed"))

        titles = sorted(
            track.title for track in response.context["tracks"]
        )
        self.assertEqual(titles, ["Plain track", "Tagged track"])
        self.assertContains(response, "?feedback_wanted=1")
        self.assertNotContains(response, "Clear filter")

    def test_feed_api_filter_and_field(self):
        self.make_track(title="Tagged track", feedback_wanted=True)
        self.make_track(title="Plain track")
        self.client.force_login(self.user)

        filtered = self.client.get(
            reverse("track_feed_api"), {"feedback_wanted": "1"}
        )

        self.assertEqual(filtered.status_code, 200)
        tracks = filtered.json()["tracks"]
        self.assertEqual([t["title"] for t in tracks], ["Tagged track"])
        self.assertIs(tracks[0]["feedback_wanted"], True)

        unfiltered = self.client.get(reverse("track_feed_api"))
        by_title = {
            t["title"]: t["feedback_wanted"]
            for t in unfiltered.json()["tracks"]
        }
        self.assertEqual(
            by_title, {"Tagged track": True, "Plain track": False}
        )

    # The edit page renders the checkbox, ticked for a track that
    # is already asking for feedback.
    def test_edit_page_renders_feedback_wanted_checkbox(self):
        track = self.make_track(feedback_wanted=True)
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("track_edit", kwargs={"slug": track.slug})
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="feedback_wanted"')
        self.assertContains(response, "Feedback Wanted")
        self.assertRegex(
            response.content.decode(),
            r'name="feedback_wanted"[^>]*checked',
        )
