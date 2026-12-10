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


@override_settings(STORAGES=TEST_STORAGES)
class TrackAdminSearchTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        admin_user = user_model.objects.create_superuser(
            "admin@example.com", "test-password-123"
        )
        self.client.force_login(admin_user)

        self.owner = user_model.objects.create_user(
            "owner@example.com", "test-password-123"
        )
        # Query update, as in the accounts tests, so setting the
        # username does not go through the profile save path.
        Profile.objects.filter(pk=self.owner.profile.pk).update(
            username="trackowner"
        )

        other = user_model.objects.create_user(
            "other@example.com", "test-password-123"
        )
        Profile.objects.filter(pk=other.profile.pk).update(
            username="someoneelse"
        )

        self.track = Track.objects.create(
            title="Searchable Track",
            user=self.owner,
            audio_file="tracks/searchable.mp3",
            moderation_status="APPROVED",
        )
        self.other_track = Track.objects.create(
            title="Unrelated Track",
            user=other,
            audio_file="tracks/unrelated.mp3",
            moderation_status="APPROVED",
        )

    def search(self, query):
        return self.client.get(
            reverse("admin:tracks_track_changelist"), {"q": query}
        )

    def result_ids(self, response):
        return [track.pk for track in response.context["cl"].result_list]

    # CustomUser has no username field, so search has to reach the
    # email directly and the username through the profile.
    def test_search_by_user_email_finds_track(self):
        response = self.search("owner@example.com")

        self.assertEqual(response.status_code, 200)
        self.assertIn(self.track.pk, self.result_ids(response))
        self.assertNotIn(self.other_track.pk, self.result_ids(response))

    def test_search_by_profile_username_finds_track(self):
        response = self.search("trackowner")

        self.assertEqual(response.status_code, 200)
        self.assertIn(self.track.pk, self.result_ids(response))
        self.assertNotIn(self.other_track.pk, self.result_ids(response))

    def test_search_by_title_still_finds_track(self):
        response = self.search("Searchable")

        self.assertEqual(response.status_code, 200)
        self.assertIn(self.track.pk, self.result_ids(response))
        self.assertNotIn(self.other_track.pk, self.result_ids(response))
