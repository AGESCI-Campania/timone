"""Utenti, ruoli e richieste di accesso: pagine della segreteria."""

from typing import Any

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.core.validators import validate_email
from django.db.models import Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST, require_safe
from hijack.views import AcquireUserView, ReleaseUserView

from timone.anagrafica.models import Capo
from timone.core import storico
from timone.core.forms import chiave

from . import collegamenti, inviti, richieste, ruoli
from .compiti import inviti_da_sistemare
from .forms import EmailForm, RuoloForm
from .models import InvitoSestante, RichiestaAccesso, Ruolo, User
from .permessi import e_segreteria, puo_gestire, puo_impersonare, richiede

leggi_e_invia = require_http_methods(["GET", "HEAD", "POST"])


def _testo(errore: ValidationError) -> str:
    return " ".join(errore.messages)


def _numeri_degli_accessi() -> list[tuple[int, str, str, str, str]]:
    """Riquadri di «Utenti e ruoli»: (numero, etichetta, indirizzo, icona, tono)."""
    richieste_aperte = RichiestaAccesso.objects.filter(stato="APERTA").count()
    da_invitare = inviti_da_sistemare().count()
    con_ruolo = User.objects.filter(pk__in=Ruolo.objects.anche_sospesi().values("utente")).count()
    elenco = reverse("accounts:utenti")
    return [
        (
            richieste_aperte,
            "Richiesta di accesso da controllare"
            if richieste_aperte == 1
            else "Richieste di accesso da controllare",
            reverse("accounts:richieste"),
            "inbox",
            "",
        ),
        (
            da_invitare,
            "Invito non partito o scaduto" if da_invitare == 1 else "Inviti non partiti o scaduti",
            elenco + "?mostra=inviti",
            "envelope",
            "",
        ),
        (
            con_ruolo,
            "Persona con un ruolo" if con_ruolo == 1 else "Persone con un ruolo",
            elenco + "?mostra=ruoli",
            "person-check",
            "",
        ),
    ]


@require_safe
@richiede(e_segreteria)
def utenti(request: HttpRequest) -> HttpResponse:
    q, mostra = request.GET.get("q", "").strip(), request.GET.get("mostra", "")
    elenco = User.objects.select_related("capo__codice_valido", "invito").order_by(
        "last_name", "first_name", "email"
    )
    for parola in q.split():
        elenco = elenco.filter(
            Q(email__icontains=parola)
            | Q(first_name__icontains=parola)
            | Q(last_name__icontains=parola)
            | Q(capo__nome__icontains=parola)
            | Q(capo__cognome__icontains=parola)
        )
    if mostra == "ruoli":
        elenco = elenco.filter(pk__in=Ruolo.objects.anche_sospesi().values("utente"))
    elif mostra == "inviti":
        elenco = elenco.filter(invito__in=inviti_da_sistemare())
    pagina = Paginator(elenco, 50).get_page(request.GET.get("pagina"))
    attivi: dict[int, list[Ruolo]] = {}
    for ruolo in (
        Ruolo.objects.anche_sospesi()
        .filter(utente__in=[u.pk for u in pagina])
        .select_related("centro", "utente")
    ):
        attivi.setdefault(ruolo.utente_id, []).append(ruolo)
    righe = [(u, attivi.get(u.pk, [])) for u in pagina]
    contesto = {
        "righe": righe,
        "pagina": pagina,
        "q": q,
        "mostra": mostra,
        "numeri": _numeri_degli_accessi(),
    }
    return render(request, "accounts/utenti.html", contesto)


def _agisci(request: HttpRequest, utente: User, azione: str) -> str:
    """Esegue l'azione della scheda; restituisce il messaggio. Solleva ValidationError."""
    da: Any = request.user
    if azione == "revoca_ruolo":
        ruoli.revoca(
            get_object_or_404(Ruolo, pk=chiave(request.POST.get("ruolo")), utente=utente),
            revocato_da=da,
        )
        return "Ruolo tolto."
    if azione == "invita":
        inviti.rimanda(utente, richiesto_da=da)
        return "Invito in partenza."
    if azione == "revoca_invito":
        inviti.revoca(utente, revocato_da=da)
        return "Invito revocato."
    if azione == "email":
        validate_email(email := request.POST.get("email", "").strip())
        collegamenti.correggi_email(utente, email, da=da)
        return "Email corretta: parte un nuovo invito."
    if azione == "scollega":
        collegamenti.scollega(utente, da=da)
        return "Account scollegato dal capo."
    if azione == "collega":
        capo = Capo.objects.filter(
            codici__codice=request.POST.get("codice_socio", "").strip()
        ).first()
        if capo is None:
            raise ValidationError("Nessun capo con questo codice socio.")
        collegamenti.collega(utente, capo, da=da, sposta="sposta" in request.POST)
        return "Account collegato."
    if azione == "scollega_sestante":
        collegamenti.scollega_sestante(utente, da=da)
        return "Al prossimo accesso l'account si ricollega per email."
    if azione in ("disattiva", "riattiva"):
        collegamenti.imposta_attivo(utente, azione == "riattiva", da=da)
        return "Account riattivato." if azione == "riattiva" else "Account disattivato."
    raise ValidationError("Operazione non riconosciuta.")


@leggi_e_invia
@richiede(e_segreteria)
def utente(request: HttpRequest, pk: int) -> HttpResponse:
    persona = get_object_or_404(User.objects.select_related("capo__codice_valido"), pk=pk)
    gestibile = puo_gestire(request.user, persona)
    if request.method == "POST":
        azione = request.POST.get("azione", "")
        # I propri ruoli locali si possono togliere; il resto solo su altri
        if not gestibile and not (azione == "revoca_ruolo" and persona.pk == request.user.pk):
            raise PermissionDenied
        try:
            messages.success(request, _agisci(request, persona, azione))
        except ValidationError as errore:
            messages.error(request, _testo(errore))
        return redirect("accounts:utente", pk)
    contesto = {
        "persona": persona,
        "gestibile": gestibile,
        "impersonabile": puo_impersonare(request.user, persona),
        "mai_entrato": inviti.mai_entrato(persona),
        "invito": InvitoSestante.objects.filter(utente=persona)
        .select_related("richiesto_da")
        .first(),
        "attivi": persona.ruoli.anche_sospesi().select_related(
            "centro", "delegato_da__utente__capo"
        ),
        "ruoli": persona.ruoli.select_related("centro", "delegato_da__utente__capo").order_by(
            "-dal", "-pk"
        ),
        "email_form": EmailForm(initial={"email": persona.email}),
        "storico": storico.di(persona).order_by("-pk")[:30],
    }
    return render(request, "accounts/utente.html", contesto)


@require_safe
@richiede(e_segreteria)
def cerca_capo(request: HttpRequest) -> HttpResponse:
    q = request.GET.get("q", "").strip()
    capi = (
        Capo.objects.attivi().cerca(q).select_related("codice_valido", "utente")[:50] if q else []
    )
    return render(request, "accounts/cerca_capo.html", {"q": q, "capi": capi})


@leggi_e_invia
@richiede(e_segreteria)
def assegna_ruolo(request: HttpRequest, pk: int) -> HttpResponse:
    capo = get_object_or_404(Capo.objects.attivi(), pk=pk)
    form = RuoloForm(request.POST or None, capo=capo)
    if request.method == "POST" and form.is_valid():
        dati = form.cleaned_data
        try:
            ruolo = ruoli.assegna(
                capo,
                dati["tipo"],
                assegnato_da=request.user,
                email=dati.get("email", ""),
                centro=dati["centro"],
                dal=dati["dal"],
                al=dati["al"],
            )
            messages.success(request, "Ruolo assegnato.")
            return redirect("accounts:utente", ruolo.utente_id)
        except inviti.EmailGiaUsata:
            form.add_error("email", "Questa email è già di un altro account: indicane una diversa.")
        except ValidationError as errore:
            form.add_error(None, errore)
    return render(request, "accounts/assegna_ruolo.html", {"capo": capo, "form": form})


@leggi_e_invia
@richiede(e_segreteria)
def pagina_richieste(request: HttpRequest) -> HttpResponse:
    if request.method == "POST":
        richiesta = get_object_or_404(RichiestaAccesso, pk=chiave(request.POST.get("richiesta")))
        azione = request.POST.get("azione")
        try:
            if azione == "approva":
                if email := request.POST.get("email", "").strip():
                    validate_email(email)
                richieste.approva(
                    richiesta, email=email, sposta="sposta" in request.POST, da=request.user
                )
                messages.success(request, "Richiesta approvata.")
            elif azione == "rifiuta":
                richieste.rifiuta(richiesta, request.POST.get("motivo", "")[:300], da=request.user)
                messages.success(request, "Richiesta rifiutata.")
            elif azione == "annulla":
                richieste.annulla(richiesta, da=request.user)
                messages.success(request, "Approvazione annullata.")
        except ValidationError as errore:
            messages.error(request, _testo(errore))
        return redirect("accounts:richieste")
    richieste.verifica_ricevute()
    con_dati = RichiestaAccesso.objects.select_related(
        "capo__codice_valido", "utente__capo", "richiesto_da__capo", "decisa_da__capo"
    )
    contesto = {
        "aperte": [(r, richieste.controlla(r)) for r in con_dati.filter(stato="APERTA")],
        "decise": con_dati.filter(decisa_il__isnull=False).order_by("-decisa_il")[:30],
    }
    return render(request, "accounts/richieste.html", contesto)


# --- Impersonificazione (D-07): controlli in `permessi.puo_impersonare` ---------------------

_acquisisci = AcquireUserView.as_view()
_rilascia = ReleaseUserView.as_view()


@require_POST
@richiede(e_segreteria)
def impersona(request: HttpRequest) -> Any:
    from timone.gestione_account import sessione

    sessione.chiudi(request)  # il token di Sestante è di chi entra, non passa all'altro
    return _acquisisci(request)


@require_POST
def fine_impersona(request: HttpRequest) -> Any:
    if not request.session.get("hijack_history"):
        return redirect("home")
    risposta = _rilascia(request)
    risposta["Location"] = reverse("accounts:utenti")
    return risposta
