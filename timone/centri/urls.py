from django.urls import path

from . import views

app_name = "centri"

urlpatterns = [
    path("", views.panoramica, name="panoramica"),
    path("nuovo/", views.modifica, name="nuovo"),
    path("importa/", views.importa, name="importa"),
    path("importa/modello.xlsx", views.scarica_modello, name="modello"),
    path("<int:pk>/", views.dettaglio, name="dettaglio"),
    path("<int:pk>/modifica/", views.modifica, name="modifica"),
    path("<int:pk>/budget/", views.budget, name="budget"),
    path("<int:pk>/incaricati/", views.incaricati, name="incaricati"),
    path("<int:pk>/incaricati/<int:ruolo>/togli/", views.togli_incaricato, name="togli_incaricato"),
]
