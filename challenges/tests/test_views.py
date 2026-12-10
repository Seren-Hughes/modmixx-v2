from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from tracks.models import Track

from ..models import MonthlyChallenge

# Keep file URLs local in tests so nothing talks to S3.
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


def make_challenge(title="June Challenge", start=None, end=None):
    today = timezone.localdate()
    return MonthlyChallenge.objects.create(
        title=title,
        description="Make a track about summer.",
        rules="One track per member.",
        start_date=start or today - timedelta(days=1),
        end_date=end or today + timedelta(days=30),
    )


def format_date(value):
    # Matches the "j F Y" format used in the templates.
    return f"{value.day} {value.strftime('%B %Y')}"


@override_settings(STORAGES=TEST_STORAGES)
class ChallengeViewTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.user = get_user_model().objects.create_user(
            "member@example.com", password="test-password-123"
        )
        # Set fields on the cached profile and save that instance:
        # logging in saves the user, and the profile signal then
        # re-saves the cached profile, which would undo a
        # query-only update.
        self.user.profile.username = "memberartist"
        self.user.profile.display_name = "Member Artist"
        self.user.profile.save()

        self.current_url = reverse("challenges:current_challenge")

    def detail_url(self, challenge):
        return reverse(
            "challenges:challenge_detail", kwargs={"pk": challenge.pk}
        )

    def make_track(
        self,
        title,
        challenge=None,
        moderation_status="APPROVED",
        created_at=None,
    ):
        track = Track.objects.create(
            title=title,
            audio_file="tracks/entry.mp3",
            user=self.user,
            challenge=challenge,
            moderation_status=moderation_status,
        )
        if created_at is not None:
            Track.objects.filter(pk=track.pk).update(
                created_at=created_at
            )
            track.refresh_from_db()
        return track

    # Anonymous visitors get the login redirect, as on the feed.
    def test_current_challenge_anonymous_redirected_to_login(self):
        response = self.client.get(self.current_url)

        self.assertRedirects(
            response,
            f"/login/?next={self.current_url}",
            fetch_redirect_response=False,
        )

    def test_challenge_detail_anonymous_redirected_to_login(self):
        challenge = make_challenge()
        url = self.detail_url(challenge)

        response = self.client.get(url)

        self.assertRedirects(
            response,
            f"/login/?next={url}",
            fetch_redirect_response=False,
        )

    def test_current_page_shows_active_challenge(self):
        challenge = make_challenge(
            start=self.today - timedelta(days=1),
            end=self.today + timedelta(days=30),
        )
        self.client.force_login(self.user)

        response = self.client.get(self.current_url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response, "challenges/current_challenge.html"
        )
        self.assertEqual(response.context["challenge"], challenge)
        self.assertEqual(
            response.context["challenge_status"], "Active"
        )
        self.assertTrue(response.context["is_active"])
        self.assertContains(response, challenge.title)
        self.assertContains(response, challenge.description)
        self.assertContains(response, challenge.rules)
        self.assertContains(response, format_date(challenge.start_date))
        self.assertContains(response, format_date(challenge.end_date))
        self.assertContains(response, "Submit a track")
        self.assertContains(response, 'href="/?share=1"')
        self.assertContains(response, "No submissions yet")
        # The navigation links here from every logged-in page.
        self.assertContains(response, 'href="/challenges/"')

    def test_current_page_shows_approved_submissions_newest_first(
        self,
    ):
        challenge = make_challenge()
        now = timezone.now()
        older = self.make_track(
            "Older entry",
            challenge=challenge,
            created_at=now - timedelta(days=2),
        )
        newer = self.make_track(
            "Newer entry",
            challenge=challenge,
            created_at=now - timedelta(days=1),
        )
        # Pending and rejected entries never join the list, and a
        # track with no challenge link is not a submission either.
        self.make_track(
            "Pending entry",
            challenge=challenge,
            moderation_status="PENDING",
            created_at=now,
        )
        self.make_track(
            "Rejected entry",
            challenge=challenge,
            moderation_status="REJECTED",
            created_at=now,
        )
        self.make_track("Plain track")
        self.client.force_login(self.user)

        response = self.client.get(self.current_url)

        self.assertEqual(
            list(response.context["submissions"]), [newer, older]
        )
        self.assertContains(response, "Newer entry")
        self.assertContains(response, "Older entry")
        self.assertContains(response, "Member Artist")
        self.assertContains(
            response,
            reverse("track_detail", kwargs={"slug": newer.slug}),
        )
        self.assertNotContains(response, "Pending entry")
        self.assertNotContains(response, "Rejected entry")
        self.assertNotContains(response, "Plain track")

    # Between monthly windows the page still answers 200: the
    # empty state names the next challenge instead of failing.
    def test_current_page_without_active_shows_next_upcoming(self):
        make_challenge(
            title="May Challenge",
            start=self.today - timedelta(days=60),
            end=self.today - timedelta(days=30),
        )
        upcoming = make_challenge(
            title="July Challenge",
            start=self.today + timedelta(days=7),
            end=self.today + timedelta(days=37),
        )
        self.client.force_login(self.user)

        response = self.client.get(self.current_url)

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context["challenge"])
        self.assertEqual(
            response.context["next_challenge"], upcoming
        )
        self.assertEqual(list(response.context["submissions"]), [])
        self.assertContains(
            response, "No active challenge right now"
        )
        self.assertContains(response, "July Challenge")
        self.assertContains(
            response, format_date(upcoming.start_date)
        )
        self.assertNotContains(response, "Submit a track")

    def test_current_page_without_any_challenge_still_loads(self):
        self.client.force_login(self.user)

        response = self.client.get(self.current_url)

        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.context["challenge"])
        self.assertIsNone(response.context["next_challenge"])
        self.assertContains(
            response, "No active challenge right now"
        )

    def test_challenge_detail_for_past_challenge_loads(self):
        past = make_challenge(
            title="May Challenge",
            start=self.today - timedelta(days=60),
            end=self.today - timedelta(days=30),
        )
        entry = self.make_track("May entry", challenge=past)
        self.client.force_login(self.user)

        response = self.client.get(self.detail_url(past))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response, "challenges/challenge_detail.html"
        )
        self.assertEqual(response.context["challenge"], past)
        self.assertEqual(response.context["challenge_status"], "Past")
        self.assertFalse(response.context["is_active"])
        self.assertContains(response, past.title)
        self.assertContains(response, past.description)
        self.assertContains(response, past.rules)
        self.assertContains(response, format_date(past.start_date))
        self.assertContains(response, format_date(past.end_date))
        self.assertContains(response, "May entry")
        self.assertContains(
            response,
            reverse("track_detail", kwargs={"slug": entry.slug}),
        )
        # A past window takes no new entries.
        self.assertNotContains(response, "Submit a track")

    def test_challenge_detail_shows_only_approved_linked_tracks(
        self,
    ):
        challenge = make_challenge(
            title="May Challenge",
            start=self.today - timedelta(days=60),
            end=self.today - timedelta(days=30),
        )
        approved = self.make_track(
            "Approved entry", challenge=challenge
        )
        self.make_track(
            "Pending entry",
            challenge=challenge,
            moderation_status="PENDING",
        )
        self.make_track(
            "Rejected entry",
            challenge=challenge,
            moderation_status="REJECTED",
        )
        self.make_track("Plain track")
        self.client.force_login(self.user)

        response = self.client.get(self.detail_url(challenge))

        self.assertEqual(
            list(response.context["submissions"]), [approved]
        )
        self.assertContains(response, "Approved entry")
        self.assertContains(response, "Member Artist")
        self.assertContains(
            response,
            reverse("track_detail", kwargs={"slug": approved.slug}),
        )
        self.assertNotContains(response, "Pending entry")
        self.assertNotContains(response, "Rejected entry")
        self.assertNotContains(response, "Plain track")

    def test_challenge_detail_for_upcoming_shows_upcoming_status(
        self,
    ):
        upcoming = make_challenge(
            title="July Challenge",
            start=self.today + timedelta(days=7),
            end=self.today + timedelta(days=37),
        )
        self.client.force_login(self.user)

        response = self.client.get(self.detail_url(upcoming))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["challenge_status"], "Upcoming"
        )
        self.assertFalse(response.context["is_active"])
        self.assertContains(response, "Upcoming")
        self.assertContains(response, "No submissions yet")
        self.assertNotContains(response, "Submit a track")

    def test_challenge_detail_unknown_pk_returns_404(self):
        self.client.force_login(self.user)

        response = self.client.get(
            reverse(
                "challenges:challenge_detail", kwargs={"pk": 9999}
            )
        )

        self.assertEqual(response.status_code, 404)
