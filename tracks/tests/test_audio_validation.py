import tempfile
import wave
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from django.core.files.uploadedfile import (
    SimpleUploadedFile,
    TemporaryUploadedFile,
)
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
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
        ),
    },
}


def wav_bytes():
    # A real one-second WAV from the stdlib, so the accept path runs
    # against actual audio bytes rather than a mocked parser.
    buffer = BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(8000)
        wav.writeframes(b"\x00\x00" * 8000)
    return buffer.getvalue()


def audio_upload(name, data, content_type):
    return SimpleUploadedFile(name, data, content_type=content_type)


def fake_audio_info(class_name, length=12.9):
    # Instances named after the classes Mutagen returns, carrying
    # only the length the duration path reads.
    info = type(class_name, (), {})()
    info.info = SimpleNamespace(length=length)
    return info


class TrackAudioValidationTests(TestCase):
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

        self.user = CustomUser.objects.create_user(
            email="audio@example.com", password="test-pass-123"
        )

    def make_form(self, upload, title="A good title"):
        return TrackUploadForm(
            {"title": title, "description": "About this track"},
            {"audio_file": upload},
        )

    def save_valid(self, form):
        # The upload view sets the user this way before saving.
        track = form.save(commit=False)
        track.user = self.user
        track.save()
        return track

    def stored_files(self):
        media = Path(self.temp_dir.name)
        return [path for path in media.rglob("*") if path.is_file()]

    # Renamed text is the case from the issue: the claimed type
    # looks like an MP3, and only the bytes give it away.
    def test_text_file_named_mp3_is_rejected(self):
        upload = audio_upload(
            "fake.mp3",
            b"this is plain text, not audio at all " * 10,
            "audio/mpeg",
        )
        form = self.make_form(upload)

        self.assertFalse(form.is_valid())
        self.assertIn("audio_file", form.errors)
        self.assertIn(
            "valid audio", str(form.errors["audio_file"][0]).lower()
        )
        # Rejection happens in clean, before storage is touched.
        self.assertEqual(Track.objects.count(), 0)
        self.assertEqual(self.stored_files(), [])

    # The same renamed-text trick under each other extension family.
    def test_text_under_other_extensions_is_rejected(self):
        cases = [
            ("fake.wav", "audio/wav"),
            ("fake.flac", "audio/flac"),
            ("fake.ogg", "audio/ogg"),
            ("fake.m4a", "audio/mp4"),
        ]
        for name, content_type in cases:
            with self.subTest(name=name):
                upload = audio_upload(
                    name,
                    b"this is plain text, not audio at all " * 10,
                    content_type,
                )
                form = self.make_form(upload)
                self.assertFalse(form.is_valid())
                self.assertIn("audio_file", form.errors)
        self.assertEqual(Track.objects.count(), 0)
        self.assertEqual(self.stored_files(), [])

    # Real WAV bytes under an .mp3 name parse as audio, just not
    # the audio the extension promises, so they are still refused.
    def test_wav_bytes_named_mp3_are_rejected(self):
        upload = audio_upload("fake.mp3", wav_bytes(), "audio/mpeg")
        form = self.make_form(upload)

        self.assertFalse(form.is_valid())
        self.assertIn("audio_file", form.errors)
        self.assertEqual(Track.objects.count(), 0)
        self.assertEqual(self.stored_files(), [])

    # A real WAV is accepted, keeps its duration, and is stored
    # whole, which also proves the file was rewound after parsing.
    def test_real_wav_is_accepted_and_stored_intact(self):
        data = wav_bytes()
        form = self.make_form(
            audio_upload("real.wav", data, "audio/wav")
        )

        self.assertTrue(form.is_valid(), form.errors)
        track = self.save_valid(form)

        self.assertEqual(track.duration, 1)
        self.assertEqual(Track.objects.count(), 1)
        stored = Path(self.temp_dir.name) / track.audio_file.name
        self.assertTrue(stored.is_file())
        self.assertEqual(stored.read_bytes(), data)

    # Large uploads arrive as TemporaryUploadedFile, so the
    # streaming path needs the same parse-and-rewind treatment.
    def test_streamed_wav_upload_is_accepted(self):
        data = wav_bytes()
        upload = TemporaryUploadedFile(
            "streamed.wav", "audio/wav", len(data), None
        )
        upload.file.write(data)
        upload.file.seek(0)
        try:
            form = self.make_form(upload)
            self.assertTrue(form.is_valid(), form.errors)
            track = self.save_valid(form)
        finally:
            temp_path = upload.file.name
            upload.file.close()
            Path(temp_path).unlink(missing_ok=True)

        self.assertEqual(track.duration, 1)
        stored = Path(self.temp_dir.name) / track.audio_file.name
        self.assertEqual(stored.read_bytes(), data)

    # Real fixtures for every format would mean binary blobs in
    # the repo, so the rest are checked at the Mutagen boundary,
    # with results named after the classes Mutagen returns.
    def test_supported_formats_are_accepted(self):
        cases = [
            ("song.mp3", "MP3", "audio/mpeg"),
            ("song.flac", "FLAC", "audio/flac"),
            ("song.ogg", "OggVorbis", "audio/ogg"),
            ("song.ogg", "OggOpus", "audio/ogg"),
            ("song.m4a", "MP4", "audio/mp4"),
            ("song.aac", "AAC", "audio/aac"),
            ("song.aac", "MP4", "audio/mp4"),
        ]
        for name, class_name, content_type in cases:
            with self.subTest(name=name, format=class_name):
                upload = audio_upload(
                    name, b"bytes the mocked parser accepts", content_type
                )
                form = self.make_form(
                    upload, title=f"Track {class_name} {name}"
                )
                with mock.patch(
                    "tracks.forms.MutagenFile",
                    return_value=fake_audio_info(class_name),
                ) as parse:
                    self.assertTrue(form.is_valid(), form.errors)
                    track = self.save_valid(form)
                self.assertEqual(track.duration, 12)
                # save() reuses the clean-time parse for duration.
                parse.assert_called_once()

    # A parsed format that contradicts the extension is refused
    # even though the bytes are genuine audio of some kind.
    def test_format_extension_mismatches_are_rejected(self):
        cases = [
            ("song.mp3", "WAVE", "audio/mpeg"),
            ("song.wav", "MP3", "audio/wav"),
            ("song.flac", "OggVorbis", "audio/flac"),
            ("song.ogg", "MP4", "audio/ogg"),
            ("song.m4a", "FLAC", "audio/mp4"),
        ]
        for name, class_name, content_type in cases:
            with self.subTest(name=name, format=class_name):
                upload = audio_upload(
                    name, b"bytes the mocked parser accepts", content_type
                )
                form = self.make_form(upload)
                with mock.patch(
                    "tracks.forms.MutagenFile",
                    return_value=fake_audio_info(class_name),
                ):
                    self.assertFalse(form.is_valid())
                self.assertIn("audio_file", form.errors)
        self.assertEqual(Track.objects.count(), 0)
        self.assertEqual(self.stored_files(), [])

    # A valid stream whose length cannot be read is still audio,
    # so it is accepted and simply stored with no duration.
    def test_valid_audio_without_duration_is_accepted(self):
        upload = audio_upload(
            "song.flac", b"bytes the mocked parser accepts", "audio/flac"
        )
        form = self.make_form(upload)
        with mock.patch(
            "tracks.forms.MutagenFile",
            return_value=fake_audio_info("FLAC", length=None),
        ):
            self.assertTrue(form.is_valid(), form.errors)
            track = self.save_valid(form)

        self.assertIsNone(track.duration)
        self.assertEqual(Track.objects.count(), 1)
