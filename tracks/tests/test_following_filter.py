from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import Follow, Profile
from tracks.models import Track
from tracks.views import _approved_feed_qs

# Keep file URLs local in tests so nothing talks to S3
TEST_STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.InMemoryStorage",
    },
    "staticfiles": {
        "BACKEND": ("django.contrib.staticfiles.storage.StaticFilesStorage"),
    },
}


@override_settings(STORAGES=TEST_STORAGES)
class FollowingFilterTests(TestCase):
    def setUp(self):
        self.viewer = self._make_user("viewer@example.com", "viewer")
        self.followed = self._make_user("followed@example.com", "followed")
        self.stranger = self._make_user("stranger@example.com", "stranger")

        Follow.objects.create(follower=self.viewer, followee=self.followed)

        self.followed_track = self._make_track("Followed track", self.followed)
        self.followed_tagged = self._make_track(
            "Followed tagged track",
            self.followed,
            feedback_wanted=True,
        )
        self.stranger_track = self._make_track("Stranger track", self.stranger)
        self.stranger_tagged = self._make_track(
            "Stranger tagged track",
            self.stranger,
            feedback_wanted=True,
        )
        self.pending_followed = self._make_track(
            "Pending followed track",
            self.followed,
            moderation_status="PENDING",
        )

    def _make_user(self, email, username):
        user = get_user_model().objects.create_user(email, "test-password-123")
        profile, _ = Profile.objects.get_or_create(user=user)
        profile.username = username
        profile.display_name = username
        profile.save()
        # Keep the cached profile in sync, as in the feed API tests,
        # so login does not save back a stale empty profile.
        user.profile = profile
        return user

    def _make_track(
        self,
        title,
        user,
        feedback_wanted=False,
        moderation_status="APPROVED",
    ):
        return Track.objects.create(
            title=title,
            user=user,
            audio_file="tracks/feed.mp3",
            moderation_status=moderation_status,
            feedback_wanted=feedback_wanted,
        )

    def feed_titles(self, response):
        return sorted(track.title for track in response.context["tracks"])

    def test_ssr_following_filter_shows_only_followed_authors(self):
        self.client.force_login(self.viewer)

        response = self.client.get(reverse("track_feed"), {"following": "1"})

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["following_only"])
        self.assertEqual(
            self.feed_titles(response),
            ["Followed tagged track", "Followed track"],
        )
        self.assertNotContains(response, "Stranger track")
        self.assertNotContains(response, "Pending followed track")
        # The active filter is shown with a way back to the full feed.
        self.assertContains(response, "Following only")
        self.assertContains(response, "Clear filter")
        self.assertContains(response, 'aria-current="true"')

    def test_ssr_without_following_filter_shows_every_approved(self):
        self.client.force_login(self.viewer)

        response = self.client.get(reverse("track_feed"))

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["following_only"])
        self.assertEqual(
            self.feed_titles(response),
            [
                "Followed tagged track",
                "Followed track",
                "Stranger tagged track",
                "Stranger track",
            ],
        )
        self.assertContains(response, "?following=1")
        self.assertNotContains(response, "Clear filter")

    def test_api_following_filter_shows_only_followed_authors(self):
        self.client.force_login(self.viewer)

        response = self.client.get(
            reverse("track_feed_api"), {"following": "1"}
        )

        self.assertEqual(response.status_code, 200)
        titles = sorted(track["title"] for track in response.json()["tracks"])
        self.assertEqual(titles, ["Followed tagged track", "Followed track"])

    # The two filters compose: followed and feedback-wanted only.
    def test_following_and_feedback_filters_compose_on_api(self):
        self.client.force_login(self.viewer)

        response = self.client.get(
            reverse("track_feed_api"),
            {"following": "1", "feedback_wanted": "1"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [track["title"] for track in response.json()["tracks"]],
            ["Followed tagged track"],
        )

    def test_following_and_feedback_filters_compose_on_page(self):
        self.client.force_login(self.viewer)

        response = self.client.get(
            reverse("track_feed"),
            {"following": "1", "feedback_wanted": "1"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.feed_titles(response), ["Followed tagged track"])
        # Each active chip keeps the other filter in its link.
        self.assertContains(response, "?feedback_wanted=1&following=1")
        self.assertContains(response, "?following=1&feedback_wanted=1")

    # A viewer who follows nobody gets an empty feed, not every track.
    def test_following_filter_with_no_follows_is_empty(self):
        self.client.force_login(self.stranger)

        response = self.client.get(
            reverse("track_feed_api"), {"following": "1"}
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["tracks"], [])

    def test_anonymous_following_filter_redirects_to_login(self):
        api_response = self.client.get(
            reverse("track_feed_api"), {"following": "1"}
        )
        page_response = self.client.get(
            reverse("track_feed"), {"following": "1"}
        )

        self.assertEqual(api_response.status_code, 302)
        self.assertIn("/login/", api_response.url)
        self.assertEqual(page_response.status_code, 302)
        self.assertIn("/login/", page_response.url)

    # The helper is guarded like liked_by_me: building the Follow
    # subquery must not evaluate against an anonymous viewer.
    def test_helper_does_not_crash_for_anonymous_user(self):
        tracks = _approved_feed_qs(AnonymousUser(), following_only=True)

        titles = sorted(track.title for track in tracks)
        self.assertEqual(
            titles,
            [
                "Followed tagged track",
                "Followed track",
                "Stranger tagged track",
                "Stranger track",
            ],
        )
