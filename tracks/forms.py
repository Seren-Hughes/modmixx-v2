import logging
import os
import re

from django import forms
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import (
    InMemoryUploadedFile,
    TemporaryUploadedFile,
)
from django.core.validators import FileExtensionValidator
from django.db.models import Q, Subquery
from django.utils import timezone
from mutagen import File as MutagenFile
from ulid import ULID

from challenges.models import MonthlyChallenge
from core.utils import get_toxicity_score

from .models import Track
from .services.moderation import scan_image_bytes

logger = logging.getLogger(__name__)

# Mutagen reports the format it found by class (MP3, WAVE, ...), not
# by the name the browser sent. Map each class to a family so a WAV
# renamed to .mp3 can be caught instead of stored under a false name.
_AUDIO_FORMAT_FAMILIES = {
    "MP3": "mp3",
    "WAVE": "wav",
    "FLAC": "flac",
    "OggVorbis": "ogg",
    "OggOpus": "ogg",
    "OggFLAC": "ogg",
    "OggSpeex": "ogg",
    "MP4": "mp4",
    "AAC": "aac",
    # Formats Mutagen can read but uploads may not use. Naming them
    # here puts renamed files on the mismatch path below.
    "AIFF": "aiff",
    "ASF": "asf",
    "APEv2File": "ape",
    "ID3FileType": "id3",
    "OggTheora": "oggtheora",
    "TrueAudio": "trueaudio",
    "WavPack": "wavpack",
    "Musepack": "musepack",
    "MonkeysAudio": "monkeysaudio",
    "OptimFROG": "optimfrog",
    "AC3": "ac3",
    "SMF": "smf",
    "TAK": "tak",
    "DSF": "dsf",
    "DSDIFF": "dsdiff",
}

# Which parsed families each allowed extension may contain. An .aac
# upload may be a raw AAC stream or an MP4 container, so both count.
_EXTENSION_FAMILIES = {
    "mp3": {"mp3"},
    "wav": {"wav"},
    "flac": {"flac"},
    "ogg": {"ogg"},
    "m4a": {"mp4"},
    "aac": {"aac", "mp4"},
}

_MODULE_FAMILIES = {
    "mp3": "mp3",
    "wave": "wav",
    "flac": "flac",
    "oggvorbis": "ogg",
    "oggopus": "ogg",
    "oggflac": "ogg",
    "mp4": "mp4",
    "aac": "aac",
}

_MIME_FAMILIES = {
    "audio/mpeg": "mp3",
    "audio/mp3": "mp3",
    "audio/wav": "wav",
    "audio/wave": "wav",
    "audio/x-wav": "wav",
    "audio/flac": "flac",
    "audio/ogg": "ogg",
    "audio/mp4": "mp4",
    "audio/x-m4a": "mp4",
    "audio/aac": "aac",
}

# Only actual payload shapes are rejected by the helper below. Bare
# words such as "script" or "data:" are ordinary text in a title or
# description, so match dangerous tags, URIs and event-handler
# attributes instead of substrings.
_DANGEROUS_RE = re.compile(
    r"<\s*(?:script|iframe|object|embed)\b"
    r"|\b(?:javascript|vbscript)\s*:"
    r"|\bdata\s*:\s*text/html\b"
    r"|\bon\w+\s*=",
    re.IGNORECASE,
)


def _find_dangerous_pattern(value):
    """Return the payload-shaped match in value, or None if clear.

    The match text is what gets reported back to the user, lowered
    to match the shape the old substring list used in its messages.
    """
    match = _DANGEROUS_RE.search(value)
    if match:
        return match.group(0).strip().lower()
    return None


def _audio_family(audio_info):
    """Return the family of a Mutagen result, or None if unknown."""
    class_name = type(audio_info).__name__
    # EasyMP3 and friends wrap the plain classes under an Easy name.
    if class_name.startswith("Easy"):
        class_name = class_name[4:]
    if class_name in _AUDIO_FORMAT_FAMILIES:
        return _AUDIO_FORMAT_FAMILIES[class_name]
    # Other Ogg containers (OggOpus above handled first) are still Ogg.
    if class_name.startswith("Ogg"):
        return "ogg"
    lowered = class_name.lower()
    for token, family in (
        ("mp3", "mp3"),
        ("wave", "wav"),
        ("flac", "flac"),
        ("ogg", "ogg"),
        ("mp4", "mp4"),
        ("aac", "aac"),
    ):
        if token in lowered:
            return family
    module = type(audio_info).__module__.rsplit(".", 1)[-1]
    if module in _MODULE_FAMILIES:
        return _MODULE_FAMILIES[module]
    mime = getattr(audio_info, "mime", None)
    if isinstance(mime, (list, tuple)):
        for entry in mime:
            if isinstance(entry, str) and entry in _MIME_FAMILIES:
                return _MIME_FAMILIES[entry]
    return None


def _parse_audio(audio_file):
    """Parse an upload with Mutagen, always rewinding it afterwards.

    Returns None when the bytes do not parse as audio. Mutagen leaves
    the pointer wherever parsing stopped, and storage reads the file
    from the start later, so rewind even when parsing fails.
    """
    try:
        audio_file.seek(0)
        return MutagenFile(audio_file)
    except Exception:
        return None
    finally:
        try:
            audio_file.seek(0)
        except Exception:
            pass


def _audio_duration(audio_info):
    """Length in whole seconds, or None when the stream has none.

    A valid stream can still report no length, so duration stays
    optional metadata rather than part of whether the file is audio.
    """
    try:
        return int(audio_info.info.length)
    except Exception:
        return None


class TrackUploadForm(forms.ModelForm):
    """
    Form for uploading and editing tracks with comprehensive validation
    and security measures.

    This form handles track creation and editing while preserving existing
    files when only metadata is updated. Implements multiple security
    validations following OWASP guidelines for file upload security and XSS
    prevention.

    Security Features:
        - File size limits (100MB for audio, 10MB for images)
        - MIME type validation (prevents malicious file uploads)
        - Filename sanitization (prevents directory traversal attacks)
        - XSS prevention through input validation
        - HTML injection protection

    Fields:
        title (str): The title of the track (max 200 characters).
        description (str): A description of the track (max 1000 characters).
        audio_file (File): The audio file - MP3, WAV, FLAC, M4A, AAC, or OGG.
        track_image (File): Optional cover image - JPG, PNG, or WebP format.
        challenge (MonthlyChallenge): Optional monthly challenge entry.
        feedback_wanted (bool): Whether the uploader is asking other
            members for constructive feedback on this track.
        is_public (bool): Whether anyone with the link can listen
            to this track without signing in, once it is approved.

    Validation:
        - Audio files: Content-type verification, size limits,
          filename sanitization
        - Images: Format validation, size limits, dimension checks
        - Text fields: XSS prevention, HTML tag filtering, length limits
        - Edit mode: Preserves existing files when not replaced

    References:
        - OWASP File Upload Security Guidelines
        - OWASP XSS Prevention Cheat Sheet
        - Django Security Best Practices
    """

    audio_file = forms.FileField(
        validators=[
            FileExtensionValidator(
                allowed_extensions=["mp3", "wav", "flac", "m4a", "aac", "ogg"]
            ),
        ],
        help_text=(
            "Supported formats: MP3, WAV, FLAC, M4A, AAC, OGG (max 100MB)"
        ),
        widget=forms.FileInput(
            attrs={"accept": "audio/*", "class": "form-control"}
        ),
    )

    track_image = forms.ImageField(
        required=False,
        validators=[
            FileExtensionValidator(
                allowed_extensions=["jpg", "jpeg", "png", "webp"]
            ),
        ],
        help_text="Optional track image: JPG, PNG, WebP (max 10MB)",
        widget=forms.FileInput(
            attrs={"accept": "image/*", "class": "form-control"}
        ),
    )

    challenge = forms.ModelChoiceField(
        queryset=MonthlyChallenge.objects.none(),
        required=False,
        label="Monthly challenge (optional)",
        empty_label="Not a challenge entry",
        widget=forms.Select(attrs={"class": "form-control"}),
    )

    # Mirrors the boolean default on the model: an unticked box is a
    # valid "no", which is what lets editing clear the flag again.
    feedback_wanted = forms.BooleanField(
        required=False,
        label="Feedback Wanted",
        help_text=(
            "Tick this if you would like other members to leave "
            "constructive feedback on your track."
        ),
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )

    # Mirrors the boolean default on the model, like feedback_wanted
    # above: an unticked box is a valid "no", which is what lets
    # editing make a track private again.
    is_public = forms.BooleanField(
        required=False,
        label="Public track",
        help_text=(
            "Anyone with the link can listen once approved, "
            "without signing in."
        ),
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )

    class Meta:
        model = Track
        fields = [
            "title",
            "description",
            "audio_file",
            "track_image",
            "challenge",
            "feedback_wanted",
            "is_public",
        ]
        widgets = {
            "title": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "placeholder": "Track title",
                    "maxlength": 200,
                }
            ),
            "description": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "rows": 4,
                    "placeholder": "Describe your track...",
                    # Matches Track.description max_length, so the
                    # browser stops at the same limit the model allows.
                    "maxlength": 1000,
                }
            ),
            "audio_file": forms.FileInput(
                attrs={"class": "form-control", "accept": "audio/*"}
            ),
            "track_image": forms.FileInput(
                attrs={"class": "form-control", "accept": "image/*"}
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # New uploads may only link the challenge running today. On
        # edit, the track's existing challenge stays in the choices
        # even after its window has passed (the union below): without
        # it, saving an unrelated edit would fail validation on a
        # value the user never picked, and there would be no way to
        # keep the link. The empty choice still allows clearing it.
        # The active challenge is picked by subquery rather than
        # MonthlyChallenge.current(), which would query straight
        # away: as a subquery the choice stays unevaluated until
        # the field renders or validates. The ordering mirrors
        # current(), so overlapping windows pick the same row.
        today = timezone.localdate()
        active = (
            MonthlyChallenge.objects.filter(
                start_date__lte=today, end_date__gte=today
            )
            .order_by("-start_date", "-id")
            .values("pk")[:1]
        )
        conditions = Q(pk__in=Subquery(active))
        if self.instance and self.instance.pk and self.instance.challenge_id:
            conditions |= Q(pk=self.instance.challenge_id)
        self.fields["challenge"].queryset = MonthlyChallenge.objects.filter(
            conditions
        )
        # If this is an edit (instance exists), make file fields not required
        if self.instance and self.instance.pk:
            self.fields["audio_file"].required = False
            self.fields["track_image"].required = False

    # https://stackoverflow.com/questions/51075396/python-django-does-not-overwrite-newly-uploaded-file-with-old-one
    # https://stackoverflow.com/questions/69448205/how-to-update-filefield-data-only-if-a-new-file-has-been-chosen-in-django-or-to
    # https://stackoverflow.com/questions/17774636/editing-a-django-model-with-a-filefield-without-re-uploading-the-file
    def clean_audio_file(self):
        """
        Validate uploaded audio files for security and format compliance.

        Implements comprehensive validation following OWASP File Upload
        Guidelines to prevent malicious uploads and ensure proper file
        handling.

        Security measures:
            - File size validation (100MB limit)
            - MIME type verification (prevents format spoofing)
            - Filename sanitization (prevents path traversal attacks - CWE-22)
            - Extension validation (handled by FileExtensionValidator)

        Returns:
            File: Validated and sanitized audio file, or existing file
            for edits

        Raises:
            ValidationError: If file fails security or format validation

        References:
            - https://owasp.org/www-community/vulnerabilities/
              Unrestricted_File_Upload
            - https://cheatsheetseries.owasp.org/cheatsheets/
              Content_Security_Policy_Cheat_Sheet.html
            - https://docs.djangoproject.com/en/5.2/ref/validators/
              (Django's native validators)
            - https://docs.djangoproject.com/en/5.2/topics/security/
              #user-uploaded-content-security
            - https://cwe.mitre.org/data/definitions/22.html
        """
        audio_file = self.cleaned_data.get("audio_file")
        # save() reuses the parse from here instead of reading twice.
        self._audio_parsed = False
        self._audio_duration = None

        # Check if this is an edit and the audio hasn't changed
        if self.instance and self.instance.pk:
            if not audio_file:
                return self.instance.audio_file
            elif hasattr(audio_file, "name") and self.instance.audio_file:
                # Check if it's the same file (same name = no new upload)
                if audio_file.name == self.instance.audio_file.name:
                    return self.instance.audio_file

        # Only validate if a new audio file was uploaded
        if audio_file and hasattr(audio_file, "file"):
            # File size validation - prevent resource exhaustion
            if audio_file.size > 100 * 1024 * 1024:
                raise forms.ValidationError("File size exceeds 100MB limit.")

            # MIME type validation - prevent format spoofing attacks
            allowed_content_types = [
                "audio/mpeg",
                "audio/mp3",
                "audio/wav",
                "audio/x-wav",
                "audio/flac",
                "audio/mp4",
                "audio/aac",
                "audio/ogg",
                "audio/x-m4a",
            ]
            if hasattr(audio_file, "content_type") and audio_file.content_type:
                if audio_file.content_type not in allowed_content_types:
                    raise forms.ValidationError(
                        f"Invalid audio file type: {audio_file.content_type}. "
                        "Please upload MP3, WAV, FLAC, M4A, AAC, or OGG files."
                    )

            # The content type above is only what the browser claimed,
            # so parse the bytes themselves. This runs in clean, before
            # anything is saved, so a text file renamed to .mp3 is
            # rejected here instead of reaching storage.
            extension = ""
            if hasattr(audio_file, "name") and audio_file.name:
                extension = os.path.splitext(audio_file.name)[1]
                extension = extension.lstrip(".").lower()
            audio_info = _parse_audio(audio_file)
            # Mutagen results can be falsy when they hold no tags, so
            # check against None rather than truthiness.
            family = (
                _audio_family(audio_info) if audio_info is not None else None
            )
            allowed_families = _EXTENSION_FAMILIES.get(extension)
            if (
                audio_info is None
                or family is None
                or allowed_families is None
                or family not in allowed_families
            ):
                raise forms.ValidationError(
                    "Uploaded file is not a valid audio file. "
                    "Please upload a valid MP3, WAV, FLAC, M4A, "
                    "AAC, or OGG file."
                )
            self._audio_parsed = True
            self._audio_duration = _audio_duration(audio_info)

            # Filename sanitization following OWASP recommendations
            # Prevents path traversal and filesystem attacks
            if hasattr(audio_file, "name") and audio_file.name:
                name, ext = os.path.splitext(audio_file.name)
                # Allow only alphanumeric characters and safe punctuation
                safe_name = "".join(
                    c for c in name if c.isalnum() or c in " -_()[]"
                )
                safe_name = safe_name.strip()[:30]
                if safe_name:
                    ulid = str(ULID())
                    audio_file.name = f"{safe_name}_{ulid}{ext}"
                else:
                    ulid = str(ULID())
                    audio_file.name = f"track_{ulid}{ext}"

            return audio_file

        return audio_file

    def clean_track_image(self):
        """
        Validate uploaded track images for security and format compliance.

        Implements comprehensive image validation to prevent malicious uploads
        and ensure proper resource management. Now includes AWS Rekognition
        content moderation.

        Security measures:
            - File size validation (10MB limit)
            - Image format verification (JPG, PNG, WebP only)
            - Dimension limits (prevents resource exhaustion)
            - Filename sanitization (prevents path traversal attacks)
            - AWS Rekognition content moderation (fail-open)

        Returns:
            ImageFile: Validated and sanitized image file, or existing file
            for edits

        Raises:
            ValidationError: If image fails security or format validation
        """
        track_image = self.cleaned_data.get("track_image")

        # Initialize moderation flags for save() method
        self._moderation_failed = False
        self._moderation_allowed = True
        self._moderation_labels = []
        self._has_new_image = False

        # Check if this is an edit and the image hasn't changed
        if self.instance and self.instance.pk:
            if not track_image:
                # No image uploaded, return existing
                return self.instance.track_image
            elif hasattr(track_image, "name") and self.instance.track_image:
                # Same name only means unchanged for the existing file.
                # A real upload with that name still needs scanning.
                is_upload = isinstance(
                    track_image,
                    (InMemoryUploadedFile, TemporaryUploadedFile),
                )
                if track_image.name == self.instance.track_image.name:
                    if not is_upload:
                        return self.instance.track_image

        # Only validate if a new image was uploaded
        if track_image and hasattr(track_image, "file"):
            self._has_new_image = True
            # Image size validation - prevent resource exhaustion
            if track_image.size > 10 * 1024 * 1024:  # 10MB limit
                raise forms.ValidationError("Image too large (max 10MB)")

            # MIME type validation - prevent format spoofing
            allowed_image_types = [
                "image/jpeg",
                "image/jpg",
                "image/png",
                "image/webp",
            ]
            if (
                hasattr(track_image, "content_type")
                and track_image.content_type
            ):
                if track_image.content_type not in allowed_image_types:
                    raise forms.ValidationError(
                        "Invalid image type. Please upload JPG, PNG, "
                        "or WebP files."
                    )

            # Image dimension validation - prevent resource exhaustion
            if hasattr(track_image, "width") and hasattr(
                track_image, "height"
            ):
                if track_image.width > 2000 or track_image.height > 2000:
                    raise forms.ValidationError(
                        "Image dimensions too large. Maximum 2000x2000 pixels."
                    )

            # AWS Rekognition content moderation
            try:
                data = track_image.read()
                track_image.seek(0)
                allowed, labels, failed = scan_image_bytes(
                    data
                )  # receives 3 values

                self._moderation_allowed = allowed
                self._moderation_labels = labels
                self._moderation_failed = (
                    failed  # Set based on the failure flag
                )

                if not allowed:
                    raise forms.ValidationError(
                        "This image violates our community guidelines."
                    )
            except forms.ValidationError:
                raise
            except Exception:
                # This shouldn't happen but keep as backup *
                self._moderation_failed = True

            # Filename sanitization following OWASP recommendations
            if hasattr(track_image, "name") and track_image.name:
                name, ext = os.path.splitext(track_image.name)
                # Allow only alphanumeric characters and safe punctuation
                safe_name = "".join(
                    c for c in name if c.isalnum() or c in " -_()[]"
                )
                safe_name = safe_name.strip()[:30]
                if safe_name:
                    ulid = str(ULID())
                    track_image.name = f"{safe_name}_{ulid}{ext}"
                else:
                    ulid = str(ULID())
                    track_image.name = f"image_{ulid}{ext}"

        # return the image as-is
        return track_image

    def clean_title(self):
        """
        Validate track title for security, format compliance and
        content moderation using Perspective API.

        Implements comprehensive input validation following OWASP guidelines
        to prevent Cross-Site Scripting (XSS) and injection attacks.
        Blocks titles with toxicity score above 0.7 threshold.

        Security measures:
            - HTML tag detection and rejection
            - JavaScript protocol filtering (javascript:, vbscript:)
            - Event handler detection (onclick, onerror, etc.)
            - Dangerous tag, URI and event-handler filtering
            - Length validation

        Returns:
            str: Validated and sanitized title

        Raises:
            ValidationError: If title contains malicious content or is invalid

        References:
            - OWASP XSS Prevention:
              https://cheatsheetseries.owasp.org/cheatsheets/Cross_Site_Scripting_Prevention_Cheat_Sheet.html
            - OWASP Input Validation:
              https://cheatsheetseries.owasp.org/cheatsheets/Input_Validation_Cheat_Sheet.html
        """
        title = self.cleaned_data.get("title")

        if title:
            title = title.strip()

            # Perspective API moderation
            try:
                toxicity = get_toxicity_score(title)
                if toxicity > 0.7:
                    raise ValidationError(
                        "Your track title may contain inappropriate language."
                        " Please revise."
                    )
            except ValidationError:
                raise  # Re-raise validation errors
            except Exception as e:
                # Fail open, but log only the exception type. The full
                # message can contain the keyed Perspective URL.
                logger.warning(
                    "Perspective API error for title: %s",
                    type(e).__name__,
                )

            # Length validation
            if len(title) < 2:
                raise forms.ValidationError(
                    "Title must be at least 2 characters."
                )

            # HTML tag detection - prevents XSS through markup injection
            if re.search(r"<[^>]*>", title):
                raise forms.ValidationError(
                    "HTML tags are not allowed in titles."
                )

            # Dangerous pattern detection - prevents script injection attacks
            pattern = _find_dangerous_pattern(title)
            if pattern:
                raise forms.ValidationError(
                    f"Title contains potentially harmful content: "
                    f"'{pattern}'. "
                    "Please remove any scripts or suspicious content."
                )

        return title

    def clean_description(self):
        """
        Validate track description for security, content compliance
        and moderation using Perspective API.

        Implements comprehensive content filtering to prevent Cross-Site
        Scripting (XSS) and other injection attacks while maintaining
        usability for legitimate content.
        Blocks descriptions with toxicity score above 0.7 threshold.

        Security measures:
            - HTML tag detection and rejection
            - JavaScript protocol filtering
            - Event handler detection
            - Dangerous tag, URI and event-handler filtering
            - Whitespace normalization

        Returns:
            str: Validated and sanitized description with
            normalized whitespace

        Raises:
            ValidationError: If description contains malicious content

        References:
        - OWASP XSS Prevention:
        https://cheatsheetseries.owasp.org/cheatsheets/Cross_Site_Scripting_Prevention_Cheat_Sheet.html
        - OWASP Input Validation:
        https://cheatsheetseries.owasp.org/cheatsheets/Input_Validation_Cheat_Sheet.html
        - CWE-79 XSS: https://cwe.mitre.org/data/definitions/79.html
        """
        description = self.cleaned_data.get("description")

        if description:
            description = description.strip()

            # Perspective API moderation
            try:
                toxicity = get_toxicity_score(description)
                if toxicity > 0.7:
                    raise ValidationError(
                        "Your track description may contain "
                        "inappropriate language. Please revise."
                    )
            except ValidationError:
                raise  # Re-raise validation errors
            except Exception as e:
                # Fail open, but log only the exception type. The full
                # message can contain the keyed Perspective URL.
                logger.warning(
                    "Perspective API error for description: %s",
                    type(e).__name__,
                )

            # HTML tag detection - prevents XSS through markup injection
            if re.search(r"<[^>]*>", description):
                raise forms.ValidationError(
                    "HTML tags are not allowed in descriptions."
                )

            # Dangerous pattern detection - prevents script injection attacks
            pattern = _find_dangerous_pattern(description)
            if pattern:
                raise forms.ValidationError(
                    f"Description contains potentially harmful content: "
                    f"'{pattern}'. "
                    "Please remove any scripts or suspicious content."
                )

            # Whitespace normalization - improves content consistency
            description = re.sub(
                r" +", " ", description
            )  # Multiple spaces to single
            description = re.sub(
                r"\n\s*\n\s*\n", "\n\n", description
            )  # Max double newlines

        return description

    def save(self, commit=True):
        """
        Save the track with moderation status based on image scan results.
        """
        track = super().save(commit=False)

        # Duration comes from the parse clean_audio_file already did,
        # so a valid upload is not read a second time just for this.
        if self.cleaned_data.get("audio_file"):
            if getattr(self, "_audio_parsed", False):
                track.duration = self._audio_duration
            else:
                # save() reached without that parse (an edit keeping its
                # existing file, say). Parse here for duration only;
                # clean is still the gate that rejects bad audio.
                audio_info = _parse_audio(self.cleaned_data["audio_file"])
                # Untagged Mutagen results are falsy, so a truthiness
                # check here would drop real durations (WAV included).
                track.duration = (
                    _audio_duration(audio_info)
                    if audio_info is not None
                    else None
                )

        # Only a new image gets a fresh moderation result. A title-only
        # edit must not change the status of the image already on file.
        if getattr(self, "_has_new_image", False):
            if getattr(self, "_moderation_failed", False):
                track.moderation_status = "PENDING"
                track.moderation_labels = None
            else:
                track.moderation_status = (
                    "APPROVED"
                    if getattr(self, "_moderation_allowed", True)
                    else "REJECTED"
                )
                track.moderation_labels = getattr(
                    self, "_moderation_labels", []
                )

            track.moderated_at = timezone.now()
        if commit:
            track.save()
        return track


# End of TrackUploadForm class
