import tempfile
from unittest import mock

from django.test import TestCase, override_settings
from django.urls import reverse

from ..forms import ProfileForm
from ..models import CustomUser, Profile

TEST_STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
        ),
    },
}


class UsernameRequiredTests(TestCase):
    def setUp(self):
        # Keep uploads off S3 and use a throwaway media folder, as in
        # ProfileModerationPreservationTests above.
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        override = override_settings(
            STORAGES=TEST_STORAGES,
            MEDIA_ROOT=self.temp_dir.name,
        )
        override.enable()
        self.addCleanup(override.disable)

        # Username checks call the toxicity service, so stub it here
        # rather than hitting the real API from tests.
        toxicity = mock.patch(
            "accounts.forms.get_toxicity_score", return_value=0.0
        )
        toxicity.start()
        self.addCleanup(toxicity.stop)

        user = CustomUser.objects.create_user(
            email="alice@example.com", password="test-pass-123"
        )
        # Signup creates the profile with no username yet, which is
        # the state real new users are in at setup.
        self.profile = user.profile

        other = CustomUser.objects.create_user(
            email="bob@example.com", password="test-pass-123"
        )
        Profile.objects.filter(pk=other.profile.pk).update(username="taken")

    def form_data(self, **overrides):
        data = {
            "username": "alice",
            "display_name": "Alice",
            "bio": "",
            "pronouns": "",
        }
        data.update(overrides)
        return data

    def give_profile_a_username(self):
        Profile.objects.filter(pk=self.profile.pk).update(username="alice")
        self.profile.refresh_from_db()

    # Setup with no username would leave the redirect with no profile
    # URL to point at, so it must be rejected instead.
    def test_empty_username_rejected_on_setup(self):
        form = ProfileForm(self.form_data(username=""), instance=self.profile)
        self.assertFalse(form.is_valid())
        self.assertIn("username", form.errors)

    # Editing an existing profile must not allow clearing the username
    # either, for the same redirect reason.
    def test_empty_username_rejected_on_edit(self):
        self.give_profile_a_username()
        form = ProfileForm(self.form_data(username=""), instance=self.profile)
        self.assertFalse(form.is_valid())
        self.assertIn("username", form.errors)

    # Usernames are lowercased during cleaning, so check a differently
    # cased duplicate is rejected as well as an exact one.
    def test_duplicate_username_rejected_on_setup(self):
        for candidate in ("taken", "TAKEN"):
            with self.subTest(candidate=candidate):
                form = ProfileForm(
                    self.form_data(username=candidate),
                    instance=self.profile,
                )
                self.assertFalse(form.is_valid(), form.errors)
                self.assertIn("username", form.errors)

    # The same duplicate check applies when editing an existing profile.
    def test_duplicate_username_rejected_on_edit(self):
        self.give_profile_a_username()
        form = ProfileForm(
            self.form_data(username="taken"), instance=self.profile
        )
        self.assertFalse(form.is_valid(), form.errors)
        self.assertIn("username", form.errors)

    # The slug and length limits on the field should still apply now
    # that the field is required.
    def test_invalid_username_rejected(self):
        for candidate in ("bad name", "a" * 31):
            with self.subTest(candidate=candidate):
                form = ProfileForm(
                    self.form_data(username=candidate),
                    instance=self.profile,
                )
                self.assertFalse(form.is_valid(), form.errors)
                self.assertIn("username", form.errors)

    # A blank setup post should re-render the form, not redirect to a
    # profile URL that has no username segment.
    def test_empty_setup_post_stays_on_setup_page(self):
        self.client.force_login(self.profile.user)
        response = self.client.post(
            reverse("profile_setup"), self.form_data(username="")
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("username", response.context["form"].errors)
        self.profile.refresh_from_db()
        self.assertFalse(self.profile.username)

    # A valid setup should land on a profile page that loads.
    def test_valid_setup_redirects_to_working_profile(self):
        self.client.force_login(self.profile.user)
        response = self.client.post(reverse("profile_setup"), self.form_data())
        self.assertRedirects(
            response,
            reverse("profile", kwargs={"username": "alice"}),
        )
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.username, "alice")
