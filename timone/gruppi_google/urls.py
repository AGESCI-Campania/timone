from django.urls import path

from . import views

app_name = "gruppi_google"

urlpatterns = [
    path("", views.elenco, name="elenco"),
    path("collegamento/", views.collegamento, name="collegamento"),
    path("modello/", views.modello, name="modello"),
    path("nuova/", views.crea, {"tipo": "nuova"}, name="nuova"),
    path("collega/", views.crea, {"tipo": "collega"}, name="collega"),
    path("nuova-temporanea/", views.crea, {"tipo": "temporanea"}, name="temporanea"),
    path("<int:pk>/", views.dettaglio, name="lista"),
    path("<int:pk>/modifica/", views.modifica, name="modifica"),
    path("<int:pk>/membri/", views.membri, name="membri"),
    path("<int:pk>/anteprima/", views.anteprima, name="anteprima"),
    path("<int:pk>/spegni/", views.spegni, name="spegni"),
    path("<int:pk>/aggiorna/", views.aggiorna, name="aggiorna"),
    path("<int:pk>/rimuovi/", views.rimuovi, name="rimuovi"),
    path("<int:pk>/escludi/", views.escludi, name="escludi"),
    path("<int:pk>/riammetti/", views.riammetti, name="riammetti"),
    path("<int:pk>/chiusura/", views.chiusura, name="chiusura"),
    path("<int:pk>/file/", views.carica_file, name="carica_file"),
    path("<int:pk>/file/<int:file>/", views.file_ragazzi, name="file"),
]
