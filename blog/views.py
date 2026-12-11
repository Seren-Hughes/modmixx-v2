from django.shortcuts import get_object_or_404, render

from .models import Post


def _published_posts():
    # The byline in the templates comes from the author's profile,
    # so join it here instead of querying once per card. Drafts
    # stay out of every public list, whoever is asking.
    return Post.objects.filter(status=Post.Status.PUBLISHED).select_related(
        "author", "author__profile"
    )


def post_list(request):
    """Published articles, newest first, optionally by category."""
    # An unknown ?category= shows the unfiltered feed rather than
    # a 404: a mistyped or stale category link should still land
    # the reader on the articles, just unfiltered, the same way
    # challenges treat an unknown ?sort=. current_category is
    # only ever a real category then, so the nav highlight and
    # the list below always agree on what is being shown.
    category = request.GET.get("category", "")
    posts = _published_posts()
    if category in Post.Category.values:
        posts = posts.filter(category=category)
    else:
        category = ""
    return render(
        request,
        "blog/post_list.html",
        {
            "posts": posts,
            "categories": Post.Category.choices,
            "current_category": category,
        },
    )


def post_detail(request, slug):
    """One article by slug. Drafts 404 for everyone but staff."""
    # Drafts answer 404, not a login redirect: the blog is public,
    # so an unpublished post should look exactly like one that
    # does not exist. Staff can still open it to preview, which
    # is what makes checking a draft before publishing possible
    # without flipping its status back and forth.
    posts = _published_posts()
    if request.user.is_staff:
        # Both statuses are previewable by staff; there are no
        # others, so the unfiltered queryset is the whole set.
        posts = Post.objects.all().select_related(
            "author", "author__profile"
        )
    post = get_object_or_404(posts, slug=slug)
    return render(request, "blog/post_detail.html", {"post": post})
