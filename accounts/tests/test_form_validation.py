import tempfile
from unittest import mock

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings

from ..forms import ProfileForm
from ..models import CustomUser, Profile

TEST_STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": ("django.contrib.staticfiles.storage.StaticFilesStorage"),
    },
}

# Real payload shapes that must still be rejected: markup, dangerous
# URIs and handler attributes, with or without angle brackets.
PAYLOADS = (
    "<script>alert(1)</script>",
    "<img src=x onerror=alert(1)>",
    "<iframe src=x></iframe>",
    "javascript:alert(1)",
    "vbscript:msgbox(1)",
    "data:text/html;base64,AAAA",
    "hello onerror=alert(1)",
    "hello onmouseover=alert(1)",
)


class ProfileFormValidationTests(TestCase):
    def setUp(self):
        # Keep uploads off S3 and use a throwaway media folder, as in
        # the username tests.
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        override = override_settings(
            STORAGES=TEST_STORAGES,
            MEDIA_ROOT=self.temp_dir.name,
        )
        override.enable()
        self.addCleanup(override.disable)

        # Text checks call the toxicity service, so stub it rather
        # than hitting the real API from tests.
        toxicity = mock.patch(
            "accounts.forms.get_toxicity_score", return_value=0.0
        )
        toxicity.start()
        self.addCleanup(toxicity.stop)

        user = CustomUser.objects.create_user(
            email="alice@example.com", password="test-pass-123"
        )
        self.profile = user.profile

    def form_data(self, **overrides):
        data = {
            "username": "alice",
            "display_name": "Alice",
            "bio": "",
            "pronouns": "",
        }
        data.update(overrides)
        return data

    def make_form(self, **overrides):
        return ProfileForm(self.form_data(**overrides), instance=self.profile)

    # Bare "script" and "data:" turn up in ordinary bios and names,
    # so text made of those words alone must be accepted.
    def test_legitimate_words_accepted_in_profile_fields(self):
        cases = [
            (
                "display_name",
                "Script writer, data: studio",
            ),
            (
                "bio",
                "I write scripts and descriptions about data: sessions",
            ),
        ]
        for field, value in cases:
            with self.subTest(field=field):
                form = self.make_form(**{field: value})
                self.assertTrue(form.is_valid(), form.errors)

        # Usernames built from those words are slug-shaped profile
        # URLs, not payloads, so they pass too.
        for candidate in (
            "scriptwriter",
            "data_fan",
            "description_fan",
        ):
            with self.subTest(username=candidate):
                form = self.make_form(username=candidate)
                self.assertTrue(form.is_valid(), form.errors)

    # The same fields must still refuse actual payloads, including
    # handler attributes written without any angle brackets.
    def test_payloads_rejected_in_profile_fields(self):
        for field in ("display_name", "bio", "pronouns"):
            for payload in PAYLOADS:
                with self.subTest(field=field, payload=payload):
                    form = self.make_form(**{field: payload})
                    self.assertFalse(form.is_valid(), form.errors)
                    self.assertIn(field, form.errors)

    # The slug field rejects "=" before clean runs in a bound form,
    # so call the cleaner directly to show onmouseover= is caught.
    # The old substring list spelled it "onmouseover:" and missed it.
    def test_clean_username_rejects_onmouseover_handler(self):
        form = ProfileForm(instance=self.profile)
        form.cleaned_data = {"username": "onmouseover=alert(1)"}

        with self.assertRaises(ValidationError) as raised:
            form.clean_username()

        self.assertIn("onmouseover=", raised.exception.messages[0])

    # The form limit and its message must follow the model field,
    # which allows 50 characters, not the old message-only 100.
    def test_display_name_limit_matches_model(self):
        max_length = Profile._meta.get_field("display_name").max_length

        form = self.make_form(display_name="a" * max_length)
        self.assertTrue(form.is_valid(), form.errors)

        form = self.make_form(display_name="a" * (max_length + 1))
        self.assertFalse(form.is_valid())
        self.assertIn("display_name", form.errors)
        self.assertIn(str(max_length), str(form.errors["display_name"][0]))

        # Directly cleaned values get the same limit in its own
        # message, rather than the stale 100-character one.
        form = ProfileForm(instance=self.profile)
        form.cleaned_data = {"display_name": "a" * (max_length + 1)}
        with self.assertRaises(ValidationError) as raised:
            form.clean_display_name()
        self.assertIn(
            f"Maximum {max_length} characters.",
            raised.exception.messages[0],
        )
