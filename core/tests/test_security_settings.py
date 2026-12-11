import importlib
import os
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse


class SecurityHeaderTests(TestCase):
    """Headers sent on a public page."""

    def test_home_sends_csp_nosniff_and_frame_deny(self):
        response = self.client.get(reverse("core:home"))
        self.assertEqual(response.status_code, 200)
        csp = response.headers["Content-Security-Policy"]
        self.assertIn("default-src 'self'", csp)
        self.assertIn("object-src 'none'", csp)
        self.assertIn(
            "form-action 'self' https://accounts.google.com", csp
        )
        self.assertEqual(
            response.headers["X-Content-Type-Options"], "nosniff"
        )
        self.assertEqual(response.headers["X-Frame-Options"], "DENY")


class LogoutMethodTests(TestCase):
    """Logout must be a POST, never a GET."""

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            email="logout@example.com", password="password123"
        )

    def test_get_logout_does_not_end_the_session(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse("account_logout"))
        # allauth shows its confirmation page instead of logging out.
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            self.client.session.get("_auth_user_id"), str(self.user.pk)
        )

    def test_post_logout_ends_the_session(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse("account_logout"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, "/")
        self.assertNotIn("_auth_user_id", self.client.session)


class ProductionSecuritySettingsTests(TestCase):
    """The DEBUG=False values check --deploy relies on."""

    def test_secure_cookies_and_hsts_when_debug_is_false(self):
        project_settings = importlib.import_module("modmixx.settings")
        with mock.patch.dict(os.environ, {"DEBUG": "False"}):
            importlib.reload(project_settings)
        # The env is restored here, but the module still holds the
        # DEBUG=False values until it is reloaded in the finally.
        try:
            self.assertTrue(project_settings.SESSION_COOKIE_SECURE)
            self.assertTrue(project_settings.CSRF_COOKIE_SECURE)
            self.assertEqual(
                project_settings.SECURE_HSTS_SECONDS, 31536000
            )
            self.assertTrue(
                project_settings.SECURE_HSTS_INCLUDE_SUBDOMAINS
            )
            self.assertFalse(project_settings.SECURE_HSTS_PRELOAD)
            self.assertTrue(project_settings.SECURE_SSL_REDIRECT)
        finally:
            importlib.reload(project_settings)

    def test_csp_defaults_are_tight(self):
        self.assertEqual(settings.SECURE_CSP["default-src"], ["'self'"])
        self.assertEqual(settings.SECURE_CSP["object-src"], ["'none'"])
        self.assertEqual(settings.SECURE_CSP["base-uri"], ["'self'"])
        # Chrome applies form-action to the OAuth redirect hop to
        # accounts.google.com, so that host is allowed alongside
        # 'self' and nothing else.
        self.assertEqual(
            settings.SECURE_CSP["form-action"],
            ["'self'", "https://accounts.google.com"],
        )
        self.assertIn(
            "https://cdn.jsdelivr.net",
            settings.SECURE_CSP["connect-src"],
        )

    def test_email_verification_and_logout_settings(self):
        self.assertEqual(settings.ACCOUNT_EMAIL_VERIFICATION, "optional")
        self.assertFalse(settings.ACCOUNT_LOGOUT_ON_GET)
