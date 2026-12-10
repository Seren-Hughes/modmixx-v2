from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.test import TestCase, override_settings
from django.urls import reverse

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


# The stream endpoint is how the browser gets same-origin audio bytes
# to decode for the waveform (S3 sends no CORS headers, so fetching the
# media URL directly fails). It must stay members-only, and must not
# hand pending/rejected audio to anyone but the track's owner.
@override_settings(STORAGES=TEST_STORAGES)
class TrackAudioStreamTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.owner = user_model.objects.create_user(
            "owner@example.com", "test-password-123"
        )
        self.other = user_model.objects.create_user(
            "other@example.com", "test-password-123"
        )

        # Real bytes in storage (a .wav, so the served content type
        # cannot pass by accident as the mp3 fallback).
        self.approved = self.make_track(
            "Approved Stream", "APPROVED", "tracks/approved.wav",
            b"approved-audio-bytes",
        )
        self.pending = self.make_track(
            "Pending Stream", "PENDING", "tracks/pending.wav",
            b"pending-audio-bytes",
        )
        self.rejected = self.make_track(
            "Rejected Stream", "REJECTED", "tracks/rejected.wav",
            b"rejected-audio-bytes",
        )

    def make_track(self, title, status, filename, payload):
        name = default_storage.save(filename, ContentFile(payload))
        return Track.objects.create(
            title=title,
            user=self.owner,
            audio_file=name,
            moderation_status=status,
        )

    def stream_url(self, track):
        return reverse(
            "track_audio_stream", kwargs={"slug": track.slug}
        )

    def response_bytes(self, response):
        if getattr(response, "streaming", False):
            return b"".join(response.streaming_content)
        return response.content

    # Anonymous users get sent to login, never audio bytes
    def test_anonymous_is_redirected_to_login(self):
        response = self.client.get(self.stream_url(self.approved))

        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response.url)

    # Any logged-in member can stream an approved track
    def test_non_owner_streams_approved_track(self):
        self.client.force_login(self.other)

        response = self.client.get(self.stream_url(self.approved))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "audio/wav")
        self.assertIn("inline", response["Content-Disposition"])
        self.assertEqual(
            self.response_bytes(response), b"approved-audio-bytes"
        )

    # Pending and rejected audio is the owner's preview only
    def test_non_owner_pending_track_is_not_found(self):
        self.client.force_login(self.other)

        response = self.client.get(self.stream_url(self.pending))

        self.assertEqual(response.status_code, 404)

    def test_non_owner_rejected_track_is_not_found(self):
        self.client.force_login(self.other)

        response = self.client.get(self.stream_url(self.rejected))

        self.assertEqual(response.status_code, 404)

    def test_owner_streams_own_pending_track(self):
        self.client.force_login(self.owner)

        response = self.client.get(self.stream_url(self.pending))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            self.response_bytes(response), b"pending-audio-bytes"
        )

    def test_owner_streams_own_rejected_track(self):
        self.client.force_login(self.owner)

        response = self.client.get(self.stream_url(self.rejected))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            self.response_bytes(response), b"rejected-audio-bytes"
        )

    def test_unknown_slug_is_not_found(self):
        self.client.force_login(self.owner)

        response = self.client.get(
            reverse(
                "track_audio_stream",
                kwargs={"slug": "no-such-track"},
            )
        )

        self.assertEqual(response.status_code, 404)

    # A track whose file is missing from storage 404s instead of
    # erroring, so the player's waveform just stays hidden.
    def test_missing_file_is_not_found(self):
        self.client.force_login(self.owner)
        track = Track.objects.create(
            title="Missing File Stream",
            user=self.owner,
            audio_file="tracks/missing.wav",
            moderation_status="APPROVED",
        )

        response = self.client.get(self.stream_url(track))

        self.assertEqual(response.status_code, 404)

    # The endpoint only reads, so POST is refused
    def test_post_is_not_allowed(self):
        self.client.force_login(self.owner)

        response = self.client.post(self.stream_url(self.approved))

        self.assertEqual(response.status_code, 405)
