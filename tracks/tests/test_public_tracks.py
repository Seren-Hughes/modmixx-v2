import tempfile
import wave
from io import BytesIO
from unittest import mock

from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import CustomUser, Profile
from comments.models import Comment

from ..forms import TrackUploadForm
from ..models import Track

# Uploading real files needs a throwaway media folder, as in the
# feedback tag tests.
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


def make_user(email, username):
    user = CustomUser.objects.create_user(
        email=email, password="test-pass-123"
    )
    profile, _ = Profile.objects.get_or_create(user=user)
    profile.username = username
    profile.display_name = username.title()
    profile.save()
    # Keep the cached profile in sync. Login saves the user again
    # and would otherwise wipe the values set above.
    user.profile = profile
    return user


class PublicTrackTestCase(TestCase):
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

        self.owner = make_user("owner@example.com", "owner")
        self.fan = make_user("fan@example.com", "fan")

        self.public_approved = self.make_track(
            "Public Approved", "APPROVED", True, b"public-approved"
        )
        self.private_approved = self.make_track(
            "Private Approved", "APPROVED", False, b"private-approved"
        )
        self.public_pending = self.make_track(
            "Public Pending", "PENDING", True, b"public-pending",
            with_image=True,
        )
        self.public_rejected = self.make_track(
            "Public Rejected", "REJECTED", True, b"public-rejected"
        )

        Comment.objects.create(
            user=self.fan,
            track=self.public_approved,
            content="A signed-in opinion",
        )

    def make_track(
        self, title, status, is_public, payload, with_image=False
    ):
        # Real bytes in storage (a .wav, so the served content type
        # cannot pass by accident as the mp3 fallback).
        filename = f"tracks/{title.lower().replace(' ', '-')}.wav"
        name = default_storage.save(filename, ContentFile(payload))
        image_name = None
        if with_image:
            # The owner view of a pending track renders its artwork,
            # so this one needs a file to render.
            image_name = default_storage.save(
                f"track_images/{title.lower().replace(' ', '-')}.jpg",
                ContentFile(b"fake-image-bytes"),
            )
        return Track.objects.create(
            title=title,
            description="About this track",
            audio_file=name,
            track_image=image_name,
            user=self.owner,
            is_public=is_public,
            moderation_status=status,
        )

    def detail_url(self, track):
        return reverse("track_detail", kwargs={"slug": track.slug})

    def stream_url(self, track):
        return reverse(
            "track_audio_stream", kwargs={"slug": track.slug}
        )

    def response_bytes(self, response):
        if getattr(response, "streaming", False):
            return b"".join(response.streaming_content)
        return response.content


class PublicTrackDetailTests(PublicTrackTestCase):
    # Tracks stay members-only until the owner opts in.
    def test_new_track_is_private_by_default(self):
        track = Track.objects.create(
            title="Plain Track", user=self.owner
        )
        self.assertFalse(track.is_public)

    # A public, approved track opens for anonymous visitors, player
    # and comments included, but the action forms (like, report,
    # comment, reply) are members-only, so none of them render.
    def test_anonymous_public_approved_track_opens_read_only(self):
        response = self.client.get(self.detail_url(self.public_approved))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Public Approved")
        self.assertContains(response, "A signed-in opinion")
        self.assertContains(response, "data-audio-player")
        self.assertContains(response, "data-player-spectrogram-toggle")
        self.assertNotContains(response, 'id="comment-form"')
        self.assertNotContains(response, "data-like-form")
        self.assertNotContains(response, 'id="report-form"')
        self.assertNotContains(response, "reply-form")
        self.assertContains(response, "Sign in")

    # A private approved track sends anonymous visitors to login,
    # as every track page did before public tracks existed.
    def test_anonymous_private_approved_track_redirects_to_login(self):
        response = self.client.get(
            self.detail_url(self.private_approved)
        )

        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response.url)

    # Public is not enough on its own: pending and rejected public
    # tracks stay hidden from anonymous visitors. They get the same
    # login redirect as a private track, rather than a 404.
    def test_anonymous_public_pending_track_redirects_to_login(self):
        response = self.client.get(self.detail_url(self.public_pending))

        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response.url)

    def test_anonymous_public_rejected_track_redirects_to_login(self):
        response = self.client.get(self.detail_url(self.public_rejected))

        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response.url)

    # A hand-made anonymous comment POST (the form is hidden, but
    # the endpoint is reachable) goes to login and saves nothing.
    def test_anonymous_comment_post_redirects_and_saves_nothing(self):
        response = self.client.post(
            self.detail_url(self.public_approved),
            {"content": "Sneaky anonymous comment"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response.url)
        self.assertEqual(Comment.objects.count(), 1)

    # Logged-in behaviour is unchanged: members still see every
    # track, private or pending, with the action forms rendered.
    def test_logged_in_stranger_sees_private_track_with_forms(self):
        self.client.force_login(self.fan)

        response = self.client.get(
            self.detail_url(self.private_approved)
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="comment-form"')
        self.assertContains(response, "data-like-form")

    def test_logged_in_stranger_sees_public_pending_track(self):
        self.client.force_login(self.fan)

        response = self.client.get(self.detail_url(self.public_pending))

        self.assertEqual(response.status_code, 200)

    def test_owner_sees_own_public_pending_track(self):
        self.client.force_login(self.owner)

        response = self.client.get(self.detail_url(self.public_pending))

        self.assertEqual(response.status_code, 200)


class PublicTrackStreamTests(PublicTrackTestCase):
    # The waveform proxy follows the track page rule: anonymous
    # visitors stream public, approved audio and nothing else.
    def test_anonymous_streams_public_approved_track(self):
        response = self.client.get(self.stream_url(self.public_approved))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "audio/wav")
        self.assertEqual(
            self.response_bytes(response), b"public-approved"
        )

    def test_anonymous_private_approved_track_redirects_to_login(self):
        response = self.client.get(
            self.stream_url(self.private_approved)
        )

        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response.url)

    def test_anonymous_public_pending_track_redirects_to_login(self):
        response = self.client.get(self.stream_url(self.public_pending))

        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response.url)

    def test_anonymous_public_rejected_track_redirects_to_login(self):
        response = self.client.get(self.stream_url(self.public_rejected))

        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response.url)

    def test_anonymous_unknown_slug_is_not_found(self):
        response = self.client.get(
            reverse(
                "track_audio_stream",
                kwargs={"slug": "no-such-track"},
            )
        )

        self.assertEqual(response.status_code, 404)

    # Logged-in rules are unchanged: approved streams for members,
    # pending is the owner's preview only.
    def test_logged_in_stranger_streams_private_approved_track(self):
        self.client.force_login(self.fan)

        response = self.client.get(
            self.stream_url(self.private_approved)
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            self.response_bytes(response), b"private-approved"
        )

    def test_logged_in_stranger_public_pending_track_is_not_found(self):
        self.client.force_login(self.fan)

        response = self.client.get(self.stream_url(self.public_pending))

        self.assertEqual(response.status_code, 404)

    def test_owner_streams_own_public_pending_track(self):
        self.client.force_login(self.owner)

        response = self.client.get(self.stream_url(self.public_pending))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            self.response_bytes(response), b"public-pending"
        )


class PublicTrackFormTests(PublicTrackTestCase):
    def upload_form(self, is_public=False, title="New track"):
        data = {
            "title": title,
            "description": "About this track",
            "challenge": "",
        }
        # A browser sends the key only when the box is ticked.
        if is_public:
            data["is_public"] = "true"
        return TrackUploadForm(data, {"audio_file": wav_upload()})

    def save_upload(self, form):
        # The upload view sets the user this way before saving.
        track = form.save(commit=False)
        track.user = self.owner
        track.save()
        return track

    def edit_form(self, track, is_public):
        data = {
            "title": track.title,
            "description": track.description,
            "challenge": "",
        }
        if is_public:
            data["is_public"] = "true"
        return TrackUploadForm(data, instance=track)

    # Ticking the box on upload stores True.
    def test_upload_with_is_public_saves_true(self):
        form = self.upload_form(is_public=True)

        self.assertTrue(form.is_valid(), form.errors)
        track = self.save_upload(form)

        track.refresh_from_db()
        self.assertTrue(track.is_public)

    # Leaving it unticked on upload stores False.
    def test_upload_without_is_public_saves_false(self):
        form = self.upload_form(is_public=False)

        self.assertTrue(form.is_valid(), form.errors)
        track = self.save_upload(form)

        track.refresh_from_db()
        self.assertFalse(track.is_public)

    # The same tick survives a real POST through the upload view.
    def test_upload_view_saves_is_public(self):
        self.client.force_login(self.owner)

        response = self.client.post(
            reverse("track_upload"),
            {
                "title": "Posted public track",
                "description": "About this track",
                "challenge": "",
                "is_public": "true",
                "audio_file": wav_upload(),
            },
        )

        self.assertEqual(response.status_code, 302)
        track = Track.objects.get(title="Posted public track")
        self.assertTrue(track.is_public)

    def make_editable_track(self, is_public):
        # A dummy filename, as in the feedback tag tests: saving an
        # edit parses the existing audio, and a real file in the
        # temp folder stays locked for cleanup on Windows.
        return Track.objects.create(
            title="Editable track",
            description="About this track",
            audio_file="tracks/old.wav",
            user=self.owner,
            is_public=is_public,
            moderation_status="APPROVED",
        )

    # Ticking the box on edit switches the flag on.
    def test_edit_can_turn_is_public_on(self):
        track = self.make_editable_track(is_public=False)
        form = self.edit_form(track, is_public=True)

        self.assertTrue(form.is_valid(), form.errors)
        form.save()

        track.refresh_from_db()
        self.assertTrue(track.is_public)

    # Unticking it on edit clears the flag again, rather than
    # leaving the old value in place.
    def test_edit_can_turn_is_public_off(self):
        track = self.make_editable_track(is_public=True)
        form = self.edit_form(track, is_public=False)

        self.assertTrue(form.is_valid(), form.errors)
        form.save()

        track.refresh_from_db()
        self.assertFalse(track.is_public)

    # The upload modal offers the checkbox with its help text.
    def test_feed_upload_modal_renders_is_public_checkbox(self):
        self.client.force_login(self.owner)

        response = self.client.get(reverse("track_feed"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="is_public"')
        self.assertContains(response, "Public track")
        self.assertContains(response, "Anyone with the link")

    # The edit page renders the checkbox, ticked for a track that
    # is already public.
    def test_edit_page_renders_is_public_checkbox_checked(self):
        self.client.force_login(self.owner)

        response = self.client.get(
            reverse(
                "track_edit", kwargs={"slug": self.public_approved.slug}
            )
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="is_public"')
        self.assertContains(response, "Public track")
        self.assertRegex(
            response.content.decode(),
            r'name="is_public"[^>]*checked',
        )
