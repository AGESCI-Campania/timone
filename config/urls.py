"""URL di Timone. Ogni modulo avrà il proprio prefisso (D-02)."""

from allauth.account.decorators import secure_admin_login
from django.contrib import admin
from django.urls import include, path

from timone.core import views

# Pagine d'errore statiche, senza database
handler403 = "timone.core.errori.accesso_negato"
handler404 = "timone.core.errori.pagina_non_trovata"
handler500 = "timone.core.errori.errore_interno"
handler429 = "timone.core.errori.troppi_tentativi"  # usato da allauth

# Il form di accesso dell'admin non chiede il secondo fattore: si passa sempre da allauth
admin.site.login = secure_admin_login(admin.site.login)  # type: ignore[method-assign]
admin.site.site_header = admin.site.site_title = "Timone"

urlpatterns = [
    path("", views.home, name="home"),
    path("healthz/", views.healthz, name="healthz"),
    path("favicon.ico", views.favicon, name="favicon"),
    path("manifest.webmanifest", views.manifest, name="manifest"),
    path("sw.js", views.service_worker, name="service_worker"),
    path("senza-rete/", views.senza_rete, name="senza_rete"),
    path("django-admin/", admin.site.urls),
    path("", include("timone.accounts.urls")),
    path("", include("timone.core.urls")),
    path("struttura/", include("timone.organizzazione.urls")),
    path("anagrafica/", include("timone.anagrafica.urls")),
    path("centri-di-costo/", include("timone.centri.urls")),
    path("eventi/", include("timone.eventi.urls")),
    path("bilanci/", include("timone.bilanci.urls")),
    path("note-spese/", include("timone.note_spese.urls")),
    path("pubblici/", include("timone.pubblici.urls")),
    path("newsletter/", include("timone.newsletter.urls")),
    path("mailing-list/", include("timone.gruppi_google.urls")),
    path("account/", include("timone.gestione_account.urls")),
    path("piattaforme/", include("timone.piattaforme.urls")),
]
