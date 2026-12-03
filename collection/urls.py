from django.urls import path

from . import views

# Served under /collection/ (see config/urls.py).
urlpatterns = [
    path("", views.plant_list, name="plant_list"),
    path("plants/<uuid:pk>/", views.plant_detail, name="plant_detail"),
    path("value/", views.value_report, name="value_report"),
]
