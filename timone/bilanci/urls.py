from django.urls import path

from . import views

app_name = "bilanci"

urlpatterns = [
    path("", views.elenco, name="elenco"),
    path("fondo-gestione/", views.fondi, name="fondi"),
    path("statistiche/", views.statistiche, name="statistiche"),
    path("<int:pk>/", views.evento, name="evento"),
    path("<int:pk>/delega/", views.delega, name="delega"),
    path("<int:pk>/delega/<int:delega_pk>/revoca/", views.revoca, name="revoca"),
    path("<int:pk>/dichiarazione/", views.dichiarazione, name="dichiarazione"),
    path("<int:pk>/documenti/<int:documento_pk>/", views.documento, name="documento"),
    path("<int:pk>/statistiche/", views.statistiche_evento, name="statistiche_evento"),
    path("<int:pk>/statistiche/pdf/", views.statistiche_pdf, name="statistiche_pdf"),
    path("<int:pk>/<slug:fase>/", views.fase, name="fase"),
    path("<int:pk>/<slug:fase>/compilatore/", views.compilatore, name="compilatore"),
    path("<int:pk>/<slug:fase>/riapri/", views.riapri, name="riapri"),
    path("<int:pk>/<slug:fase>/righe/", views.riga, name="riga_nuova"),
    path("<int:pk>/<slug:fase>/righe/<int:riga_pk>/", views.riga, name="riga"),
    path("<int:pk>/<slug:fase>/righe/<int:riga_pk>/togli/", views.togli_riga, name="togli_riga"),
    path("<int:pk>/<slug:fase>/entrate/", views.entrate, name="entrate"),
    path("<int:pk>/<slug:fase>/dati/", views.dati_evento, name="dati_evento"),
    path("<int:pk>/<slug:fase>/invia/", views.invia, name="invia"),
    path("<int:pk>/<slug:fase>/anteprima/", views.anteprima, name="anteprima"),
]
