from django.urls import path

from . import views_configurazione as configurazione
from . import views_gestione as views
from .views_mailpit import mailpit

app_name = "core"
urlpatterns = [
    path("versione/", views.versione, name="versione"),
    path("da-sapere/<slug:codice>/", views.ho_capito, name="ho_capito"),
    path("informativa/", views.informativa, name="informativa"),
    path("impostazioni/", views.impostazioni, name="impostazioni"),
    path("impostazioni/email/", configurazione.email, name="email"),
    path("impostazioni/email/mailpit/", mailpit, name="mailpit"),
    path("impostazioni/email/mailpit/<path:percorso>", mailpit),
    path("impostazioni/collegamenti/", configurazione.collegamenti, name="collegamenti"),
    path(
        "impostazioni/collegamenti/<slug:codice>/",
        configurazione.collegamento,
        name="collegamento",
    ),
    path("impostazioni/testi/", views.testi, name="testi"),
    path("impostazioni/testi/<slug:codice>/", views.testo, name="testo"),
    path("impostazioni/informativa/", views.informativa_modifica, name="informativa_modifica"),
    path("impostazioni/conservazione/", views.conservazione, name="conservazione"),
    path("impostazioni/aggiornamenti/", views.aggiornamenti, name="aggiornamenti"),
]
