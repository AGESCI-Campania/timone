from django.urls import path

from . import views

app_name = "eventi"

urlpatterns = [
    path("nuovo/", views.modifica, name="nuovo"),
    path("<int:pk>/modifica/", views.modifica, name="modifica"),
    path("carica/", views.carica, name="carica"),
    path("carica/modello/", views.modello, name="modello"),
    path("carica/<int:pk>/", views.anteprima, name="anteprima"),
    path("da-convalidare/", views.da_convalidare, name="da_convalidare"),
    path("<int:pk>/convalida/", views.convalida, name="convalida"),
    path("<int:pk>/unisci/", views.unisci, name="unisci"),
    path("deleghe/", views.deleghe, name="deleghe"),
    path("tipi/", views.tipi, name="tipi"),
    path("tipi/nuovo/", views.tipo, name="tipo_nuovo"),
    path("tipi/<int:pk>/", views.tipo, name="tipo"),
    path("impostazioni/", views.impostazioni_modulo, name="impostazioni"),
]
