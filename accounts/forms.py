import os
import re

from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import (
    InMemoryUploadedFile,
    TemporaryUploadedFile,
)
from django.utils import timezone
from ulid import ULID

from core.utils import get_toxicity_score
from tracks.services.moderation import scan_image_bytes

from .models import CustomUser, Profile

# Only actual payload shapes are rejected by the helpers below. Bare
# words such as "script" or "data:" are ordinary text in a bio or
# display name, so match dangerous tags, URIs and event-handler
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


class CustomUserCreationForm(UserCreationForm):
    class Meta:
        model = CustomUser
        fields = ("email",)


class ProfileForm(forms.ModelForm):
    """Form for creating and editing user profiles.
       Applies XSS/HTML injection protection and file upload security.
    Fields:
        username: Unique username for the profile.
        display_name: Name displayed to others.
        bio: Short biography or description.
        pronouns: User's preferred pronouns.
        profile_picture: Optional profile image.
        is_public: Whether anonymous visitors may view this profile
            and its public tracks without signing in.
    """

    # Mirrors the model default: an unticked box is a valid "no",
    # which is what lets editing turn a public profile private again.
    is_public = forms.BooleanField(
        required=False,
        label="Public profile",
        help_text=(
            "Anyone can view your profile and public tracks "
            "without signing in."
        ),
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )

    class Meta:
        model = Profile
        fields = [
            "username",
            "display_name",
            "bio",
            "pronouns",
            "profile_picture",
            "is_public",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Different help text for new vs existing profiles
        if self.instance.pk:  # Editing existing profile
            self.fields["username"].help_text = (
                "Warning! Changing this will break any existing URL links "
                "to your profile."
            )
        else:  # Creating new profile
            self.fields["username"].help_text = (
                "Choose your unique profile URL (letters, numbers, hyphens, "
                "underscores only)"
            )

        # A profile URL needs a username, so a blank save is rejected
        # instead of leaving a profile with nowhere to redirect to.
        # Update (rather than replace) the messages so the length and
        # slug checks keep their own errors too.
        self.fields["username"].required = True
        self.fields["username"].error_messages.update(
            {
                "invalid": "Username can only contain letters, numbers,"
                " hyphens, and underscores",
                "required": "Username is required. Pick one for your"
                " profile URL.",
            }
        )

    def clean_display_name(self):
        display_name = self.cleaned_data.get("display_name")
        if display_name:
            display_name = display_name.strip()
            # Remove HTML tags
            if re.search(r"<[^>]*>", display_name):
                raise ValidationError(
                    "HTML tags are not allowed in display name."
                )
            # Check for dangerous patterns
            pattern = _find_dangerous_pattern(display_name)
            if pattern:
                raise ValidationError(
                    f"Display name contains potentially harmful content: "
                    f"'{pattern}'."
                )
            # Perspective API moderation
            try:
                toxicity = get_toxicity_score(display_name)
                if toxicity > 0.7:
                    raise ValidationError(
                        "Your display name may contain inappropriate "
                        "language. Please revise."
                    )
            except ValidationError:
                raise
            except Exception:
                pass  # Allow if API fails
            # The model field is the limit of record here; reading it
            # keeps this check and its message from drifting to 100
            # again while the field allows only 50.
            max_length = Profile._meta.get_field("display_name").max_length
            if len(display_name) > max_length:
                raise ValidationError(
                    f"Display name too long. Maximum {max_length} "
                    "characters."
                )
        return display_name

    def clean_bio(self):
        bio = self.cleaned_data.get("bio")
        if bio:
            bio = bio.strip()
            # Remove HTML tags
            if re.search(r"<[^>]*>", bio):
                raise ValidationError("HTML tags are not allowed in bio.")
            # Check for dangerous patterns
            pattern = _find_dangerous_pattern(bio)
            if pattern:
                raise ValidationError(
                    f"Bio contains potentially harmful content: "
                    f"'{pattern}'."
                )
            # Perspective API moderation
            try:
                toxicity = get_toxicity_score(bio)
                if toxicity > 0.7:
                    raise ValidationError(
                        "Your bio may contain inappropriate language. "
                        "Please revise."
                    )
            except ValidationError:
                raise
            except Exception:
                pass  # Allow if API fails
            if len(bio) > 500:
                raise ValidationError("Bio too long. Maximum 500 characters.")
        return bio

    def clean_pronouns(self):
        pronouns = self.cleaned_data.get("pronouns")
        if pronouns:
            pronouns = pronouns.strip()
            # Remove HTML tags
            if re.search(r"<[^>]*>", pronouns):
                raise ValidationError("HTML tags are not allowed in pronouns.")
            # Check for dangerous patterns
            pattern = _find_dangerous_pattern(pronouns)
            if pattern:
                raise ValidationError(
                    f"Pronouns contain potentially harmful content: "
                    f"'{pattern}'."
                )
            # Perspective API moderation
            try:
                toxicity = get_toxicity_score(pronouns)
                if toxicity > 0.7:
                    raise ValidationError(
                        "Your pronouns may contain inappropriate language. "
                        "Please revise."
                    )
            except ValidationError:
                raise
            except Exception:
                pass  # Allow if API fails
            if len(pronouns) > 50:
                raise ValidationError(
                    "Pronouns too long. Maximum 50 characters."
                )
        return pronouns

    def clean_username(self):
        username = self.cleaned_data.get("username")
        # The required check normally catches blanks first. Guard here
        # too so an empty value can never slip through as a profile URL.
        if not username:
            raise ValidationError("Username is required.")
        if " " in username:
            raise ValidationError("Username cannot contain spaces")
        # Remove HTML tags
        if re.search(r"<[^>]*>", username):
            raise ValidationError("HTML tags are not allowed in username.")
        # Check for dangerous patterns. The on* attribute pattern
        # also covers onmouseover, which the old substring list
        # spelled with a colon and so never actually matched.
        pattern = _find_dangerous_pattern(username)
        if pattern:
            raise ValidationError(
                f"Username contains potentially harmful content: "
                f"'{pattern}'."
            )

        try:
            toxicity = get_toxicity_score(username)
            if toxicity > 0.7:
                raise ValidationError(
                    "Your username may contain inappropriate language. "
                    "Please revise."
                )
        except ValidationError:
            raise
        except Exception:
            pass  # Allow if API fails

        return username.lower()

    def clean_profile_picture(self):
        """
        Security validation for newly uploaded profile pictures only.
        - File size: 20MB max
        - Extension: jpg, jpeg, png, webp
        - MIME type: image/jpeg, image/png, image/webp
        - Filename sanitization with ULID for uniqueness
        - AWS Rekognition content moderation
        """
        image = self.cleaned_data.get("profile_picture")

        # Initialize moderation flags
        self._moderation_failed = False
        self._moderation_allowed = True
        self._moderation_labels = []
        self._has_new_image = False

        # Only validate if a new file is uploaded
        if isinstance(image, (InMemoryUploadedFile, TemporaryUploadedFile)):
            self._has_new_image = True
            # File size validation (20MB limit)
            if image.size > 20 * 1024 * 1024:
                raise ValidationError(
                    "Image file too large. Maximum size is 20MB."
                )

            # File extension validation (case-insensitive)
            allowed_extensions = ["jpg", "jpeg", "png", "webp"]
            filename = image.name.split("/")[-1].split("\\")[-1]
            ext = filename.split(".")[-1].lower() if "." in filename else ""
            if ext not in allowed_extensions:
                raise ValidationError(
                    "Invalid file type. Only JPG, PNG, and WebP files "
                    "are allowed."
                )

            # MIME type validation
            allowed_types = ["image/jpeg", "image/png", "image/webp"]
            if (
                hasattr(image, "content_type")
                and image.content_type not in allowed_types
            ):
                raise ValidationError(
                    "Invalid image format. Only JPG, PNG, and WebP "
                    "are allowed."
                )

            # Basic filename sanitization
            if ".." in filename or "/" in filename or "\\" in filename:
                raise ValidationError("Invalid filename.")

            # AWS Rekognition content moderation
            try:
                data = image.read()
                image.seek(0)  # Reset file pointer for storage

                allowed, labels, failed = scan_image_bytes(data)
                self._moderation_allowed = allowed
                self._moderation_labels = labels
                self._moderation_failed = failed

                if not allowed:
                    raise ValidationError(
                        "This image violates our community guidelines."
                    )

            except ValidationError:
                raise  # Re-raise validation errors
            except Exception:
                # Fail-open: allow upload but mark as pending
                self._moderation_failed = True

            # Generate unique filename with ULID
            name, ext = os.path.splitext(filename)
            safe_name = "".join(
                c for c in name if c.isalnum() or c in " -_()[]"
            )
            safe_name = safe_name.strip()[:30]

            if safe_name:
                ulid = str(ULID())
                image.name = f"{safe_name}_{ulid}{ext}"
            else:
                ulid = str(ULID())
                image.name = f"profile_{ulid}{ext}"

        return image

    def save(self, commit=True):
        """
        Save profile with moderation status based on image scan results.
        """
        profile = super().save(commit=False)

        # Only a new image gets a fresh moderation result. A bio-only
        # edit must not change the status of the image already on file.
        if getattr(self, "_has_new_image", False):
            if getattr(self, "_moderation_failed", False):
                profile.moderation_status = "PENDING"
                profile.moderation_labels = None
            else:
                profile.moderation_status = (
                    "APPROVED"
                    if getattr(self, "_moderation_allowed", True)
                    else "REJECTED"
                )
                profile.moderation_labels = getattr(
                    self, "_moderation_labels", []
                )
            profile.moderated_at = timezone.now()

        if commit:
            profile.save()
        return profile
