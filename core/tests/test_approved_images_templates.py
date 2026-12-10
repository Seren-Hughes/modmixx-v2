from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from accounts.models import Profile
from comments.models import Comment
from tracks.models import Track


class ApprovedImagesTemplateTests(TestCase):
    """Check the real profile and comment pages respect moderation status."""

    def setUp(self):
        user_model = get_user_model()
        self.owner = user_model.objects.create_user(
            email="owner@example.com", password="password123"
        )
        self.other = user_model.objects.create_user(
            email="other@example.com", password="password123"
        )

        # Use queryset updates so these tests do not go through the file
        # cleanup in Profile.save() or trigger any image handling.
        self.owner.profile.username = "owner"
        self.owner.profile.display_name = "Owner"
        self.owner.profile.save()
        Profile.objects.filter(user=self.owner).update(
            profile_picture="profile_pictures/pending-avatar.jpg",
            moderation_status="PENDING",
        )
        self.other.profile.username = "other"
        self.other.profile.display_name = "Other"
        self.other.profile.save()

        self.pending_track = Track.objects.create(
            title="Pending track",
            user=self.owner,
            audio_file="tracks/pending.mp3",
        )
        Track.objects.filter(pk=self.pending_track.pk).update(
            track_image="track_images/pending-artwork.jpg",
            moderation_status="PENDING",
        )

        self.approved_track = Track.objects.create(
            title="Approved track",
            user=self.owner,
            audio_file="tracks/approved.mp3",
        )
        Track.objects.filter(pk=self.approved_track.pk).update(
            track_image="track_images/approved-artwork.jpg",
            moderation_status="APPROVED",
        )

        Comment.objects.create(
            user=self.owner,
            track=self.approved_track,
            content="Nice track",
        )

        # Refetch the users so logging in does not save a stale cached
        # profile over the rows updated above.
        self.owner = user_model.objects.select_related("profile").get(
            pk=self.owner.pk
        )
        self.other = user_model.objects.select_related("profile").get(
            pk=self.other.pk
        )

    def test_pending_images_are_hidden_from_other_users_on_profile(self):
        self.client.force_login(self.other)
        response = self.client.get(
            reverse("profile", kwargs={"username": "owner"})
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "pending-avatar.jpg")
        self.assertNotContains(response, "pending-artwork.jpg")
        # Approved images still show, so other users are not left blank.
        self.assertContains(response, "approved-artwork.jpg")

    def test_owner_sees_own_pending_images_on_profile(self):
        self.client.force_login(self.owner)
        response = self.client.get(
            reverse("profile", kwargs={"username": "owner"})
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "pending-avatar.jpg")
        self.assertContains(response, "pending-artwork.jpg")

    def test_approved_profile_picture_shows_to_other_users_on_profile(self):
        Profile.objects.filter(user=self.owner).update(
            moderation_status="APPROVED"
        )
        self.client.force_login(self.other)
        response = self.client.get(
            reverse("profile", kwargs={"username": "owner"})
        )
        self.assertContains(response, "pending-avatar.jpg")

    def test_pending_comment_avatar_hidden_from_other_users(self):
        self.client.force_login(self.other)
        response = self.client.get(
            reverse(
                "track_detail", kwargs={"slug": self.approved_track.slug}
            )
        )
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "pending-avatar.jpg")

    def test_pending_comment_avatar_shows_to_its_owner(self):
        self.client.force_login(self.owner)
        response = self.client.get(
            reverse(
                "track_detail", kwargs={"slug": self.approved_track.slug}
            )
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "pending-avatar.jpg")
