import os

from django.conf import settings
from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.utils.text import slugify


# Create your models here.
class Track(models.Model):
    """
    Represents a music track.
    Attributes:
        title (str): The title of the track.
        slug (str): A unique slug for the track, auto-generated from the title.
        description (str): A brief description of the track.
        audio_file (FileField): The audio file of the track.
        track_image (ImageField): An optional image associated with the track.
        user (ForeignKey): The user who uploaded the track.
        challenge (ForeignKey): The monthly challenge this track was
            entered for, if any.
        feedback_wanted (bool): Whether the uploader is asking other
            members for constructive feedback on this track.
        is_public (bool): Whether anonymous visitors with the link
            may open this track once it is approved.
        created_at (DateTimeField): Timestamp when the track was created.
        updated_at (DateTimeField): Timestamp when the track was last updated.
    Methods:
        save(): Auto-generates a slug from the title if not provided.

    """

    # Basic track information
    title = models.CharField(max_length=200)
    slug = models.SlugField(unique=True, blank=True, null=True)
    description = models.TextField(max_length=1000, blank=True, null=True)

    # File and image fields
    audio_file = models.FileField(upload_to="tracks/", blank=True)
    track_image = models.ImageField(
        upload_to="track_images/", blank=True, null=True
    )

    # User who uploaded the track
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="tracks",
    )

    # Monthly challenge this track was entered for, if any. SET_NULL
    # rather than CASCADE: removing a challenge should unlink its
    # entries, not delete members' tracks with them. related_name
    # gives MonthlyChallenge.tracks, which the challenge page will
    # read to list submissions.
    challenge = models.ForeignKey(
        "challenges.MonthlyChallenge",
        on_delete=models.SET_NULL,
        related_name="tracks",
        null=True,
        blank=True,
    )

    # A plain boolean rather than a tag list: the upload form offers
    # one "Feedback Wanted" checkbox, and the feed only ever needs to
    # separate tracks asking for feedback from those that are not.
    feedback_wanted = models.BooleanField(default=False)

    # Off by default for the same reason profiles are: tracks have
    # always been members-only here, so a track only opens to
    # anonymous visitors once its owner ticks the public box.
    # Moderation still gates them -- a public track that is pending
    # or rejected stays hidden from anonymous visitors.
    is_public = models.BooleanField(default=False)

    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    # Moderation fields
    MOD_STATUS = (
        ("PENDING", "Pending"),
        ("APPROVED", "Approved"),
        ("REJECTED", "Rejected"),
    )
    moderation_status = models.CharField(
        max_length=9, choices=MOD_STATUS, default="PENDING"
    )
    moderation_labels = models.JSONField(blank=True, null=True)
    moderated_at = models.DateTimeField(blank=True, null=True)

    # Track duration
    duration = models.PositiveIntegerField(
        null=True, blank=True, help_text="Duration in seconds"
    )

    class Meta:
        ordering = ["-created_at"]  # Newest tracks first

    def __str__(self):
        display_name = self.user.profile.display_name
        username = self.user.profile.username
        return f"{self.title} by {display_name or username}"

    def save(self, *args, **kwargs):
        # Generate slug from title if not provided OR if title has changed
        if not self.slug or (self.pk and self.title):
            # For existing tracks, check if title changed
            if self.pk:
                try:
                    old_track = Track.objects.get(pk=self.pk)
                    if old_track.title != self.title:
                        # Title changed, regenerate slug
                        base_slug = slugify(self.title)
                        slug = base_slug
                        counter = 1
                        while (
                            Track.objects.filter(slug=slug)
                            .exclude(pk=self.pk)
                            .exists()
                        ):
                            slug = f"{base_slug}-{counter}"
                            counter += 1
                        self.slug = slug
                except Track.DoesNotExist:
                    pass
            else:
                # New track, generate slug
                base_slug = slugify(self.title)
                slug = base_slug
                counter = 1
                while Track.objects.filter(slug=slug).exists():
                    slug = f"{base_slug}-{counter}"
                    counter += 1
                self.slug = slug
        super().save(*args, **kwargs)

    @property
    def audio_mime_type(self):
        # Templates and the API used to claim every file was audio/mpeg,
        # so non-mp3 uploads were offered to the browser under the wrong
        # type. Fall back to mp3 for anything we do not recognise.
        ext = ""
        if self.audio_file and self.audio_file.name:
            ext = os.path.splitext(self.audio_file.name)[1].lstrip(".").lower()
        return {
            "mp3": "audio/mpeg",
            "wav": "audio/wav",
            "flac": "audio/flac",
            "ogg": "audio/ogg",
            "m4a": "audio/mp4",
            "aac": "audio/aac",
        }.get(ext, "audio/mpeg")

    def get_audio_filename(self):
        """Return just the filename without path."""
        if self.audio_file:
            return os.path.basename(self.audio_file.name)
        return "No file"

    def get_image_filename(self):
        """Return just the image filename without path."""
        if self.track_image:
            return os.path.basename(self.track_image.name)
        return "No image"

    def get_duration_display(self):
        """Return duration in MM:SS format"""
        if not self.duration:
            return "Unknown"

        minutes = self.duration // 60
        seconds = self.duration % 60
        return f"{minutes}:{seconds:02d}"


class Like(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="likes",
    )
    track = models.ForeignKey(
        Track,
        on_delete=models.CASCADE,
        related_name="likes",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        # The toggle view checks before it creates, but two requests
        # from the same user can race past that check. The constraint
        # is the backstop: the database refuses a second row for the
        # same user and track instead of double-counting the like.
        constraints = [
            models.UniqueConstraint(
                fields=["user", "track"],
                name="unique_like_per_user_track",
            )
        ]

    def __str__(self):
        return f"{self.user} liked {self.track.title}"


class Report(models.Model):
    STATUS_CHOICES = (
        ("pending", "Pending"),
        ("reviewed", "Reviewed"),
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="reports",
    )
    track = models.ForeignKey(
        Track,
        on_delete=models.CASCADE,
        related_name="reports",
    )
    # Optional detail from the reporter. The view trims and caps it at
    # the field length; admins read the rest in the moderation queue.
    reason = models.TextField(max_length=500, blank=True)
    status = models.CharField(
        max_length=20, choices=STATUS_CHOICES, default="pending"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Report of {self.track.title} by {self.user} ({self.status})"


# Signal handler to delete files from S3 when a Track is deleted
@receiver(post_delete, sender=Track)
def delete_files_on_track_delete(sender, instance, **kwargs):
    """Delete audio and image files from S3 when a Track instance is deleted.
    Args:
        sender (Model): The model class that sent the signal.
        instance (Track): The instance of the Track being deleted.
        **kwargs: Additional keyword arguments.
    """
    # Check if the instance has audio_file and track_image, then delete them
    if instance.audio_file:
        instance.audio_file.delete(save=False)
    if instance.track_image:
        instance.track_image.delete(save=False)
