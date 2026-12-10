from django.urls import path

from . import views

# URL patterns for the tracks app
urlpatterns = [
    path("", views.track_feed, name="track_feed"),  # Main track feed
    path("upload/", views.track_upload, name="track_upload"),
    # API endpoints - must come before slug patterns
    path(
        "feed-api/", views.track_feed_api, name="track_feed_api"
    ),  # API endpoint for track feed
    path(
        "api/<slug:slug>/audio/", views.track_audio_api, name="track_audio_api"
    ),
    path(
        "api/<slug:slug>/audio-stream/",
        views.track_audio_stream,
        name="track_audio_stream",
    ),
    # Slug patterns - must come last
    path("<slug:slug>/like/", views.track_like, name="track_like"),
    path("<slug:slug>/report/", views.track_report, name="track_report"),
    path("<slug:slug>/edit/", views.track_edit, name="track_edit"),
    path("<slug:slug>/delete/", views.track_delete, name="track_delete"),
    path("<slug:slug>/", views.track_detail, name="track_detail"),
]
