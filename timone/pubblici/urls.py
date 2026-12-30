from django.urls import path

from . import views

app_name = "pubblici"

urlpatterns = [
    path("", views.elenco, name="elenco"),
    path("nuovo/", views.modifica, name="nuovo"),
    path("<int:pk>/", views.modifica, name="modifica"),
    path("<int:pk>/elimina/", views.elimina, name="elimina"),
    path("rover-e-scolte/", views.giovani, name="giovani"),
    path("rover-e-scolte/import/<int:pk>/", views.importazione, name="import"),
]
