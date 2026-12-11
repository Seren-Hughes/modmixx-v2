from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import Profile
from tracks.models import Report, Track

# Keep file URLs local in tests so nothing talks to S3
TEST_STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.InMemoryStorage",
    },
    "staticfiles": {
        "BACKEND": ("django.contrib.staticfiles.storage.StaticFilesStorage"),
    },
}

AJAX = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}


@override_settings(STORAGES=TEST_STORAGES)
class ReportFormTests(TestCase):
    def setUp(self):
        self.owner = self._make_user("owner@example.com", "owner")
        self.fan = self._make_user("fan@example.com", "fan")
        self.track = Track.objects.create(
            title="Reported Track",
            user=self.owner,
            audio_file="tracks/reported.mp3",
            moderation_status="APPROVED",
        )
        self.report_url = reverse(
            "track_report", kwargs={"slug": self.track.slug}
        )
        self.detail_url = reverse(
            "track_detail", kwargs={"slug": self.track.slug}
        )

    def _make_user(self, email, username):
        user = get_user_model().objects.create_user(email, "test-password-123")
        profile, _ = Profile.objects.get_or_create(user=user)
        profile.username = username
        profile.display_name = username
        profile.save()
        # Keep the cached profile in sync, as in the other tracks
        # tests, so login does not save back a stale empty profile.
        user.profile = profile
        return user

    def disclosure_html(self, response):
        html = response.content.decode()
        start = html.index("<details")
        end = html.index("</details>") + len("</details>")
        return html[start:end]

    # At rest only the Report summary shows. The heading, reason box,
    # note and submit button live inside the (closed) disclosure, so
    # they stay hidden until it is opened.
    def test_detail_renders_closed_report_disclosure(self):
        self.client.force_login(self.fan)

        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)
        disclosure = self.disclosure_html(response)
        # Closed by default: no open attribute on the <details> tag.
        self.assertNotIn("open", disclosure.split(">", 1)[0])
        # The summary is styled as the old Report button.
        self.assertContains(
            response,
            '<summary class="btn btn-outline-danger btn-sm"',
        )
        self.assertIn("> Report", disclosure)
        self.assertIn("Report this track", disclosure)
        self.assertIn('id="report-reason"', disclosure)
        self.assertIn('name="reason"', disclosure)
        self.assertIn('maxlength="500"', disclosure)
        self.assertIn("not shown publicly", disclosure)
        self.assertIn("Submit report", disclosure)
        # The form still posts to the same endpoint as before.
        self.assertIn(f'action="{self.report_url}"', disclosure)
        self.assertIn('id="report-form"', disclosure)

    # Submitting the form unchanged: a plain POST with no reason is
    # still a valid pending report.
    def test_post_without_reason_creates_pending_report(self):
        self.client.force_login(self.fan)

        response = self.client.post(self.report_url)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, self.detail_url)
        report = Report.objects.get()
        self.assertEqual(report.user, self.fan)
        self.assertEqual(report.track, self.track)
        self.assertEqual(report.reason, "")
        self.assertEqual(report.status, "pending")

    def test_post_with_reason_creates_pending_report(self):
        self.client.force_login(self.fan)

        response = self.client.post(
            self.report_url, {"reason": "  spammy artwork  "}
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, self.detail_url)
        report = Report.objects.get()
        self.assertEqual(report.reason, "spammy artwork")
        self.assertEqual(report.status, "pending")

    # The view takes the raw POST value, so a reason longer than the
    # field is capped at 500 characters instead of erroring.
    def test_reason_is_capped_at_500_characters(self):
        self.client.force_login(self.fan)

        self.client.post(self.report_url, {"reason": "x" * 600}, **AJAX)

        self.assertEqual(len(Report.objects.get().reason), 500)

    # The AJAX path the detail page JS uses is unchanged too.
    def test_ajax_post_without_reason_still_reports(self):
        self.client.force_login(self.fan)

        response = self.client.post(self.report_url, **AJAX)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["reported"])
        self.assertEqual(response.json()["status"], "pending")
        self.assertEqual(Report.objects.get().reason, "")
