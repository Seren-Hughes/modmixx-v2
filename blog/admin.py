from django.contrib import admin

from .models import Post


# Register your models here.
@admin.register(Post)
class PostAdmin(admin.ModelAdmin):
    """
    Admin interface for Post.

    Staff write and publish articles here; there is no public
    writing UI, so this is the only place posts are authored.
    """

    list_display = (
        "title",
        "category",
        "status",
        "is_sponsored",
        "published_at",
    )
    list_filter = ("category", "status", "is_sponsored")
    search_fields = ("title", "body")
    prepopulated_fields = {"slug": ("title",)}
    readonly_fields = ("created_at", "updated_at")
