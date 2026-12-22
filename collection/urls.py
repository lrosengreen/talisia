from django.urls import path

from . import first_inventory, spring_cleaning, views

# Served under /collection/ (see config/urls.py).
urlpatterns = [
    path("", views.plant_list, name="plant_list"),
    path("login/", views.log_in, name="log_in"),
    path("plants/<uuid:pk>/", views.plant_detail, name="plant_detail"),
    path("value/", views.value_report, name="value_report"),
    path("plants/<uuid:pk>/edit/", views.edit_plant, name="edit_plant"),
    path("plants/<uuid:pk>/check/", views.plant_check, name="plant_check"),
    path("plants/<uuid:pk>/relabel/", views.plant_relabel, name="plant_relabel"),
    path("todo/", views.todo_list, name="todo_list"),
    path("todo/checklist/", views.todo_checklist, name="todo_checklist"),
    path("plants/<uuid:pk>/transfer/", views.transfer_plant, name="transfer_plant"),
    path("plants/<uuid:pk>/move/", views.move_plant, name="move_plant"),
    path("plants/<uuid:pk>/remove/", views.remove_plant, name="remove_plant"),
    path("plants/<uuid:pk>/delete/", views.delete_plant, name="delete_plant"),
    path("add/", views.add_plant, name="add_plant"),
    path("add/names/", views.name_suggestions, name="name_suggestions"),
    path("add/label/", views.read_label, name="read_label"),
    path("plants/<uuid:pk>/propagate/", views.add_to_accession, name="add_to_accession"),
    path("plants/<uuid:pk>/photos/", views.add_photos, name="add_photos"),
    path("photos/<uuid:pk>/", views.photo, name="photo"),
    path("photos/<uuid:pk>/delete/", views.delete_photo, name="delete_photo"),
    path("photos/<uuid:pk>/<str:size>.jpg", views.photo_file, name="photo_file"),
    path("check/", views.check, name="check"),
    path("check/locations/", views.add_location, name="add_location"),
    path("check/first/", first_inventory.page, name="first_inventory"),  # temporary
    path("labels/", views.labels, name="labels"),
    path("cards/", views.cards, name="cards"),
    path("cards/print/", views.cards_print, name="cards_print"),
    path("cards/print/<uuid:pk>/", views.cards_print, name="card_print"),
    path("conservation/", views.conservation_page, name="conservation"),
    path("utilities/", views.utilities, name="utilities"),
    path("utilities/spring-cleaning/", spring_cleaning.page, name="spring_cleaning"),
    path("utilities/spring-cleaning/one-plant/", spring_cleaning.one_plant, name="one_plant"),
    path("utilities/spring-cleaning/delete/", spring_cleaning.delete_unused, name="delete_unused"),
]
