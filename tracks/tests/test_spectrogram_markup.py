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
# between them. Since #75 the spectrogram is a detailed analysis view,
# so only the track detail page renders it; feed cards (server-side
# here, feed.js-built for infinite scroll) and profile players render
# none of it, and player.js no-ops when the elements are absent. The
# spectrogram itself is static since #74 (computed in player.js from
# the decoded buffer, never by touching the <audio> element); the JS
# is not exercised here (there is no JS test harness), so these tests
# pin the markup contract it relies on.
SPECTROGRAM_HOOKS = (
    "data-player-spectrogram-toggle",
    "data-player-spectrogram-canvas",
    "data-player-spectrogram",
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
        # Hidden until the toggle is pressed and player.js has decoded
        # the stream and drawn the static columns, so no-JS (native
        # controls) and still-decoding states show no empty strip and
        # playback is never waiting on the spectrogram.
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

    def assert_no_spectrogram_markup(self, response):
        self.assertEqual(response.status_code, 200)
        for hook in SPECTROGRAM_HOOKS:
            with self.subTest(hook=hook):
                self.assertNotContains(response, hook)
        self.assertNotContains(
            response, f'id="spectrogram-{self.track.slug}"'
        )

    def test_track_detail_renders_spectrogram_markup(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse(
                "track_detail", kwargs={"slug": self.track.slug}
            )
        )

        self.assert_spectrogram_markup(response)

    def test_feed_renders_no_spectrogram_markup(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("track_feed"))

        self.assert_no_spectrogram_markup(response)

    def test_profile_renders_no_spectrogram_markup(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("profile", kwargs={"username": "listener"})
        )

        self.assert_no_spectrogram_markup(response)
