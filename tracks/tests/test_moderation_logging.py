import contextlib
from io import StringIO
from unittest import mock

from django.test import SimpleTestCase, override_settings

from ..forms import TrackUploadForm


# A Perspective failure should fail open, and the log must not carry the
# keyed URL that requests puts in exception messages.
class PerspectiveFailureLoggingTests(SimpleTestCase):
    def setUp(self):
        self.form = TrackUploadForm()
        self.secret_url = (
            "https://commentanalyzer.googleapis.com/"
            "v1alpha1/comments:analyze?key=fake-perspective-key"
        )

    def test_title_failure_fails_open_without_logging_key(self):
        self.form.cleaned_data = {"title": "Good title"}
        error = RuntimeError(f"request failed for {self.secret_url}")
        with mock.patch(
            "tracks.forms.get_toxicity_score", side_effect=error
        ):
            with self.assertLogs("tracks.forms", level="WARNING") as logs:
                result = self.form.clean_title()

        self.assertEqual(result, "Good title")
        output = "\n".join(logs.output)
        self.assertIn("RuntimeError", output)
        self.assertNotIn("fake-perspective-key", output)
        self.assertNotIn("commentanalyzer.googleapis.com", output)

    def test_description_failure_fails_open_without_logging_key(self):
        self.form.cleaned_data = {"description": "Some good details"}
        error = RuntimeError(f"request failed for {self.secret_url}")
        with mock.patch(
            "tracks.forms.get_toxicity_score", side_effect=error
        ):
            with self.assertLogs("tracks.forms", level="WARNING") as logs:
                result = self.form.clean_description()

        self.assertEqual(result, "Some good details")
        output = "\n".join(logs.output)
        self.assertIn("RuntimeError", output)
        self.assertNotIn("fake-perspective-key", output)


# Rekognition gets bounded timeouts too, and a failed scan still fails open.
@override_settings(
    REKOGNITION_ACCESS_KEY="fake-rekognition-key",
    REKOGNITION_SECRET="fake-rekognition-secret",
)
class RekognitionFailureTests(SimpleTestCase):
    def test_failed_scan_fails_open_without_logging_key(self):
        from ..services.moderation import scan_image_bytes

        client = mock.Mock()
        client.detect_moderation_labels.side_effect = RuntimeError(
            "scan failed for fake-rekognition-key"
        )
        stdout = StringIO()
        with mock.patch(
            "tracks.services.moderation.boto3.client",
            return_value=client,
        ) as boto_client:
            with contextlib.redirect_stdout(stdout):
                with self.assertLogs(
                    "tracks.services.moderation", level="WARNING"
                ) as logs:
                    result = scan_image_bytes(b"image bytes")

        self.assertEqual(result, (True, [], True))
        output = "\n".join(logs.output)
        self.assertIn("RuntimeError", output)
        self.assertNotIn("fake-rekognition-key", output)
        self.assertNotIn("fake-rekognition-key", stdout.getvalue())

        # The client is created with timeouts, so calls cannot hang.
        config = boto_client.call_args.kwargs["config"]
        self.assertEqual(config.connect_timeout, 3)
        self.assertEqual(config.read_timeout, 5)
