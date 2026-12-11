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

# player.js binds by these hooks, so every surface must render all of
# them. The JS itself is not exercised here (there is no JS test
# harness); these tests pin the contract it relies on. The playback
# speed control was removed everywhere (#78), so no surface renders
# data-player-rate; the spectrogram is detail-only (#75) and is
# pinned in test_spectrogram_markup.py.
PLAYER_HOOKS = (
    "data-audio-player",
    "data-audio-element",
    "data-player-toggle",
    "data-player-seek",
    "data-player-elapsed",
    "data-player-remaining",
    "data-player-mute",
    "data-player-volume",
    "data-player-announcer",
    "data-player-error",
)


@override_settings(STORAGES=TEST_STORAGES)
class PlayerMarkupTests(TestCase):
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

        # A wav file, so the MIME type cannot pass by accident as mp3
        self.track = Track.objects.create(
            title="Player Track",
            user=self.user,
            audio_file="tracks/player.wav",
            moderation_status="APPROVED",
        )

    def assert_player_markup(self, response):
        self.assertEqual(response.status_code, 200)
        for hook in PLAYER_HOOKS:
            with self.subTest(hook=hook):
                self.assertContains(response, hook)
        # The shared controller and its styles are actually loaded
        self.assertContains(response, "js/player.js")
        self.assertContains(response, "css/player.css")
        # One <source>, offered with the type the API reports
        self.assertContains(response, 'preload="metadata"')
        self.assertContains(response, 'type="audio/wav"', count=1)
        self.assertNotContains(response, 'type="audio/mpeg"')
        # Custom controls replace the native ones on these pages
        self.assertNotContains(response, "<audio controls")
        # Playback speed was removed (#78): no rate hook anywhere.
        self.assertNotContains(response, "data-player-rate")
        # Labels name the track, so controls are usable out of context
        self.assertContains(
            response,
            'aria-label="Play Player Track by Listener"',
        )
        self.assertContains(
            response, 'aria-label="Seek through Player Track"'
        )
        self.assertContains(
            response, 'aria-label="Volume for Player Track"'
        )
        self.assertContains(
            response, 'aria-label="Mute Player Track"'
        )

    def test_feed_renders_player_markup(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("track_feed"))

        self.assert_player_markup(response)

    def test_track_detail_renders_player_markup(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse(
                "track_detail", kwargs={"slug": self.track.slug}
            )
        )

        self.assert_player_markup(response)
        # The detail page is the one surface with the waveform strip
        # and the spectrogram toggle/container player.js enhances.
        for hook in (
            "data-player-waveform",
            "data-player-waveform-canvas",
            "data-player-spectrogram-toggle",
            "data-player-spectrogram-canvas",
        ):
            with self.subTest(hook=hook):
                self.assertContains(response, hook)
