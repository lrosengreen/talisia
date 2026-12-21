from django.contrib import admin
from django.urls import include, path

from collection import views, visitor_photos

# An address that leads nowhere: see views.not_found.
handler404 = "collection.views.not_found"

# Everything a person works in lives under /collection/. Three addresses stay at the top
# level, for people without a login: the bare domain, the short link printed in QR codes,
# and the To do checklist, whose address is a secret shared with those who do the work.
# /collection/ itself shows someone not logged in the public index of the plants.
urlpatterns = [
    # A public page with a picture. It never redirects, so a visitor to the bare domain
    # is not shown the login screen unasked; a small "Log in" on it is the way in.
    path("", views.front, name="front"),
    # On every printed label, so it must stay short and never change.
    # The address in QR codes. Anything is accepted after /p/, so that a code typed in
    # capitals, or scanned with a slash on the end, still finds its plant.
    path("p/<str:code>", views.plant_by_qr, name="plant_by_qr"),
    path("p/<str:code>/", views.plant_by_qr),
    path("p/<str:code>/photos/<uuid:pk>/<str:size>.jpg", views.public_photo, name="public_photo"),
    path("p/<str:code>/photos/add", visitor_photos.add, name="visitor_photo"),  # temporary
    path("todo/<str:code>/", views.todo_shared, name="todo_shared"),
    path("collection/admin/", admin.site.urls),
    path("collection/", include("collection.urls")),
]
