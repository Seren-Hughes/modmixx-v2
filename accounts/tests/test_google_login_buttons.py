import re

from django.test import TestCase
from django.urls import reverse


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
