from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from comments.models import Comment
from tracks.models import Track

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


@override_settings(STORAGES=TEST_STORAGES)
class DashboardOverviewTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        self.staff = user_model.objects.create_user(
            "staff@example.com",
            password="test-password-123",
            is_staff=True,
        )
        self.member = user_model.objects.create_user(
            "member@example.com", password="test-password-123"
        )
        self.pending_member = user_model.objects.create_user(
            "pending@example.com", password="test-password-123"
        )

        # Set fields on the cached profile and save that instance:
        # logging in saves the user, and the profile signal then
        # re-saves the cached profile, which would undo a
        # query-only update. Staff and member profiles are approved
        # so only the pending member counts as awaiting moderation.
        self.staff.profile.username = "siteowner"
        self.staff.profile.moderation_status = "APPROVED"
        self.staff.profile.save()
        self.member.profile.username = "memberartist"
        self.member.profile.display_name = "Member Artist"
        self.member.profile.moderation_status = "APPROVED"
        self.member.profile.save()
        self.pending_member.profile.username = "pendingmember"
        self.pending_member.profile.save()

        self.approved_track = Track.objects.create(
            title="Approved Track",
            user=self.member,
            audio_file="tracks/approved.mp3",
            moderation_status="APPROVED",
        )
        self.pending_track = Track.objects.create(
            title="Pending Track",
            user=self.member,
            audio_file="tracks/pending.mp3",
            moderation_status="PENDING",
        )
        self.second_pending_track = Track.objects.create(
            title="Second Pending Track",
            user=self.member,
            audio_file="tracks/pending-two.mp3",
            moderation_status="PENDING",
        )
        self.comment = Comment.objects.create(
            user=self.member,
            track=self.approved_track,
            content="Great work on this one",
        )

    def test_anonymous_redirected_to_login(self):
        response = self.client.get(reverse("dashboard:overview"))

        self.assertRedirects(
            response,
            "/admin/login/?next=/dashboard/",
            fetch_redirect_response=False,
        )

    def test_non_staff_authenticated_user_denied(self):
        self.client.force_login(self.member)

        response = self.client.get(reverse("dashboard:overview"))

        # staff_member_required sends anyone who is not staff to
        # the admin login page rather than returning a 403.
        self.assertRedirects(
            response,
            "/admin/login/?next=/dashboard/",
            fetch_redirect_response=False,
        )

    def test_staff_sees_pending_counts_and_recent_activity(self):
        self.client.force_login(self.staff)

        response = self.client.get(reverse("dashboard:overview"))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "dashboard/overview.html")
        self.assertEqual(response.context["pending_track_count"], 2)
        self.assertEqual(response.context["pending_profile_count"], 1)
        self.assertEqual(response.context["total_track_count"], 3)
        self.assertEqual(response.context["total_user_count"], 3)

        recent_track_ids = [
            track.pk for track in response.context["recent_tracks"]
        ]
        self.assertIn(self.pending_track.pk, recent_track_ids)
        self.assertIn(self.approved_track.pk, recent_track_ids)
        self.assertEqual(
            response.context["recent_comments"][0].pk, self.comment.pk
        )

        self.assertContains(response, "Pending Track")
        self.assertContains(response, "Great work on this one")
        # Pending cards link into the admin filtered to PENDING.
        self.assertContains(
            response, "?moderation_status__exact=PENDING"
        )
        # Staff also get the dashboard link in the site navigation.
        self.assertContains(response, 'href="/dashboard/"')

    def test_admin_index_links_to_dashboard(self):
        self.client.force_login(self.staff)

        response = self.client.get(reverse("admin:index"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, reverse("dashboard:overview"))
        self.assertContains(response, "View dashboard overview")
