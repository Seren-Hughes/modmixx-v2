from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.text import slugify


class Post(models.Model):
    """
    A news or blog article, authored by staff in the admin.

    Fields:
        title: The headline shown on the feed and the article page.
        slug: Unique URL slug, generated from the title on save
            when blank. See save() for why it is left alone after
            that.
        category: One of the editorial sections in Category. A
            post sits in exactly one section; sponsorship is a
            separate flag below, not a section of its own, so a
            sponsored review still reads as a review.
        body: Plain text paragraphs. Rendered with linebreaks and
            autoescaped, never marked safe: there is no markup
            pipeline to sanitise, so HTML in a post stays text.
        author: The staff account the post is bylined to.
        is_sponsored: Paid-for posts carry this so the templates
            can label them Sponsored wherever they appear.
        status: Draft posts exist in the admin but stay off the
            public feed and return 404 publicly; see views.
        published_at: When the post first went live. Set on save
            when a post is first published without one, so the
            feed order does not move on later edits.
    """

    class Category(models.TextChoices):
        NEWS = "news", "News"
        HOW_TO = "how-to", "How-to"
        TUTORIAL = "tutorial", "Tutorial"
        FREEWARE = "freeware", "Freeware"
        HARDWARE = "hardware", "Hardware"
        REVIEW = "review", "Review"
        INTERVIEW = "interview", "Interview"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PUBLISHED = "published", "Published"

    title = models.CharField(max_length=200)
    # Blank so save() can fill it; the admin prepopulates it from
    # the title, which save() then treats as already set.
    slug = models.SlugField(unique=True, blank=True)
    category = models.CharField(
        max_length=20,
        choices=Category.choices,
        default=Category.NEWS,
    )
    body = models.TextField()
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="blog_posts",
    )
    is_sponsored = models.BooleanField(default=False)
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.DRAFT,
    )
    published_at = models.DateTimeField(blank=True, null=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        # Newest published first; created_at breaks ties for posts
        # published in the same moment and keeps drafts (which have
        # no published_at) in a stable order in the admin list too.
        ordering = ["-published_at", "-created_at"]

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        # Only fill a blank slug. Once a post has a slug it is part
        # of its URL, so fixing a typo in the title afterwards must
        # not silently move the article and break links to it.
        # Duplicate titles are normal (two "Studio tour" posts),
        # so a taken slug gets a numeric suffix, counted from 1
        # like Track slugs, instead of failing the save outright.
        if not self.slug:
            base_slug = slugify(self.title) or "post"
            slug = base_slug
            counter = 1
            while (
                Post.objects.filter(slug=slug)
                .exclude(pk=self.pk)
                .exists()
            ):
                slug = f"{base_slug}-{counter}"
                counter += 1
            self.slug = slug
        # Stamp the first publish only. Unpublishing and publishing
        # again keeps the original date, so the post returns to its
        # place in the feed instead of jumping to the top.
        if self.status == self.Status.PUBLISHED and not self.published_at:
            self.published_at = timezone.now()
        super().save(*args, **kwargs)
