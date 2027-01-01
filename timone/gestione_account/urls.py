from django.urls import path

from . import views

app_name = "gestione_account"
urlpatterns = [
    path("", views.elenco, name="elenco"),
    path("entra/", views.entra, name="entra"),
    path("ritorno/", views.ritorno, name="ritorno"),
    path("<int:pk>/", views.scheda, name="scheda"),
    path("<int:pk>/ruoli/<slug:codice>/", views.ruoli, name="ruoli"),
]
