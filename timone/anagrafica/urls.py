from django.urls import path

from . import views

app_name = "anagrafica"

urlpatterns = [
    path("", views.panoramica, name="panoramica"),
    path("capi/", views.capi, name="capi"),
    path("capi/<int:pk>/", views.capo, name="capo"),
    path("capi/<int:pk>/altro-codice/", views.segnala_doppione, name="segnala_doppione"),
    path("import/", views.import_elenco, name="import_elenco"),
    path("import/<int:pk>/", views.import_dettaglio, name="import"),
    path("import/<int:pk>/conferma/", views.import_conferma, name="import_conferma"),
    path("import/<int:pk>/annulla/", views.import_annulla, name="import_annulla"),
    path("doppioni/", views.doppioni_elenco, name="doppioni"),
    path("doppioni/<int:pk>/", views.doppione, name="doppione"),
    path("doppioni/<int:pk>/decidi/", views.doppione_decidi, name="doppione_decidi"),
    path("incarichi/", views.incarichi_quadro, name="incarichi"),
    path("incarichi/<int:pk>/", views.incarico, name="incarico"),
    path("incarichi/assegna/<int:tipo>/", views.incarico_assegna, name="incarico_assegna"),
    path("incarichi/tipi/", views.tipi, name="tipi"),
    path("incarichi/tipi/nuovo/", views.tipo, name="tipo_nuovo"),
    path("incarichi/tipi/<int:pk>/", views.tipo, name="tipo"),
    path("esterni/", views.esterni, name="esterni"),
    path("esterni/nuovo/", views.esterno, name="esterno_nuovo"),
    path("esterni/<int:pk>/", views.esterno, name="esterno"),
]
