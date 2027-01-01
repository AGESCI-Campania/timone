"""Pagine della newsletter e indirizzo per gli avvisi di OneSignal."""

import json
import logging
import uuid
from collections.abc import Callable
from typing import Any

from django.contrib import messages
from django.core.exceptions import RequestDataTooBig, ValidationError
from django.core.paginator import Paginator
from django.db.models import Count
from django.http import HttpRequest, HttpResponse
from django.http.request import UnreadablePostError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.crypto import constant_time_compare
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST, require_safe

from timone.accounts.permessi import e_amministratore, e_segreteria, richiede
from timone.anagrafica.models import visibili as capi_visibili
from timone.core.configurazione import segreto_onesignal
from timone.pubblici.models import Destinatari
from timone.pubblici.services import gestisce_pubblici, numero_visibile
from timone.pubblici.services import visibili as pubblici_visibili

from . import services, statistiche
from .client import ErroreOneSignal
from .forms import AppForm
from .iscritti import escludi_identificativo
from .models import Allineamento, AppOneSignal, Escluso, Iscritto, Segmento

log = logging.getLogger("timone.newsletter")

ERRORI = (ValidationError, ErroreOneSignal)
PER_PAGINA = 50
INVII_MOSTRATI = 200
RIGHE_MOSTRATE = 200


def _testo(errore: Exception) -> str:
    return " ".join(errore.messages) if isinstance(errore, ValidationError) else str(errore)


def _app(request: HttpRequest, pk: int) -> AppOneSignal:
    return get_object_or_404(services.visibili(request.user), pk=pk)


def _numero(request: HttpRequest, nome: str) -> int:
    valore = request.POST.get(nome, "")
    return int(valore) if valore.isdecimal() and len(valore) < 19 else 0


def _riquadro(
    valore: object, etichetta: str, url: str, icona: str, tono: str = ""
) -> dict[str, object]:
    return {"valore": valore, "etichetta": etichetta, "url": url, "icona": icona, "tono": tono}


def _numeri(apps: list[AppOneSignal], utente: Any) -> list[dict[str, object]]:
    """I riquadri in cima. Capi e Rover e Scolte restano separati: un totale unico farebbe
    ricavare per differenza il numero di minorenni che non si mostra perché troppo piccolo."""
    iscritti = dict(
        Iscritto.objects.filter(app__in=apps, stato=Iscritto.Stato.PRESENTE)
        .order_by()
        .values_list("app__destinatari")
        .annotate(n=Count("pk"))
    )
    numeri = []
    for destinatari, uno, tanti in (
        (Destinatari.CAPI, "Capo iscritto", "Capi iscritti"),
        (Destinatari.RS, "Iscritto fra Rover e Scolte", "Iscritti fra Rover e Scolte"),
    ):
        if any(app.destinatari == destinatari for app in apps):
            n = iscritti.get(destinatari, 0)
            mostrato = numero_visibile(utente, n, minori=destinatari == Destinatari.RS)
            # Il singolare accanto a «meno di 5» direbbe che è uno solo
            etichetta = uno if str(mostrato) == "1" else tanti
            numeri.append(_riquadro(mostrato, etichetta, "", "people"))
    pubblicati = Segmento.objects.filter(app__in=apps, stato=Segmento.Stato.PUBBLICATO).count()
    numeri.append(
        _riquadro(
            pubblicati,
            "Segmento pubblicato" if pubblicati == 1 else "Segmenti pubblicati",
            reverse("newsletter:segmenti"),
            "tags",
        )
    )
    # Le stesse condizioni delle etichette «Da controllare» e «Aspetta la conferma»
    fermi = [a for a in apps if a.attiva and a.da_confermare and not a.confermato]
    controllare = [a for a in apps if a.attiva and (a in fermi or a.problema)]
    segreteria = e_segreteria(utente)
    url = ""
    if segreteria and len(controllare) == 1:
        url = reverse("newsletter:app", args=[controllare[0].pk])
    numeri.append(
        _riquadro(
            len(controllare),
            "App da controllare",
            url,
            "exclamation-triangle",
            "urgente" if segreteria and fermi else "",
        )
    )
    return numeri


@richiede(gestisce_pubblici)
@require_safe
@never_cache
def panoramica(request: HttpRequest) -> HttpResponse:
    apps = list(services.visibili(request.user))
    righe = [{"app": app, "numeri": services.numeri(app, request.user)} for app in apps]
    return render(
        request,
        "newsletter/panoramica.html",
        {
            "righe": righe,
            "numeri": _numeri(apps, request.user) if apps else [],
            "segreteria": e_segreteria(request.user),
            "amministratore": e_amministratore(request.user),
        },
    )


# --- App: solo l'amministratore ----------------------------------------------------------


@richiede(e_amministratore)
@require_safe
@never_cache
def elenco_app(request: HttpRequest) -> HttpResponse:
    return render(
        request,
        "newsletter/elenco_app.html",
        {"apps": AppOneSignal.objects.all(), "avvisi_configurati": bool(segreto_onesignal())},
    )


@richiede(e_amministratore)
@never_cache
def configura(request: HttpRequest, pk: int | None = None) -> HttpResponse:
    app = get_object_or_404(AppOneSignal, pk=pk) if pk else AppOneSignal()
    form = AppForm(request.POST or None, instance=app)
    if request.method == "POST" and form.is_valid():
        try:
            services.salva_app(
                form.save(commit=False), chiave=form.cleaned_data["chiave"], utente=request.user
            )
            messages.success(request, "App salvata. Prova il collegamento.")
            return redirect("newsletter:elenco_app")
        except ValidationError as errore:
            form.add_error(None, _testo(errore))
    return render(request, "newsletter/configura.html", {"form": form, "nuova": pk is None})


@richiede(e_amministratore)
@require_POST
def prova(request: HttpRequest, pk: int) -> HttpResponse:
    app = get_object_or_404(AppOneSignal, pk=pk)
    try:
        services.prova(app, utente=request.user)
        messages.success(request, f"Il collegamento con «{app.nome}» funziona.")
    except ErroreOneSignal as errore:
        messages.error(request, _testo(errore))
    return redirect("newsletter:elenco_app")


@richiede(e_amministratore)
@require_POST
def attiva(request: HttpRequest, pk: int) -> HttpResponse:
    accendi = request.POST.get("attiva") == "1"
    services.imposta_attiva(get_object_or_404(AppOneSignal, pk=pk), accendi, utente=request.user)
    messages.success(
        request,
        "App riattivata."
        if accendi
        else "App sospesa: Timone non la aggiorna più. Su OneSignal resta tutto com'è.",
    )
    return redirect("newsletter:elenco_app")


# --- Iscritti: segreteria --------------------------------------------------------------------


@richiede(e_segreteria)
@require_safe
@never_cache
def dettaglio(request: HttpRequest, pk: int) -> HttpResponse:
    app = _app(request, pk)
    return render(
        request,
        "newsletter/app.html",
        {
            "app": app,
            "numeri": services.numeri(app, request.user),
            "allineamento": services.allineamento_aperto(app),
            "da_scegliere": app.iscritti.filter(da_scegliere=True).count(),
            "da_togliere": app.rimozioni.filter(fatta_il__isnull=True).count(),
        },
    )


def _azione(esegui: Callable[..., None], fatto: str) -> Callable[..., HttpResponse]:
    @richiede(e_segreteria)
    @require_POST
    def view(request: HttpRequest, pk: int) -> HttpResponse:
        try:
            esegui(_app(request, pk), utente=request.user)
            messages.success(request, fatto)
        except ERRORI as errore:
            messages.error(request, _testo(errore))
        return redirect("newsletter:app", pk=pk)

    return view


aggiorna = _azione(services.aggiorna_adesso, "L'aggiornamento parte entro qualche minuto.")
procedi = _azione(services.procedi, "Confermato: l'aggiornamento riparte entro qualche minuto.")


@richiede(e_segreteria)
@never_cache
def allineamento(request: HttpRequest, pk: int) -> HttpResponse:
    app = _app(request, pk)
    if request.method == "POST":
        try:
            if "conferma" in request.POST:
                services.conferma_allineamento(
                    app,
                    _numero(request, "allineamento"),
                    etichette=request.POST.getlist("etichetta"),
                    sposta="sposta" in request.POST,
                    utente=request.user,
                )
                messages.success(
                    request, "Confermato. Gli iscritti si aggiornano entro qualche minuto."
                )
                return redirect("newsletter:app", pk=pk)
            if "annulla" in request.POST:
                services.annulla_allineamento(app, utente=request.user)
                messages.success(request, "Annullato: su OneSignal non è cambiato niente.")
                return redirect("newsletter:app", pk=pk)
            services.chiedi_allineamento(app, utente=request.user)
            messages.success(request, "Timone legge gli iscritti entro qualche minuto.")
        except ERRORI as errore:
            messages.error(request, _testo(errore))
        return redirect("newsletter:allineamento", pk=pk)
    aperto = services.allineamento_aperto(app)
    righe = aperto.righe if aperto else []
    return render(
        request,
        "newsletter/allineamento.html",
        {
            "app": app,
            "aperto": aperto,
            "pronto": aperto is not None and aperto.stato == Allineamento.Stato.PRONTO,
            "spostare": [r for r in righe if r["tipo"] == "spostare"],
            "sconosciuti": [r for r in righe if r["tipo"] == "sconosciuti"][:RIGHE_MOSTRATE],
            "mostrate": RIGHE_MOSTRATE,
            "etichette": sorted(aperto.etichette.items()) if aperto else [],
        },
    )


@richiede(e_segreteria)
@never_cache
def scelte(request: HttpRequest, pk: int) -> HttpResponse:
    app = _app(request, pk)
    if request.method == "POST":
        try:
            services.scegli(
                app, _numero(request, "iscritto"), _numero(request, "persona"), utente=request.user
            )
            messages.success(request, "Scelta salvata.")
        except ERRORI as errore:
            messages.error(request, _testo(errore))
        return redirect("newsletter:scelte", pk=pk)
    righe = services.da_scegliere(app, utente=request.user)
    return render(request, "newsletter/scelte.html", {"app": app, "righe": righe})


# --- Pubblici pubblicati ------------------------------------------------------------------------


@richiede(gestisce_pubblici)
@require_safe
@never_cache
def segmenti(request: HttpRequest) -> HttpResponse:
    return render(
        request,
        "newsletter/segmenti.html",
        {
            "righe": services.righe_segmenti(request.user),
            "amministratore": e_amministratore(request.user),
        },
    )


@richiede(gestisce_pubblici)
@require_POST
def pubblica(request: HttpRequest) -> HttpResponse:
    pubblico = get_object_or_404(pubblici_visibili(request.user), pk=_numero(request, "pubblico"))
    try:
        services.pubblica(pubblico, _app(request, _numero(request, "app")), utente=request.user)
        messages.success(request, "Il segmento arriva su OneSignal entro qualche minuto.")
    except ERRORI as errore:
        messages.error(request, _testo(errore))
    return redirect("newsletter:segmenti")


@richiede(gestisce_pubblici)
@require_POST
def ritira(request: HttpRequest, pk: int) -> HttpResponse:
    services.ritira(get_object_or_404(Segmento, pk=pk), utente=request.user)
    messages.success(request, "Il segmento sparisce da OneSignal entro qualche minuto.")
    return redirect("newsletter:segmenti")


# --- Statistiche ---------------------------------------------------------------------------------


@richiede(gestisce_pubblici)
@require_safe
@never_cache
def statistiche_invii(request: HttpRequest) -> HttpResponse:
    apps = services.visibili(request.user)
    scelta = request.GET.get("app", "")
    app = apps.filter(pk=scelta).first() if scelta.isdecimal() and len(scelta) < 19 else None
    app = app or apps.first()
    invii = statistiche.visibili(request.user).filter(app=app)[:INVII_MOSTRATI]
    return render(
        request,
        "newsletter/statistiche.html",
        {
            "apps": apps,
            "app": app,
            "dati": statistiche.riassunto(invii, request.user),
            "avvertenza": statistiche.AVVERTENZA,
            "segreteria": e_segreteria(request.user),
        },
    )


@richiede(gestisce_pubblici)
@require_safe
@never_cache
def invio(request: HttpRequest, pk: int) -> HttpResponse:
    voce = get_object_or_404(statistiche.visibili(request.user), pk=pk)
    esiti = statistiche.esiti_visibili(request.user).filter(invio=voce)
    esiti = esiti.order_by("capo__cognome", "capo__nome")
    return render(
        request,
        "newsletter/invio.html",
        {
            "riga": statistiche.riga(voce, request.user),
            "invio": voce,
            "totali": statistiche.totali_visibili(voce, request.user),
            "avvertenza": statistiche.AVVERTENZA,
            "per_persona": e_segreteria(request.user) and not voce.app.minori,
            "pagina": Paginator(esiti, PER_PAGINA).get_page(request.GET.get("pagina")),
        },
    )


@richiede(e_segreteria)
@require_safe
@never_cache
def persone(request: HttpRequest) -> HttpResponse:
    cerca = request.GET.get("cerca", "").strip()
    trovati = capi_visibili(request.user).cerca(cerca)[:PER_PAGINA] if cerca else []
    return render(request, "newsletter/persone.html", {"cerca": cerca, "trovati": trovati})


@richiede(e_segreteria)
@require_safe
@never_cache
def persona(request: HttpRequest, pk: int) -> HttpResponse:
    capo = get_object_or_404(capi_visibili(request.user), pk=pk)
    esiti = (
        statistiche.esiti_visibili(request.user).filter(capo=capo).order_by("-invio__inviato_il")
    )
    return render(
        request,
        "newsletter/persona.html",
        {
            "capo": capo,
            "avvertenza": statistiche.AVVERTENZA,
            "pagina": Paginator(esiti, PER_PAGINA).get_page(request.GET.get("pagina")),
        },
    )


# --- Avvisi di OneSignal (D-76) ---------------------------------------------------------------------

DISISCRIZIONE = "message.email.unsubscribed"
DIMENSIONE_AVVISO = 16 * 1024


def _identificativo(valore: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(valore))
    except ValueError:
        return None


@csrf_exempt
@require_POST
@never_cache
def eventi(request: HttpRequest, app_id: uuid.UUID) -> HttpResponse:
    """OneSignal non firma il corpo: protegge solo il segreto nell'intestazione, controllato prima di
    leggere qualsiasi cosa. Ricevere due volte lo stesso avviso non cambia nulla."""
    segreto = segreto_onesignal()
    ricevuto = request.headers.get("Authorization", "")
    # Il confronto si fa sempre, anche con gli avvisi spenti
    giusto = constant_time_compare(ricevuto.encode(), f"Bearer {segreto}".encode())
    if not segreto or not giusto:
        return HttpResponse(status=403)
    dichiarata = request.headers.get("Content-Length", "")
    if not dichiarata.isdecimal():
        return HttpResponse(status=411)
    if len(dichiarata) > 9 or int(dichiarata) > DIMENSIONE_AVVISO:
        return HttpResponse(status=413)
    try:
        dati = json.loads(request.read(DIMENSIONE_AVVISO + 1))
    except ValueError, RecursionError, UnreadablePostError, RequestDataTooBig:
        return HttpResponse(status=400)
    if not isinstance(dati, dict):
        return HttpResponse(status=400)
    app = get_object_or_404(AppOneSignal, app_id=app_id)
    if dati.get("event.kind") == DISISCRIZIONE:
        chi = _identificativo(dati.get("event.external_id"))
        if chi is None or not escludi_identificativo(app, chi, Escluso.Fonte.AVVISO):
            # Iscritto non gestito da Timone, o già tolto: ci pensa il controllo della notte
            log.info("Newsletter, app %s: disiscrizione di una persona non riconosciuta", app.pk)
    return HttpResponse(status=204)
