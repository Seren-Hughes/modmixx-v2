from django import forms

from .models import Message


class MessageForm(forms.ModelForm):
    """Form for sending a message.

    The body limit comes from the model field, matching comments.
    Toxicity is checked in the send view, where the message is saved.
    """

    class Meta:
        model = Message
        fields = ["body"]
        widgets = {
            "body": forms.Textarea(
                attrs={
                    "rows": 2,
                    "placeholder": "Write a message…",
                    "class": "form-control",
                    "style": "resize:vertical;",
                }
            ),
        }
