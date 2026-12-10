from django import template

register = template.Library()


def _visible_image_url(image, moderation_status, is_owner):
    """Return the image URL only if the current viewer may see it.

    Approved images show for everyone. Pending images show only to their
    owner, so people can still see what they uploaded while it is reviewed.
    Rejected images stay hidden for everyone.
    """
    if not image:
        return ""
    if moderation_status == "APPROVED":
        return image.url
    if is_owner and moderation_status == "PENDING":
        return image.url
    return ""


def _is_owner(context, owner):
    # The profile view passes is_owner explicitly, other templates (such as
    # comments) only have the logged-in user to compare against.
    if context.get("is_owner"):
        return True
    user = context.get("user")
    return user is not None and owner is not None and user == owner


@register.simple_tag(takes_context=True)
def approved_profile_picture(context, profile):
    """Return a profile picture URL if the viewer may see that picture."""
    if profile is None:
        return ""
    return _visible_image_url(
        getattr(profile, "profile_picture", None),
        getattr(profile, "moderation_status", None),
        _is_owner(context, getattr(profile, "user", None)),
    )


@register.simple_tag(takes_context=True)
def approved_track_image(context, track):
    """Return a track image URL if the viewer may see that image."""
    if track is None:
        return ""
    return _visible_image_url(
        getattr(track, "track_image", None),
        getattr(track, "moderation_status", None),
        _is_owner(context, getattr(track, "user", None)),
    )
