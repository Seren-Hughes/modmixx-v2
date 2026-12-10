from unittest import mock

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from accounts.models import Profile
from tracks.models import Track

from .forms import CommentForm
from .models import Comment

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
class CommentSafetyTests(TestCase):
    def setUp(self):
        # Comments must never call the real moderation API in tests
        toxicity = mock.patch(
            "comments.forms.get_toxicity_score", return_value=0.0
        )
        toxicity.start()
        self.addCleanup(toxicity.stop)

        user_model = get_user_model()
        self.user = user_model.objects.create_user(
            "listener@example.com", "test-password-123"
        )
        profile, _ = Profile.objects.get_or_create(user=self.user)
        profile.username = "listener"
        profile.display_name = "Listener"
        profile.save()
        # Keep the cached profile in sync, as in the tracks tests
        self.user.profile = profile

        self.track = Track.objects.create(
            title="First Track",
            user=self.user,
            audio_file="tracks/first.mp3",
            moderation_status="APPROVED",
        )
        self.other_track = Track.objects.create(
            title="Second Track",
            user=self.user,
            audio_file="tracks/second.mp3",
            moderation_status="APPROVED",
        )

        self.comment = Comment.objects.create(
            user=self.user, track=self.track, content="On the first track"
        )
        self.other_track_comment = Comment.objects.create(
            user=self.user,
            track=self.other_track,
            content="On the second track",
        )
        self.deleted_comment = Comment.objects.create(
            user=self.user,
            track=self.track,
            content="Gone but kept for its replies",
            deleted=True,
        )
        self.own_comment = Comment.objects.create(
            user=self.user, track=self.track, content="Original text"
        )

    def post_comment(self, data, ajax=True):
        # AJAX posts come back as JSON, plain posts redirect
        headers = (
            {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"} if ajax else {}
        )
        return self.client.post(
            reverse("comments:post_comment"), data, **headers
        )

    # A reply must stay on its parent's track, not jump to another one
    def test_cross_track_parent_is_rejected(self):
        self.client.force_login(self.user)
        count = Comment.objects.count()

        response = self.post_comment(
            {
                "content": "Wrong thread",
                "track": self.track.id,
                "parent": self.other_track_comment.id,
            }
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.json()["success"])
        self.assertIn("parent", response.json()["errors"])
        self.assertEqual(Comment.objects.count(), count)

    # Deleted comments keep their replies but cannot gain new ones
    def test_deleted_parent_is_rejected(self):
        self.client.force_login(self.user)
        count = Comment.objects.count()

        response = self.post_comment(
            {
                "content": "Reply to a deleted comment",
                "track": self.track.id,
                "parent": self.deleted_comment.id,
            }
        )

        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.json()["success"])
        self.assertIn("parent", response.json()["errors"])
        self.assertEqual(Comment.objects.count(), count)

    # The same rejection applies without JavaScript, just as a redirect
    def test_cross_track_parent_is_rejected_without_javascript(self):
        self.client.force_login(self.user)
        count = Comment.objects.count()

        response = self.post_comment(
            {
                "content": "Wrong thread",
                "track": self.track.id,
                "parent": self.other_track_comment.id,
            },
            ajax=False,
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(Comment.objects.count(), count)

    # A normal same-track reply still posts and lands in the right thread
    def test_same_track_reply_is_saved(self):
        self.client.force_login(self.user)

        response = self.post_comment(
            {
                "content": "A fair point",
                "track": self.track.id,
                "parent": self.comment.id,
            }
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["success"])
        reply = Comment.objects.get(content="A fair point")
        self.assertEqual(reply.parent, self.comment)
        self.assertEqual(reply.track, self.track)

    # Editing with no JavaScript must still save, then redirect back
    def test_non_ajax_edit_saves_the_change(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse(
                "comments:comment_edit",
                kwargs={"comment_id": self.own_comment.id},
            ),
            {"content": "Edited without JavaScript"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response.url,
            reverse("track_detail", kwargs={"slug": self.track.slug}),
        )
        self.own_comment.refresh_from_db()
        self.assertEqual(
            self.own_comment.content, "Edited without JavaScript"
        )

    # The AJAX edit response is unchanged: JSON with the new content
    def test_ajax_edit_still_returns_json(self):
        self.client.force_login(self.user)

        response = self.client.post(
            reverse(
                "comments:comment_edit",
                kwargs={"comment_id": self.own_comment.id},
            ),
            {"content": "Edited over AJAX"},
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["success"])
        self.assertEqual(response.json()["content"], "Edited over AJAX")
        self.own_comment.refresh_from_db()
        self.assertEqual(self.own_comment.content, "Edited over AJAX")

    # Stored as typed, but it must be shown escaped, never as live markup.
    # The edit script uses textContent for the same reason.
    def test_html_comment_is_rendered_as_inert_text(self):
        self.client.force_login(self.user)
        payload = '<script>alert("xss")</script>'

        response = self.post_comment(
            {"content": payload, "track": self.track.id}
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["success"])
        self.assertTrue(Comment.objects.filter(content=payload).exists())

        page = self.client.get(
            reverse("track_detail", kwargs={"slug": self.track.slug})
        )
        self.assertContains(
            page, "&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt;"
        )
        self.assertNotContains(page, payload)


# A Perspective failure should fail open, and the log must not carry the
# keyed URL that requests puts in exception messages.
class PerspectiveFailureLoggingTests(SimpleTestCase):
    def test_content_failure_fails_open_without_logging_key(self):
        form = CommentForm()
        form.cleaned_data = {"content": "Nice track"}
        error = RuntimeError(
            "request failed for https://commentanalyzer.googleapis.com/"
            "v1alpha1/comments:analyze?key=fake-perspective-key"
        )
        with mock.patch(
            "comments.forms.get_toxicity_score", side_effect=error
        ):
            with self.assertLogs("comments.forms", level="WARNING") as logs:
                result = form.clean_content()

        self.assertEqual(result, "Nice track")
        output = "\n".join(logs.output)
        self.assertIn("RuntimeError", output)
        self.assertNotIn("fake-perspective-key", output)
        self.assertNotIn("commentanalyzer.googleapis.com", output)
