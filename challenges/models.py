from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


# Create your models here.
class MonthlyChallenge(models.Model):
    """
    A monthly challenge members can submit tracks to.

    Fields:
        title: The challenge name shown on the challenge page.
        description: What the challenge is about.
        rules: Submission rules shown alongside the description.
        start_date: First date the challenge is active (inclusive).
        end_date: Last date the challenge is active (inclusive).
    """

    # Challenge information
    title = models.CharField(max_length=200)
    description = models.TextField()
    rules = models.TextField()

    # Active window. Dates, not datetimes: a monthly challenge runs
    # whole days, so the boundary days count as active.
    start_date = models.DateField()
    end_date = models.DateField()

    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]  # Newest challenges first
        constraints = [
            # Backstop for writes that skip full_clean() (bulk updates,
            # raw saves): the window must run forwards.
            models.CheckConstraint(
                condition=models.Q(end_date__gt=models.F("start_date")),
                name="monthlychallenge_end_after_start",
            )
        ]

    def __str__(self):
        return self.title

    def clean(self):
        super().clean()
        # Same rule as the CheckConstraint, but raised here so admin
        # and form errors point at end_date instead of failing on save.
        if (
            self.start_date
            and self.end_date
            and self.end_date <= self.start_date
        ):
            raise ValidationError(
                {"end_date": "End date must be after the start date."}
            )

    @classmethod
    def current(cls):
        """
        Return the challenge active today, or None if there is none.

        Both boundary dates count. Overlapping windows should not
        happen for monthly challenges, but if they do the most
        recently started one wins so the result is deterministic.
        """
        today = timezone.localdate()
        return (
            cls.objects.filter(
                start_date__lte=today, end_date__gte=today
            )
            .order_by("-start_date", "-id")
            .first()
        )
