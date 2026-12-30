from django.urls import path

from . import views

app_name = "note_spese"

urlpatterns = [
    path("", views.panoramica, name="panoramica"),
    path("nuova/", views.nuova, name="nuova"),
    path("nuova-per-altri/", views.nuova_per_altri, name="nuova_per_altri"),
    path("beneficiario-esterno/", views.nuovo_esterno, name="nuovo_esterno"),
    path("il-mio-iban/", views.profilo, name="profilo"),
    path("da-lavorare/", views.lavoro, name="lavoro"),
    path("elenco/", views.elenco, name="elenco"),
    path("eventi/", views.eventi, name="eventi"),
    path("eventi/nuovo/", views.nuovo_evento, name="nuovo_evento"),
    path("eventi/<int:pk>/", views.evento, name="evento"),
    path("chiusura/", views.chiusura, name="chiusura"),
    path("impostazioni/", views.impostazioni, name="impostazioni"),
    path("impostazioni/categorie/nuova/", views.categoria, name="nuova_categoria"),
    path("impostazioni/categorie/<int:pk>/", views.categoria, name="categoria"),
    path("impostazioni/tariffe/nuova/", views.tariffa, name="nuova_tariffa"),
    path("impostazioni/tariffe/<int:pk>/", views.tariffa, name="tariffa"),
    path("cerca/estero/", views.cerca_estero, name="cerca_estero"),
    path("cerca/<slug:tipo>/", views.cerca, name="cerca"),
    path("<int:pk>/", views.dettaglio, name="dettaglio"),
    path("<int:pk>/testata/", views.testata, name="testata"),
    path("<int:pk>/iban/", views.iban_nota, name="iban"),
    path("<int:pk>/pdf/", views.pdf_nota, name="pdf"),
    path("<int:pk>/azione/<slug:nome>/", views.azione, name="azione"),
    path("<int:pk>/spese/nuova/", views.scegli_categoria, name="scegli_categoria"),
    path("<int:pk>/spese/nuova/<int:categoria>/", views.riga, name="nuova_riga"),
    path("<int:pk>/spese/<int:riga_pk>/", views.riga, name="riga"),
    path("<int:pk>/spese/<int:riga_pk>/ritorno/", views.ritorno, name="ritorno"),
    path("<int:pk>/spese/<int:riga_pk>/elimina/", views.elimina_riga, name="elimina_riga"),
    path("<int:pk>/spese/<int:riga_pk>/correggi/", views.correggi, name="correggi"),
    path("<int:pk>/giustificativi/nuovo/", views.carica, name="carica"),
    path("<int:pk>/giustificativi/<int:allegato>/", views.allegato, name="allegato"),
    path(
        "<int:pk>/giustificativi/<int:allegato>/elimina/",
        views.elimina_allegato,
        name="elimina_allegato",
    ),
]
