import re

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

# The pinned bar's own hooks (base.html): seek/volume/mute/error live
# here now, not on the per-page roots.
PINNED_HOOKS = (
    "data-pinned-player",
    "data-pinned-audio",
    "data-pinned-toggle",
    "data-pinned-seek",
    "data-pinned-elapsed",
    "data-pinned-remaining",
    "data-pinned-mute",
    "data-pinned-volume",
    "data-pinned-close",
    "data-pinned-title",
    "data-pinned-artist",
    "data-pinned-error",
)


@override_settings(STORAGES=TEST_STORAGES)
class PinnedPlayerTests(TestCase):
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
            title="Pinned Track",
            user=self.user,
            audio_file="tracks/pinned.wav",
            moderation_status="APPROVED",
        )

    def assert_pinned_bar(self, response):
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        for hook in PINNED_HOOKS:
            with self.subTest(hook=hook):
                self.assertContains(response, hook)
        # Exactly one <audio> element in the whole document: the
        # pinned element in base.html. Per-root elements are gone.
        # HTML comments mention "<audio>" in prose, so strip them
        # before counting real elements.
        markup_only = re.sub(r"<!--.*?-->", "", html, flags=re.DOTALL)
        self.assertEqual(markup_only.count("<audio"), 1)
        self.assertContains(response, 'id="pinned-player-audio"')
        self.assertNotContains(response, "data-audio-element")
        self.assertNotContains(response, "<audio controls")
        # The bar starts hidden; player.js unhides it once a track
        # is loaded (and restores it paused after a reload).
        self.assertRegex(
            html,
            r'id="pinned-player"[^>]*\bhidden\b',
        )
        # player.js (pinned playback + PJAX) and the page scripts are
        # loaded by base.html on every page, so they survive swaps.
        self.assertContains(response, "js/player.js")
        self.assertContains(response, "css/player.css")

    def assert_trigger_hooks(self, response):
        self.assertContains(
            response, f'data-player-slug="{self.track.slug}"'
        )
        self.assertContains(response, 'data-track-title="Pinned Track"')
        self.assertContains(response, 'data-track-artist="Listener"')
        # The trigger carries the playable source URL for the pinned
        # element (the track's file), not a per-root <source>.
        self.assertRegex(
            response.content.decode(),
            r'data-audio-src="[^"]*pinned\.wav"',
        )

    def test_pinned_bar_present_for_anonymous(self):
        response = self.client.get(reverse("contact"))

        self.assert_pinned_bar(response)

    def test_pinned_bar_present_for_logged_in_user(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("track_feed"))

        self.assert_pinned_bar(response)
        self.assert_trigger_hooks(response)

    def test_feed_has_no_per_root_audio(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("track_feed"))

        self.assert_pinned_bar(response)
        self.assert_trigger_hooks(response)
        # Per-root seek/volume/error controls moved to the pinned bar.
        self.assertNotContains(response, "data-player-seek")
        self.assertNotContains(response, "data-player-volume")
        self.assertNotContains(response, "data-player-error")

    def test_track_detail_has_no_per_root_audio(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse(
                "track_detail", kwargs={"slug": self.track.slug}
            )
        )

        self.assert_pinned_bar(response)
        self.assert_trigger_hooks(response)
        self.assertNotContains(response, "data-player-seek")

    def test_profile_has_no_per_root_audio(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("profile", kwargs={"username": "listener"})
        )

        self.assert_pinned_bar(response)
        self.assert_trigger_hooks(response)
        self.assertNotContains(response, "data-player-seek")

    def test_pinned_bar_hidden_initially_on_detail(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse(
                "track_detail", kwargs={"slug": self.track.slug}
            )
        )

        html = response.content.decode()
        match = re.search(r'<div id="pinned-player"[^>]*>', html)
        self.assertIsNotNone(match)
        self.assertIn("hidden", match.group(0))
