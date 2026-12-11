import calendar
from datetime import date

from django.core.management.base import BaseCommand
from django.utils import timezone

from challenges.models import MonthlyChallenge


# One brief per window, in date order: last month, this month, then
# next month. The briefs are written to work in any month, so the
# same three can be reused whenever this is run.
DEMO_CHALLENGES = (
    {
        "month_offset": -1,
        "title": "Rebuild a Classic",
        "description": (
            "Take a well-known track and rebuild its structure from "
            "scratch in your own style. Keep the bones — the intro, "
            "the build, the drop, the outro — but write every part "
            "yourself instead of copying the original. The point is "
            "to learn what makes the arrangement work by putting "
            "your own track through the same shape."
        ),
        "rules": (
            "- One complete track per member.\n"
            "- Build the arrangement from scratch; do not copy "
            "loops, stems or melodies from the original.\n"
            "- Name your track after the classic it rebuilds from "
            "if you like, so listeners can compare.\n"
            "- Submit before the challenge window closes."
        ),
    },
    {
        "month_offset": 0,
        "title": "Sample a Sound Around You",
        "description": (
            "Make a track built around a short sample you recorded "
            "yourself — kitchen percussion, street noise, a voice "
            "note, anything in reach. Use the sample as the lead, "
            "the rhythm, or texture, and build the rest of the "
            "track around it. Everyday sounds are welcome here; "
            "polish is not the point."
        ),
        "rules": (
            "- One track per member.\n"
            "- The main sample must be recorded by you; do not use "
            "a commercial sample pack for it.\n"
            "- Other instruments and loops are fine, as long as "
            "your sample is clearly in the track.\n"
            "- Get permission from anyone identifiable in a "
            "real-world recording before using it."
        ),
    },
    {
        "month_offset": 1,
        "title": "Finish the Idea",
        "description": (
            "Dig out an unfinished project and bring it to a final "
            "mix. It can be however old and however rough it starts "
            "out, but the finished version needs a beginning, an "
            "ending and a mix you are happy to play to someone "
            "else. This month is about closing loops, not starting "
            "new ones."
        ),
        "rules": (
            "- One track per member.\n"
            "- The track must use work started before this "
            "challenge — no brand-new sketches.\n"
            "- It needs a clear start and end, not a loop that "
            "just stops.\n"
            "- Fix the mix if you can; a finished rough mix beats "
            "a perfect loop."
        ),
    },
)


def _month_window(today, offset):
    # Shift by whole months from a month index rather than stepping
    # days, so December rolls into January of the next year and each
    # window runs from the 1st to that month's actual last day.
    month_index = today.year * 12 + (today.month - 1) + offset
    year, month_zero_based = divmod(month_index, 12)
    month = month_zero_based + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last_day)


class Command(BaseCommand):
    help = "Create demo challenges for last, this and next month."

    def handle(self, *args, **options):
        today = timezone.localdate()
        created_count = 0
        skipped_count = 0

        for demo in DEMO_CHALLENGES:
            start_date, end_date = _month_window(today, demo["month_offset"])
            # Keyed on title plus start_date: a re-run in the same
            # month finds the rows already there instead of adding
            # duplicates, while the same brief next month is a new
            # window and gets its own row. Defaults only apply when
            # the row is created, so a re-run changes nothing.
            challenge, created = MonthlyChallenge.objects.get_or_create(
                title=demo["title"],
                start_date=start_date,
                defaults={
                    "description": demo["description"],
                    "rules": demo["rules"],
                    "end_date": end_date,
                },
            )
            window = (
                f"{challenge.start_date:%d %b %Y} to "
                f"{challenge.end_date:%d %b %Y}"
            )
            if created:
                created_count += 1
                self.stdout.write(
                    self.style.SUCCESS(
                        f"Created: {challenge.title} ({window})"
                    )
                )
            else:
                skipped_count += 1
                self.stdout.write(
                    f"Skipped (already exists): "
                    f"{challenge.title} ({window})"
                )

        self.stdout.write(
            f"Done: {created_count} created, " f"{skipped_count} skipped."
        )
