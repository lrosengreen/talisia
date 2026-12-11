from django.contrib import admin
from django.urls import include, path

from collection import views, visitor_photos

# An address that leads nowhere: see views.not_found.
handler404 = "collection.views.not_found"

# Everything a person works in lives under /collection/. Two addresses stay at
# the top level: the bare domain, and the short link printed in QR codes.
urlpatterns = [
    # A public page with a picture and nothing else. It does not lead on to the
    # collection, so a visitor to the bare domain is never shown the login screen.
    path("", views.front, name="front"),
    # On every printed label, so it must stay short and never change.
    # The address in QR codes. Anything is accepted after /p/, so that a code typed in
    # capitals, or scanned with a slash on the end, still finds its plant.
    path("p/<str:code>", views.plant_by_qr, name="plant_by_qr"),
    path("p/<str:code>/", views.plant_by_qr),
    path("p/<str:code>/photos/<uuid:pk>/<str:size>.jpg", views.public_photo, name="public_photo"),
    path("p/<str:code>/photos/add", visitor_photos.add, name="visitor_photo"),  # temporary
    path("collection/admin/", admin.site.urls),
    path("collection/", include("collection.urls")),
]
