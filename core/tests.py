from types import SimpleNamespace
from unittest import mock

from django.contrib.auth import get_user_model
from django.template import Context, Template
from django.test import SimpleTestCase, TestCase
from django.urls import reverse

from accounts.models import Profile
from comments.models import Comment
from tracks.models import Track

from . import utils

PROFILE_PICTURE_URL = "/media/profile_pictures/avatar.jpg"
TRACK_IMAGE_URL = "/media/track_images/artwork.jpg"


def render_tag(template_text, context):
    # Render a small snippet so the tags are tested the way templates use them.
    return Template(template_text).render(Context(context))


def make_profile(user, status, picture_url=PROFILE_PICTURE_URL):
    picture = SimpleNamespace(url=picture_url) if picture_url else None
    return SimpleNamespace(
        user=user, profile_picture=picture, moderation_status=status
    )


def make_track(user, status, image_url=TRACK_IMAGE_URL):
    image = SimpleNamespace(url=image_url) if image_url else None
    return SimpleNamespace(
        user=user, track_image=image, moderation_status=status
    )


class ApprovedImagesTagTests(SimpleTestCase):
    def setUp(self):
        self.owner = SimpleNamespace(pk=1)
        self.other = SimpleNamespace(pk=2)

    def profile_picture_url(self, profile, user=None, **extra):
        context = {"profile": profile, "user": user}
        context.update(extra)
        return render_tag(
            "{% load approved_images %}"
            "{% approved_profile_picture profile as url %}[{{ url }}]",
            context,
        )

    def track_image_url(self, track, user=None, **extra):
        context = {"track": track, "user": user}
        context.update(extra)
        return render_tag(
            "{% load approved_images %}"
            "{% approved_track_image track as url %}[{{ url }}]",
            context,
        )

    def test_approved_profile_picture_shows_for_other_users(self):
        profile = make_profile(self.owner, "APPROVED")
        self.assertEqual(
            self.profile_picture_url(profile, self.other),
            f"[{PROFILE_PICTURE_URL}]",
        )

    def test_pending_profile_picture_is_hidden_from_other_users(self):
        profile = make_profile(self.owner, "PENDING")
        self.assertEqual(self.profile_picture_url(profile, self.other), "[]")

    def test_pending_profile_picture_shows_to_its_owner(self):
        profile = make_profile(self.owner, "PENDING")
        self.assertEqual(
            self.profile_picture_url(profile, self.owner),
            f"[{PROFILE_PICTURE_URL}]",
        )

    def test_pending_profile_picture_shows_when_is_owner_is_set(self):
        # The profile view passes is_owner rather than relying on the user.
        profile = make_profile(self.owner, "PENDING")
        self.assertEqual(
            self.profile_picture_url(profile, is_owner=True),
            f"[{PROFILE_PICTURE_URL}]",
        )

    def test_rejected_profile_picture_is_hidden_from_everyone(self):
        profile = make_profile(self.owner, "REJECTED")
        self.assertEqual(self.profile_picture_url(profile, self.other), "[]")
        self.assertEqual(self.profile_picture_url(profile, self.owner), "[]")

    def test_profile_without_a_picture_returns_no_url(self):
        profile = make_profile(self.owner, "APPROVED", picture_url=None)
        self.assertEqual(self.profile_picture_url(profile, self.owner), "[]")

    def test_approved_track_image_shows_for_other_users(self):
        track = make_track(self.owner, "APPROVED")
        self.assertEqual(
            self.track_image_url(track, self.other), f"[{TRACK_IMAGE_URL}]"
        )

    def test_pending_track_image_is_hidden_from_other_users(self):
        track = make_track(self.owner, "PENDING")
        self.assertEqual(self.track_image_url(track, self.other), "[]")

    def test_pending_track_image_shows_to_its_owner(self):
        track = make_track(self.owner, "PENDING")
        self.assertEqual(
            self.track_image_url(track, self.owner), f"[{TRACK_IMAGE_URL}]"
        )
        self.assertEqual(
            self.track_image_url(track, is_owner=True), f"[{TRACK_IMAGE_URL}]"
        )

    def test_rejected_track_image_is_hidden_from_everyone(self):
        track = make_track(self.owner, "REJECTED")
        self.assertEqual(self.track_image_url(track, self.other), "[]")
        self.assertEqual(self.track_image_url(track, self.owner), "[]")

    def test_track_without_an_image_returns_no_url(self):
        track = make_track(self.owner, "APPROVED", image_url=None)
        self.assertEqual(self.track_image_url(track, self.owner), "[]")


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


class PerspectiveTimeoutTests(SimpleTestCase):
    # A hanging Perspective call must not hang form validation, so the
    # timeout has to be passed on every request.
    def test_post_passes_timeout_and_returns_score(self):
        response = mock.Mock()
        response.json.return_value = {
            "attributeScores": {
                "TOXICITY": {"summaryScore": {"value": 0.2}}
            }
        }
        with mock.patch.object(
            utils, "PERSPECTIVE_API_KEY", "fake-perspective-key"
        ), mock.patch.object(
            utils.requests, "post", return_value=response
        ) as post:
            score = utils.get_toxicity_score("hello")

        self.assertEqual(score, 0.2)
        self.assertEqual(post.call_args.kwargs["timeout"], 5)

    # Callers fail open when this raises, so just check it propagates.
    def test_post_failure_raises(self):
        with mock.patch.object(utils.requests, "post") as post:
            post.side_effect = utils.requests.Timeout("timed out")
            with self.assertRaises(utils.requests.Timeout):
                utils.get_toxicity_score("hello")
