from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from accounts.models import Profile
from tracks.models import Track

from ..admin import CommentAdmin
from ..models import Comment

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


class CommentAdminRegistrationTests(SimpleTestCase):
    # The default registration used to run before CommentAdmin was
    # defined, so the custom admin never reached the site.
    def test_comment_registered_with_custom_admin(self):
        self.assertTrue(admin.site.is_registered(Comment))
        self.assertIsInstance(
            admin.site.get_model_admin(Comment), CommentAdmin
        )


@override_settings(STORAGES=TEST_STORAGES)
class CommentAdminSearchTests(TestCase):
    def setUp(self):
        user_model = get_user_model()
        admin_user = user_model.objects.create_superuser(
            "admin@example.com", "test-password-123"
        )
        self.client.force_login(admin_user)

        self.user = user_model.objects.create_user(
            "commenter@example.com", "test-password-123"
        )
        # Query update, as in the other app tests, so setting the
        # username does not go through the profile save path.
        Profile.objects.filter(pk=self.user.profile.pk).update(
            username="commentername"
        )

        other = user_model.objects.create_user(
            "other@example.com", "test-password-123"
        )
        Profile.objects.filter(pk=other.profile.pk).update(
            username="someoneelse"
        )

        track = Track.objects.create(
            title="Commented Track",
            user=self.user,
            audio_file="tracks/commented.mp3",
            moderation_status="APPROVED",
        )
        self.comment = Comment.objects.create(
            user=self.user,
            track=track,
            content="A comment worth finding",
        )
        self.other_comment = Comment.objects.create(
            user=other,
            track=track,
            content="An unrelated remark",
        )

    def search(self, query):
        return self.client.get(
            reverse("admin:comments_comment_changelist"), {"q": query}
        )

    def result_ids(self, response):
        return [obj.pk for obj in response.context["cl"].result_list]

    # CustomUser has no username field, so search has to reach the
    # email directly and the username through the profile.
    def test_search_by_user_email_finds_comment(self):
        response = self.search("commenter@example.com")

        self.assertEqual(response.status_code, 200)
        self.assertIn(self.comment.pk, self.result_ids(response))
        self.assertNotIn(
            self.other_comment.pk, self.result_ids(response)
        )

    def test_search_by_profile_username_finds_comment(self):
        response = self.search("commentername")

        self.assertEqual(response.status_code, 200)
        self.assertIn(self.comment.pk, self.result_ids(response))
        self.assertNotIn(
            self.other_comment.pk, self.result_ids(response)
        )

    def test_search_by_content_still_finds_comment(self):
        response = self.search("worth finding")

        self.assertEqual(response.status_code, 200)
        self.assertIn(self.comment.pk, self.result_ids(response))
        self.assertNotIn(
            self.other_comment.pk, self.result_ids(response)
        )
