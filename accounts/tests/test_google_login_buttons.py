import re

from django.test import TestCase, override_settings
from django.urls import reverse

# Dummy Google app: CI and fresh checkouts have no real
# SOCIAL_AUTH_GOOGLE_OAUTH2_KEY/SECRET, and allauth cannot build
# the redirect URL with a None client_id. This keeps the POST
# test environment-independent; nothing real is needed because
# the redirect to Google is never followed.
TEST_PROVIDERS = {
    "google": {
        "APP": {
            "client_id": "test-client-id",
            "secret": "test-secret",
        },
        "SCOPE": [
            "profile",
            "email",
        ],
        "AUTH_PARAMS": {
            "access_type": "online",
            "prompt": "select_account consent",
        },
        "VERIFIED_EMAIL": True,
    }
}


@override_settings(SOCIALACCOUNT_PROVIDERS=TEST_PROVIDERS)
class GoogleLoginButtonTests(TestCase):
    """Check the Google buttons post straight to Google sign-in."""

    def check_google_button(self, url_name, label):
        response = self.client.get(reverse(url_name))
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()

        match = re.search(
            r'<form method="post" '
            r'action="(?P<action>[^"]*google[^"]*)">'
            r"(?P<body>.*?)</form>",
            content,
            re.DOTALL,
        )
        self.assertIsNotNone(match)
        self.assertIn("/google/login/", match.group("action"))
        self.assertIn("csrfmiddlewaretoken", match.group("body"))
        self.assertIn(
            f'<button type="submit" class="google-btn">{label}</button>',
            match.group("body"),
        )
        self.assertNotIn('<a href="/google/login/"', content)

        # Allauth answers the POST with a redirect to Google, skipping
        # its intermediate confirmation page. Do not follow it there.
        redirect = self.client.post(match.group("action"))
        self.assertEqual(redirect.status_code, 302)
        self.assertTrue(
            redirect["Location"].startswith(
                "https://accounts.google.com/"
            )
        )

    def test_login_page_posts_straight_to_google(self):
        self.check_google_button("login", "Sign in with Google")

    def test_signup_page_posts_straight_to_google(self):
        self.check_google_button("signup", "Sign up with Google")
