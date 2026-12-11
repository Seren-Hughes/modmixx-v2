from datetime import timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from tracks.models import Like, Track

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


@override_settings(STORAGES=TEST_STORAGES)
class ChallengeSubmissionSortFilterTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            "member@example.com", password="test-password-123"
        )
        # Set fields on the cached profile and save that instance,
        # as in test_views: a query-only update would be undone
        # when logging in re-saves the cached profile.
        self.user.profile.username = "memberartist"
        self.user.profile.display_name = "Member Artist"
        self.user.profile.save()
        self.likers = [
            user_model.objects.create_user(
                f"liker{i}@example.com", password="test-password-123"
            )
            for i in (1, 2, 3)
        ]

        self.challenge = make_challenge()
        now = timezone.now()
        # Dates, titles, feedback flags and like counts are all
        # spread apart so each sort below gives a different order:
        # alpha is oldest but most liked and asks for feedback,
        # delta is newest and feedback-wanted with no likes, and
        # beta and gamma tie on one like each, beta being newer.
        self.alpha = self.make_track(
            "banana tune",
            created_at=now - timedelta(days=3),
            feedback_wanted=True,
        )
        self.gamma = self.make_track(
            "apple tune",
            created_at=now - timedelta(days=2),
        )
        self.beta = self.make_track(
            "Cherry tune",
            created_at=now - timedelta(days=1),
        )
        self.delta = self.make_track(
            "date tune",
            created_at=now,
            feedback_wanted=True,
        )
        self.like(self.alpha, self.likers[0], self.likers[1])
        self.like(self.gamma, self.likers[1])
        self.like(self.beta, self.likers[0])
        # Pending and rejected entries sit at the front of every
        # ordering if the approved-only rule ever slips: earliest
        # title, newest date, most likes, feedback wanted.
        self.make_track(
            "Aardvark pending",
            moderation_status="PENDING",
            created_at=now,
            feedback_wanted=True,
        )
        self.make_track(
            "Aardvark rejected",
            moderation_status="REJECTED",
            created_at=now,
            feedback_wanted=True,
        )
        pending = Track.objects.get(title="Aardvark pending")
        self.like(pending, *self.likers)

        self.current_url = reverse("challenges:current_challenge")
        self.detail_url = reverse(
            "challenges:challenge_detail",
            kwargs={"pk": self.challenge.pk},
        )
        self.client.force_login(self.user)

    def make_track(
        self,
        title,
        challenge=None,
        moderation_status="APPROVED",
        created_at=None,
        feedback_wanted=False,
    ):
        track = Track.objects.create(
            title=title,
            audio_file="tracks/entry.mp3",
            user=self.user,
            challenge=challenge or self.challenge,
            moderation_status=moderation_status,
            feedback_wanted=feedback_wanted,
        )
        if created_at is not None:
            Track.objects.filter(pk=track.pk).update(
                created_at=created_at
            )
            track.refresh_from_db()
        return track

    def like(self, track, *users):
        for user in users:
            Like.objects.create(user=user, track=track)

    def get_submissions(self, url, params=None):
        response = self.client.get(url, params or {})
        self.assertEqual(response.status_code, 200)
        return response, list(response.context["submissions"])

    # Expected order for each sort, with the feedback filter off.
    def expected_orders(self):
        return {
            "newest": [self.delta, self.beta, self.gamma, self.alpha],
            "oldest": [self.alpha, self.gamma, self.beta, self.delta],
            "title": [self.gamma, self.alpha, self.beta, self.delta],
            "most_liked": [
                self.alpha,
                self.beta,
                self.gamma,
                self.delta,
            ],
        }

    def test_default_sort_is_newest_on_current_page(self):
        response, submissions = self.get_submissions(self.current_url)

        self.assertEqual(
            submissions, self.expected_orders()["newest"]
        )
        self.assertEqual(response.context["current_sort"], "newest")
        self.assertFalse(response.context["feedback_wanted_only"])

    def test_oldest_sort_on_current_page(self):
        _, submissions = self.get_submissions(
            self.current_url, {"sort": "oldest"}
        )

        self.assertEqual(
            submissions, self.expected_orders()["oldest"]
        )

    def test_title_sort_ignores_case_on_current_page(self):
        # "banana" only comes before "Cherry" when case is ignored:
        # a plain ordering would put the capitalised title first.
        _, submissions = self.get_submissions(
            self.current_url, {"sort": "title"}
        )

        self.assertEqual(
            submissions, self.expected_orders()["title"]
        )

    def test_most_liked_sort_newest_first_on_ties(self):
        _, submissions = self.get_submissions(
            self.current_url, {"sort": "most_liked"}
        )

        # Alpha leads on two likes; beta and gamma tie on one and
        # beta is newer; delta has none.
        self.assertEqual(
            submissions, self.expected_orders()["most_liked"]
        )
        self.assertEqual(
            [track.like_count for track in submissions], [2, 1, 1, 0]
        )

    def test_every_sort_applies_on_detail_page(self):
        for sort, expected in self.expected_orders().items():
            with self.subTest(sort=sort):
                response, submissions = self.get_submissions(
                    self.detail_url, {"sort": sort}
                )

                self.assertEqual(submissions, expected)
                self.assertEqual(
                    response.context["current_sort"], sort
                )
                for track in expected:
                    self.assertContains(response, track.title)

    # The pending and rejected tracks would top every ordering
    # above, so exact lists under each sort prove they stay out.
    def test_approved_only_under_every_sort_and_filter(self):
        cases = [
            ({}, self.expected_orders()["newest"]),
            ({"sort": "oldest"}, self.expected_orders()["oldest"]),
            ({"sort": "title"}, self.expected_orders()["title"]),
            (
                {"sort": "most_liked"},
                self.expected_orders()["most_liked"],
            ),
            (
                {"feedback_wanted": "1"},
                [self.delta, self.alpha],
            ),
            (
                {"sort": "oldest", "feedback_wanted": "1"},
                [self.alpha, self.delta],
            ),
            (
                {"sort": "title", "feedback_wanted": "1"},
                [self.alpha, self.delta],
            ),
            (
                {"sort": "most_liked", "feedback_wanted": "1"},
                [self.alpha, self.delta],
            ),
        ]
        for params, expected in cases:
            with self.subTest(params=params):
                response, submissions = self.get_submissions(
                    self.current_url, params
                )

                self.assertEqual(submissions, expected)
                self.assertNotContains(response, "Aardvark pending")
                self.assertNotContains(response, "Aardvark rejected")

    def test_feedback_filter_restricts_to_feedback_wanted(self):
        _, submissions = self.get_submissions(
            self.current_url, {"feedback_wanted": "1"}
        )

        self.assertEqual(submissions, [self.delta, self.alpha])

    def test_feedback_filter_off_without_the_param(self):
        # Only the value 1 filters, matching the feed: anything
        # else leaves the full list in place.
        for params in ({}, {"feedback_wanted": "0"}):
            with self.subTest(params=params):
                _, submissions = self.get_submissions(
                    self.current_url, params
                )

                self.assertEqual(
                    submissions, self.expected_orders()["newest"]
                )

    def test_feedback_filter_combines_with_sort(self):
        _, by_age = self.get_submissions(
            self.current_url,
            {"sort": "oldest", "feedback_wanted": "1"},
        )
        _, by_likes = self.get_submissions(
            self.current_url,
            {"sort": "most_liked", "feedback_wanted": "1"},
        )

        self.assertEqual(by_age, [self.alpha, self.delta])
        self.assertEqual(by_likes, [self.alpha, self.delta])

    def test_invalid_sort_falls_back_to_newest(self):
        for url in (self.current_url, self.detail_url):
            with self.subTest(url=url):
                response, submissions = self.get_submissions(
                    url, {"sort": "bogus"}
                )

                self.assertEqual(
                    submissions, self.expected_orders()["newest"]
                )
                self.assertEqual(
                    response.context["current_sort"], "newest"
                )
                self.assertContains(
                    response, 'value="newest" selected'
                )

    def test_sort_and_filter_params_preserved_in_form(self):
        response = self.client.get(
            self.current_url,
            {"sort": "title", "feedback_wanted": "1"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["current_sort"], "title")
        self.assertTrue(response.context["feedback_wanted_only"])
        self.assertContains(response, 'name="sort"')
        self.assertContains(response, 'value="title" selected')
        self.assertRegex(
            response.content.decode(),
            r'name="feedback_wanted"[^>]*value="1"[^>]*checked',
        )
        # Clearing the filter keeps the chosen sort, so dropping
        # back to all submissions stays in the same order.
        self.assertContains(response, 'href="?sort=title"')
        self.assertContains(response, "Clear filter")

    def test_params_preserved_on_detail_page(self):
        response = self.client.get(
            self.detail_url,
            {"sort": "oldest", "feedback_wanted": "1"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'value="oldest" selected')
        self.assertRegex(
            response.content.decode(),
            r'name="feedback_wanted"[^>]*value="1"[^>]*checked',
        )
        self.assertContains(response, 'href="?sort=oldest"')

    def test_form_defaults_to_newest_without_feedback(self):
        response = self.client.get(self.current_url)

        self.assertContains(response, 'value="newest" selected')
        self.assertNotRegex(
            response.content.decode(),
            r'name="feedback_wanted"[^>]*checked',
        )
        self.assertNotContains(response, "Clear filter")

    def test_each_submission_still_links_to_track_detail(self):
        response, _ = self.get_submissions(
            self.detail_url, {"sort": "most_liked"}
        )

        for track in (
            self.alpha,
            self.beta,
            self.gamma,
            self.delta,
        ):
            self.assertContains(
                response,
                reverse("track_detail", kwargs={"slug": track.slug}),
            )

    def test_empty_state_adapts_when_filter_excludes_all(self):
        past = make_challenge(
            title="May Challenge",
            start=self.today - timedelta(days=60),
            end=self.today - timedelta(days=30),
        )
        self.make_track(
            "Quiet entry", challenge=past, feedback_wanted=False
        )
        url = reverse(
            "challenges:challenge_detail", kwargs={"pk": past.pk}
        )

        response = self.client.get(url, {"feedback_wanted": "1"})

        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response, "No feedback-wanted submissions yet."
        )
        self.assertNotContains(response, "No submissions yet.")
        self.assertNotContains(response, "Quiet entry")

    def test_empty_state_unchanged_without_filter(self):
        past = make_challenge(
            title="May Challenge",
            start=self.today - timedelta(days=60),
            end=self.today - timedelta(days=30),
        )
        self.make_track(
            "Quiet entry", challenge=past, feedback_wanted=False
        )
        url = reverse(
            "challenges:challenge_detail", kwargs={"pk": past.pk}
        )

        response = self.client.get(url)

        self.assertContains(response, "Quiet entry")
        self.assertNotContains(
            response, "No feedback-wanted submissions yet."
        )
