import calendar
from datetime import date
from io import StringIO

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone

from ..models import MonthlyChallenge


def month_window(today, offset):
    # Worked out here rather than imported from the command, so the
    # test checks the command against dates computed independently:
    # shift by whole months, then take the 1st to the month's last
    # day, handling the December to January rollover.
    month_index = today.year * 12 + (today.month - 1) + offset
    year, month_zero_based = divmod(month_index, 12)
    month = month_zero_based + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last_day)


def run_command():
    stdout = StringIO()
    call_command("seed_demo_challenges", stdout=stdout)
    return stdout.getvalue()


def snapshot():
    # Every stored field, so a re-run can be checked for having
    # changed nothing at all.
    return list(
        MonthlyChallenge.objects.order_by("start_date").values_list(
            "id",
            "title",
            "description",
            "rules",
            "start_date",
            "end_date",
            "created_at",
            "updated_at",
        )
    )


class SeedDemoChallengesCommandTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()

    def test_creates_past_current_and_upcoming_challenges(self):
        output = run_command()

        self.assertEqual(MonthlyChallenge.objects.count(), 3)
        challenges = list(MonthlyChallenge.objects.order_by("start_date"))
        # Briefs land in window order: past, current, upcoming.
        self.assertEqual(
            [challenge.title for challenge in challenges],
            [
                "Rebuild a Classic",
                "Sample a Sound Around You",
                "Finish the Idea",
            ],
        )
        for offset, challenge in zip((-1, 0, 1), challenges):
            start_date, end_date = month_window(self.today, offset)
            self.assertEqual(challenge.start_date, start_date)
            self.assertEqual(challenge.end_date, end_date)
            self.assertTrue(challenge.title.strip())
            self.assertTrue(challenge.description.strip())
            self.assertTrue(challenge.rules.strip())

        past, current, upcoming = challenges
        self.assertLess(past.end_date, self.today)
        self.assertLessEqual(current.start_date, self.today)
        self.assertLessEqual(self.today, current.end_date)
        self.assertGreater(upcoming.start_date, self.today)
        self.assertEqual(MonthlyChallenge.current(), current)

        for challenge in challenges:
            self.assertIn(f"Created: {challenge.title}", output)
        self.assertIn("3 created, 0 skipped", output)

    def test_second_run_creates_no_duplicates_and_updates_nothing(
        self,
    ):
        run_command()
        before = snapshot()

        output = run_command()

        self.assertEqual(MonthlyChallenge.objects.count(), 3)
        self.assertEqual(snapshot(), before)
        for row in before:
            self.assertIn(f"Skipped (already exists): {row[1]}", output)
        self.assertIn("0 created, 3 skipped", output)
