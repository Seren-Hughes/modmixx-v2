from types import SimpleNamespace

from django.template import Context, Template
from django.test import SimpleTestCase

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
