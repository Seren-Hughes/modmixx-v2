import tempfile
from unittest import mock

from django.test import TestCase, override_settings

from accounts.models import CustomUser

from ..forms import TrackUploadForm
from ..models import Track

# The moderation tests upload real files, so they need a temp folder
MODERATION_TEST_STORAGES = {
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


class TrackFormValidationTests(TestCase):
    def setUp(self):
        # Keep uploads off S3 and use a throwaway media folder.
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        override = override_settings(
            STORAGES=MODERATION_TEST_STORAGES,
            MEDIA_ROOT=self.temp_dir.name,
        )
        override.enable()
        self.addCleanup(override.disable)

        # Moderation is not what is under test here, and it must
        # never call the real services.
        toxicity = mock.patch(
            "tracks.forms.get_toxicity_score", return_value=0.0
        )
        toxicity.start()
        self.addCleanup(toxicity.stop)
        scan = mock.patch(
            "tracks.forms.scan_image_bytes",
            return_value=(True, [], False),
        )
        scan.start()
        self.addCleanup(scan.stop)

        user = CustomUser.objects.create_user(
            email="alice@example.com", password="test-pass-123"
        )
        # An existing track puts the form in edit mode, where no
        # file upload is needed to exercise the text fields.
        self.track = Track.objects.create(
            title="Old title",
            description="About this track",
            audio_file="tracks/old.mp3",
            user=user,
        )

    def form_data(self, **overrides):
        data = {
            "title": "Old title",
            "description": "About this track",
        }
        data.update(overrides)
        return data

    def make_form(self, **overrides):
        return TrackUploadForm(
            self.form_data(**overrides), instance=self.track
        )

    # Bare "script" and "data:" turn up in ordinary titles and
    # descriptions, so text made of those words alone must pass.
    def test_legitimate_words_accepted_in_track_fields(self):
        cases = [
            ("title", "Script description, data: live take"),
            (
                "description",
                "I wrote the script and description for this "
                "data: driven session",
            ),
        ]
        for field, value in cases:
            with self.subTest(field=field):
                form = self.make_form(**{field: value})
                self.assertTrue(form.is_valid(), form.errors)

    # The same fields must still refuse actual payloads, including
    # handler attributes written without any angle brackets.
    def test_payloads_rejected_in_track_fields(self):
        for field in ("title", "description"):
            for payload in PAYLOADS:
                with self.subTest(field=field, payload=payload):
                    form = self.make_form(**{field: payload})
                    self.assertFalse(form.is_valid(), form.errors)
                    self.assertIn(field, form.errors)

    # The widget maxlength used to allow 2000 characters that the
    # model then refused, so both must agree on the model limit.
    def test_description_limit_matches_model_and_widget(self):
        max_length = Track._meta.get_field("description").max_length

        form = TrackUploadForm(instance=self.track)
        # Widget attrs are rendered as strings, so compare numbers.
        self.assertEqual(
            int(form.fields["description"].widget.attrs["maxlength"]),
            max_length,
        )
        self.assertEqual(form.fields["description"].max_length, max_length)

        form = self.make_form(description="a" * max_length)
        self.assertTrue(form.is_valid(), form.errors)

        form = self.make_form(description="a" * (max_length + 1))
        self.assertFalse(form.is_valid())
        self.assertIn("description", form.errors)
        self.assertIn(str(max_length), str(form.errors["description"][0]))

    # A trailing comma made this help text a one-element tuple,
    # which templates render as a list instead of plain text.
    def test_audio_help_text_is_plain_string(self):
        help_text = TrackUploadForm().fields["audio_file"].help_text

        self.assertIsInstance(help_text, str)
        self.assertEqual(
            help_text,
            "Supported formats: MP3, WAV, FLAC, M4A, AAC, OGG " "(max 100MB)",
        )
