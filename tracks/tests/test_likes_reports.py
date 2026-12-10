from django.contrib import admin
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import NoReverseMatch, reverse

from accounts.models import Profile
from comments.models import Comment
from tracks.admin import LikeAdmin, ReportAdmin
from tracks.models import Like, Report, Track

# Keep file URLs local in tests so nothing talks to S3
TEST_STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.InMemoryStorage",
    },
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
        ),
    },
}

AJAX = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}


@override_settings(STORAGES=TEST_STORAGES)
class LikeReportTestCase(TestCase):
    def setUp(self):
        self.owner = self._make_user("owner@example.com", "owner")
        self.fan = self._make_user("fan@example.com", "fan")
        self.other = self._make_user("other@example.com", "other")

        self.track = Track.objects.create(
            title="Liked Track",
            user=self.owner,
            audio_file="tracks/liked.mp3",
            moderation_status="APPROVED",
        )
        self.like_url = reverse(
            "track_like", kwargs={"slug": self.track.slug}
        )
        self.report_url = reverse(
            "track_report", kwargs={"slug": self.track.slug}
        )
        self.detail_url = reverse(
            "track_detail", kwargs={"slug": self.track.slug}
        )

    def _make_user(self, email, username):
        user = get_user_model().objects.create_user(
            email, "test-password-123"
        )
        profile, _ = Profile.objects.get_or_create(user=user)
        profile.username = username
        profile.display_name = username
        profile.save()
        # Keep the cached profile in sync, as in the feed API tests,
        # so login does not save back a stale empty profile.
        user.profile = profile
        return user

    def api_track(self):
        response = self.client.get(reverse("track_feed_api"))
        self.assertEqual(response.status_code, 200)
        return next(
            track
            for track in response.json()["tracks"]
            if track["slug"] == self.track.slug
        )


@override_settings(STORAGES=TEST_STORAGES)
class LikeToggleTests(LikeReportTestCase):
    # A first press creates the like and returns to the track page
    # when there is no same-site Referer to go back to.
    def test_plain_post_likes_and_redirects_to_track_detail(self):
        self.client.force_login(self.fan)

        response = self.client.post(self.like_url)

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, self.detail_url)
        self.assertTrue(
            Like.objects.filter(user=self.fan, track=self.track).exists()
        )

    # The like form sits on the feed too, so a same-site Referer
    # wins over the track page fallback.
    def test_plain_post_redirects_back_to_same_site_referer(self):
        self.client.force_login(self.fan)
        referer = f"http://testserver{reverse('track_feed')}"

        response = self.client.post(
            self.like_url, HTTP_REFERER=referer
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, referer)
        self.assertEqual(Like.objects.count(), 1)

    # Pressing again removes the like instead of adding a second one.
    def test_second_post_toggles_the_like_off(self):
        self.client.force_login(self.fan)
        self.client.post(self.like_url)
        self.assertEqual(Like.objects.count(), 1)

        response = self.client.post(self.like_url, **AJAX)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(), {"liked": False, "like_count": 0}
        )
        self.assertEqual(Like.objects.count(), 0)

    def test_ajax_post_likes_and_returns_new_count(self):
        self.client.force_login(self.fan)

        response = self.client.post(self.like_url, **AJAX)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(), {"liked": True, "like_count": 1}
        )

    # One row per user and track, enforced by the database itself
    # and not just by the toggle check in the view.
    def test_second_like_row_for_same_pair_is_impossible(self):
        Like.objects.create(user=self.fan, track=self.track)

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Like.objects.create(user=self.fan, track=self.track)

        self.assertEqual(Like.objects.count(), 1)

    def test_anonymous_post_is_redirected_to_login(self):
        response = self.client.post(self.like_url)

        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response.url)
        self.assertEqual(Like.objects.count(), 0)

    # Liking changes state, so only POST may do it.
    def test_get_is_not_allowed(self):
        self.client.force_login(self.fan)

        response = self.client.get(self.like_url)

        self.assertEqual(response.status_code, 405)
        self.assertEqual(Like.objects.count(), 0)

    def test_unknown_track_slug_is_404(self):
        self.client.force_login(self.fan)

        response = self.client.post(
            reverse("track_like", kwargs={"slug": "no-such-track"})
        )

        self.assertEqual(response.status_code, 404)


@override_settings(STORAGES=TEST_STORAGES)
class LikeDisplayTests(LikeReportTestCase):
    # Counts are annotated in one query, so a track with both
    # comments and likes must not inflate either count.
    def test_feed_api_reports_like_and_comment_counts(self):
        Like.objects.create(user=self.fan, track=self.track)
        Like.objects.create(user=self.other, track=self.track)
        Comment.objects.create(
            user=self.fan, track=self.track, content="Nice"
        )
        Comment.objects.create(
            user=self.other, track=self.track, content="Great"
        )
        Comment.objects.create(
            user=self.fan,
            track=self.track,
            content="Deleted",
            deleted=True,
        )

        self.client.force_login(self.fan)
        track = self.api_track()

        self.assertEqual(track["like_count"], 2)
        self.assertEqual(track["comment_count"], 2)
        self.assertTrue(track["liked_by_me"])
        self.assertEqual(track["like_url"], self.like_url)

    # liked_by_me is per viewer: the fan who liked sees True, the
    # other member sees the same count with False.
    def test_feed_api_liked_by_me_differs_per_user(self):
        Like.objects.create(user=self.fan, track=self.track)

        self.client.force_login(self.other)
        track = self.api_track()

        self.assertEqual(track["like_count"], 1)
        self.assertFalse(track["liked_by_me"])

    def test_feed_api_zero_likes_by_default(self):
        self.client.force_login(self.fan)

        track = self.api_track()

        self.assertEqual(track["like_count"], 0)
        self.assertFalse(track["liked_by_me"])

    # The server-rendered first page carries the same annotation
    # as the API, including the pressed state of the button.
    def test_feed_page_shows_like_count_and_pressed_state(self):
        Like.objects.create(user=self.fan, track=self.track)
        self.client.force_login(self.fan)

        response = self.client.get(reverse("track_feed"))

        self.assertEqual(response.status_code, 200)
        feed_track = next(
            track
            for track in response.context["tracks"]
            if track.slug == self.track.slug
        )
        self.assertEqual(feed_track.like_count, 1)
        self.assertTrue(feed_track.liked_by_me)
        self.assertContains(response, self.like_url)
        self.assertContains(response, 'aria-pressed="true"')

    def test_track_detail_context_matches_like_state(self):
        Like.objects.create(user=self.fan, track=self.track)
        Like.objects.create(user=self.other, track=self.track)

        self.client.force_login(self.fan)
        response = self.client.get(self.detail_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["like_count"], 2)
        self.assertTrue(response.context["liked_by_me"])
        self.assertContains(response, self.like_url)
        self.assertContains(response, self.report_url)

        self.client.force_login(self.other)
        other_response = self.client.get(self.detail_url)
        self.assertEqual(other_response.context["like_count"], 2)
        self.assertTrue(other_response.context["liked_by_me"])

        # A member who has not liked the track sees False, same count.
        self.client.force_login(self.owner)
        owner_response = self.client.get(self.detail_url)
        self.assertEqual(owner_response.context["like_count"], 2)
        self.assertFalse(owner_response.context["liked_by_me"])


@override_settings(STORAGES=TEST_STORAGES)
class ReportTests(LikeReportTestCase):
    def test_post_creates_pending_report_with_reason(self):
        self.client.force_login(self.fan)

        response = self.client.post(
            self.report_url, {"reason": "  spammy artwork  "}
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, self.detail_url)
        report = Report.objects.get()
        self.assertEqual(report.user, self.fan)
        self.assertEqual(report.track, self.track)
        self.assertEqual(report.reason, "spammy artwork")
        self.assertEqual(report.status, "pending")

    # A bare flag with no reason is still a valid report.
    def test_post_without_reason_creates_pending_report(self):
        self.client.force_login(self.fan)

        response = self.client.post(self.report_url, **AJAX)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["reported"])
        self.assertEqual(response.json()["status"], "pending")
        report = Report.objects.get()
        self.assertEqual(report.reason, "")
        self.assertEqual(report.status, "pending")

    # The view takes the raw POST value, so it caps the reason at
    # the model field length instead of trusting the form attribute.
    def test_reason_is_capped_at_field_length(self):
        self.client.force_login(self.fan)

        self.client.post(
            self.report_url, {"reason": "x" * 600}, **AJAX
        )

        self.assertEqual(len(Report.objects.get().reason), 500)

    def test_anonymous_post_is_redirected_to_login(self):
        response = self.client.post(
            self.report_url, {"reason": "spam"}
        )

        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response.url)
        self.assertEqual(Report.objects.count(), 0)

    def test_get_is_not_allowed(self):
        self.client.force_login(self.fan)

        response = self.client.get(self.report_url)

        self.assertEqual(response.status_code, 405)
        self.assertEqual(Report.objects.count(), 0)

    def test_unknown_track_slug_is_404(self):
        self.client.force_login(self.fan)

        response = self.client.post(
            reverse("track_report", kwargs={"slug": "no-such-track"}),
            {"reason": "spam"},
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(Report.objects.count(), 0)

    # Reports are admin-only: there is no named public list route,
    # and the would-be list path is just a missing track slug.
    def test_no_public_report_list_route(self):
        with self.assertRaises(NoReverseMatch):
            reverse("track_report_list")

        self.client.force_login(self.fan)
        response = self.client.get("/tracks/reports/")

        self.assertEqual(response.status_code, 404)


@override_settings(STORAGES=TEST_STORAGES)
class ReportAdminTests(LikeReportTestCase):
    def setUp(self):
        super().setUp()
        self.admin_user = get_user_model().objects.create_superuser(
            "admin@example.com", "test-password-123"
        )
        self.report = Report.objects.create(
            user=self.fan,
            track=self.track,
            reason="spammy artwork",
        )

    def test_models_are_registered_in_admin(self):
        self.assertTrue(admin.site.is_registered(Report))
        self.assertTrue(admin.site.is_registered(Like))
        self.assertIsInstance(
            admin.site._registry[Report], ReportAdmin
        )
        like_admin = admin.site._registry[Like]
        self.assertIsInstance(like_admin, LikeAdmin)
        self.assertIn("user", like_admin.readonly_fields)
        self.assertIn("track", like_admin.readonly_fields)

    # The queue is for staff only; members are sent to admin login.
    def test_non_admin_cannot_open_report_queue(self):
        self.client.force_login(self.fan)

        response = self.client.get(
            reverse("admin:tracks_report_changelist")
        )

        self.assertEqual(response.status_code, 302)
        self.assertIn("/admin/login/", response.url)

    def test_admin_can_find_report_by_search(self):
        self.client.force_login(self.admin_user)

        response = self.client.get(
            reverse("admin:tracks_report_changelist"),
            {"q": "spammy"},
        )

        self.assertEqual(response.status_code, 200)
        result_ids = [
            report.pk for report in response.context["cl"].result_list
        ]
        self.assertIn(self.report.pk, result_ids)

    def test_mark_reviewed_action_updates_status(self):
        self.client.force_login(self.admin_user)

        response = self.client.post(
            reverse("admin:tracks_report_changelist"),
            {
                "action": "mark_reviewed",
                "_selected_action": [str(self.report.pk)],
            },
        )

        self.assertEqual(response.status_code, 302)
        self.report.refresh_from_db()
        self.assertEqual(self.report.status, "reviewed")
