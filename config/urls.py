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
]
