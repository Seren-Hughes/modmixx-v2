from django.urls import path

from . import views

app_name = "messaging"

urlpatterns = [
    path("", views.inbox, name="inbox"),
    path("<int:pk>/", views.thread, name="thread"),
    path(
        "new/<str:username>/",
        views.start_conversation,
        name="start_conversation",
    ),
]
