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

# player.js enhances by these hooks: one toggle per analysis panel,
# all four (spectrogram included) in one toggle row above the
# panels (#107), each paired with its panel by aria-controls/id and
# aria-expanded, in the audio-analysis section below the player
# (#94). The EQ panel carries its spectrum canvas (#108) with the
# hover tooltip (#115) inside the spectrum wrapper, the stereo
# panel its vectorscope canvas (#109) and the loudness panel its
# loudness-over-time canvas (#116) above its meter track
# (role="meter", #109), all as static skeletons player.js fills
# from the decoded audio.
# Like the spectrogram (#75) the tools are a detailed analysis
# view, so only the track detail page renders them; feed cards and
# profile players render none of it, and player.js no-ops when the
# elements are absent. The panels themselves start hidden (the
# hidden attribute) and are computed lazily by player.js from the
# already-decoded audio on first toggle (#76); the JS is not
# exercised here (there is no JS test harness), so these tests pin
# the markup contract it relies on, including the below-player
# placement and the not-LUFS disclaimer in the loudness panel.
ANALYSIS_KINDS = ("eq", "stereo", "loudness")
ANALYSIS_HOOKS = (
    "data-player-analysis-toggle",
    "data-player-analysis",
    "data-audio-analysis-panel",
    "data-analysis-body",
    "audio-analysis__toggles",
    "data-analysis-spectrum-canvas",
    "data-analysis-stereo-canvas",
    "data-loudness-meter-track",
    "data-spectrum-readout",
    "data-spectrum-tooltip",
    "data-loudness-timeline-canvas",
)


@override_settings(STORAGES=TEST_STORAGES)
class AnalysisToolsMarkupTests(TestCase):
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
        # would otherwise wipe the username and display name set
        # above.
        self.user.profile = profile

        self.track = Track.objects.create(
            title="Analysis Track",
            user=self.user,
            audio_file="tracks/analysis.wav",
            moderation_status="APPROVED",
        )

    def assert_analysis_markup(self, response):
        self.assertEqual(response.status_code, 200)
        for hook in ANALYSIS_HOOKS:
            with self.subTest(hook=hook):
                self.assertContains(response, hook)
        html = response.content.decode()
        for kind in ANALYSIS_KINDS:
            with self.subTest(kind=kind):
                panel_id = f"analysis-{kind}-{self.track.slug}"
                self.assertContains(
                    response, f'data-player-analysis-toggle="{kind}"'
                )
                self.assertContains(
                    response, f'aria-controls="{panel_id}"'
                )
                self.assertContains(response, f'id="{panel_id}"')
                self.assertContains(
                    response, f'data-audio-analysis-panel="{kind}"'
                )
                # Hidden until the toggle is pressed and player.js
                # has computed the panel from the decoded audio, so
                # no-JS and still-decoding states show no empty box
                # and playback never waits on analysis.
                self.assertIsNotNone(
                    re.search(
                        rf'id="{re.escape(panel_id)}"[^>]*\bhidden\b',
                        html,
                    )
                )
        # The toggles start collapsed (aria-expanded, flipped by
        # player.js) and name the track, like the spectrogram toggle.
        self.assertContains(response, 'aria-expanded="false"')
        self.assertContains(
            response,
            'aria-label="Show EQ analysis for Analysis Track"',
        )
        self.assertContains(
            response,
            'aria-label="Show stereo width for Analysis Track"',
        )
        self.assertContains(
            response,
            'aria-label="Show loudness and headroom for '
            'Analysis Track"',
        )
        # The loudness panel carries the not-LUFS disclaimer as
        # static markup, so it shows with the panel even before
        # player.js renders the levels into it.
        self.assertContains(
            response,
            "Streaming loudness (LUFS) is measured differently",
        )
        # One toggle row (#107): all four toggles sit inside the
        # .audio-analysis__toggles container, in spectrogram/EQ/
        # stereo/loudness order and before every panel, and every
        # toggle uses aria-expanded (the spectrogram toggle is
        # normalised from aria-pressed to match the others).
        toggles_index = html.index("audio-analysis__toggles")
        toggle_indexes = [
            html.index("data-player-spectrogram-toggle"),
            html.index('data-player-analysis-toggle="eq"'),
            html.index('data-player-analysis-toggle="stereo"'),
            html.index('data-player-analysis-toggle="loudness"'),
        ]
        for toggle_index in toggle_indexes:
            with self.subTest(toggle_index=toggle_index):
                self.assertGreater(toggle_index, toggles_index)
        self.assertEqual(toggle_indexes, sorted(toggle_indexes))
        first_panel_index = html.index(
            'data-audio-analysis-panel="spectrogram"'
        )
        self.assertLess(toggle_indexes[-1], first_panel_index)
        # (Checked within the spectrogram <button> tag itself: other
        # aria-pressed attributes elsewhere on the page are not it.)
        spectrogram_tag_start = html.index(
            "data-player-spectrogram-toggle"
        )
        spectrogram_tag = html[
            spectrogram_tag_start: html.index(
                ">", spectrogram_tag_start
            )
        ]
        self.assertIn('aria-expanded="false"', spectrogram_tag)
        self.assertNotIn("aria-pressed", spectrogram_tag)
        # The spectrogram panel itself also starts hidden.
        self.assertIsNotNone(
            re.search(
                rf'id="spectrogram-{re.escape(self.track.slug)}"'
                rf"[^>]*\bhidden\b",
                html,
            )
        )
        # Visualiser skeletons (#108/#109): the spectrum and stereo
        # canvases live inside their own panels, and the loudness
        # panel carries the meter track with role="meter" and its
        # -48..0 range, all static markup player.js fills in.
        self.assertLess(
            html.index('data-audio-analysis-panel="eq"'),
            html.index("data-analysis-spectrum-canvas"),
        )
        self.assertLess(
            html.index("data-analysis-spectrum-canvas"),
            html.index('data-audio-analysis-panel="stereo"'),
        )
        self.assertLess(
            html.index('data-audio-analysis-panel="stereo"'),
            html.index("data-analysis-stereo-canvas"),
        )
        self.assertLess(
            html.index("data-analysis-stereo-canvas"),
            html.index('data-audio-analysis-panel="loudness"'),
        )
        # The loudness-over-time canvas (#116) sits inside the
        # loudness panel, above its meter track.
        self.assertLess(
            html.index('data-audio-analysis-panel="loudness"'),
            html.index("data-loudness-timeline-canvas"),
        )
        self.assertLess(
            html.index("data-loudness-timeline-canvas"),
            html.index("data-loudness-meter-track"),
        )
        self.assertContains(response, 'role="meter"')
        self.assertContains(response, 'aria-valuemin="-48"')
        self.assertContains(response, 'aria-valuemax="0"')
        # EQ tooltip (#115): inside the spectrum wrapper, after the
        # canvas; the live readout is visually-hidden markup inside
        # the same wrapper, and there is no visible band list or
        # permanent readout line under the graph any more.
        self.assertLess(
            html.index("data-analysis-spectrum-canvas"),
            html.index("data-spectrum-tooltip"),
        )
        self.assertLess(
            html.index("data-spectrum-tooltip"),
            html.index('data-audio-analysis-panel="stereo"'),
        )
        self.assertContains(response, 'role="tooltip"')
        self.assertIsNotNone(
            re.search(
                r'class="visually-hidden"[^>]*data-spectrum-readout',
                html,
            )
        )
        self.assertNotContains(
            response, "audio-analysis__spectrum-readout"
        )
        self.assertNotContains(response, "Hover a band for details")
        self.assertNotContains(response, "band list below")
        # Below the player (#94, #76): the analysis section and the
        # toggles/panels inside it render after the player in source
        # order, so the trigger row stays compact. data-player-toggle
        # is the detail page's play trigger (see
        # test_spectrogram_markup.py).
        self.assertContains(response, "data-audio-analysis")
        controls_index = html.index("data-player-toggle")
        for hook in (
            "data-audio-analysis",
            'data-player-analysis-toggle="eq"',
            'data-player-analysis-toggle="stereo"',
            'data-player-analysis-toggle="loudness"',
            f'id="analysis-loudness-{self.track.slug}"',
        ):
            with self.subTest(hook=hook):
                self.assertGreater(html.index(hook), controls_index)

    def assert_no_analysis_markup(self, response):
        self.assertEqual(response.status_code, 200)
        for hook in ANALYSIS_HOOKS:
            with self.subTest(hook=hook):
                self.assertNotContains(response, hook)
        self.assertNotContains(response, "data-audio-analysis")
        self.assertNotContains(response, 'role="meter"')
        self.assertNotContains(
            response, f'id="analysis-eq-{self.track.slug}"'
        )
        self.assertNotContains(
            response, f'id="analysis-stereo-{self.track.slug}"'
        )
        self.assertNotContains(
            response, f'id="analysis-loudness-{self.track.slug}"'
        )

    def test_track_detail_renders_analysis_markup(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse(
                "track_detail", kwargs={"slug": self.track.slug}
            )
        )

        self.assert_analysis_markup(response)

    def test_feed_renders_no_analysis_markup(self):
        self.client.force_login(self.user)

        response = self.client.get(reverse("track_feed"))

        self.assert_no_analysis_markup(response)

    def test_profile_renders_no_analysis_markup(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse("profile", kwargs={"username": "listener"})
        )

        self.assert_no_analysis_markup(response)
