from django.urls import path

from . import views

app_name = "challenges"

# URL patterns for the challenges app
urlpatterns = [
    path("", views.current_challenge, name="current_challenge"),
    path("<int:pk>/", views.challenge_detail, name="challenge_detail"),
]
