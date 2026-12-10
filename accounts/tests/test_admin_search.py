from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from ..models import Profile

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
class AccountsAdminSearchTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        admin_user = user_model.objects.create_superuser(
            "admin@example.com", "test-password-123"
        )
        self.client.force_login(admin_user)

        self.user = user_model.objects.create_user(
            "searchable@example.com", "test-password-123"
        )
        # Query update, as in the username tests, so setting the
        # username does not go through the profile save path.
        Profile.objects.filter(pk=self.user.profile.pk).update(
            username="searchtarget"
        )

        self.other = user_model.objects.create_user(
            "other@example.com", "test-password-123"
        )
        Profile.objects.filter(pk=self.other.profile.pk).update(
            username="someoneelse"
        )

    def search(self, url_name, query):
        return self.client.get(reverse(url_name), {"q": query})

    def result_ids(self, response):
        return [obj.pk for obj in response.context["cl"].result_list]

    # CustomUser has no username field, so the user changelist has
    # to reach the username through the profile.
    def test_user_search_by_email_finds_user(self):
        response = self.search(
            "admin:accounts_customuser_changelist",
            "searchable@example.com",
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(self.user.pk, self.result_ids(response))
        self.assertNotIn(self.other.pk, self.result_ids(response))

    def test_user_search_by_profile_username_finds_user(self):
        response = self.search(
            "admin:accounts_customuser_changelist", "searchtarget"
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(self.user.pk, self.result_ids(response))
        self.assertNotIn(self.other.pk, self.result_ids(response))

    # ProfileAdmin sits on the profile itself, so the email is the
    # part that has to go through the user.
    def test_profile_search_by_user_email_finds_profile(self):
        response = self.search(
            "admin:accounts_profile_changelist",
            "searchable@example.com",
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(self.user.profile.pk, self.result_ids(response))
        self.assertNotIn(self.other.profile.pk, self.result_ids(response))

    def test_profile_search_by_username_finds_profile(self):
        response = self.search(
            "admin:accounts_profile_changelist", "searchtarget"
        )

        self.assertEqual(response.status_code, 200)
        self.assertIn(self.user.profile.pk, self.result_ids(response))
        self.assertNotIn(self.other.profile.pk, self.result_ids(response))
