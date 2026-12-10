from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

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
class ProfilePaginationTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            "owner@example.com", "test-password-123"
        )
        profile = self.user.profile
        profile.username = "owner"
        profile.display_name = "Owner"
        profile.save()
        # Keep the cached profile in sync, as in the tracks tests
        self.user.profile = profile

        # Seven tracks, created a day apart so newest-first ordering
        # does not depend on timestamps landing in the same second.
        base = timezone.now() - timedelta(days=7)
        for number in range(1, 8):
            track = Track.objects.create(
                title=f"Track {number:02d}",
                user=self.user,
                audio_file=f"tracks/track-{number:02d}.mp3",
                moderation_status="APPROVED",
            )
            Track.objects.filter(pk=track.pk).update(
                created_at=base + timedelta(days=number)
            )

        self.profile_url = reverse("profile", kwargs={"username": "owner"})

    def titles(self, response):
        return [track.title for track in response.context["user_tracks"]]

    # Page size matches the feed (5), so page 1 is the five newest tracks
    def test_first_page_shows_five_newest_tracks(self):
        self.client.force_login(self.user)

        response = self.client.get(self.profile_url)

        self.assertEqual(response.status_code, 200)
        page_obj = response.context["page_obj"]
        self.assertEqual(page_obj.number, 1)
        self.assertTrue(page_obj.has_next())
        self.assertFalse(page_obj.has_previous())
        self.assertEqual(
            self.titles(response),
            ["Track 07", "Track 06", "Track 05", "Track 04", "Track 03"],
        )
        # The heading counts every track, not just this page of them
        self.assertContains(response, "Tracks (7)")
        self.assertContains(response, 'href="?page=2"')

    def test_second_page_shows_remaining_tracks(self):
        self.client.force_login(self.user)

        response = self.client.get(self.profile_url, {"page": 2})

        self.assertEqual(response.status_code, 200)
        page_obj = response.context["page_obj"]
        self.assertEqual(page_obj.number, 2)
        self.assertTrue(page_obj.has_previous())
        self.assertFalse(page_obj.has_next())
        self.assertEqual(self.titles(response), ["Track 02", "Track 01"])
        self.assertContains(response, "Page 2 of 2")
        self.assertContains(response, 'href="?page=1"')

    # get_page falls back to the last page for numbers past the end,
    # so a stale bookmark cannot land on an empty profile.
    def test_page_past_the_end_shows_last_page(self):
        self.client.force_login(self.user)

        response = self.client.get(self.profile_url, {"page": 99})

        self.assertEqual(response.context["page_obj"].number, 2)
        self.assertEqual(self.titles(response), ["Track 02", "Track 01"])
