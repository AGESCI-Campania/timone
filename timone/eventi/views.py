"""Pagine della segreteria sugli eventi. Elenco e pagina dell'evento sono nel modulo dei bilanci."""

from django.contrib import messages
from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.text import slugify
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST, require_safe

from timone.accounts.permessi import e_segreteria, richiede
from timone.core.storico import di, registra

from . import importa, impostazioni, services
from .forms import CaricaForm, EmailForm, EventoForm, ImpostazioniForm, TipoForm
from .models import DelegaEvento, Evento, ImportEventi, ImpostazioniEventi, TipoEvento
from .services import RegolaViolata

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@richiede(e_segreteria)
def modifica(request: HttpRequest, pk: int | None = None) -> HttpResponse:
    evento = get_object_or_404(Evento.objects.correnti(), pk=pk) if pk else None
    form = EventoForm(request.POST or None, evento=evento)
    if request.method == "POST" and form.is_valid():
        try:
            salvato = services.salva_evento(
                evento, form.dati_evento(), form.persone, utente=request.user
            )
        except RegolaViolata as errore:
            form.add_error(None, str(errore))
        else:
            messages.success(request, "Evento salvato.")
            return redirect("bilanci:evento", pk=salvato.pk)
    return render(request, "eventi/modifica.html", {"form": form, "evento": evento})


# --- Import ----------------------------------------------------------------------------------


@richiede(e_segreteria)
@require_safe
def modello(request: HttpRequest) -> HttpResponse:
    risposta = HttpResponse(importa.modello(), content_type=XLSX)
    risposta["Content-Disposition"] = 'attachment; filename="eventi-modello.xlsx"'
    return risposta


@richiede(e_segreteria)
def carica(request: HttpRequest) -> HttpResponse:
    form = CaricaForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        file = form.cleaned_data["file"]
        try:
            importa.leggi(file)
        except importa.FileNonValido as errore:
            form.add_error("file", str(errore))
        else:
            file.seek(0)
            caricato = ImportEventi(caricato_da=request.user)  # type: ignore[misc]
            caricato.file.save("eventi.xlsx", ContentFile(file.read()))
            return redirect("eventi:anteprima", pk=caricato.pk)
    recenti = ImportEventi.objects.select_related("caricato_da__capo")[:10]
    return render(request, "eventi/carica.html", {"form": form, "recenti": recenti})


@richiede(e_segreteria)
def anteprima(request: HttpRequest, pk: int) -> HttpResponse:
    caricato = get_object_or_404(ImportEventi, pk=pk, stato=ImportEventi.Stato.ANTEPRIMA)
    if request.method == "POST":
        try:
            if "annulla" in request.POST:
                importa.annulla(caricato, utente=request.user)
                messages.info(request, "Caricamento annullato: nessun evento è cambiato.")
            else:
                esito = importa.conferma(
                    caricato, request.POST.get("impronta", ""), utente=request.user
                )
                messages.success(
                    request, f"Eventi nuovi: {esito['nuovi']}. Aggiornati: {esito['aggiornati']}."
                )
        except RegolaViolata as errore:
            messages.error(request, str(errore))
            return redirect("eventi:anteprima", pk=pk)
        return redirect("bilanci:elenco")
    with caricato.file.open("rb") as file:
        voci = importa.analizza(importa.leggi(file))
    contesto = {
        "caricato": caricato,
        "voci": voci,
        "impronta": importa.impronta(voci),
        "con_anomalie": sum(bool(v.anomalie) for v in voci),
        "nuovi": sum(v.evento is None for v in voci),
        "aggiornati": sum(v.evento is not None for v in voci),
    }
    return render(request, "eventi/anteprima.html", contesto)


# --- Eventi creati dai capi ------------------------------------------------------------------


@richiede(e_segreteria)
@require_safe
def da_convalidare(request: HttpRequest) -> HttpResponse:
    eventi = (
        Evento.objects.correnti()  # type: ignore[attr-defined]
        .filter(convalidato=False)
        .select_related("creato_da__capo")
        .order_by("creato_il")
    )
    return render(request, "eventi/da_convalidare.html", {"eventi": eventi})


@richiede(e_segreteria)
@require_POST
def convalida(request: HttpRequest, pk: int) -> HttpResponse:
    evento = get_object_or_404(Evento, pk=pk)
    try:
        services.convalida(evento, utente=request.user)
        messages.success(request, f"«{evento.titolo}» è convalidato.")
    except RegolaViolata as errore:
        messages.error(request, str(errore))
    return redirect("eventi:da_convalidare")


@richiede(e_segreteria)
def unisci(request: HttpRequest, pk: int) -> HttpResponse:
    evento = get_object_or_404(Evento.objects.correnti(), pk=pk, convalidato=False)
    if request.method == "POST":
        scelto = request.POST.get("destinazione", "")
        destinazione = get_object_or_404(Evento, pk=int(scelto) if scelto.isdecimal() else 0)
        try:
            services.unisci(evento, destinazione, utente=request.user)
        except RegolaViolata as errore:
            messages.error(request, str(errore))
            return redirect("eventi:unisci", pk=pk)
        messages.success(request, f"Evento unito a «{destinazione.titolo}».")
        return redirect("eventi:da_convalidare")
    cerca = request.GET.get("cerca", evento.titolo).strip()
    altri = Evento.objects.correnti().exclude(pk=pk)  # type: ignore[attr-defined]
    for parola in cerca.split():
        altri = altri.filter(Q(titolo__icontains=parola) | Q(codice_buonacaccia=parola))
    return render(
        request, "eventi/unisci.html", {"evento": evento, "cerca": cerca, "altri": altri[:30]}
    )


# --- Deleghe da sistemare --------------------------------------------------------------------


@richiede(e_segreteria)
def deleghe(request: HttpRequest) -> HttpResponse:
    aperte = (
        DelegaEvento.objects.attive()  # type: ignore[attr-defined]
        .filter(email_da_indicare=True)
        .select_related("capocampo__evento", "capocampo__capo", "delegato")
        .order_by("creata_il")
    )
    form = EmailForm(request.POST or None)
    if request.method == "POST":
        scelta = request.POST.get("delega", "")
        delega = get_object_or_404(aperte, pk=int(scelta) if scelta.isdecimal() else 0)
        if form.is_valid():
            try:
                services.sistema_delega(delega, form.cleaned_data["email"], utente=request.user)
                messages.success(request, "Email registrata: la persona riceverà l'invito.")
            except RegolaViolata as errore:
                messages.error(request, str(errore))
        else:
            messages.error(request, "Indica un'email valida.")
        return redirect("eventi:deleghe")
    return render(request, "eventi/deleghe.html", {"deleghe": aperte, "form": form})


# --- Tipi e impostazioni ---------------------------------------------------------------------


@richiede(e_segreteria)
@require_safe
def tipi(request: HttpRequest) -> HttpResponse:
    return render(request, "eventi/tipi.html", {"tipi": TipoEvento.objects.all()})


@richiede(e_segreteria)
def tipo(request: HttpRequest, pk: int | None = None) -> HttpResponse:
    riga = get_object_or_404(TipoEvento, pk=pk) if pk else None
    form = TipoForm(request.POST or None, instance=riga)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            nuovo = form.save(commit=False)
            if riga is None:
                nuovo.codice = _codice_libero(nuovo.nome)
            nuovo.save()
            registra(
                "tipo_evento.salvato",
                nuovo,
                utente=request.user,
                nome=nuovo.nome,
                variante=nuovo.variante,
                attivo=nuovo.attivo,
            )
        messages.success(request, "Tipo di evento salvato.")
        return redirect("eventi:tipi")
    return render(request, "eventi/tipo.html", {"form": form, "tipo": riga})


def _codice_libero(nome: str) -> str:
    base = slugify(nome)[:24] or "tipo"
    codice, n = base, 2
    while TipoEvento.objects.filter(codice=codice).exists():
        codice, n = f"{base}-{n}", n + 1
    return codice


@sensitive_post_parameters("iban")
@richiede(e_segreteria)
def impostazioni_modulo(request: HttpRequest) -> HttpResponse:
    riga = ImpostazioniEventi.correnti()
    presente = bool(riga.iban_regione_cifrato)
    form = ImpostazioniForm(request.POST or None, instance=riga)
    if request.method == "POST" and form.is_valid():
        impostazioni.salva(
            intestatario=form.cleaned_data["intestatario_regione"],
            url_buonacaccia=form.cleaned_data["url_buonacaccia"],
            iban=form.cleaned_data["iban"],
            togli_iban=form.cleaned_data["togli_iban"],
            utente=request.user,
        )
        messages.success(request, "Impostazioni salvate.")
        return redirect("eventi:impostazioni")
    contesto = {"form": form, "iban_presente": presente, "storico": di(riga)[:20]}
    return render(request, "eventi/impostazioni.html", contesto)
