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

# player.js enhances by these hooks: the waveform container/canvas and
# the same-origin stream URL it fetches for decoding. The JS itself is
# not exercised here (there is no JS test harness); these tests pin
# the markup contract it relies on, on every surface that renders a
# player (feed cards are covered server-side; feed.js builds the same
# markup for infinite-scroll cards).
WAVEFORM_HOOKS = (
    "data-player-waveform",
    "data-player-waveform-canvas",
)


@override_settings(STORAGES=TEST_STORAGES)
class WaveformMarkupTests(TestCase):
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

        self.track = Track.objects.create(
            title="Waveform Track",
            user=self.user,
            audio_file="tracks/waveform.wav",
            moderation_status="APPROVED",
        )
        self.stream_url = reverse(
            "track_audio_stream", kwargs={"slug": self.track.slug}
        )

    def assert_waveform_markup(self, response):
        self.assertEqual(response.status_code, 200)
        for hook in WAVEFORM_HOOKS:
            with self.subTest(hook=hook):
                self.assertContains(response, hook)
        # The stream URL player.js fetches (same-origin proxy; the S3
        # media URL would fail CORS in fetch()).
        self.assertContains(
            response, f'data-audio-stream-url="{self.stream_url}"'
        )
        # Hidden until player.js enhances the player and peaks load,
        # so no-JS and decode-failure states show no empty strip.
        self.assertContains(response, "data-player-waveform\n")

    def test_feed_renders_waveform_markup(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("track_feed"))

        self.assert_waveform_markup(response)

    def test_track_detail_renders_waveform_markup(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse(
                "track_detail", kwargs={"slug": self.track.slug}
            )
        )

        self.assert_waveform_markup(response)

    def test_profile_renders_waveform_markup(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("profile", kwargs={"username": "listener"})
        )

        self.assert_waveform_markup(response)
