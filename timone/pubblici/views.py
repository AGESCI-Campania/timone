"""Pagine dei pubblici e dell'import di Rover e Scolte. Regole e permessi sono in `services.py`."""

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe

from timone.accounts.permessi import e_segreteria, richiede

from . import criteri, services
from .forms import BlocchiFormSet, CaricaGiovaniForm, PubblicoForm, criteri_da
from .models import ImportGiovani, Pubblico
from .ricerca_soci import FileNonValido

PER_PAGINA = 50


def _testo(errore: ValidationError) -> str:
    return " ".join(errore.messages)


def _numero(request: HttpRequest, pubblico: Pubblico) -> str:
    return services.numero_visibile(
        request.user, services.numero_previsto(pubblico), minori=pubblico.minori
    )


@richiede(services.gestisce_pubblici)
@require_safe
def elenco(request: HttpRequest) -> HttpResponse:
    righe = [
        {
            "pubblico": p,
            "descrizione": services.descrizione(p),
            "numero": _numero(request, p),
            "in_uso": services.in_uso(p),
            "modificabile": services.puo_modificare(request.user, p),
        }
        for p in services.visibili(request.user)
    ]
    segreteria = e_segreteria(request.user)
    totale = len(righe)
    usati = sum(1 for riga in righe if riga["in_uso"])
    # Riquadri: (numero, etichetta, indirizzo, icona, tono)
    numeri = [
        (totale, "Pubblico" if totale == 1 else "Pubblici", "", "people", ""),
        (usati, "Pubblico in uso" if usati == 1 else "Pubblici in uso", "", "check-circle", ""),
    ]
    if segreteria:
        giovani = services.giovani_visibili(request.user).filter(attivo=True).count()
        numeri.append(
            (
                giovani,
                "Rover o Scolta nell'elenco" if giovani == 1 else "Rover e Scolte nell'elenco",
                reverse("pubblici:giovani"),
                "person-badge",
                "",
            )
        )
    return render(
        request,
        "pubblici/elenco.html",
        {"righe": righe, "numeri": numeri, "segreteria": segreteria},
    )


@richiede(services.gestisce_pubblici)
def modifica(request: HttpRequest, pk: int | None = None) -> HttpResponse:
    """Crea o modifica. «Aggiungi un'alternativa» e «Calcola» rimostrano la pagina senza salvare."""
    pubblico = get_object_or_404(services.visibili(request.user), pk=pk) if pk else Pubblico()
    if pk and not services.puo_modificare(request.user, pubblico):
        raise PermissionDenied
    numero = descrizione = None
    if request.method == "POST":
        dati = request.POST.copy()
        if "aggiungi" in dati:
            totale = str(dati.get("form-TOTAL_FORMS", ""))
            dati["form-TOTAL_FORMS"] = str(int(totale) + 1) if totale.isdecimal() else "1"
        form = PubblicoForm(dati, instance=pubblico)
        blocchi = BlocchiFormSet(dati)
        if form.is_valid() and blocchi.is_valid() and "aggiungi" not in dati:
            bozza = form.save(commit=False)
            bozza.criteri = criteri_da(blocchi)
            try:
                if "calcola" in dati:
                    criteri.valida(bozza.criteri, bozza.destinatari)
                    numero, descrizione = _numero(request, bozza), services.descrizione(bozza)
                else:
                    services.salva(bozza, utente=request.user)
                    messages.success(
                        request,
                        f"Pubblico salvato. Destinatari previsti: {_numero(request, bozza)}.",
                    )
                    return redirect("pubblici:elenco")
            except ValidationError as errore:
                form.add_error(None, _testo(errore))
    else:
        form = PubblicoForm(instance=pubblico)
        blocchi = BlocchiFormSet(initial=pubblico.criteri.get("blocchi", []))
    return render(
        request,
        "pubblici/modifica.html",
        {
            "form": form,
            "blocchi": blocchi,
            "pubblico": pubblico if pk else None,
            "in_uso": bool(pk) and services.in_uso(pubblico),
            "numero": numero,
            "descrizione": descrizione,
            "altre_possibili": blocchi.total_form_count() < criteri.MASSIMO_BLOCCHI,
        },
    )


@richiede(services.gestisce_pubblici)
@require_POST
def elimina(request: HttpRequest, pk: int) -> HttpResponse:
    pubblico = get_object_or_404(services.visibili(request.user), pk=pk)
    try:
        services.elimina(pubblico, utente=request.user)
        messages.success(request, "Pubblico eliminato.")
    except ValidationError as errore:
        messages.error(request, _testo(errore))
    return redirect("pubblici:elenco")


# --- Rover e Scolte: solo segreteria e amministratore ---------------------------


@richiede(e_segreteria)
@never_cache
def giovani(request: HttpRequest) -> HttpResponse:
    form = CaricaGiovaniForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        file = form.cleaned_data["file"]
        if file.size > services.DIMENSIONE_MASSIMA:
            form.add_error("file", "Il file è troppo grande.")
        else:
            try:
                nuova = services.prepara_import(file.read(), utente=request.user)
                return redirect("pubblici:import", pk=nuova.pk)
            except FileNonValido as errore:
                form.add_error("file", str(errore))
    cerca = request.GET.get("cerca", "").strip()
    persone = services.cerca_giovani(services.giovani_visibili(request.user), cerca)
    return render(
        request,
        "pubblici/giovani.html",
        {
            "form": form,
            "cerca": cerca,
            "pagina": Paginator(persone, PER_PAGINA).get_page(request.GET.get("pagina")),
            "in_sospeso": ImportGiovani.objects.filter(stato=ImportGiovani.Stato.ANTEPRIMA).first(),
            "ultimo": ImportGiovani.objects.filter(stato=ImportGiovani.Stato.CONFERMATO).first(),
        },
    )


@richiede(e_segreteria)
@never_cache
def importazione(request: HttpRequest, pk: int) -> HttpResponse:
    voce = get_object_or_404(ImportGiovani, pk=pk)
    if request.method == "POST":
        try:
            if "conferma" in request.POST:
                services.conferma_import(pk, utente=request.user)
                messages.success(request, "Import confermato: Rover e Scolte sono aggiornati.")
            else:
                services.annulla_import(pk, utente=request.user)
                messages.success(request, "Import annullato: non è stato salvato niente.")
        except ValidationError as errore:
            messages.error(request, _testo(errore))
        return redirect("pubblici:giovani")
    riepilogo = voce.riepilogo
    return render(
        request,
        "pubblici/import.html",
        {
            "voce": voce,
            "riepilogo": riepilogo,
            "persone": Paginator(voce.righe, PER_PAGINA).get_page(request.GET.get("pagina")),
            "da_confermare": voce.stato == ImportGiovani.Stato.ANTEPRIMA,
            "molti_escono": riepilogo.get("non_piu_presenti", 0) * 5
            > riepilogo.get("attivi_prima", 0),
        },
    )
