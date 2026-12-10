import tempfile
import wave
from datetime import timedelta
from io import BytesIO
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import CustomUser, Profile
from challenges.models import MonthlyChallenge

from ..forms import TrackUploadForm
from ..models import Track

# Uploading real files needs a throwaway media folder, as in the
# moderation and audio validation tests.
TEST_STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": ("django.contrib.staticfiles.storage.StaticFilesStorage"),
    },
}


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


class ChallengeLinkTests(TestCase):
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

        self.today = timezone.localdate()

    def make_challenge(self, title, start_days, end_days):
        return MonthlyChallenge.objects.create(
            title=title,
            description="Make a track about summer.",
            rules="One track per member.",
            start_date=self.today + timedelta(days=start_days),
            end_date=self.today + timedelta(days=end_days),
        )

    def current_challenge(self):
        return self.make_challenge("June Challenge", -1, 30)

    def past_challenge(self):
        return self.make_challenge("May Challenge", -60, -30)

    def future_challenge(self):
        return self.make_challenge("July Challenge", 1, 30)

    def make_track(self, title="A track", challenge=None):
        return Track.objects.create(
            title=title,
            description="About this track",
            audio_file="tracks/old.wav",
            user=self.user,
            challenge=challenge,
            moderation_status="APPROVED",
        )

    def upload_form(self, challenge="", title="New track"):
        data = {
            "title": title,
            "description": "About this track",
            "challenge": challenge,
        }
        return TrackUploadForm(data, {"audio_file": wav_upload()})

    def save_upload(self, form):
        # The upload view sets the user this way before saving.
        track = form.save(commit=False)
        track.user = self.user
        track.save()
        return track

    def edit_form(self, track, challenge):
        data = {
            "title": track.title,
            "description": track.description,
            "challenge": challenge,
        }
        return TrackUploadForm(data, instance=track)

    # A new upload can link the challenge running today.
    def test_upload_with_current_challenge_saves_link(self):
        current = self.current_challenge()
        form = self.upload_form(challenge=str(current.pk))

        self.assertTrue(form.is_valid(), form.errors)
        track = self.save_upload(form)

        track.refresh_from_db()
        self.assertEqual(track.challenge, current)

    # The same link survives a real POST through the upload view.
    def test_upload_view_saves_challenge_link(self):
        current = self.current_challenge()
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("track_upload"),
            {
                "title": "Posted track",
                "description": "About this track",
                "challenge": str(current.pk),
                "audio_file": wav_upload(),
            },
        )

        self.assertEqual(response.status_code, 302)
        track = Track.objects.get(title="Posted track")
        self.assertEqual(track.challenge, current)
        self.assertEqual(
            response.url,
            reverse("track_detail", kwargs={"slug": track.slug}),
        )

    # Leaving the choice empty stores no link at all.
    def test_upload_without_challenge_saves_null(self):
        form = self.upload_form(challenge="")

        self.assertTrue(form.is_valid(), form.errors)
        track = self.save_upload(form)

        track.refresh_from_db()
        self.assertIsNone(track.challenge)

    # New uploads are offered only the running challenge, never a
    # past or future one.
    def test_new_upload_choices_only_offer_current_challenge(self):
        current = self.current_challenge()
        self.past_challenge()
        self.future_challenge()

        form = TrackUploadForm()
        field = form.fields["challenge"]

        self.assertEqual(list(field.queryset), [current])
        self.assertFalse(field.required)
        self.assertEqual(field.label, "Monthly challenge (optional)")
        self.assertEqual(field.widget.attrs.get("class"), "form-control")

    # A past challenge id posted on a new upload is refused, not
    # silently stored.
    def test_new_upload_rejects_past_challenge(self):
        past = self.past_challenge()
        form = self.upload_form(challenge=str(past.pk))

        self.assertFalse(form.is_valid())
        self.assertIn("challenge", form.errors)
        self.assertEqual(Track.objects.count(), 0)

    # Editing keeps the existing link available and valid even
    # after its window has passed, alongside the current one.
    def test_edit_keeps_past_challenge_in_choices(self):
        past = self.past_challenge()
        current = self.current_challenge()
        track = self.make_track(challenge=past)

        form = TrackUploadForm(instance=track)
        self.assertEqual(
            {c.pk for c in form.fields["challenge"].queryset},
            {past.pk, current.pk},
        )

        edit = self.edit_form(track, str(past.pk))
        self.assertTrue(edit.is_valid(), edit.errors)
        edit.save()

        track.refresh_from_db()
        self.assertEqual(track.challenge, past)

    # The empty choice on edit clears the link.
    def test_edit_can_clear_challenge(self):
        track = self.make_track(challenge=self.past_challenge())
        form = self.edit_form(track, "")

        self.assertTrue(form.is_valid(), form.errors)
        form.save()

        track.refresh_from_db()
        self.assertIsNone(track.challenge)

    # An edit can also move a track onto the current challenge.
    def test_edit_can_reassign_to_current_challenge(self):
        current = self.current_challenge()
        track = self.make_track(challenge=self.past_challenge())
        form = self.edit_form(track, str(current.pk))

        self.assertTrue(form.is_valid(), form.errors)
        form.save()

        track.refresh_from_db()
        self.assertEqual(track.challenge, current)

    # Removing a challenge unlinks its tracks instead of
    # deleting them: that is what SET_NULL is for.
    def test_deleting_challenge_unlinks_track(self):
        track = self.make_track(challenge=self.past_challenge())
        track.challenge.delete()

        track.refresh_from_db()
        self.assertIsNone(track.challenge)

    def test_feed_badges_linked_track_only(self):
        current = self.current_challenge()
        self.make_track(title="Linked track", challenge=current)
        self.make_track(title="Plain track")
        self.client.force_login(self.user)

        response = self.client.get(reverse("track_feed"))

        self.assertContains(response, "Monthly challenge entry", count=1)
        # The upload modal offers the running challenge.
        self.assertContains(response, 'name="challenge"')
        self.assertContains(response, current.title)

    def test_feed_without_link_shows_no_badge(self):
        self.make_track(title="Plain track")
        self.client.force_login(self.user)

        response = self.client.get(reverse("track_feed"))

        self.assertNotContains(response, "Monthly challenge entry")

    def test_track_detail_badges_linked_track(self):
        track = self.make_track(challenge=self.past_challenge())
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("track_detail", kwargs={"slug": track.slug})
        )

        self.assertContains(response, "Monthly challenge entry")

    def test_track_detail_without_link_shows_no_badge(self):
        track = self.make_track()
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("track_detail", kwargs={"slug": track.slug})
        )

        self.assertNotContains(response, "Monthly challenge entry")

    # The edit page renders the field with the existing (past)
    # challenge selected, so it can be kept, cleared or changed.
    def test_edit_page_renders_challenge_field(self):
        past = self.past_challenge()
        track = self.make_track(challenge=past)
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("track_edit", kwargs={"slug": track.slug})
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="challenge"')
        self.assertContains(response, past.title)
