import base64
import logging

from django.conf import settings
from openai import OpenAI

logger = logging.getLogger(__name__)

# Threshold tiers carried over from the policy this replaces. The
# drug tier stays at 99% because those categories false-positive easily
# (e.g. a prescription bottle in a normal photo); the old serious tier
# (nudity, sexual activity, violence, hate symbols, smoking) maps to
# the OpenAI sexual/violence/hate categories at 85%. Everything else
# -- harassment and self-harm -- keeps the old 80% default.
_DRUG_CATEGORIES = {"illicit", "illicit/violent"}
_SERIOUS_CATEGORIES = {
    "sexual",
    "sexual/minors",
    "violence",
    "violence/graphic",
    "hate",
    "hate/threatening",
}


def _threshold_for(category):
    if category in _DRUG_CATEGORIES:
        return 0.99
    if category in _SERIOUS_CATEGORIES:
        return 0.85
    return 0.80


def _image_mime_type(image_bytes):
    # Sniff the format from magic bytes rather than trusting the
    # upload's declared type, which the form already validated but
    # this service should not rely on.
    if image_bytes[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if image_bytes[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if image_bytes[:4] == b"RIFF" and image_bytes[8:12] == b"WEBP":
        return "image/webp"
    if image_bytes[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    # Uploads only allow jpg/png/webp, so this is just a fallback for
    # bytes that do not match any known header.
    return "image/jpeg"


def scan_image_bytes(image_bytes: bytes):
    """
    Scan image content using the OpenAI Moderations API.

    Analyzes image bytes for inappropriate content including sexual
    content, violence, hate, and illicit material. Implements
    confidence-based thresholds for different content types.

    Args:
        image_bytes (bytes): Raw image data to analyze

    Returns:
        tuple: (allowed: bool, labels: list, failed: bool)
            - allowed: Whether image passes moderation
            - labels: List of detected moderation labels with confidence
            - failed: Whether the scan process failed (fail-open policy)

    Labels keep the previous shape, {"Name": ..., "Confidence":
    ...} with confidence on a 0-100 scale, so stored moderation_labels
    and admin display keep working unchanged.

    Confidence Thresholds:
        - Illicit content: 99% (avoid false positives)
        - Sexual/violent/hate content: 85% (stricter enforcement)
        - Other inappropriate content: 80% (default minimum)
    """
    if not getattr(settings, "IMAGE_MODERATION_ENABLED", True):
        return True, [], False
    try:
        # The API takes an image URL, but an upload has no public URL
        # yet, so send the bytes as a base64 data URI instead.
        data_uri = "data:{};base64,{}".format(
            _image_mime_type(image_bytes),
            base64.b64encode(image_bytes).decode("ascii"),
        )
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
            input=[{"type": "image_url", "image_url": {"url": data_uri}}],
        )
        # The SDK returns a pydantic model, not a dict; model_dump
        # with aliases keeps the "illicit/violent" style names the
        # threshold tiers below are keyed on.
        scores = result.results[0].category_scores.model_dump(
            by_alias=True
        )
        labels = [
            {"Name": category, "Confidence": score * 100}
            for category, score in scores.items()
        ]
        blocked = any(
            score >= _threshold_for(category)
            for category, score in scores.items()
        )
        return (not blocked), labels, False
    except Exception as e:
        # Log only the exception type. The full message can carry
        # request details we do not want in the logs.
        logger.warning(
            "Image moderation scan failed (fail-open): %s", type(e).__name__
        )
        return True, [], True  # Fail-open: allowed but mark as failed
