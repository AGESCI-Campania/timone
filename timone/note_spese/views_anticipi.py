"""Pagine degli anticipi. Un anticipo si prende sempre da `anticipi_visibili(utente)`."""

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_safe

from timone.core import storico
from timone.core.anno import anno_scout, etichetta

from . import anticipi, azioni, compilazione, passaggi, ricerca
from .filtri import Filtri
from .forms import AnticipoForm, IbanForm
from .interfacce import piattaforma
from .models import Anticipo, Impostazioni, ProfiloPagamento, StatoAnticipo
from .views import (
    CON_DATI,
    PER_PAGINA,
    _e_capo,
    _e_segreteria,
    _errori,
    _modulo,
    _percorso,
    esegui_azione,
    richiede,
)
from .visibilita import accede, anticipi_visibili, iban_in_chiaro


def _anticipo(request: HttpRequest, pk: int) -> Anticipo:
    """404 anche se l'anticipo c'è ma non si può vedere."""
    return get_object_or_404(
        anticipi_visibili(request.user).select_related(*CON_DATI, "nota"), pk=pk
    )


def _percorso_anticipo(anticipo: Anticipo, titolo: str) -> list[dict[str, str]]:
    elenco_url = reverse("note_spese:anticipi")
    return _percorso(("Anticipi", elenco_url), (str(anticipo), anticipo.percorso), (titolo, ""))


@require_safe
@richiede(accede)
def elenco(request: HttpRequest) -> HttpResponse:
    filtri = Filtri.da(request.GET)
    trovati = filtri.anticipi(anticipi_visibili(request.user).select_related(*CON_DATI))
    parametri = request.GET.copy()
    parametri.pop("pagina", None)
    return render(
        request,
        "note_spese/anticipi.html",
        {
            "pagina": Paginator(trovati, PER_PAGINA).get_page(request.GET.get("pagina")),
            "parametri": parametri.urlencode(),
            "filtri": filtri,
            "filtrato": filtri != Filtri(),
            "stati": StatoAnticipo.choices,
            "anni": [(str(a), etichetta(a)) for a in range(anno_scout(), anno_scout() - 4, -1)],
            "esporta": _e_segreteria(request.user),
            "esportabili": [("anticipi", "Anticipi")],
            "e_capo": _e_capo(request.user),
            "percorso": _percorso(("Anticipi", "")),
        },
    )


def _pagina_richiesta(request: HttpRequest, *, per_altri: bool) -> HttpResponse:
    p = piattaforma()
    titolo = "Anticipo per un'altra persona" if per_altri else "Chiedi un anticipo"
    iniziali = {}
    if not per_altri:
        profilo = ProfiloPagamento.objects.filter(capo=p.capo_id(request.user)).first()
        if profilo:
            iniziali = {
                "iban": iban_in_chiaro(request.user, profilo),
                "intestatario": profilo.intestatario,
            }
    dati = request.POST if request.method == "POST" else None
    form = AnticipoForm(dati, centri=p.centri(), per_altri=per_altri, initial=iniziali)
    evento = request.GET.get("evento", "")
    campi = [ricerca.campo("eventi", "evento", "Evento", dati, iniziali=[evento] if evento else ())]
    if per_altri:
        persona = request.GET.get("persona", "")
        campi.insert(
            0,
            ricerca.campo(
                "beneficiari",
                "persona",
                "Beneficiario",
                dati,
                iniziali=[persona] if persona else (),
            ),
        )
    if dati is not None and form.is_valid():
        scelto = dati.get("evento", "")
        eventi = p.eventi().filter(pk=int(scelto) if scelto.isdecimal() and len(scelto) < 18 else 0)
        persone = ricerca.persone(dati, "persona") if per_altri else []
        if not eventi.exists():
            form.add_error(None, "Cerca l'evento e sceglilo dall'elenco.")
        elif per_altri and not persone:
            form.add_error(None, "Cerca il beneficiario e sceglilo dall'elenco.")
        else:
            valori = form.cleaned_data
            try:
                anticipo = anticipi.richiedi(
                    request.user,
                    evento=eventi.get(),
                    importo=valori["importo"],
                    scopo=valori["scopo"],
                    centro=valori["centro"],
                    valore_iban=valori["iban"],
                    intestatario=valori["intestatario"],
                    persona=persone[0] if persone else None,
                )
            except ValidationError as errore:
                _errori(form, errore)
            else:
                messages.success(request, "Richiesta inviata alla segreteria.")
                return redirect(anticipo.percorso)
    return render(
        request,
        "note_spese/anticipo_nuovo.html",
        {
            "titolo": titolo,
            "form": form,
            "campi": campi,
            "ritorno": "anticipo=1&altri=1" if per_altri else "anticipo=1",
            "percorso": _percorso(("Anticipi", reverse("note_spese:anticipi")), (titolo, "")),
        },
    )


@never_cache
@sensitive_post_parameters("iban")
@richiede(_e_capo)
def nuovo(request: HttpRequest) -> HttpResponse:
    return _pagina_richiesta(request, per_altri=False)


@never_cache
@sensitive_post_parameters("iban")
@richiede(_e_segreteria)
def nuovo_per_altri(request: HttpRequest) -> HttpResponse:
    return _pagina_richiesta(request, per_altri=True)


@require_safe
@richiede(accede)
def dettaglio(request: HttpRequest, pk: int) -> HttpResponse:
    anticipo = _anticipo(request, pk)
    segreteria = _e_segreteria(request.user)
    decide = passaggi.puo_decidere(request.user, anticipo)
    verifica = segreteria or decide or piattaforma().e_organizzazione(request.user)
    anno = anticipo.anno_erogazione or anno_scout()
    return render(
        request,
        "note_spese/anticipo.html",
        {
            "anticipo": anticipo,
            "azioni": [
                (n, azioni.AZIONI_ANTICIPO[n])
                for n in azioni.possibili_anticipo(anticipo, request.user)
            ],
            "si_restituisce": anticipi.si_puo_restituire(anticipo) and anticipo.nota_id,
            "cambia_iban": segreteria and anticipo.stato == StatoAnticipo.IN_VERIFICA,
            "segnalazioni": anticipi.segnalazioni(anticipo) if verifica else [],
            "propria": decide and compilazione.e_beneficiario(request.user, anticipo),
            "regola": Impostazioni.correnti().get_regola_display() if decide else "",
            "collegio": piattaforma().collegio() if decide else None,
            "firme": anticipo.autorizzazioni.filter(giro=anticipo.giro),
            "conto": piattaforma().conto_centro(anticipo.centro_id, anno)
            if verifica and anticipo.centro_id
            else None,
            "anno": anno,
            "storico": storico.di(anticipo),
            "percorso": _percorso(
                ("Anticipi", reverse("note_spese:anticipi")), (str(anticipo), "")
            ),
        },
    )


@never_cache  # quella del versamento mostra l'IBAN
@richiede(accede)
def azione(request: HttpRequest, pk: int, nome: str) -> HttpResponse:
    anticipo = _anticipo(request, pk)
    scelta = azioni.AZIONI_ANTICIPO.get(nome)
    return esegui_azione(
        request,
        anticipo,
        nome,
        azioni.AZIONI_ANTICIPO,
        azioni.possibili_anticipo(anticipo, request.user),
        importo=anticipo.da_restituire if nome == "restituzione" else anticipo.importo,
        iban=iban_in_chiaro(request.user, anticipo) if nome == "eroga" else "",
        segnalazioni=anticipi.segnalazioni(anticipo)
        if nome in ("eroga", "approva", "autorizza", "restituzione")
        else [],
        percorso=_percorso_anticipo(anticipo, scelta.etichetta if scelta else ""),
    )


@never_cache
@sensitive_post_parameters("iban")
@richiede(_e_segreteria)
def iban(request: HttpRequest, pk: int) -> HttpResponse:
    anticipo = _anticipo(request, pk)
    if anticipo.stato != StatoAnticipo.IN_VERIFICA:
        return redirect(anticipo.percorso)
    form = IbanForm(
        request.POST or None,
        profilo=True,  # si corregge solo l'anticipo
        initial={
            "iban": iban_in_chiaro(request.user, anticipo),
            "intestatario": anticipo.intestatario,
        },
    )
    if request.method == "POST" and form.is_valid():
        try:
            anticipi.correggi_iban(
                anticipo, request.user, form.cleaned_data["iban"], form.cleaned_data["intestatario"]
            )
        except ValidationError as errore:
            _errori(form, errore)
        else:
            messages.success(request, "IBAN salvato.")
            return redirect(anticipo.percorso)
    return _modulo(
        request,
        "IBAN per l'anticipo",
        form,
        percorso=_percorso_anticipo(anticipo, "IBAN"),
    )
