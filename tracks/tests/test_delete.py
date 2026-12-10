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


# Direct links to the delete URL used to hit a missing template,
# so the confirmation page and the POST behind it both need cover.
@override_settings(STORAGES=TEST_STORAGES)
class TrackDeleteTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.owner = user_model.objects.create_user(
            "owner@example.com", "test-password-123"
        )
        profile, _ = Profile.objects.get_or_create(user=self.owner)
        profile.username = "owner"
        profile.save()
        self.owner.profile = profile

        self.other = user_model.objects.create_user(
            "other@example.com", "test-password-123"
        )
        other_profile, _ = Profile.objects.get_or_create(user=self.other)
        other_profile.username = "other"
        other_profile.save()
        self.other.profile = other_profile

        self.track = Track.objects.create(
            title="Delete Me",
            user=self.owner,
            audio_file="tracks/delete-me.mp3",
            moderation_status="APPROVED",
        )

    # The owner opening the delete URL gets a working confirmation page.
    def test_owner_get_shows_confirmation_page(self):
        self.client.force_login(self.owner)

        response = self.client.get(
            reverse("track_delete", args=[self.track.slug])
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response, "tracks/track_delete_confirm.html"
        )
        self.assertContains(response, "Delete Me")
        self.assertContains(response, "<form")
        self.assertTrue(Track.objects.filter(pk=self.track.pk).exists())

    # Someone else's track looks like it is not there at all.
    def test_non_owner_get_is_404(self):
        self.client.force_login(self.other)

        response = self.client.get(
            reverse("track_delete", args=[self.track.slug])
        )

        self.assertEqual(response.status_code, 404)

    # The modal forms POST here, so that path must keep deleting.
    def test_owner_post_deletes_track(self):
        self.client.force_login(self.owner)

        response = self.client.post(
            reverse("track_delete", args=[self.track.slug])
        )

        self.assertEqual(response.status_code, 302)
        self.assertRedirects(response, reverse("track_feed"))
        self.assertFalse(Track.objects.filter(pk=self.track.pk).exists())

    # A non-owner POST must not be able to delete the track.
    def test_non_owner_post_is_404_and_keeps_track(self):
        self.client.force_login(self.other)

        response = self.client.post(
            reverse("track_delete", args=[self.track.slug])
        )

        self.assertEqual(response.status_code, 404)
        self.assertTrue(Track.objects.filter(pk=self.track.pk).exists())
