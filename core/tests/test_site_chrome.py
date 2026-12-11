from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from comments.models import Comment
from tracks.models import Track


def make_user(email, username, display_name):
    user = get_user_model().objects.create_user(
        email=email, password="password123"
    )
    user.profile.username = username
    user.profile.display_name = display_name
    user.profile.save()
    return user


class FooterCopyrightTests(TestCase):
    """Check the footer year is generated, not a hardcoded default."""

    def test_footer_shows_current_year(self):
        response = self.client.get(reverse("core:home"))
        self.assertEqual(response.status_code, 200)
        year = timezone.localtime().year
        self.assertContains(response, f"&copy; {year} modmixx")
        self.assertNotContains(response, "&copy; 2025")

    def test_footer_has_no_social_links(self):
        response = self.client.get(reverse("core:home"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "github.com/Seren-Hughes")
        self.assertNotContains(response, "linkedin.com/in/seren-hughes")
        self.assertNotContains(response, "instagram.com/")
        self.assertNotContains(response, "youtube.com/")
        self.assertNotContains(response, "social-link")
        # The text links stay.
        self.assertContains(response, 'class="footer-link">About</a>')
        self.assertContains(response, 'class="footer-link">Contact</a>')
        self.assertContains(
            response, 'class="footer-link">Community Guidelines</a>'
        )


class CompactCommentAndBadgeTests(TestCase):
    """Check comments render compactly and badges keep their hooks.

    Badge and filter colours now come from the Bootstrap variables in
    variables.css, so the templates keep the bg-primary / bg-secondary /
    btn-outline-primary classes and only the rendered hooks are checked.
    """

    def setUp(self):
        self.owner = make_user(
            "owner@example.com", "owner", "Owner"
        )
        self.track = Track.objects.create(
            title="A track",
            user=self.owner,
            audio_file="tracks/old.wav",
            moderation_status="APPROVED",
            feedback_wanted=True,
        )
        self.comment = Comment.objects.create(
            user=self.owner,
            track=self.track,
            content="First comment",
        )
        self.reply = Comment.objects.create(
            user=self.owner,
            track=self.track,
            content="A reply",
            parent=self.comment,
        )
        self.client.force_login(self.owner)

    def test_comments_render_with_compact_spacing(self):
        response = self.client.get(
            reverse("track_detail", kwargs={"slug": self.track.slug})
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "First comment")
        self.assertContains(response, "A reply")
        # Compact card spacing instead of the old mb-3 / full padding.
        self.assertContains(response, "card comment-card mb-2 ms-0")
        self.assertContains(response, "card-body py-2 px-3")
        self.assertNotContains(response, "card comment-card mb-3")
        # Replies still indent clearly: level 0 + 2 from the recursion.
        self.assertContains(response, "card comment-card mb-2 ms-2")

    def test_detail_badges_render_with_existing_classes(self):
        response = self.client.get(
            reverse("track_detail", kwargs={"slug": self.track.slug})
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response, '<span class="badge bg-primary">Feedback wanted</span>'
        )
        self.assertContains(
            response,
            '<span id="comment-count" '
            'class="badge bg-secondary ms-2">2</span>',
        )

    def test_feed_badge_and_filters_render(self):
        response = self.client.get(reverse("track_feed"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(
            response, '<span class="badge bg-primary">Feedback wanted</span>'
        )
        self.assertContains(
            response, "btn btn-outline-primary btn-sm rounded-pill"
        )

        filtered = self.client.get(
            reverse("track_feed"), {"feedback_wanted": "1"}
        )
        self.assertContains(
            filtered, "btn btn-primary btn-sm rounded-pill"
        )
        self.assertContains(filtered, 'aria-current="true"')
