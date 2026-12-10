import re

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse


class HomePageAccessibilityTests(TestCase):
    """Check the landing page image has real alt text, not a placeholder."""

    def test_home_image_alt_is_descriptive(self):
        response = self.client.get(reverse("core:home"))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "[Describe the image]")
        self.assertContains(
            response, 'alt="Making beats on a mobile phone"'
        )


class SocialLinkLabelTests(TestCase):
    """Check footer social links are labelled as the platforms they open.

    The links go to the platforms' homepages, so the labels must not
    claim they lead to modmixx accounts.
    """

    def test_social_links_labelled_by_platform(self):
        response = self.client.get(reverse("core:home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'aria-label="Instagram"')
        self.assertContains(response, 'aria-label="YouTube"')
        self.assertNotContains(response, "Follow modmixx on Instagram")
        self.assertNotContains(
            response, "Subscribe to modmixx on YouTube"
        )


class DiscoverNavCurrentTests(TestCase):
    """Check Discover gets aria-current on / for signed-in users.

    Signed-in users hitting / are served the feed by core:home, so the
    nav check has to match that view as well as track_feed.
    """

    def test_discover_marked_current_on_home(self):
        user = get_user_model().objects.create_user(
            email="viewer@example.com", password="password123"
        )
        user.profile.username = "viewer"
        user.profile.display_name = "Viewer"
        user.profile.save()

        self.client.force_login(user)
        response = self.client.get(reverse("core:home"))
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIsNotNone(
            re.search(
                r'href="/"\s+aria-current="page">\s*Discover', content
            )
        )
