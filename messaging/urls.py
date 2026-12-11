from django.urls import path

from . import views

app_name = "messaging"

urlpatterns = [
    path("", views.inbox, name="inbox"),
    path("<int:pk>/", views.thread, name="thread"),
    path(
        "<int:pk>/messages/<int:message_id>/report/",
        views.report_message,
        name="report_message",
    ),
    path(
        "new/<str:username>/",
        views.start_conversation,
        name="start_conversation",
    ),
    path(
        "block/<str:username>/",
        views.block_user,
        name="block_user",
    ),
    path(
        "unblock/<str:username>/",
        views.unblock_user,
        name="unblock_user",
    ),
]
