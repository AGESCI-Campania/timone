from django.urls import path

from . import views

app_name = "organizzazione"

urlpatterns = [
    path("zone/", views.zone, name="zone"),
    path("zone/<int:pk>/", views.zona, name="zona"),
    path("zone/<int:pk>/nomi/", views.aggiungi_nome, name="aggiungi_nome"),
    path("zone/<int:pk>/unisci/", views.unisci, name="unisci"),
    path("nomi/<int:pk>/togli/", views.togli_nome, name="togli_nome"),
    path("gruppi/", views.gruppi, name="gruppi"),
    path("gruppi/<int:pk>/", views.gruppo, name="gruppo"),
]
