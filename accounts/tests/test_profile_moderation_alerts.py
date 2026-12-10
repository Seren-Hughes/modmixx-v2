from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import Profile


class ProfileModerationAlertTests(TestCase):
    """Check the profile page shows moderation alerts to the right viewer.

    The alerts are addressed to the picture's owner ("Your profile
    picture..."), so they must follow the displayed profile's status
    and only appear on that user's own page.
    """

    def setUp(self):
        user_model = get_user_model()
        self.owner = user_model.objects.create_user(
            email="owner@example.com", password="password123"
        )
        self.other = user_model.objects.create_user(
            email="other@example.com", password="password123"
        )

        self.owner.profile.username = "owner"
        self.owner.profile.display_name = "Owner"
        self.owner.profile.save()
        self.other.profile.username = "other"
        self.other.profile.display_name = "Other"
        self.other.profile.save()

        # Use queryset updates so these tests do not go through the file
        # cleanup in Profile.save() or trigger any image handling.
        Profile.objects.filter(user=self.owner).update(
            moderation_status="PENDING"
        )
        Profile.objects.filter(user=self.other).update(
            moderation_status="APPROVED"
        )

        # Refetch the users so logging in does not save a stale cached
        # profile over the rows updated above.
        self.owner = user_model.objects.select_related("profile").get(
            pk=self.owner.pk
        )
        self.other = user_model.objects.select_related("profile").get(
            pk=self.other.pk
        )

    def test_owner_sees_pending_alert_on_own_profile(self):
        self.client.force_login(self.owner)
        response = self.client.get(
            reverse("profile", kwargs={"username": "owner"})
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Profile Picture Pending")
        self.assertContains(
            response, "Your profile picture is being reviewed"
        )

    def test_owner_sees_rejected_alert_on_own_profile(self):
        Profile.objects.filter(user=self.owner).update(
            moderation_status="REJECTED"
        )
        # Refetch before logging in, as in setUp above.
        self.owner = get_user_model().objects.select_related(
            "profile"
        ).get(pk=self.owner.pk)
        self.client.force_login(self.owner)
        response = self.client.get(
            reverse("profile", kwargs={"username": "owner"})
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Profile Picture Rejected")
        self.assertContains(
            response, "Please upload a different image"
        )

    def test_other_user_does_not_see_pending_alert(self):
        # The owner's picture is pending, but this alert is for the
        # owner only, so other viewers should not see it.
        self.client.force_login(self.other)
        response = self.client.get(
            reverse("profile", kwargs={"username": "owner"})
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Profile Picture Pending")
        self.assertNotContains(
            response, "Your profile picture is being reviewed"
        )

    def test_pending_viewer_sees_no_alert_on_anothers_profile(self):
        # The viewer has a pending picture, but that must not put the
        # alert on someone else's profile.
        Profile.objects.filter(user=self.other).update(
            moderation_status="PENDING"
        )
        # Refetch before logging in, as in setUp above.
        self.other = get_user_model().objects.select_related(
            "profile"
        ).get(pk=self.other.pk)
        self.client.force_login(self.other)
        response = self.client.get(
            reverse("profile", kwargs={"username": "owner"})
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Profile Picture Pending")
        self.assertNotContains(response, "Profile Picture Rejected")
