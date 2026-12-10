import tempfile
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.utils import timezone
from PIL import Image

from accounts.models import CustomUser

from ..forms import TrackUploadForm
from ..models import Track

# The moderation tests upload real files, so they need a temp folder
MODERATION_TEST_STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
        ),
    },
}


def png_upload(name="new.png"):
    buffer = BytesIO()
    Image.new("RGB", (1, 1), color="white").save(
        buffer, format="PNG"
    )
    return SimpleUploadedFile(
        name, buffer.getvalue(), content_type="image/png"
    )


class TrackModerationPreservationTests(TestCase):
    def setUp(self):
        # Keep uploads off S3 and use a throwaway media folder.
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        override = override_settings(
            STORAGES=MODERATION_TEST_STORAGES,
            MEDIA_ROOT=self.temp_dir.name,
        )
        override.enable()
        self.addCleanup(override.disable)

        toxicity = mock.patch(
            "tracks.forms.get_toxicity_score", return_value=0.0
        )
        toxicity.start()
        self.addCleanup(toxicity.stop)

        user = CustomUser.objects.create_user(
            email="bob@example.com", password="test-pass-123"
        )
        self.track = Track.objects.create(
            title="Old title",
            description="About this track",
            audio_file="tracks/old.mp3",
            track_image="track_images/old.png",
            user=user,
        )
        self.moderated_at = timezone.now() - timedelta(days=1)
        Track.objects.filter(pk=self.track.pk).update(
            moderation_status="REJECTED",
            moderation_labels=[{"Name": "Violence"}],
            moderated_at=self.moderated_at,
        )
        self.track.refresh_from_db()
        self.moderated_at = self.track.moderated_at

        # No audio file on disk: the form handles a missing file when
        # working out duration, and an open handle blocks temp cleanup.
        media = Path(self.temp_dir.name)
        (media / "track_images").mkdir(parents=True, exist_ok=True)
        (media / "track_images" / "old.png").write_bytes(b"old image")

    def form_data(self, **overrides):
        data = {
            "title": "Old title",
            "description": "About this track",
        }
        data.update(overrides)
        return data

    # A title-only edit should not approve an image rejected by a reviewer.
    def test_title_only_edit_keeps_rejected_status(self):
        with mock.patch("tracks.forms.scan_image_bytes") as scan:
            form = TrackUploadForm(
                self.form_data(title="New title"),
                instance=self.track,
            )
            self.assertTrue(form.is_valid(), form.errors)
            form.save()
            scan.assert_not_called()

        self.track.refresh_from_db()
        self.assertEqual(self.track.title, "New title")
        self.assertEqual(self.track.moderation_status, "REJECTED")
        self.assertEqual(
            self.track.moderation_labels, [{"Name": "Violence"}]
        )
        self.assertEqual(self.track.moderated_at, self.moderated_at)

    # Uploading a replacement image should still apply the scan result.
    def test_new_image_applies_moderation_result(self):
        with mock.patch(
            "tracks.forms.scan_image_bytes",
            return_value=(True, [], False),
        ) as scan:
            form = TrackUploadForm(
                self.form_data(),
                {"track_image": png_upload()},
                instance=self.track,
            )
            self.assertTrue(form.is_valid(), form.errors)
            form.save()
            scan.assert_called_once()

        self.track.refresh_from_db()
        self.assertEqual(self.track.moderation_status, "APPROVED")
        self.assertEqual(self.track.moderation_labels, [])
        self.assertGreater(self.track.moderated_at, self.moderated_at)
