from django.urls import path

from . import views

app_name = "piattaforme"
urlpatterns = [
    path("", views.quadro, name="quadro"),
    path("<slug:codice>/", views.dettaglio, name="dettaglio"),
]
