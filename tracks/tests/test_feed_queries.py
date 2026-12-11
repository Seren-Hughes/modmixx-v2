from unittest import mock

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from accounts.models import Profile
from comments.models import Comment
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


@override_settings(STORAGES=TEST_STORAGES)
class FeedQueryTests(TestCase):
    def setUp(self):
        # Comments must never call the real moderation API in tests
        toxicity = mock.patch(
            "comments.forms.get_toxicity_score", return_value=0.0
        )
        toxicity.start()
        self.addCleanup(toxicity.stop)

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
            title="Counted Track",
            user=self.user,
            audio_file="tracks/counted.wav",
            moderation_status="APPROVED",
        )
        self.top_comment = Comment.objects.create(
            user=self.user, track=self.track, content="First visible"
        )
        Comment.objects.create(
            user=self.user, track=self.track, content="Second visible"
        )
        Comment.objects.create(
            user=self.user,
            track=self.track,
            content="Deleted placeholder",
            deleted=True,
        )
        Comment.objects.create(
            user=self.user,
            track=self.track,
            content="Visible reply",
            parent=self.top_comment,
        )
        # Two top-level comments, one reply and one deleted comment, so
        # the visible count for this track is three everywhere it shows.

    def test_counts_match_between_feed_api_and_track_page(self):
        self.client.force_login(self.user)

        feed = self.client.get(reverse("track_feed"))
        feed_track = next(
            track
            for track in feed.context["tracks"]
            if track.slug == self.track.slug
        )
        self.assertEqual(feed_track.visible_comment_count, 3)
        self.assertContains(feed, "3 comments")

        api = self.client.get(reverse("track_feed_api"))
        api_track = next(
            track
            for track in api.json()["tracks"]
            if track["slug"] == self.track.slug
        )
        self.assertEqual(api_track["comment_count"], 3)

        detail = self.client.get(
            reverse("track_detail", kwargs={"slug": self.track.slug})
        )
        self.assertEqual(detail.context["visible_comment_count"], 3)
        # The deleted comment still renders as a placeholder, and its
        # neighbours and replies are unaffected by the counting change.
        self.assertContains(detail, "[deleted comment]")
        self.assertContains(detail, "Visible reply")

    def test_feed_api_returns_audio_mime_type(self):
        self.client.force_login(self.user)

        api = self.client.get(reverse("track_feed_api"))
        api_track = next(
            track
            for track in api.json()["tracks"]
            if track["slug"] == self.track.slug
        )
        self.assertEqual(api_track["audio_mime_type"], "audio/wav")

        # The server-rendered pages hand the player the same file:
        # since #84 the trigger's data-audio-src carries the wav URL
        # for the pinned element (there is no per-page <source>
        # with a type any more).
        feed = self.client.get(reverse("track_feed"))
        self.assertContains(feed, 'counted.wav"')
        detail = self.client.get(
            reverse("track_detail", kwargs={"slug": self.track.slug})
        )
        self.assertContains(detail, 'counted.wav"')

    def test_feed_query_count_does_not_grow_per_track(self):
        self.client.force_login(self.user)

        # Compare against a baseline instead of an exact count, so a
        # harmless added query elsewhere does not break this test. What
        # matters is that more tracks do not mean more queries.
        with CaptureQueriesContext(connection) as baseline:
            self.client.get(reverse("track_feed"))

        for number in range(3):
            extra = Track.objects.create(
                title=f"Extra Track {number}",
                user=self.user,
                audio_file="tracks/extra.mp3",
                moderation_status="APPROVED",
            )
            Comment.objects.create(
                user=self.user, track=extra, content="Extra comment"
            )

        with CaptureQueriesContext(connection) as after:
            self.client.get(reverse("track_feed"))

        self.assertLess(len(after.captured_queries), 30)
        self.assertLessEqual(
            len(after.captured_queries), len(baseline.captured_queries) + 2
        )

    def test_track_detail_query_count_does_not_grow_per_reply(self):
        self.client.force_login(self.user)
        detail_url = reverse(
            "track_detail", kwargs={"slug": self.track.slug}
        )

        with CaptureQueriesContext(connection) as baseline:
            self.client.get(detail_url)

        for number in range(3):
            Comment.objects.create(
                user=self.user,
                track=self.track,
                content=f"Extra reply {number}",
                parent=self.top_comment,
            )

        with CaptureQueriesContext(connection) as after:
            self.client.get(detail_url)

        self.assertLess(len(after.captured_queries), 30)
        self.assertLessEqual(
            len(after.captured_queries), len(baseline.captured_queries) + 2
        )


class AudioMimeTypeTests(SimpleTestCase):
    # The browser is told the type from the file extension, so every
    # upload format the form accepts needs its own entry here.
    def test_mime_type_follows_file_extension(self):
        cases = {
            "tracks/clip.mp3": "audio/mpeg",
            "tracks/clip.wav": "audio/wav",
            "tracks/clip.FLAC": "audio/flac",
            "tracks/clip.ogg": "audio/ogg",
            "tracks/clip.m4a": "audio/mp4",
            "tracks/clip.aac": "audio/aac",
        }
        for filename, expected in cases.items():
            with self.subTest(filename=filename):
                track = Track(title="Clip", audio_file=filename)
                self.assertEqual(track.audio_mime_type, expected)

    # Anything unrecognised, including no file at all, keeps the mp3
    # default the players always used to assume.
    def test_unknown_extension_falls_back_to_mpeg(self):
        track = Track(title="Clip", audio_file="tracks/clip.xyz")
        self.assertEqual(track.audio_mime_type, "audio/mpeg")

    def test_missing_file_falls_back_to_mpeg(self):
        track = Track(title="Clip")
        self.assertEqual(track.audio_mime_type, "audio/mpeg")
