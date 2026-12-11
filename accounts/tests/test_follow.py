from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import Follow, Profile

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
class FollowTestCase(TestCase):
    def setUp(self):
        self.owner = self._make_user("owner@example.com", "owner")
        self.fan = self._make_user("fan@example.com", "fan")
        self.other = self._make_user("other@example.com", "other")

        self.follow_url = reverse(
            "profile_follow", kwargs={"username": "owner"}
        )
        self.profile_url = reverse("profile", kwargs={"username": "owner"})

    def _make_user(self, email, username):
        user = get_user_model().objects.create_user(email, "test-password-123")
        profile, _ = Profile.objects.get_or_create(user=user)
        profile.username = username
        profile.display_name = username
        profile.save()
        # Keep the cached profile in sync, as in the tracks tests,
        # so login does not save back a stale empty profile.
        user.profile = profile
        return user


@override_settings(STORAGES=TEST_STORAGES)
class FollowToggleTests(FollowTestCase):
    # A first press creates the follow and returns to the profile.
    def test_plain_post_follows_and_redirects_to_profile(self):
        self.client.force_login(self.fan)

        response = self.client.post(self.follow_url)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, self.profile_url)
        follow = Follow.objects.get()
        self.assertEqual(follow.follower, self.fan)
        self.assertEqual(follow.followee, self.owner)
        self.assertEqual(self.owner.followers.count(), 1)
        self.assertEqual(self.fan.following.count(), 1)

    # Pressing again removes the follow instead of adding a second one.
    def test_second_post_toggles_the_follow_off(self):
        self.client.force_login(self.fan)
        self.client.post(self.follow_url)
        self.assertEqual(Follow.objects.count(), 1)

        response = self.client.post(self.follow_url, **AJAX)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(), {"following": False, "followers_count": 0}
        )
        self.assertEqual(Follow.objects.count(), 0)

    def test_ajax_post_follows_and_returns_new_count(self):
        self.client.force_login(self.fan)

        response = self.client.post(self.follow_url, **AJAX)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(), {"following": True, "followers_count": 1}
        )

    # One row per pair, enforced by the database itself and not
    # just by the toggle check in the view.
    def test_second_follow_row_for_same_pair_is_impossible(self):
        Follow.objects.create(follower=self.fan, followee=self.owner)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Follow.objects.create(follower=self.fan, followee=self.owner)

        self.assertEqual(Follow.objects.count(), 1)

    # Following yourself is stopped by the check constraint too,
    # so no caller can store the row the view rejects.
    def test_self_follow_row_is_impossible_at_database_level(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Follow.objects.create(follower=self.owner, followee=self.owner)

        self.assertEqual(Follow.objects.count(), 0)

    # A plain self-follow is a message and a redirect back, never a
    # 500 from the check constraint firing in the view.
    def test_self_follow_plain_post_is_rejected_with_message(self):
        self.client.force_login(self.owner)

        response = self.client.post(self.follow_url, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "You cannot follow yourself.")
        self.assertEqual(Follow.objects.count(), 0)

    def test_self_follow_ajax_post_is_400(self):
        self.client.force_login(self.owner)

        response = self.client.post(self.follow_url, **AJAX)

        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.json()["following"])
        self.assertEqual(Follow.objects.count(), 0)

    def test_anonymous_post_is_redirected_to_login(self):
        response = self.client.post(self.follow_url)

        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response.url)
        self.assertEqual(Follow.objects.count(), 0)

    # Following changes state, so only POST may do it.
    def test_get_is_not_allowed(self):
        self.client.force_login(self.fan)

        response = self.client.get(self.follow_url)

        self.assertEqual(response.status_code, 405)
        self.assertEqual(Follow.objects.count(), 0)

    def test_unknown_username_is_404(self):
        self.client.force_login(self.fan)

        response = self.client.post(
            reverse("profile_follow", kwargs={"username": "no-such-user"})
        )

        self.assertEqual(response.status_code, 404)


@override_settings(STORAGES=TEST_STORAGES)
class FollowProfileDisplayTests(FollowTestCase):
    # The owner sees neither follow button on their own page.
    def test_owner_sees_no_follow_button_on_own_profile(self):
        self.client.force_login(self.owner)

        response = self.client.get(self.profile_url)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["is_owner"])
        self.assertFalse(response.context["is_following"])
        self.assertNotContains(response, "data-follow-toggle")
        self.assertContains(response, "Edit Profile")

    # A member who does not follow the owner yet gets Follow.
    def test_stranger_sees_follow_button(self):
        self.client.force_login(self.fan)

        response = self.client.get(self.profile_url)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["is_owner"])
        self.assertFalse(response.context["is_following"])
        self.assertEqual(response.context["followers_count"], 0)
        self.assertContains(response, self.follow_url)
        self.assertContains(response, ">Follow</button>")

    # A follower sees Unfollow on the same button.
    def test_follower_sees_unfollow_button(self):
        Follow.objects.create(follower=self.fan, followee=self.owner)
        self.client.force_login(self.fan)

        response = self.client.get(self.profile_url)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["is_following"])
        self.assertContains(response, ">Unfollow</button>")
        self.assertContains(response, 'aria-pressed="true"')

    # Counts are the profile owner's followers and following, shown
    # to every viewer the same way.
    def test_profile_shows_followers_and_following_counts(self):
        Follow.objects.create(follower=self.fan, followee=self.owner)
        Follow.objects.create(follower=self.owner, followee=self.other)
        self.client.force_login(self.other)

        response = self.client.get(self.profile_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["followers_count"], 1)
        self.assertEqual(response.context["following_count"], 1)
        self.assertContains(response, "1 follower")
        self.assertContains(response, "1 following")

    def test_profile_counts_use_plural_above_one(self):
        Follow.objects.create(follower=self.fan, followee=self.owner)
        Follow.objects.create(follower=self.other, followee=self.owner)
        self.client.force_login(self.other)

        response = self.client.get(self.profile_url)

        self.assertEqual(response.context["followers_count"], 2)
        self.assertContains(response, "2 followers")
        self.assertContains(response, "0 following")
