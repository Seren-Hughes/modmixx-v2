from unittest import mock

from django.test import SimpleTestCase

from .. import utils


class PerspectiveTimeoutTests(SimpleTestCase):
    # A hanging Perspective call must not hang form validation, so the
    # timeout has to be passed on every request.
    def test_post_passes_timeout_and_returns_score(self):
        response = mock.Mock()
        response.json.return_value = {
            "attributeScores": {
                "TOXICITY": {"summaryScore": {"value": 0.2}}
            }
        }
        with mock.patch.object(
            utils, "PERSPECTIVE_API_KEY", "fake-perspective-key"
        ), mock.patch.object(
            utils.requests, "post", return_value=response
        ) as post:
            score = utils.get_toxicity_score("hello")

        self.assertEqual(score, 0.2)
        self.assertEqual(post.call_args.kwargs["timeout"], 5)

    # Callers fail open when this raises, so just check it propagates.
    def test_post_failure_raises(self):
        with mock.patch.object(utils.requests, "post") as post:
            post.side_effect = utils.requests.Timeout("timed out")
            with self.assertRaises(utils.requests.Timeout):
                utils.get_toxicity_score("hello")
