from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import Profile
from tracks.models import Like, Track

# Keep file URLs local in tests so nothing talks to S3
TEST_STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.InMemoryStorage",
    },
    "staticfiles": {
        "BACKEND": ("django.contrib.staticfiles.storage.StaticFilesStorage"),
    },
}

AJAX = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}


@override_settings(STORAGES=TEST_STORAGES)
class ProfilePlayerActionTests(TestCase):
    def setUp(self):
        self.owner = self._make_user("owner@example.com", "owner")
        self.fan = self._make_user("fan@example.com", "fan")
        self.other = self._make_user("other@example.com", "other")

        self.track = Track.objects.create(
            title="Profile Track",
            user=self.owner,
            audio_file="tracks/profile-track.mp3",
            moderation_status="APPROVED",
        )
        self.like_url = reverse("track_like", kwargs={"slug": self.track.slug})
        self.comments_url = (
            reverse("track_detail", kwargs={"slug": self.track.slug})
            + "#comments"
        )
        self.profile_url = reverse("profile", kwargs={"username": "owner"})

    def _make_user(self, email, username):
        user = get_user_model().objects.create_user(email, "test-password-123")
        profile, _ = Profile.objects.get_or_create(user=user)
        profile.username = username
        profile.display_name = username
        profile.save()
        # Keep the cached profile in sync, as in the other accounts
        # tests, so login does not save back a stale empty profile.
        user.profile = profile
        return user

    def profile_track(self, response):
        return next(
            track
            for track in response.context["user_tracks"]
            if track.slug == self.track.slug
        )

    # Two likes from other members: the count is annotated on the
    # profile queryset, and the fan who liked one sees it pressed.
    def test_profile_shows_like_count_and_liked_state_for_fan(self):
        Like.objects.create(user=self.fan, track=self.track)
        Like.objects.create(user=self.other, track=self.track)
        self.client.force_login(self.fan)

        response = self.client.get(self.profile_url)

        self.assertEqual(response.status_code, 200)
        track = self.profile_track(response)
        self.assertEqual(track.like_count, 2)
        self.assertTrue(track.liked_by_me)
        self.assertContains(response, self.like_url)
        self.assertContains(response, "<span data-like-count>2</span>")
        self.assertContains(response, 'aria-pressed="true"')

    # Same count, different viewer: a member who has not liked the
    # track sees the button unpressed.
    def test_profile_liked_state_differs_per_viewer(self):
        Like.objects.create(user=self.fan, track=self.track)
        self.client.force_login(self.other)

        response = self.client.get(self.profile_url)

        track = self.profile_track(response)
        self.assertEqual(track.like_count, 1)
        self.assertFalse(track.liked_by_me)
        self.assertContains(response, "<span data-like-count>1</span>")
        self.assertContains(
            response,
            'aria-label="Like Profile Track"',
        )

    def test_profile_shows_comment_link_to_detail_comments(self):
        self.client.force_login(self.fan)

        response = self.client.get(self.profile_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, f'href="{self.comments_url}"')
        self.assertContains(response, 'aria-label="Comment on Profile Track"')

    def test_profile_with_no_likes_shows_zero_count(self):
        self.client.force_login(self.fan)

        response = self.client.get(self.profile_url)

        track = self.profile_track(response)
        self.assertEqual(track.like_count, 0)
        self.assertFalse(track.liked_by_me)
        self.assertContains(response, "<span data-like-count>0</span>")

    # track_like does not stop anyone liking their own track (the
    # detail page shows the owner the same unpressed button), so the
    # profile mirrors that: the owner can like and then sees the
    # pressed state on their own track.
    def test_owner_can_like_own_track_and_sees_liked_state(self):
        self.client.force_login(self.owner)

        response = self.client.post(self.like_url, **AJAX)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"liked": True, "like_count": 1})
        self.assertTrue(
            Like.objects.filter(user=self.owner, track=self.track).exists()
        )

        profile_response = self.client.get(self.profile_url)

        track = self.profile_track(profile_response)
        self.assertEqual(track.like_count, 1)
        self.assertTrue(track.liked_by_me)
        self.assertContains(profile_response, 'aria-pressed="true"')

    # The button posts to the shared toggle endpoint, so the profile
    # reflects the new state on the next render, both ways.
    def test_profile_like_toggle_syncs_with_endpoint(self):
        self.client.force_login(self.fan)

        self.client.post(self.like_url, **AJAX)
        response = self.client.get(self.profile_url)
        track = self.profile_track(response)
        self.assertEqual(track.like_count, 1)
        self.assertTrue(track.liked_by_me)

        self.client.post(self.like_url, **AJAX)
        response = self.client.get(self.profile_url)
        track = self.profile_track(response)
        self.assertEqual(track.like_count, 0)
        self.assertFalse(track.liked_by_me)
