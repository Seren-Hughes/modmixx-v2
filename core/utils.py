from django.conf import settings
from openai import OpenAI


def get_toxicity_score(text):
    """
    Score text using the OpenAI Moderations API.

    Args:
        text (str): The text content to analyze

    Returns:
        float: Highest category score, between 0.0 and 1.0. Callers
            compare against their existing 0.7 threshold, so this
            stands in for the old single toxicity score.

    Raises:
        openai.APIError: If the API call fails. Callers catch this
            and fail open.
    """
    # Callers already skip empty values. Guarding here just avoids
    # a needless call, which the API rejects for empty input.
    if not text:
        return 0.0
    # Timeout so a slow moderation call cannot hang form validation
    # forever, and no retries: the SDK default of 2 would let one
    # validation wait roughly three timeouts before callers fail
    # open on the error. The API key goes in a header, not a URL,
    # but it must still never be logged.
    client = OpenAI(
        api_key=getattr(settings, "OPENAI_API_KEY", None),
        timeout=5,
        max_retries=0,
    )
    result = client.moderations.create(
        model=getattr(
            settings, "OPENAI_MODERATION_MODEL", "omni-moderation-latest"
        ),
        input=text,
    )
    # The SDK returns a pydantic model, not a dict; dict mocks hid
    # the missing model_dump() and every real call raised.
    scores = result.results[0].category_scores.model_dump(by_alias=True)
    return max(scores.values())
