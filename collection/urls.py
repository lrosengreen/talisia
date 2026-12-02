from django.urls import path

from . import views

urlpatterns = [
    path("", views.plant_list, name="plant_list"),
    path("plants/<uuid:pk>/", views.plant_detail, name="plant_detail"),
    path("p/<uuid:pk>", views.plant_by_qr, name="plant_by_qr"),
    path("value/", views.value_report, name="value_report"),
]
