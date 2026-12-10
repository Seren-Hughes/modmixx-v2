from django.urls import path

from . import views

app_name = "dashboard"

urlpatterns = [
    path("", views.overview, name="overview"),
    path(
        "moderation/",
        views.moderation_queue,
        name="moderation_queue",
    ),
    path(
        "moderation/<str:item_type>/<int:item_id>/action/",
        views.moderation_action,
        name="moderation_action",
    ),
]
