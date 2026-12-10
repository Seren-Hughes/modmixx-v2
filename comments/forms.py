import logging

from django import forms
from .models import Comment
from core.utils import get_toxicity_score
from django.core.exceptions import ValidationError

logger = logging.getLogger(__name__)


class CommentForm(forms.ModelForm):
    """
    Form for creating and editing comments with content moderation.
    Uses Google's Perspective API to detect and block toxic content.
    """

    parent = forms.ModelChoiceField(
        queryset=Comment.objects.all(),
        required=False,
        widget=forms.HiddenInput,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # A reply belongs to a thread on one track, so parent choices are
        # limited to comments that are not deleted and sit on that track.
        # The track comes from the comment being edited, or from the
        # hidden track field posted with a new reply.
        queryset = Comment.objects.filter(deleted=False)
        track_id = self._track_id()
        if track_id is not None:
            queryset = queryset.filter(track_id=track_id)
        self.fields["parent"].queryset = queryset

    def _track_id(self):
        """Work out which track this comment is for, if known."""
        if self.instance and self.instance.pk and self.instance.track_id:
            return self.instance.track_id
        # Track is posted alongside the form but is not a form field.
        track_id = self.data.get("track") if self.data else None
        try:
            return int(track_id)
        except (TypeError, ValueError):
            return None

    def clean_parent(self):
        parent = self.cleaned_data.get("parent")
        if parent is None:
            return parent
        # If the track was not known above, the queryset could not filter
        # by it. Reject here rather than attach the reply to a guess.
        track_id = self._track_id()
        if (
            parent.deleted
            or track_id is None
            or parent.track_id != track_id
        ):
            raise ValidationError(
                "You can only reply to a comment on the same track."
            )
        return parent

    class Meta:
        model = Comment
        fields = ["content", "parent"]
        widgets = {
            "content": forms.Textarea(
                attrs={
                    "rows": 2,
                    "placeholder": "Comment prompt…",
                    "class": "form-control",
                    "style": "resize:vertical;",
                }
            ),
        }

    def clean_content(self):
        """
        Validate comment content for toxicity using Perspective API.
        Blocks comments with toxicity score above 0.7 threshold.
        """
        content = self.cleaned_data.get("content")
        # Tags stay in the stored text on purpose. Templates escape
        # comment content and the edit script sets textContent, so markup
        # displays as inert text. Stripping it here would mangle comments
        # that only mention markup in passing.
        if content:
            try:
                # Check content toxicity using Perspective API
                toxicity = get_toxicity_score(content)
                if toxicity > 0.7:
                    raise ValidationError(
                        "Your comment may contain toxic language. "
                        "Please revise."
                    )
            except ValidationError:
                # Re-raise validation errors (don't suppress toxicity blocks)
                raise
            except Exception as e:
                # Fail open, but log only the exception type. The full
                # message can contain the keyed Perspective URL.
                logger.warning(
                    "Perspective API error: %s", type(e).__name__
                )
        return content
