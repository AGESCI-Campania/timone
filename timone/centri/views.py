from dataclasses import asdict
from typing import Any

from django.contrib import messages
from django.core import signing
from django.core.exceptions import ValidationError
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST, require_safe

from timone.accounts.models import Ruolo
from timone.accounts.permessi import e_segreteria, richiede
from timone.anagrafica.models import Capo
from timone.core import storico
from timone.core.anno import anno_scout, etichetta
from timone.core.forms import chiave

from . import importazione, services
from .budget import Situazione, situazione, situazioni
from .forms import BudgetForm, CentroForm, ImportForm, IncaricatoForm, scelte_anno
from .models import CentroDiCosto

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
SALE_ANTEPRIMA = "timone.centri.importa"


def _anno(request: HttpRequest) -> int:
    richiesto = request.GET.get("anno", "")
    ammessi = {str(a): a for a, _ in scelte_anno()}
    return ammessi.get(richiesto, anno_scout())


def _percorso(*voci: tuple[str, str]) -> list[dict[str, str]]:
    percorso = [{"label": "Centri di costo", "url": reverse("centri:panoramica")}]
    return percorso + [{"label": e, "url": u} for e, u in voci]


def _numero(n: int, uno: str, tanti: str, icona: str, tono: str = "") -> dict[str, Any]:
    etichetta = uno if n == 1 else tanti
    return {"valore": n, "etichetta": etichetta, "url": "", "icona": icona, "tono": tono}


def _numeri(centri: list[CentroDiCosto], conti: dict[int, Situazione]) -> list[dict[str, Any]]:
    """Solo conteggi: gli importi di un centro padre e dei figli non si sommano.

    Chi non è più attivo non ha bisogno di un budget, ma se ha sforato resta da vedere.
    """
    attivi = [c for c in centri if c.attivo]
    sforati = sum(conti[c.pk].sforato for c in centri)
    return [
        _numero(len(attivi), "Centro attivo", "Centri attivi", "diagram-3"),
        _numero(
            sforati,
            "Centro sforato",
            "Centri sforati",
            "exclamation-triangle",
            "urgente" if sforati else "",
        ),
        _numero(
            sum(conti[c.pk].a_rischio for c in centri),
            "Centro a rischio",
            "Centri a rischio",
            "graph-up",
        ),
        _numero(
            sum(conti[c.pk].budget is None for c in attivi),
            "Centro senza budget",
            "Centri senza budget",
            "piggy-bank",
        ),
    ]


@require_safe
@richiede(services.accede)
def panoramica(request: HttpRequest) -> HttpResponse:
    anno = _anno(request)
    albero = services.in_albero(services.visibili(request.user))
    conti = situazioni([c.pk for c, _ in albero], anno)
    nomi: dict[int | None, list[str]] = {}
    for ruolo in (
        Ruolo.objects.attivi()
        .filter(tipo=Ruolo.Tipo.INCARICATO_CDC, centro__in=conti)
        .select_related("utente__capo")
    ):
        nomi.setdefault(ruolo.centro_id, []).append(str(ruolo.utente.capo or ruolo.utente))
    return render(
        request,
        "centri/panoramica.html",
        {
            "righe": [
                {
                    "centro": c,
                    "livelli": range(livello),
                    "conto": conti[c.pk],
                    "incaricati": nomi.get(c.pk, []),
                }
                for c, livello in albero
            ],
            "numeri": _numeri([c for c, _ in albero], conti) if albero else [],
            "anno": anno,
            "anni": scelte_anno(),
            "gestisce": services.gestisce(request.user),
        },
    )


@require_safe
@richiede(services.accede)
def dettaglio(request: HttpRequest, pk: int) -> HttpResponse:
    centro = get_object_or_404(services.visibili(request.user), pk=pk)
    anno = _anno(request)
    return render(
        request,
        "centri/dettaglio.html",
        {
            "centro": centro,
            "anno": anno,
            "anni": scelte_anno(),
            "conto": situazione(centro.pk, anno),
            "incaricati": services.incaricati(centro),
            "gestisce": services.gestisce(request.user),
            "segreteria": e_segreteria(request.user),
            "storico": storico.di(centro)[:20] if services.gestisce(request.user) else [],
            "percorso": _percorso((centro.nome, "")),
        },
    )


@richiede(services.gestisce)
def modifica(request: HttpRequest, pk: int | None = None) -> HttpResponse:
    centro = get_object_or_404(CentroDiCosto, pk=pk) if pk else CentroDiCosto()
    form = CentroForm(request.POST or None, instance=centro)
    if request.method == "POST" and form.is_valid():
        services.salva_centro(form.instance, request.user)
        messages.success(request, "Centro salvato.")
        return redirect("centri:dettaglio", form.instance.pk)
    titolo = "Modifica il centro" if pk else "Nuovo centro"
    return render(
        request,
        "centri/modulo.html",
        {"form": form, "titolo": titolo, "percorso": _percorso((titolo, ""))},
    )


@richiede(services.gestisce)
def budget(request: HttpRequest, pk: int) -> HttpResponse:
    centro = get_object_or_404(CentroDiCosto, pk=pk)
    anno = _anno(request)
    attuale = centro.budget.filter(anno=anno).first()
    form = BudgetForm(
        request.POST or None,
        initial={
            "importo": attuale.importo if attuale else None,
            "speso_prima": attuale.speso_prima if attuale else None,
        },
    )
    if request.method == "POST" and form.is_valid():
        services.imposta_budget(
            centro,
            anno,
            importo=form.cleaned_data["importo"],
            speso_prima=form.cleaned_data["speso_prima"] or 0,
            utente=request.user,
        )
        messages.success(request, f"Budget {etichetta(anno)} salvato.")
        return redirect(f"{reverse('centri:dettaglio', args=[pk])}?anno={anno}")
    return render(
        request,
        "centri/modulo.html",
        {
            "form": form,
            "titolo": f"Budget {etichetta(anno)} di {centro}",
            "percorso": _percorso(
                (centro.nome, reverse("centri:dettaglio", args=[pk])), ("Budget", "")
            ),
        },
    )


@richiede(e_segreteria)
def incaricati(request: HttpRequest, pk: int) -> HttpResponse:
    """GET cerca un capo; POST lo assegna."""
    centro = get_object_or_404(CentroDiCosto, pk=pk)
    if request.method == "POST":
        capo = get_object_or_404(Capo.objects.attivi(), pk=chiave(request.POST.get("capo")))
        try:
            services.assegna_incaricato(centro, capo, request.user)
        except ValidationError as errore:
            messages.error(request, " ".join(errore.messages))
        else:
            messages.success(request, f"{capo.nome_completo} ora vede questo centro.")
            return redirect("centri:dettaglio", pk)
    form = IncaricatoForm(request.GET or None)
    trovati: Any = []
    if form.is_valid():
        trovati = Capo.objects.attivi().cerca(form.cleaned_data["cerca"])[:20]
    return render(
        request,
        "centri/incaricati.html",
        {
            "centro": centro,
            "form": form,
            "trovati": trovati,
            "percorso": _percorso(
                (centro.nome, reverse("centri:dettaglio", args=[pk])), ("Aggiungi incaricato", "")
            ),
        },
    )


@require_POST
@richiede(e_segreteria)
def togli_incaricato(request: HttpRequest, pk: int, ruolo: int) -> HttpResponse:
    riga = get_object_or_404(Ruolo, pk=ruolo, centro_id=pk, tipo=Ruolo.Tipo.INCARICATO_CDC)
    try:
        services.togli_incaricato(riga, request.user)
    except ValidationError as errore:
        messages.error(request, " ".join(errore.messages))
    else:
        messages.success(request, "Incaricato tolto.")
    return redirect("centri:dettaglio", pk)


@require_safe
@richiede(services.gestisce)
def scarica_modello(request: HttpRequest) -> HttpResponse:
    risposta = HttpResponse(importazione.modello(_anno(request)), content_type=XLSX)
    risposta["Content-Disposition"] = 'attachment; filename="centri-di-costo.xlsx"'
    return risposta


@richiede(services.gestisce)
def importa(request: HttpRequest) -> HttpResponse:
    """Primo invio: anteprima. Secondo invio: conferma delle stesse righe, firmate."""
    if request.method == "POST" and "righe" in request.POST:
        try:
            dati = signing.loads(
                request.POST["righe"], salt=f"{SALE_ANTEPRIMA}.{request.user.pk}", max_age=3600
            )
            righe = [importazione.Riga(**r) for r in dati["righe"]]
            fatti = importazione.conferma(righe, dati["anno"], request.user)
        except signing.BadSignature:
            messages.error(request, "L'anteprima è scaduta: ricarica il file.")
        except importazione.FileNonValido as errore:
            messages.error(request, str(errore))
        else:
            messages.success(request, f"Import concluso: {fatti} centri creati o aggiornati.")
            return redirect(f"{reverse('centri:panoramica')}?anno={dati['anno']}")
        return redirect("centri:importa")

    form = ImportForm(request.POST or None, request.FILES or None)
    contesto: dict[str, Any] = {
        "form": form,
        "percorso": _percorso(("Importa da file", "")),
    }
    if request.method == "POST" and form.is_valid():
        anno = form.cleaned_data["anno"]
        try:
            righe = importazione.analizza(importazione.leggi(form.cleaned_data["file"]), anno)
        except importazione.FileNonValido as errore:
            form.add_error("file", str(errore))
        else:
            con_anomalie = sum(bool(r.anomalie) for r in righe)
            contesto |= {
                "righe": righe,
                "anno": anno,
                "con_anomalie": con_anomalie,
                "firmate": ""
                if con_anomalie
                else signing.dumps(
                    {"anno": anno, "righe": [asdict(r) for r in righe]},
                    salt=f"{SALE_ANTEPRIMA}.{request.user.pk}",
                    compress=True,
                ),
            }
    return render(request, "centri/importa.html", contesto)
