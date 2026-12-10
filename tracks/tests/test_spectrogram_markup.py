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

# player.js enhances by these hooks: the spectrogram toggle in the
# controls, its hidden canvas container, and the aria-controls pairing
# between them. The JS itself is not exercised here (there is no JS
# test harness; the live analyser behaviour needs a browser); these
# tests pin the markup contract it relies on, on every surface that
# renders a player (feed cards are covered server-side; feed.js builds
# the same markup for infinite-scroll cards).
SPECTROGRAM_HOOKS = (
    "data-player-spectrogram-toggle",
    "data-player-spectrogram-canvas",
)


@override_settings(STORAGES=TEST_STORAGES)
class SpectrogramMarkupTests(TestCase):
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
            title="Spectrogram Track",
            user=self.user,
            audio_file="tracks/spectrogram.wav",
            moderation_status="APPROVED",
        )

    def assert_spectrogram_markup(self, response):
        self.assertEqual(response.status_code, 200)
        for hook in SPECTROGRAM_HOOKS:
            with self.subTest(hook=hook):
                self.assertContains(response, hook)
        # Hidden until player.js routes playback through the blob
        # graph and the toggle is pressed, so no-JS and small-screen
        # states show no empty spectrogram strip.
        self.assertContains(response, "data-player-spectrogram\n")
        # The toggle names the track and starts unpressed; player.js
        # flips aria-pressed and the label when toggled.
        self.assertContains(
            response,
            'aria-label="Show spectrogram for Spectrogram Track"',
        )
        self.assertContains(
            response,
            f'aria-controls="spectrogram-{self.track.slug}"',
        )
        self.assertContains(
            response,
            f'id="spectrogram-{self.track.slug}"',
        )

    def test_feed_renders_spectrogram_markup(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("track_feed"))

        self.assert_spectrogram_markup(response)

    def test_track_detail_renders_spectrogram_markup(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse(
                "track_detail", kwargs={"slug": self.track.slug}
            )
        )

        self.assert_spectrogram_markup(response)

    def test_profile_renders_spectrogram_markup(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("profile", kwargs={"username": "listener"})
        )

        self.assert_spectrogram_markup(response)
