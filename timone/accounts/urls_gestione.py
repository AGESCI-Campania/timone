"""Pagine di Timone per accessi e profilo (namespace `accounts`)."""

from django.urls import path

from . import views_gestione, views_profilo

app_name = "accounts"
urlpatterns = [
    path("richiesta-accesso/", views_profilo.richiesta_accesso, name="richiesta_accesso"),
    path("profilo/", views_profilo.profilo, name="profilo"),
    path("profilo/collegamento/", views_profilo.collegamento, name="collegamento"),
    path("profilo/deleghe/", views_profilo.deleghe, name="deleghe"),
    path(
        "profilo/installazione/nascondi/",
        views_profilo.nascondi_installazione,
        name="nascondi_installazione",
    ),
    path("profilo/notifiche/", views_profilo.push_iscrivi, name="push_iscrivi"),
    path(
        "profilo/notifiche/<int:pk>/elimina/",
        views_profilo.push_elimina,
        name="push_elimina",
    ),
    path(
        "profilo/conferma-email/<str:gettone>/",
        views_profilo.conferma_email_avvisi,
        name="conferma_email_avvisi",
    ),
    path("accessi/", views_gestione.utenti, name="utenti"),
    path("accessi/utente/<int:pk>/", views_gestione.utente, name="utente"),
    path("accessi/utente/<int:pk>/foto/", views_profilo.foto, name="foto"),
    path("accessi/capi/", views_gestione.cerca_capo, name="cerca_capo"),
    path("accessi/capi/<int:pk>/ruolo/", views_gestione.assegna_ruolo, name="assegna_ruolo"),
    path("accessi/richieste/", views_gestione.pagina_richieste, name="richieste"),
    path("accessi/impersona/", views_gestione.impersona, name="impersona"),
    path("accessi/impersona/fine/", views_gestione.fine_impersona, name="fine_impersona"),
]
