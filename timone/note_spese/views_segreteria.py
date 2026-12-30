"""Report, file esportati, copie su Drive e giorni del riepilogo."""

from django.contrib import messages
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import content_disposition_header
from django.views.decorators.http import require_POST, require_safe

from timone.core.anno import anno_scout, etichetta
from timone.core.storico import registra

from . import copie, export
from .filtri import Filtri
from .forms import RiepilogoForm
from .models import Impostazioni
from .promemoria import cambia_riepilogo
from .views import _e_amministratore, _e_segreteria, _modulo, _percorso, richiede


@require_POST
@richiede(_e_segreteria)
def esporta(request: HttpRequest, cosa: str, formato: str) -> HttpResponse:
    """In POST perché lascia una riga nello storico: chi, che cosa, quante righe."""
    if cosa not in export.COSE or formato not in export.FORMATI:
        raise Http404
    filtri = Filtri.da(request.GET)
    contenuto, righe = export.crea(cosa, formato, request.user, filtri)
    registra(
        "note.export",
        utente=request.user,
        descrizione=f"Scaricato un file: {cosa}, {righe} righe",
        cosa=cosa,
        formato=formato,
        righe=righe,
        filtri=filtri.senza_testo,
        con_ricerca=bool(filtri.cerca),
    )
    nome = f"{cosa}-{timezone.localdate():%Y-%m-%d}.{formato}"
    risposta = HttpResponse(contenuto, content_type=export.FORMATI[formato])
    risposta["Content-Disposition"] = content_disposition_header(True, nome) or ""
    risposta["Cache-Control"] = "no-store"
    return risposta


@require_safe
@richiede(_e_segreteria)
def report(request: HttpRequest) -> HttpResponse:
    anni = range(anno_scout(), anno_scout() - 11, -1)
    scelto = request.GET.get("anno", "")
    anno = int(scelto) if scelto in {str(a) for a in anni} else anno_scout()
    return render(
        request,
        "note_spese/report.html",
        {
            "anno": anno,
            "anni": [(a, etichetta(a)) for a in anni],
            **export.report(anno),
            "breadcrumb_items": _percorso(("Report", "")),
        },
    )


@richiede(_e_segreteria)
def copie_drive(request: HttpRequest) -> HttpResponse:
    if request.method == "POST":
        n = copie.riprova_adesso()
        messages.success(
            request,
            "Timone riprova entro qualche minuto." if n else "Non c'è nessuna copia da riprovare.",
        )
        return redirect("note_spese:copie")
    return render(
        request,
        "note_spese/copie.html",
        {**copie.situazione(), "breadcrumb_items": _percorso(("Copie su Drive", ""))},
    )


@richiede(_e_amministratore)
def riepilogo(request: HttpRequest) -> HttpResponse:
    attuali = Impostazioni.correnti()
    form = RiepilogoForm(
        request.POST or None,
        initial={"giorni": attuali.riepilogo_giorni, "ora": attuali.riepilogo_ora},
    )
    if request.method == "POST" and form.is_valid():
        cambia_riepilogo(request.user, **form.cleaned_data)
        messages.success(request, "Riepilogo salvato.")
        return redirect("core:impostazioni")
    return _modulo(
        request,
        "Riepilogo delle note spese",
        form,
        spiegazione="Un'email alla segreteria e a chi autorizza con ciò che aspetta. Parte solo se "
        "c'è qualcosa da fare.",
        breadcrumb_items=[
            {"label": "Impostazioni", "url": reverse("core:impostazioni")},
            {"label": "Riepilogo delle note spese", "url": ""},
        ],
    )
