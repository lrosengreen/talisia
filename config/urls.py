from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

from collection import views

# Everything a person works in lives under /collection/. Two addresses stay at
# the top level: the bare domain, and the short link printed in QR codes.
urlpatterns = [
    # Sends visitors on to the plant list for now. A temporary redirect, so the
    # front page can become something else later without browsers remembering.
    path("", RedirectView.as_view(pattern_name="plant_list")),
    # On every printed label, so it must stay short and never change.
    path("p/<uuid:pk>", views.plant_by_qr, name="plant_by_qr"),
    path("collection/admin/", admin.site.urls),
    path("collection/", include("collection.urls")),
]
