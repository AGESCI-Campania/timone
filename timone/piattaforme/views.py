"""Stato delle piattaforme (D-81): per chi ha il ruolo tecnico e per gli amministratori."""

from typing import Any

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from timone.accounts.permessi import e_tecnico, richiede

from . import servizi
from .elenco import PER_CODICE, Piattaforma
from .forms import RinvioForm
from .quadro import AGGIORNATA, Riga, componi

leggi_e_invia = require_http_methods(["GET", "HEAD", "POST"])
AZIONI = {
    "prendi": (servizi.prendi, "Te ne occupi tu."),
    "lascia": (servizi.lascia, "Non se ne occupa più nessuno."),
    "riapri": (servizi.riapri, "È di nuovo da aggiornare."),
}


@leggi_e_invia
@never_cache
@richiede(e_tecnico)
def quadro(request: HttpRequest) -> HttpResponse:
    if request.method == "POST":
        accesi = request.POST.get("avvisi") == "accesi"
        servizi.scegli_avvisi(request.user, accesi)
        messages.success(request, "Avvisi accesi." if accesi else "Avvisi spenti.")
        return redirect("piattaforme:quadro")
    contesto = {"quadro": componi(), "avvisi_accesi": servizi.avvisi_accesi(request.user)}
    return render(request, "piattaforme/quadro.html", contesto)


def _pagina_aggiornamenti(piattaforma: Piattaforma) -> str:
    dove = piattaforma.aggiornamenti
    return dove if not dove or dove.startswith("https://") else reverse(dove)


def _esegui(request: HttpRequest, codice: str) -> None:
    dati = request.POST
    dove = (codice, dati.get("voce", ""), dati.get("versione", ""))
    azione = dati.get("azione", "")
    try:
        if azione == "rinvia":
            form = RinvioForm(dati)
            if not form.is_valid():
                raise ValidationError("Scrivi il motivo e una data valida.")
            servizi.rinvia(*dove, **form.cleaned_data, utente=request.user)
            messages.success(request, "Rimandata.")
        elif azione in AZIONI:
            fai, conferma = AZIONI[azione]
            fai(*dove, utente=request.user)
            messages.success(request, conferma)
        else:
            raise Http404
    except ValidationError as errore:
        messages.error(request, " ".join(errore.messages))


def _voci(riga: Riga) -> list[dict[str, Any]]:
    return [
        {
            "voce": voce,
            "form": RinvioForm(auto_id=f"{voce.codice}_%s") if voce.aperta else None,
            "richiesta": servizi.richiesta(riga, voce) if voce.aperta else "",
        }
        for voce in riga.voci
        if voce.stato != AGGIORNATA
    ]


@leggi_e_invia
@never_cache
@richiede(e_tecnico)
def dettaglio(request: HttpRequest, codice: str) -> HttpResponse:
    if codice not in PER_CODICE:
        raise Http404
    if request.method == "POST":
        _esegui(request, codice)
        return redirect("piattaforme:dettaglio", codice)
    riga = componi().riga(codice)
    if riga is None:
        raise Http404
    contesto = {
        "riga": riga,
        "da_guardare": _voci(riga),
        "a_posto": [v for v in riga.voci if v.stato == AGGIORNATA],
        "aggiornamenti": _pagina_aggiornamenti(riga.piattaforma),
        "storico": servizi.storico_di(codice),
    }
    return render(request, "piattaforme/dettaglio.html", contesto)
