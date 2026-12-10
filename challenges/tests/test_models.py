from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone

from ..models import MonthlyChallenge


def make_challenge(title="June Challenge", start=None, end=None):
    today = timezone.localdate()
    return MonthlyChallenge.objects.create(
        title=title,
        description="Make a track about summer.",
        rules="One track per member.",
        start_date=start or today - timedelta(days=1),
        end_date=end or today + timedelta(days=30),
    )


class MonthlyChallengeCreationTests(TestCase):
    def test_create_stores_fields_and_timestamps(self):
        today = timezone.localdate()
        challenge = MonthlyChallenge.objects.create(
            title="June Challenge",
            description="Make a track about summer.",
            rules="One track per member.",
            start_date=today,
            end_date=today + timedelta(days=30),
        )

        self.assertEqual(challenge.title, "June Challenge")
        self.assertEqual(
            challenge.description, "Make a track about summer."
        )
        self.assertEqual(challenge.rules, "One track per member.")
        self.assertEqual(challenge.start_date, today)
        self.assertEqual(
            challenge.end_date, today + timedelta(days=30)
        )
        self.assertIsNotNone(challenge.created_at)
        self.assertIsNotNone(challenge.updated_at)

    def test_str_returns_title(self):
        challenge = make_challenge(title="June Challenge")

        self.assertEqual(str(challenge), "June Challenge")


class MonthlyChallengeValidationTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()

    def build(self, start, end):
        return MonthlyChallenge(
            title="June Challenge",
            description="Make a track about summer.",
            rules="One track per member.",
            start_date=start,
            end_date=end,
        )

    def test_end_date_equal_to_start_date_is_rejected(self):
        challenge = self.build(self.today, self.today)

        with self.assertRaises(ValidationError) as raised:
            challenge.full_clean()
        self.assertIn("end_date", raised.exception.message_dict)

    def test_end_date_before_start_date_is_rejected(self):
        challenge = self.build(
            self.today + timedelta(days=1), self.today
        )

        with self.assertRaises(ValidationError) as raised:
            challenge.full_clean()
        self.assertIn("end_date", raised.exception.message_dict)

    def test_end_date_after_start_date_passes(self):
        challenge = self.build(
            self.today, self.today + timedelta(days=1)
        )

        challenge.full_clean()  # Should not raise.

    def test_database_rejects_end_date_not_after_start_date(self):
        # objects.create() skips clean(), so this exercises the
        # CheckConstraint backstop. The atomic block keeps the
        # expected IntegrityError from poisoning the test.
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                MonthlyChallenge.objects.create(
                    title="Backwards Challenge",
                    description="Make a track about summer.",
                    rules="One track per member.",
                    start_date=self.today,
                    end_date=self.today,
                )


class MonthlyChallengeCurrentTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()

    def test_current_returns_none_when_no_challenges_exist(self):
        self.assertIsNone(MonthlyChallenge.current())

    def test_current_returns_challenge_active_today(self):
        challenge = make_challenge(
            start=self.today - timedelta(days=5),
            end=self.today + timedelta(days=5),
        )

        self.assertEqual(MonthlyChallenge.current(), challenge)

    def test_current_includes_challenge_starting_today(self):
        challenge = make_challenge(
            start=self.today,
            end=self.today + timedelta(days=30),
        )

        self.assertEqual(MonthlyChallenge.current(), challenge)

    def test_current_includes_challenge_ending_today(self):
        challenge = make_challenge(
            start=self.today - timedelta(days=30),
            end=self.today,
        )

        self.assertEqual(MonthlyChallenge.current(), challenge)

    def test_current_excludes_past_challenge(self):
        make_challenge(
            title="May Challenge",
            start=self.today - timedelta(days=60),
            end=self.today - timedelta(days=30),
        )

        self.assertIsNone(MonthlyChallenge.current())

    def test_current_excludes_future_challenge(self):
        make_challenge(
            title="July Challenge",
            start=self.today + timedelta(days=1),
            end=self.today + timedelta(days=30),
        )

        self.assertIsNone(MonthlyChallenge.current())

    def test_current_ignores_past_and_future_around_active(self):
        active = make_challenge(
            title="June Challenge",
            start=self.today - timedelta(days=5),
            end=self.today + timedelta(days=5),
        )
        make_challenge(
            title="May Challenge",
            start=self.today - timedelta(days=60),
            end=self.today - timedelta(days=30),
        )
        make_challenge(
            title="July Challenge",
            start=self.today + timedelta(days=1),
            end=self.today + timedelta(days=30),
        )

        self.assertEqual(MonthlyChallenge.current(), active)

    def test_current_prefers_most_recent_start_when_windows_overlap(
        self,
    ):
        # Overlapping monthly windows should not happen, but the
        # tie-break keeps current() deterministic if they do.
        make_challenge(
            title="Early Challenge",
            start=self.today - timedelta(days=20),
            end=self.today + timedelta(days=20),
        )
        recent = make_challenge(
            title="June Challenge",
            start=self.today - timedelta(days=2),
            end=self.today + timedelta(days=20),
        )

        self.assertEqual(MonthlyChallenge.current(), recent)
