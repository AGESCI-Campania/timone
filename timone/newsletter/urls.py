from django.urls import path

from . import views

app_name = "newsletter"

urlpatterns = [
    path("", views.panoramica, name="panoramica"),
    # Impostazioni: solo l'amministratore
    path("app/", views.elenco_app, name="elenco_app"),
    path("app/nuova/", views.configura, name="nuova"),
    path("app/<int:pk>/configura/", views.configura, name="configura"),
    path("app/<int:pk>/prova/", views.prova, name="prova"),
    path("app/<int:pk>/attiva/", views.attiva, name="attiva"),
    # Iscritti: segreteria
    path("app/<int:pk>/", views.dettaglio, name="app"),
    path("app/<int:pk>/aggiorna/", views.aggiorna, name="aggiorna"),
    path("app/<int:pk>/procedi/", views.procedi, name="procedi"),
    path("app/<int:pk>/allineamento/", views.allineamento, name="allineamento"),
    path("app/<int:pk>/scelte/", views.scelte, name="scelte"),
    # Pubblici pubblicati e statistiche: anche la redazione
    path("segmenti/", views.segmenti, name="segmenti"),
    path("segmenti/pubblica/", views.pubblica, name="pubblica"),
    path("segmenti/<int:pk>/ritira/", views.ritira, name="ritira"),
    path("statistiche/", views.statistiche_invii, name="statistiche"),
    path("statistiche/<int:pk>/", views.invio, name="invio"),
    # Per persona: segreteria
    path("statistiche/persone/", views.persone, name="persone"),
    path("statistiche/persone/<int:pk>/", views.persona, name="persona"),
    # Avvisi di disiscrizione da OneSignal
    path("eventi/<uuid:app_id>/", views.eventi, name="eventi"),
]
