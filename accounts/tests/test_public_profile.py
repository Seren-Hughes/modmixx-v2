from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from tracks.models import Track

from ..models import Profile

# Keep file URLs local in tests so nothing talks to S3
TEST_STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.InMemoryStorage",
    },
    "staticfiles": {
        "BACKEND": ("django.contrib.staticfiles.storage.StaticFilesStorage"),
    },
}


def make_user(email, username):
    user = get_user_model().objects.create_user(
        email, "test-password-123"
    )
    profile, _ = Profile.objects.get_or_create(user=user)
    profile.username = username
    profile.display_name = username.title()
    profile.save()
    # Keep the cached profile in sync, as in the follow tests, so
    # login does not save back a stale empty profile.
    user.profile = profile
    return user


def make_track(user, title, is_public=False, moderation_status="APPROVED"):
    return Track.objects.create(
        title=title,
        user=user,
        audio_file=f"tracks/{title.lower().replace(' ', '-')}.mp3",
        is_public=is_public,
        moderation_status=moderation_status,
    )


@override_settings(STORAGES=TEST_STORAGES)
class PublicProfileAccessTests(TestCase):
    def setUp(self):
        self.owner = make_user("owner@example.com", "owner")
        self.fan = make_user("fan@example.com", "fan")
        self.profile_url = reverse("profile", kwargs={"username": "owner"})

        make_track(self.owner, "Public Approved", is_public=True)
        make_track(self.owner, "Private Approved")
        make_track(
            self.owner,
            "Public Pending",
            is_public=True,
            moderation_status="PENDING",
        )
        make_track(
            self.owner,
            "Public Rejected",
            is_public=True,
            moderation_status="REJECTED",
        )

    def listed_titles(self, response):
        return [track.title for track in response.context["user_tracks"]]

    def make_profile_public(self):
        Profile.objects.filter(user=self.owner).update(is_public=True)

    # Profiles stay members-only until the owner opts in, so a new
    # profile must not quietly be public.
    def test_new_profile_is_private_by_default(self):
        profile = Profile.objects.get(user=self.owner)
        self.assertFalse(profile.is_public)

    # A private profile sends anonymous visitors to login, as every
    # profile did before public profiles existed.
    def test_anonymous_private_profile_redirects_to_login(self):
        response = self.client.get(self.profile_url)

        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response.url)
        self.assertIn("next=", response.url)

    # A public profile opens for anonymous visitors, but its track
    # list is narrowed to tracks that are both public and approved:
    # private tracks stay off it, and a public pending track's page
    # would deny an anonymous visitor anyway.
    def test_anonymous_public_profile_lists_only_public_approved(self):
        self.make_profile_public()

        response = self.client.get(self.profile_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.listed_titles(response), ["Public Approved"])
        self.assertContains(response, "Public Approved")
        self.assertNotContains(response, "Private Approved")
        self.assertNotContains(response, "Public Pending")
        self.assertNotContains(response, "Public Rejected")
        # Liking is login-only, so no like form for anonymous visitors.
        self.assertNotContains(response, "data-like-form")

    # The anonymous narrowing happens before pagination, so the
    # page count counts only tracks this viewer can open.
    def test_anonymous_public_profile_pagination_counts_visible_only(
        self,
    ):
        self.make_profile_public()
        for number in range(2, 8):
            make_track(
                self.owner, f"Extra Public {number}", is_public=True
            )

        response = self.client.get(self.profile_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["page_obj"].paginator.count, 7)
        self.assertEqual(len(self.listed_titles(response)), 5)

        page_two = self.client.get(self.profile_url, {"page": 2})
        self.assertEqual(len(self.listed_titles(page_two)), 2)

    # Logged-in members keep the full listing on a private profile.
    def test_logged_in_stranger_sees_private_profile_and_all_tracks(self):
        self.client.force_login(self.fan)

        response = self.client.get(self.profile_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            sorted(self.listed_titles(response)),
            [
                "Private Approved",
                "Public Approved",
                "Public Pending",
                "Public Rejected",
            ],
        )

    # ... and on a public one: the narrowing is for anonymous
    # visitors only.
    def test_logged_in_stranger_sees_all_tracks_on_public_profile(self):
        self.make_profile_public()
        self.client.force_login(self.fan)

        response = self.client.get(self.profile_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(self.listed_titles(response)), 4)
        self.assertContains(response, "data-like-form")


@override_settings(STORAGES=TEST_STORAGES)
class PublicProfileFormTests(TestCase):
    def setUp(self):
        # Text cleaning checks toxicity; stub it so the form tests
        # never call the real service.
        toxicity = mock.patch(
            "accounts.forms.get_toxicity_score", return_value=0.0
        )
        toxicity.start()
        self.addCleanup(toxicity.stop)

        self.owner = make_user("owner@example.com", "owner")
        self.edit_url = reverse("profile_edit")
        self.setup_url = reverse("profile_setup")

    def form_data(self, is_public=False):
        data = {
            "username": "owner",
            "display_name": "Owner",
            "bio": "",
            "pronouns": "",
        }
        # A browser sends the key only when the box is ticked.
        if is_public:
            data["is_public"] = "true"
        return data

    def test_edit_page_renders_public_checkbox(self):
        self.client.force_login(self.owner)

        response = self.client.get(self.edit_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="is_public"')
        self.assertContains(response, "Public profile")
        self.assertContains(response, "without signing in")

    # Ticking the box on edit switches the profile public.
    def test_profile_edit_can_make_profile_public(self):
        self.client.force_login(self.owner)

        response = self.client.post(
            self.edit_url, self.form_data(is_public=True)
        )

        self.assertEqual(response.status_code, 302)
        self.owner.profile.refresh_from_db()
        self.assertTrue(self.owner.profile.is_public)

    # Unticking it on edit turns the profile private again rather
    # than leaving the old value in place.
    def test_profile_edit_can_make_profile_private_again(self):
        Profile.objects.filter(user=self.owner).update(is_public=True)
        self.client.force_login(self.owner)

        response = self.client.post(self.edit_url, self.form_data())

        self.assertEqual(response.status_code, 302)
        self.owner.profile.refresh_from_db()
        self.assertFalse(self.owner.profile.is_public)

    # Setup uses the same form, so the flag can be set there too.
    def test_profile_setup_saves_public_flag(self):
        self.client.force_login(self.owner)

        response = self.client.post(
            self.setup_url, self.form_data(is_public=True)
        )

        self.assertEqual(response.status_code, 302)
        self.owner.profile.refresh_from_db()
        self.assertTrue(self.owner.profile.is_public)
