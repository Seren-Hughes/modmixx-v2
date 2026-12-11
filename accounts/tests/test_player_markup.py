from django.contrib.auth import get_user_model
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

# player.js binds by these hooks, so the profile list must render all
# of them. The JS itself is not exercised here (there is no JS test
# harness); these tests pin the contract it relies on. Playback speed
# was removed everywhere (#78) and the spectrogram is detail-only
# (#75), so neither renders here.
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
class ProfilePlayerMarkupTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            "owner@example.com", "test-password-123"
        )
        profile = self.user.profile
        profile.username = "owner"
        profile.display_name = "Owner"
        profile.save()
        # Keep the cached profile in sync, as in the tracks tests
        self.user.profile = profile

        # A wav file, so the MIME type cannot pass by accident as mp3
        self.track = Track.objects.create(
            title="Profile Track",
            user=self.user,
            audio_file="tracks/profile.wav",
            moderation_status="APPROVED",
        )
        self.profile_url = reverse(
            "profile", kwargs={"username": "owner"}
        )

    def test_profile_renders_player_markup(self):
        self.client.force_login(self.user)

        response = self.client.get(self.profile_url)

        self.assertEqual(response.status_code, 200)
        for hook in PLAYER_HOOKS:
            with self.subTest(hook=hook):
                self.assertContains(response, hook)
        # The shared controller and its styles are actually loaded
        self.assertContains(response, "js/player.js")
        self.assertContains(response, "css/player.css")
        # One <source>, offered with the type the API reports. The old
        # profile player offered the same file as mp3, wav and ogg.
        self.assertContains(response, 'preload="metadata"')
        self.assertContains(response, 'type="audio/wav"', count=1)
        self.assertNotContains(response, 'type="audio/mpeg"')
        self.assertNotContains(response, 'type="audio/ogg"')
        # Custom controls replace the native ones here too
        self.assertNotContains(response, "<audio controls")
        # No playback-speed control (#78) and no spectrogram (#75)
        # on the profile players.
        self.assertNotContains(response, "data-player-rate")
        self.assertNotContains(response, "data-player-spectrogram")
        # Labels name the track, so controls are usable out of context
        self.assertContains(
            response,
            'aria-label="Play Profile Track by Owner"',
        )
        self.assertContains(
            response, 'aria-label="Seek through Profile Track"'
        )
        self.assertContains(
            response, 'aria-label="Volume for Profile Track"'
        )
        self.assertContains(
            response, 'aria-label="Mute Profile Track"'
        )
