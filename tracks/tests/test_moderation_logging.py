import contextlib
from io import StringIO
from unittest import mock

from django.test import SimpleTestCase, override_settings
from openai.types.moderation import CategoryScores

from ..forms import TrackUploadForm


# Use the real SDK class here: category_scores is a pydantic model,
# not a dict, and dict mocks hid the missing model_dump() call that
# silently let every image pass on real API responses.
def _category_scores(scores):
    defaults = {
        field.alias or name: 0.0
        for name, field in CategoryScores.model_fields.items()
    }
    defaults.update(scores)
    return CategoryScores(**defaults)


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


# Image moderation gets bounded timeouts too, and a failed scan
# still fails open. The OpenAI client is mocked so no real API call
# is made.
@override_settings(
    OPENAI_API_KEY="fake-openai-key",
    OPENAI_MODERATION_MODEL="omni-moderation-latest",
    IMAGE_MODERATION_ENABLED=True,
)
class OpenAIImageModerationTests(SimpleTestCase):
    def _scan(self, scores, image_bytes=b"\xff\xd8\xff\xe0fake-jpeg"):
        from ..services.moderation import scan_image_bytes

        result = mock.MagicMock()
        result.results[0].category_scores = _category_scores(scores)
        with mock.patch("tracks.services.moderation.OpenAI") as client:
            client.return_value.moderations.create.return_value = result
            outcome = scan_image_bytes(image_bytes)
        return outcome, client

    def test_blocked_at_each_tier_threshold(self):
        cases = [
            ("illicit", 0.99),
            ("illicit/violent", 0.99),
            ("sexual", 0.85),
            ("sexual/minors", 0.85),
            ("violence", 0.85),
            ("violence/graphic", 0.85),
            ("hate", 0.85),
            ("hate/threatening", 0.85),
            ("harassment", 0.80),
            ("harassment/threatening", 0.80),
            ("self-harm", 0.80),
            ("self-harm/intent", 0.80),
            ("self-harm/instructions", 0.80),
        ]
        for category, score in cases:
            with self.subTest(category=category):
                (allowed, _labels, failed), _client = self._scan(
                    {category: score}
                )
                self.assertFalse(allowed)
                self.assertFalse(failed)

    def test_allowed_below_thresholds(self):
        # Slash-named categories sit just under their tier thresholds
        # but above the 0.80 default, so this also catches a parse
        # that drops the aliases and mis-tiers them.
        scores = {
            "illicit": 0.98,
            "illicit/violent": 0.98,
            "sexual": 0.84,
            "sexual/minors": 0.84,
            "violence": 0.84,
            "violence/graphic": 0.84,
            "hate": 0.84,
            "hate/threatening": 0.84,
            "harassment": 0.79,
            "self-harm": 0.79,
            "self-harm/intent": 0.79,
        }
        (allowed, _labels, failed), _client = self._scan(scores)

        self.assertTrue(allowed)
        self.assertFalse(failed)

    def test_labels_keep_name_confidence_shape(self):
        (_allowed, labels, _failed), _client = self._scan(
            {"sexual": 0.5, "harassment": 0.25}
        )

        # The real SDK object carries every category, so look the
        # two under test up by name rather than expecting only them.
        by_name = {label["Name"]: label["Confidence"] for label in labels}
        self.assertEqual(by_name["sexual"], 50.0)
        self.assertEqual(by_name["harassment"], 25.0)
        self.assertTrue(
            all(set(label) == {"Name", "Confidence"} for label in labels)
        )

    def test_client_created_with_timeout_and_no_retries(self):
        _outcome, client = self._scan({"sexual": 0.1})

        # Bounded timeouts and no retries, so calls cannot hang.
        self.assertEqual(client.call_args.kwargs["timeout"], 5)
        self.assertEqual(client.call_args.kwargs["max_retries"], 0)
        self.assertEqual(
            client.call_args.kwargs["api_key"], "fake-openai-key"
        )

    def test_data_uri_uses_sniffed_mime_type(self):
        png = b"\x89PNG\r\n\x1a\nfake-png"
        _outcome, client = self._scan({"sexual": 0.1}, png)

        create_kwargs = (
            client.return_value.moderations.create.call_args.kwargs
        )
        self.assertEqual(
            create_kwargs["model"], "omni-moderation-latest"
        )
        image_input = create_kwargs["input"][0]
        self.assertEqual(image_input["type"], "image_url")
        self.assertTrue(
            image_input["image_url"]["url"].startswith(
                "data:image/png;base64,"
            )
        )

    def test_disabled_skips_api_call(self):
        from ..services.moderation import scan_image_bytes

        with override_settings(IMAGE_MODERATION_ENABLED=False):
            with mock.patch(
                "tracks.services.moderation.OpenAI"
            ) as client:
                result = scan_image_bytes(b"\xff\xd8\xff\xe0fake-jpeg")

        self.assertEqual(result, (True, [], False))
        client.assert_not_called()

    def test_failed_scan_fails_open_without_logging_key(self):
        from ..services.moderation import scan_image_bytes

        error = RuntimeError(
            "scan failed for fake-openai-key data:image/jpeg;base64,x"
        )
        stdout = StringIO()
        with mock.patch("tracks.services.moderation.OpenAI") as client:
            client.return_value.moderations.create.side_effect = error
            with contextlib.redirect_stdout(stdout):
                with self.assertLogs(
                    "tracks.services.moderation", level="WARNING"
                ) as logs:
                    result = scan_image_bytes(b"\xff\xd8\xff\xe0fake-jpeg")

        self.assertEqual(result, (True, [], True))
        output = "\n".join(logs.output)
        self.assertIn("RuntimeError", output)
        self.assertNotIn("fake-openai-key", output)
        self.assertNotIn("fake-openai-key", stdout.getvalue())
