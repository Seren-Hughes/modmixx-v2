from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase, override_settings
from openai.types.moderation import CategoryScores

from .. import utils


# Use the real SDK class here: category_scores is a pydantic model,
# not a dict, and dict mocks hid the missing model_dump() call that
# silently disabled moderation on every real API response.
def _category_scores(scores):
    defaults = {
        field.alias or name: 0.0
        for name, field in CategoryScores.model_fields.items()
    }
    defaults.update(scores)
    return CategoryScores(**defaults)


def _result(scores):
    return SimpleNamespace(
        results=[SimpleNamespace(category_scores=_category_scores(scores))]
    )


class OpenAITextModerationTests(SimpleTestCase):
    # Callers compare against >0.7, so the highest category score
    # stands in for the old single toxicity score.
    @override_settings(
        OPENAI_API_KEY="fake-openai-key",
        OPENAI_MODERATION_MODEL="test-model",
    )
    def test_returns_highest_category_score(self):
        with mock.patch.object(utils, "OpenAI") as openai_class:
            create = openai_class.return_value.moderations.create
            create.return_value = _result(
                {"hate": 0.1, "harassment": 0.82, "violence": 0.3}
            )
            score = utils.get_toxicity_score("hello")

        self.assertEqual(score, 0.82)
        create.assert_called_once_with(model="test-model", input="hello")

    # A hanging moderation call must not hang form validation, so
    # the timeout is set on the client and retries are off: the SDK
    # default of 2 would multiply the wait before failing open.
    @override_settings(OPENAI_API_KEY="fake-openai-key")
    def test_client_configured_with_timeout_and_no_retries(self):
        with mock.patch.object(utils, "OpenAI") as openai_class:
            create = openai_class.return_value.moderations.create
            create.return_value = _result({"hate": 0.1})
            utils.get_toxicity_score("hello")

        openai_class.assert_called_once_with(
            api_key="fake-openai-key", timeout=5, max_retries=0
        )

    # Callers fail open when this raises, and log only the exception
    # type, so check the error propagates and nothing is logged here
    # where the key could leak into output.
    @override_settings(OPENAI_API_KEY="fake-openai-key")
    def test_api_failure_raises_without_logging(self):
        with mock.patch.object(utils, "OpenAI") as openai_class:
            create = openai_class.return_value.moderations.create
            create.side_effect = RuntimeError("timed out")
            with self.assertRaises(RuntimeError):
                with self.assertNoLogs():
                    utils.get_toxicity_score("hello")

    # Callers already skip empty values; returning 0.0 here just
    # avoids a needless call, which the API rejects for empty input.
    def test_empty_text_skips_api_call(self):
        with mock.patch.object(utils, "OpenAI") as openai_class:
            self.assertEqual(utils.get_toxicity_score(""), 0.0)

        openai_class.assert_not_called()
