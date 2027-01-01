"""Account e piattaforme (D-79): sola lettura, per chi gestisce gli account di Sestante."""

import secrets
from collections.abc import Callable
from functools import wraps
from typing import Any

from allauth.socialaccount.models import SocialAccount
from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.crypto import constant_time_compare
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from timone.accounts.inviti import PROVIDER
from timone.accounts.models import User
from timone.accounts.permessi import GRUPPO_GESTIONE_ACCOUNT, gestisce_account, richiede

from . import sessione
from .configurazione import piattaforma, piattaforme
from .icone import icona, iniziali
from .ruoli import Esito, NonDisponibile, RuoloLocale, ruoli_di
from .sestante import (
    AccessoScaduto,
    ErroreSestante,
    Persona,
    cerca,
    configurato,
    indirizzo_autorizzazione,
    io,
    persona,
    revoca,
    scambia,
)

INGRESSO = "account_sestante_ingresso"
STATI = (("", "Tutti"), ("attivi", "Attivi"), ("disattivati", "Disattivati"))
TIMONE = "timone"


def riservata(view: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
    """Modulo non configurato = 404; chi non gestisce gli account, o sta impersonando = 403."""
    protetta = never_cache(richiede(gestisce_account)(view))

    @wraps(view)
    def controllata(request: HttpRequest, *args: Any, **kwargs: Any) -> Any:
        if not configurato():
            raise Http404
        return protetta(request, *args, **kwargs)

    return controllata


def _serve_accesso(request: HttpRequest, *, scaduto: bool, riquadro: bool = False) -> HttpResponse:
    request.session.pop(sessione.CHIAVE, None)
    modello = "_scaduto" if riquadro else "ingresso"
    return render(request, f"gestione_account/{modello}.html", {"scaduto": scaduto})


# --- Ingresso da Sestante -----------------------------------------------------------------


def _ritorno(request: HttpRequest) -> str:
    return request.build_absolute_uri(reverse("gestione_account:ritorno"))


@require_safe
@riservata
def entra(request: HttpRequest) -> HttpResponse:
    stato, verificatore = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    request.session[INGRESSO] = {"stato": stato, "verificatore": verificatore}
    return redirect(
        indirizzo_autorizzazione(ritorno=_ritorno(request), stato=stato, verificatore=verificatore)
    )


@require_safe
@riservata
def ritorno(request: HttpRequest) -> HttpResponse:
    atteso = request.session.pop(INGRESSO, None)
    codice = request.GET.get("code", "")
    if not atteso or not constant_time_compare(atteso["stato"], request.GET.get("state", "")):
        messages.error(request, "L'accesso non è riuscito: riprova.")
        return redirect("gestione_account:elenco")
    if not codice:
        messages.error(request, "Sestante non ha permesso l'accesso agli account.")
        return redirect("gestione_account:elenco")
    try:
        token, durata = scambia(
            codice=codice, ritorno=_ritorno(request), verificatore=atteso["verificatore"]
        )
    except ErroreSestante:
        messages.error(request, "Sestante non risponde: riprova fra poco.")
        return redirect("gestione_account:elenco")
    try:
        chi = io(token)
        stessa = SocialAccount.objects.filter(
            user=request.user.pk, provider=PROVIDER, uid=chi.uid
        ).exists()
        ammessa = stessa and GRUPPO_GESTIONE_ACCOUNT in chi.gruppi
    except AccessoScaduto, ErroreSestante:
        revoca(token)
        messages.error(request, "Sestante non risponde: riprova fra poco.")
        return redirect("gestione_account:elenco")
    if not ammessa:
        # Sul browser può esserci la sessione di Sestante di un'altra persona
        revoca(token)
        messages.error(
            request,
            "Su Sestante sei entrato con un altro account, oppure non gestisci più gli account.",
        )
        return redirect("gestione_account:elenco")
    sessione.apri(request, token, durata)
    return redirect("gestione_account:elenco")


# --- Elenco e scheda ----------------------------------------------------------------------


@require_http_methods(["GET", "HEAD", "POST"])
@riservata
def elenco(request: HttpRequest) -> HttpResponse:
    """La ricerca si invia con POST: nomi ed email non finiscono negli indirizzi e nei log."""
    try:
        token = sessione.token(request)
    except AccessoScaduto:
        return _serve_accesso(request, scaduto=request.method == "POST")
    q, stato = request.POST.get("q", "").strip()[:200], request.POST.get("stato", "")
    numero = request.POST.get("pagina", "1")
    contesto: dict[str, Any] = {"q": q, "stato": stato, "stati": STATI, "cercato": False}
    if request.method == "POST":
        contesto["cercato"] = True
        try:
            contesto["pagina"] = cerca(
                token,
                q,
                attivi={"attivi": True, "disattivati": False}.get(stato),
                pagina=max(1, int(numero)) if numero.isdecimal() and len(numero) < 7 else 1,
            )
        except AccessoScaduto:
            return _serve_accesso(request, scaduto=True)
        except ErroreSestante:
            contesto["errore"] = True
    return render(request, "gestione_account/elenco.html", contesto)


def _in_timone(chi: Persona) -> tuple[User | None, Esito]:
    """I ruoli di Timone, con le stesse regole chieste alle altre piattaforme."""
    utente = User.objects.filter(
        socialaccount__provider=PROVIDER, socialaccount__uid=chi.uid
    ).first()
    per_email = False
    if utente is None and chi.email:
        trovati = list(User.objects.filter(email__iexact=chi.email)[:2])
        if len(trovati) > 1:
            return None, Esito(trovata=False, ambigua=True)
        utente = trovati[0] if trovati else None
        if (
            utente
            and not utente.is_superuser
            and SocialAccount.objects.filter(user=utente, provider=PROVIDER).exists()
        ):
            return None, Esito(trovata=False, ambigua=True)
        per_email = utente is not None
    if utente is None or utente.is_superuser:
        return None, Esito(trovata=False)
    ruoli = utente.ruoli.attivi().select_related("centro") if utente.is_active else []
    return utente, Esito(
        trovata=True,
        per_email=per_email,
        attiva=utente.is_active,
        ruoli=tuple(
            RuoloLocale(
                etichetta=r.get_tipo_display(),
                da_sestante=r.origine == r.Origine.SESTANTE,
                ambito=str(r.centro) if r.centro else "",
                dal=r.dal,
                al=r.al,
            )
            for r in ruoli
        ),
    )


@require_safe
@riservata
def scheda(request: HttpRequest, pk: int) -> HttpResponse:
    try:
        chi = persona(sessione.token(request), pk)
    except AccessoScaduto:
        return _serve_accesso(request, scaduto=True)
    except ErroreSestante:
        return render(request, "gestione_account/scheda.html", {"errore": True, "pk": pk})
    if chi is None:
        raise Http404
    utente, esito = _in_timone(chi)
    contesto = {
        "persona": chi,
        "capo": utente.capo if utente else None,
        "entra_in_timone": chi.puo_entrare(TIMONE),
        "esito": esito,
        "piattaforme": [
            {
                "piattaforma": p,
                "entra": chi.puo_entrare(p.codice),
                "icona": icona(p.codice),
                "iniziali": iniziali(p.nome),
            }
            for p in piattaforme()
        ],
    }
    return render(request, "gestione_account/scheda.html", contesto)


@require_safe
@riservata
def ruoli(request: HttpRequest, pk: int, codice: str) -> HttpResponse:
    """Il riquadro di una piattaforma: ognuno si carica da solo, così una lenta non blocca le altre.

    La persona si rilegge da Sestante: così decide sempre lui chi si può vedere.
    """
    dove = piattaforma(codice)
    if dove is None:
        raise Http404
    contesto: dict[str, Any] = {"piattaforma": dove, "pk": pk}
    try:
        chi = persona(sessione.token(request), pk)
        if chi is None:
            raise Http404
        contesto["esito"] = ruoli_di(dove, uid=chi.uid, email=chi.email)
    except AccessoScaduto:
        return _serve_accesso(request, scaduto=True, riquadro=True)
    except ErroreSestante, NonDisponibile:
        contesto["non_disponibile"] = True
    return render(request, "gestione_account/_ruoli.html", contesto)
