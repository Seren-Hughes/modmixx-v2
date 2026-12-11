from datetime import timedelta

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from ..admin import PostAdmin
from ..models import Post


def format_date(value):
    # Matches the "j F Y" format used in the templates.
    return f"{value.day} {value.strftime('%B %Y')}"


class BlogTestCase(TestCase):
    def setUp(self):
        self.author = get_user_model().objects.create_user(
            "staff@example.com",
            password="test-password-123",
            is_staff=True,
        )
        # Set fields on the cached profile and save that instance:
        # logging in saves the user, and the profile signal then
        # re-saves the cached profile, which would undo a
        # query-only update.
        self.author.profile.username = "staffwriter"
        self.author.profile.display_name = "Staff Writer"
        self.author.profile.save()

        self.member = get_user_model().objects.create_user(
            "member@example.com", password="test-password-123"
        )
        self.list_url = reverse("blog:post_list")

    def make_post(self, title, **kwargs):
        kwargs.setdefault("body", "Some article body text.")
        kwargs.setdefault("category", Post.Category.NEWS)
        kwargs.setdefault("status", Post.Status.PUBLISHED)
        kwargs.setdefault("author", self.author)
        return Post.objects.create(title=title, **kwargs)

    def detail_url(self, post):
        return reverse(
            "blog:post_detail", kwargs={"slug": post.slug}
        )


class PostModelTests(BlogTestCase):
    def test_slug_generated_from_title(self):
        post = self.make_post("My First Article!")
        self.assertEqual(post.slug, "my-first-article")

    def test_duplicate_titles_get_distinct_slugs(self):
        # Two posts sharing a title is a normal editorial case, so
        # the second must get its own URL instead of failing.
        first = self.make_post("Studio tour")
        second = self.make_post("Studio tour")
        third = self.make_post("Studio tour")

        self.assertEqual(first.slug, "studio-tour")
        self.assertNotEqual(second.slug, first.slug)
        self.assertTrue(second.slug.startswith("studio-tour-"))
        self.assertEqual(
            len({first.slug, second.slug, third.slug}), 3
        )

    def test_slug_kept_when_title_changes(self):
        # The slug is part of the published URL: a later title
        # tidy-up must not move the article.
        post = self.make_post("Original headline")
        post.title = "Corrected headline"
        post.save()

        post.refresh_from_db()
        self.assertEqual(post.slug, "original-headline")

    def test_published_at_set_on_first_publish(self):
        post = self.make_post("Going live", status=Post.Status.DRAFT)
        self.assertIsNone(post.published_at)

        before = timezone.now()
        post.status = Post.Status.PUBLISHED
        post.save()
        post.refresh_from_db()

        self.assertIsNotNone(post.published_at)
        self.assertGreaterEqual(post.published_at, before)

    def test_explicit_published_at_preserved(self):
        when = timezone.now() - timedelta(days=3)
        post = self.make_post("Backdated", published_at=when)
        self.assertEqual(post.published_at, when)

    def test_republishing_keeps_first_published_at(self):
        # Unpublishing then publishing again returns the post to
        # its old place in the feed instead of the top of it.
        when = timezone.now() - timedelta(days=3)
        post = self.make_post("Briefly hidden", published_at=when)
        post.status = Post.Status.DRAFT
        post.save()
        post.status = Post.Status.PUBLISHED
        post.save()

        post.refresh_from_db()
        self.assertEqual(post.published_at, when)


class PostAdminTests(BlogTestCase):
    def test_post_registered_with_expected_admin(self):
        self.assertTrue(admin.site.is_registered(Post))
        post_admin = admin.site._registry[Post]
        self.assertIsInstance(post_admin, PostAdmin)
        self.assertEqual(
            post_admin.list_display,
            (
                "title",
                "category",
                "status",
                "is_sponsored",
                "published_at",
            ),
        )
        self.assertEqual(
            post_admin.list_filter,
            ("category", "status", "is_sponsored"),
        )
        self.assertIn("title", post_admin.search_fields)
        self.assertIn("body", post_admin.search_fields)
        self.assertEqual(
            post_admin.prepopulated_fields, {"slug": ("title",)}
        )
        self.assertEqual(
            post_admin.readonly_fields,
            ("created_at", "updated_at"),
        )


class PostListViewTests(BlogTestCase):
    def test_list_shows_published_newest_first_without_login(self):
        # The blog is public content, so the feed answers 200 to
        # an anonymous visitor and the nav links to it too.
        now = timezone.now()
        older = self.make_post(
            "Older article",
            published_at=now - timedelta(days=2),
        )
        newer = self.make_post(
            "Newer article",
            published_at=now - timedelta(days=1),
        )
        self.make_post(
            "Draft article", status=Post.Status.DRAFT
        )

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "blog/post_list.html")
        self.assertEqual(
            list(response.context["posts"]), [newer, older]
        )
        self.assertContains(response, "Newer article")
        self.assertContains(response, "Older article")
        self.assertContains(response, "Staff Writer")
        self.assertContains(
            response, format_date(newer.published_at)
        )
        self.assertContains(
            response, self.detail_url(newer)
        )
        self.assertNotContains(response, "Draft article")
        self.assertContains(response, 'href="/blog/"')

    def test_list_empty_state(self):
        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(list(response.context["posts"]), [])
        self.assertContains(response, "No articles yet")

    def test_category_filter_shows_only_that_category(self):
        review = self.make_post(
            "Review piece", category=Post.Category.REVIEW
        )
        self.make_post(
            "News piece", category=Post.Category.NEWS
        )

        response = self.client.get(
            self.list_url, {"category": "review"}
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            list(response.context["posts"]), [review]
        )
        self.assertEqual(
            response.context["current_category"], "review"
        )
        self.assertContains(response, "Review piece")
        self.assertNotContains(response, "News piece")
        # Every category gets a nav link, with its label shown.
        for value, label in Post.Category.choices:
            self.assertContains(
                response, f"?category={value}"
            )
            self.assertContains(response, label)

    def test_unknown_category_shows_unfiltered_feed(self):
        # A stale or mistyped category link should still land on
        # the articles, unfiltered, rather than a 404.
        post = self.make_post("Any article")

        response = self.client.get(
            self.list_url, {"category": "not-a-category"}
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            list(response.context["posts"]), [post]
        )
        self.assertEqual(response.context["current_category"], "")
        self.assertContains(response, "Any article")

    def test_sponsored_badge_only_when_flagged(self):
        self.make_post(
            "Paid piece", is_sponsored=True
        )
        self.make_post("Organic piece", is_sponsored=False)

        response = self.client.get(self.list_url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Paid piece")
        self.assertContains(response, "Sponsored")
        # The badge class is the warning styling, distinct from
        # the plain category badge next to it.
        self.assertContains(
            response, 'badge bg-warning text-dark'
        )


class PostDetailViewTests(BlogTestCase):
    def test_detail_shows_published_article_without_login(self):
        now = timezone.now() - timedelta(days=1)
        post = self.make_post(
            "Detail piece",
            category=Post.Category.TUTORIAL,
            body="First paragraph.\n\nSecond paragraph.",
            published_at=now,
        )

        response = self.client.get(self.detail_url(post))

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(
            response, "blog/post_detail.html"
        )
        self.assertEqual(response.context["post"], post)
        self.assertContains(response, "Detail piece")
        self.assertContains(response, "First paragraph.")
        self.assertContains(response, "Second paragraph.")
        self.assertContains(response, "Staff Writer")
        self.assertContains(response, format_date(now))
        self.assertContains(response, "Tutorial")
        self.assertNotContains(response, "Sponsored")

    def test_detail_body_markup_is_escaped(self):
        # Bodies are plain text rendered with linebreaks; markup
        # in one must show as text, not run as HTML.
        post = self.make_post(
            "Escape piece",
            body="<script>alert(1)</script>\n\nText after.",
        )

        response = self.client.get(self.detail_url(post))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(
            response, "<script>alert(1)</script>"
        )
        self.assertContains(
            response, "&lt;script&gt;alert(1)&lt;/script&gt;"
        )
        self.assertContains(response, "Text after.")

    def test_detail_draft_404_for_anonymous(self):
        post = self.make_post(
            "Hidden draft", status=Post.Status.DRAFT
        )

        response = self.client.get(self.detail_url(post))

        self.assertEqual(response.status_code, 404)

    def test_detail_draft_404_for_member(self):
        # A logged-in non-staff member gets the same 404 as an
        # anonymous visitor: the draft simply is not there.
        post = self.make_post(
            "Hidden draft", status=Post.Status.DRAFT
        )
        self.client.force_login(self.member)

        response = self.client.get(self.detail_url(post))

        self.assertEqual(response.status_code, 404)

    def test_detail_draft_preview_for_staff(self):
        # Staff preview drafts before publishing, so checking one
        # does not mean flipping its status back and forth.
        post = self.make_post(
            "Staff preview", status=Post.Status.DRAFT
        )
        self.client.force_login(self.author)

        response = self.client.get(self.detail_url(post))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Staff preview")
        self.assertContains(response, "Draft")

    def test_detail_sponsored_post_labelled(self):
        post = self.make_post(
            "Paid detail", is_sponsored=True
        )

        response = self.client.get(self.detail_url(post))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Sponsored post")
        self.assertContains(
            response, 'badge bg-warning text-dark'
        )

    def test_detail_unknown_slug_404(self):
        response = self.client.get("/blog/no-such-article/")
        self.assertEqual(response.status_code, 404)
