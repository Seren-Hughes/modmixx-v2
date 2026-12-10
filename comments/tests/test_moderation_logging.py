from unittest import mock

from django.test import SimpleTestCase

from ..forms import CommentForm


# A Perspective failure should fail open, and the log must not carry the
# keyed URL that requests puts in exception messages.
class PerspectiveFailureLoggingTests(SimpleTestCase):
    def test_content_failure_fails_open_without_logging_key(self):
        form = CommentForm()
        form.cleaned_data = {"content": "Nice track"}
        error = RuntimeError(
            "request failed for https://commentanalyzer.googleapis.com/"
            "v1alpha1/comments:analyze?key=fake-perspective-key"
        )
        with mock.patch(
            "comments.forms.get_toxicity_score", side_effect=error
        ):
            with self.assertLogs("comments.forms", level="WARNING") as logs:
                result = form.clean_content()

        self.assertEqual(result, "Nice track")
        output = "\n".join(logs.output)
        self.assertIn("RuntimeError", output)
        self.assertNotIn("fake-perspective-key", output)
        self.assertNotIn("commentanalyzer.googleapis.com", output)
