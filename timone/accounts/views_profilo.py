"""Richiesta di accesso pubblica e pagine personali."""

import json
from typing import cast

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.http.response import HttpResponseBase
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from timone.core.canali import push_configurate
from timone.core.file_privati import rispondi
from timone.core.forms import chiave
from timone.core.limiti import consenti
from timone.core.models import Impostazioni, IscrizionePush
from timone.core.rete import ip_client

from . import profilo as servizi
from . import richieste, ruoli
from .forms import CollegamentoForm, DelegaForm, EmailAvvisiForm, RichiestaAccessoForm
from .middleware import non_per_altri
from .models import Ruolo, User
from .permessi import e_segreteria

leggi_e_invia = require_http_methods(["GET", "HEAD", "POST"])


def _io(request: HttpRequest) -> User:
    """`request.user` nelle pagine con accesso obbligatorio."""
    return cast(User, request.user)


RICHIESTE_PER_INDIRIZZO = 5  # all'ora
RICHIESTE_TOTALI = 300  # all'ora, da tutti gli indirizzi


@never_cache
@leggi_e_invia
def richiesta_accesso(request: HttpRequest) -> HttpResponse:
    """D-65. A dati ben scritti la risposta è sempre la stessa: nessun controllo avviene qui."""
    aperta = Impostazioni.corrente().richieste_accesso_aperte
    form = RichiestaAccessoForm(request.POST or None)
    if request.method == "POST" and aperta and form.is_valid():
        if not (
            consenti("richiesta", ip_client(request), massimo=RICHIESTE_PER_INDIRIZZO, secondi=3600)
            and consenti("richiesta", "tutti", massimo=RICHIESTE_TOTALI, secondi=3600)
        ):
            form.add_error(None, "Troppe richieste: riprova fra un'ora.")
            return render(
                request, "accounts/richiesta.html", {"form": form, "aperta": aperta}, status=429
            )
        dati = form.cleaned_data
        richieste.ricevi(dati["codice_socio"], dati["email_buonastrada"], dati["email_accesso"])
        return render(request, "accounts/richiesta_inviata.html")
    return render(request, "accounts/richiesta.html", {"form": form, "aperta": aperta})


@leggi_e_invia
@login_required
@non_per_altri
def profilo(request: HttpRequest) -> HttpResponse:
    utente = _io(request)
    form = EmailAvvisiForm(
        request.POST if request.POST.get("azione") == "email" else None,
        initial={"email": utente.email_avvisi},
    )
    if request.POST.get("azione") == "push":
        utente.push_attive = "push_attive" in request.POST
        utente.save(update_fields=["push_attive"])
        messages.success(request, "Preferenza salvata.")
        return redirect("accounts:profilo")
    if form.is_bound and form.is_valid():
        try:
            if servizi.cambia_email_avvisi(utente, form.cleaned_data["email"]):
                messages.success(request, "Ti abbiamo scritto: apri il link per confermare.")
            else:
                messages.success(request, "Gli avvisi arrivano all'email di accesso.")
            return redirect("accounts:profilo")
        except ValidationError as errore:
            form.add_error("email", errore)
    contesto = {
        "form": form,
        "ruoli": utente.ruoli.anche_sospesi().select_related("centro", "delegato_da__utente__capo"),
        "puo_delegare": bool(ruoli.delegabili(utente)),
        "dispositivi": IscrizionePush.objects.filter(utente=utente),
        "push_configurate": push_configurate(),
        "vapid_public_key": settings.VAPID_PUBLIC_KEY,
    }
    return render(request, "accounts/profilo.html", contesto)


@never_cache
@leggi_e_invia
def conferma_email_avvisi(request: HttpRequest, gettone: str) -> HttpResponse:
    """Il link arriva per email: vale anche senza essere entrati. Conferma solo il pulsante, perché
    alcuni programmi di posta aprono i link da soli."""
    try:
        email = servizi.email_da_confermare(gettone)
        if request.method == "POST":
            servizi.conferma_email_avvisi(gettone)
            messages.success(request, "Indirizzo confermato: gli avvisi arriveranno lì.")
            return redirect("home")
    except ValidationError as errore:
        messages.error(request, " ".join(errore.messages))
        return redirect("home")
    return render(request, "accounts/conferma_email.html", {"email": email})


@leggi_e_invia
@login_required
@non_per_altri
def collegamento(request: HttpRequest) -> HttpResponse:
    """D-66: chi è entrato ma non è collegato a un capo scrive il codice socio."""
    if _io(request).capo_id or _io(request).is_superuser:
        return redirect("accounts:profilo")
    form = CollegamentoForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        if not consenti("collegamento", _io(request).pk, massimo=5, secondi=3600):
            form.add_error(None, "Troppe richieste: riprova fra un'ora.")
        else:
            richieste.chiedi_collegamento(_io(request), form.cleaned_data["codice_socio"])
            messages.success(request, "Richiesta inviata: la segreteria la controllerà.")
            return redirect("home")
    in_attesa = _io(request).richieste_accesso.filter(stato="APERTA").first()
    return render(request, "accounts/collegamento.html", {"form": form, "in_attesa": in_attesa})


@leggi_e_invia
@login_required
@non_per_altri
def deleghe(request: HttpRequest) -> HttpResponse:
    if request.POST.get("azione") == "revoca":
        delega = get_object_or_404(Ruolo, pk=chiave(request.POST.get("ruolo")), origine="DELEGA")
        if not ruoli.puo_revocare(_io(request), delega):
            raise Http404
        try:
            ruoli.revoca(delega, revocato_da=_io(request))
            messages.success(request, "Delega revocata.")
        except ValidationError as errore:
            messages.error(request, " ".join(errore.messages))
        return redirect("accounts:deleghe")
    form = DelegaForm(request.POST or None, utente=_io(request))
    if request.method == "POST" and form.is_valid():
        dati = form.cleaned_data
        try:
            nuova = ruoli.delega(dati["ruolo"], dati["capo"], dati["al"], delegante=_io(request))
            if nuova:
                messages.success(request, "Delega data.")
            else:
                messages.warning(
                    request,
                    "Questa persona non ha un'email utilizzabile: la segreteria è stata avvisata. "
                    "Ripeti la delega quando avrà un account.",
                )
            return redirect("accounts:deleghe")
        except ValidationError as errore:
            form.add_error(None, errore)
    date = (
        Ruolo.objects.filter(delegato_da__utente=_io(request))
        .attivi()
        .select_related("utente__capo", "centro")
    )
    contesto = {"form": form, "deleghe": date, "delegabili": ruoli.delegabili(_io(request))}
    return render(request, "accounts/deleghe.html", contesto)


@require_POST
@login_required
@non_per_altri
def nascondi_installazione(request: HttpRequest) -> HttpResponse:
    """Chiude per sempre, nella pagina iniziale, il suggerimento di installare l'app."""
    utente = _io(request)
    utente.suggerimento_app_nascosto = True
    utente.save(update_fields=["suggerimento_app_nascosto"])
    return redirect("home")


@require_POST
@login_required
def push_iscrivi(request: HttpRequest) -> JsonResponse:
    """Chiamata da push.js con l'iscrizione creata dal browser."""
    if getattr(request.user, "utente_reale", None) or not push_configurate():
        return JsonResponse({"errore": "Non disponibile."}, status=403)
    try:
        dati = json.loads(request.body[:5000])
        nome = servizi.nome_dispositivo(request.headers.get("User-Agent", ""))
        servizi.iscrivi_push(_io(request), dati, nome)
    except ValueError, ValidationError:
        return JsonResponse({"errore": "Iscrizione non valida."}, status=400)
    return JsonResponse({"ok": True})


@require_POST
@login_required
@non_per_altri
def push_elimina(request: HttpRequest, pk: int) -> HttpResponse:
    get_object_or_404(IscrizionePush, pk=pk, utente=_io(request)).delete()
    messages.success(request, "Dispositivo tolto.")
    return redirect("accounts:profilo")


@require_safe
@login_required
def foto(request: HttpRequest, pk: int) -> HttpResponseBase:
    """La vedono l'interessato e la segreteria."""
    if pk != _io(request).pk and not e_segreteria(_io(request)):
        raise Http404
    utente = get_object_or_404(User, pk=pk)
    if not utente.foto:
        raise Http404
    return rispondi(utente.foto, "image/jpeg", cache="private, max-age=300")
