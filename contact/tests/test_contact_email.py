from unittest.mock import patch

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django_recaptcha.client import RecaptchaResponse

from ..models import ContactMessage


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    # The site address is the sender; the visitor must never be From.
    DEFAULT_FROM_EMAIL="modmixx@example.com",
)
class ContactEmailTests(TestCase):
    def test_valid_post_sends_admin_email_and_redirects(self):
        # Fake a passing captcha at the library boundary so the test
        # never talks to Google.
        with patch(
            "django_recaptcha.fields.client.submit",
            return_value=RecaptchaResponse(is_valid=True),
        ):
            response = self.client.post(
                reverse("contact"),
                {
                    "name": "Sam Visitor",
                    "email": "sam@example.com",
                    "subject": "Gig booking question",
                    "message": "Are you free in June?",
                    "website": "",  # Honeypot stays empty for real users
                    "captcha": "test-token",
                },
            )

        # Redirect, so refreshing the success page cannot resubmit.
        self.assertRedirects(
            response, reverse("contact_success"), fetch_redirect_response=False
        )

        # The submission is still stored for follow-up.
        self.assertEqual(ContactMessage.objects.count(), 1)
        saved = ContactMessage.objects.get()
        self.assertEqual(saved.subject, "Gig booking question")
        self.assertEqual(saved.email, "sam@example.com")

        # Admin email first, confirmation to the visitor second.
        self.assertEqual(len(mail.outbox), 2)
        admin_mail = mail.outbox[0]
        self.assertEqual(admin_mail.from_email, "modmixx@example.com")
        self.assertEqual(admin_mail.reply_to, ["sam@example.com"])
        self.assertEqual(admin_mail.to, ["modmixx@example.com"])
        self.assertIn("Gig booking question", admin_mail.subject)
        self.assertIn("Gig booking question", admin_mail.body)
        self.assertIn("Are you free in June?", admin_mail.body)
        self.assertIn("Sam Visitor", admin_mail.body)

        confirmation = mail.outbox[1]
        self.assertEqual(confirmation.from_email, "modmixx@example.com")
        self.assertEqual(confirmation.to, ["sam@example.com"])
