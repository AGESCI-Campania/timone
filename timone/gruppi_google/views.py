"""Pagine delle mailing list. La redazione vede solo l'elenco, con nomi e numeri."""

from collections.abc import Callable
from typing import Any

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST, require_safe

from timone.accounts.permessi import e_segreteria, richiede
from timone.pubblici import services as servizi_pubblici
from timone.pubblici.services import numero_visibile

from . import ragazzi_xlsx, services, temporanee
from .aggiornamento import mancanze
from .client import ErroreGoogle
from .forms import ChiusuraForm, CollegaForm, FileForm, ListaForm, TemporaneaForm
from .models import FileRagazzi, ListaDistrutta, MailingList
from .ragazzi_xlsx import FileNonValido

ERRORI = (ValidationError, ErroreGoogle, FileNonValido)
ESITI_MOSTRATI = 20


def _testo(errore: Exception) -> str:
    return " ".join(errore.messages) if isinstance(errore, ValidationError) else str(errore)


def _lista(request: HttpRequest, pk: int) -> MailingList:
    return get_object_or_404(services.visibili(request.user), pk=pk)


def _numeri(utente: Any, liste: list[MailingList]) -> list[tuple[int, str, str, str, str]]:
    """Riquadri dell'elenco: (numero, etichetta, indirizzo, icona, tono).

    Lo stato delle liste si conta solo per chi lo vede nella tabella: segreteria e amministratore.
    """
    totale = len(liste)
    numeri = [(totale, "Mailing list", "", "at", "")]
    if e_segreteria(utente):
        accese = sum(1 for x in liste if x.accesa and not x.in_distruzione_dal)
        # Gli stessi casi del segnale «da controllare» o «aspetta la tua conferma» della tabella
        ferme = sum(
            1 for x in liste if not x.in_distruzione_dal and (x.da_riconfermare or x.problema)
        )
        numeri += [
            (accese, "Lista accesa" if accese == 1 else "Liste accese", "", "check-circle", ""),
            (
                ferme,
                "Lista da controllare" if ferme == 1 else "Liste da controllare",
                "",
                "exclamation-triangle",
                "urgente" if ferme else "",
            ),
        ]
    if servizi_pubblici.gestisce_pubblici(utente):
        pubblici = servizi_pubblici.visibili(utente).count()
        numeri.append(
            (
                pubblici,
                "Pubblico" if pubblici == 1 else "Pubblici",
                reverse("pubblici:elenco"),
                "people",
                "",
            )
        )
    return numeri


@richiede(services.vede_liste)
@require_safe
@never_cache
def elenco(request: HttpRequest) -> HttpResponse:
    segreteria = e_segreteria(request.user)
    liste: Any = services.visibili(request.user)  # con `quanti`, aggiunto dalla query
    righe = [
        {"lista": lista, "membri": numero_visibile(request.user, lista.quanti, minori=lista.minori)}
        for lista in liste
    ]
    return render(
        request,
        "gruppi_google/elenco.html",
        {
            "righe": righe,
            "numeri": _numeri(request.user, [riga["lista"] for riga in righe]),
            "segreteria": segreteria,
            "mancanze": mancanze() if segreteria else [],
            "distrutte": ListaDistrutta.objects.all()[:ESITI_MOSTRATI] if segreteria else [],
        },
    )


@richiede(e_segreteria)
@require_POST
def collegamento(request: HttpRequest) -> HttpResponse:
    problemi = services.controlla_collegamento(utente=request.user)
    for problema in problemi:
        messages.error(request, problema)
    if not problemi:
        messages.success(request, "Il collegamento con Google funziona.")
    return redirect("gruppi_google:elenco")


@richiede(e_segreteria)
@require_safe
def modello(request: HttpRequest) -> HttpResponse:
    risposta = HttpResponse(ragazzi_xlsx.modello(), content_type=ragazzi_xlsx.TIPO)
    risposta["Content-Disposition"] = 'attachment; filename="modello-esploratori-e-guide.xlsx"'
    return risposta


# --- Creare e cambiare --------------------------------------------------------------

TIPI: dict[str, tuple[type[ListaForm], str]] = {
    "nuova": (ListaForm, "Nuova mailing list"),
    "collega": (CollegaForm, "Collega un gruppo che c'è già su Google"),
    "temporanea": (TemporaneaForm, "Nuova lista temporanea per Esploratori e Guide"),
}


@richiede(e_segreteria)
def crea(request: HttpRequest, tipo: str) -> HttpResponse:
    classe, titolo = TIPI[tipo]
    form = classe(request.POST or None)
    if request.method == "POST" and form.is_valid():
        lista = MailingList(**form.cleaned_data, adottata=tipo == "collega")
        try:
            services.crea(lista, utente=request.user)
            messages.success(request, "Lista creata. È ancora spenta: su Google non c'è nulla.")
            return redirect("gruppi_google:lista", pk=lista.pk)
        except ValidationError as errore:
            form.add_error(None, _testo(errore))
    return render(request, "gruppi_google/modifica.html", {"form": form, "titolo": titolo})


@richiede(e_segreteria)
def modifica(request: HttpRequest, pk: int) -> HttpResponse:
    lista = _lista(request, pk)
    iniziali = {
        "nome": lista.nome,
        "indirizzo": lista.indirizzo,
        "profilo": lista.profilo,
        "pubblico": lista.pubblico,
    }
    form = ListaForm(request.POST or None, initial=iniziali)
    if lista.temporanea:
        del form.fields["pubblico"], form.fields["profilo"]
    if not lista.mai_accesa:
        form.fields["indirizzo"].disabled = True
        form.fields["indirizzo"].help_text = "Non si cambia dopo la prima accensione."
    if request.method == "POST" and form.is_valid():
        try:
            services.modifica(lista, **{**iniziali, **form.cleaned_data}, utente=request.user)
            messages.success(request, "Modifiche salvate.")
            return redirect("gruppi_google:lista", pk=pk)
        except ValidationError as errore:
            form.add_error(None, _testo(errore))
    return render(
        request,
        "gruppi_google/modifica.html",
        {"form": form, "titolo": f"Modifica «{lista.nome}»", "lista": lista},
    )


@richiede(e_segreteria)
@never_cache
@require_safe
def dettaglio(request: HttpRequest, pk: int) -> HttpResponse:
    lista = _lista(request, pk)
    contesto: dict[str, Any] = {
        "lista": lista,
        "mancanze": mancanze(),
        "esiti": lista.esiti.all()[:ESITI_MOSTRATI],
        "esclusi": services.esclusi(lista, utente=request.user),
    }
    if lista.data_chiusura is not None:
        contesto |= {
            "distruzione": temporanee.data_distruzione(lista.data_chiusura),
            "form_file": FileForm(),
            "form_chiusura": ChiusuraForm(attuale=lista.data_chiusura),
            "da_confermare": lista.file.filter(confermato_il__isnull=True).first(),
            "quanti_ragazzi": lista.ragazzi.count(),
        }
    return render(request, "gruppi_google/lista.html", contesto)


@richiede(e_segreteria)
@never_cache
@require_safe
def membri(request: HttpRequest, pk: int) -> HttpResponse:
    lista = _lista(request, pk)
    righe, senza_email = services.righe_membri(lista, utente=request.user)
    return render(
        request,
        "gruppi_google/membri.html",
        {"lista": lista, "righe": righe, "senza_email": senza_email},
    )


@richiede(e_segreteria)
@never_cache
def anteprima(request: HttpRequest, pk: int) -> HttpResponse:
    """L'elenco letto da Google, da vedere prima di accendere o di sbloccare una lista."""
    lista = _lista(request, pk)
    if request.method == "POST":
        try:
            services.accendi(
                lista,
                request.POST.get("firma", ""),
                utente=request.user,
                cambia_impostazioni="cambia_impostazioni" in request.POST,
            )
        except ERRORI as errore:
            messages.error(request, _testo(errore))
            return redirect("gruppi_google:anteprima", pk=pk)
        messages.success(
            request, "Confermato. L'aggiornamento parte entro qualche minuto: l'esito è qui sotto."
        )
        return redirect("gruppi_google:lista", pk=pk)
    try:
        vista = services.anteprima(lista, utente=request.user)
    except ERRORI as errore:
        messages.error(request, _testo(errore))
        return redirect("gruppi_google:lista", pk=pk)
    return render(request, "gruppi_google/anteprima.html", {"lista": lista, "vista": vista})


# --- Pulsanti -------------------------------------------------------------------------


def _azione(
    esegui: Callable[[HttpRequest, MailingList], str], destinazione: str = "gruppi_google:lista"
) -> Callable[..., Any]:
    """Un pulsante della pagina di una lista: esegue, lo dice e torna alla pagina."""

    @richiede(e_segreteria)
    @require_POST
    def view(request: HttpRequest, pk: int) -> HttpResponse:
        try:
            messages.success(request, esegui(request, _lista(request, pk)))
        except ERRORI as errore:
            messages.error(request, _testo(errore))
        if not MailingList.objects.filter(pk=pk).exists():
            return redirect("gruppi_google:elenco")
        return redirect(destinazione, pk=pk)

    return view


def _spegni(request: HttpRequest, lista: MailingList) -> str:
    services.spegni(lista, utente=request.user)
    return "La lista non si aggiorna più. Il gruppo resta su Google com'è."


def _aggiorna(request: HttpRequest, lista: MailingList) -> str:
    services.aggiorna_adesso(lista, utente=request.user)
    return "L'aggiornamento parte entro qualche minuto."


def _rimuovi(request: HttpRequest, lista: MailingList) -> str:
    services.rimuovi(lista, utente=request.user)
    return "Lista rimossa da Timone. Un eventuale gruppo su Google resta com'è."


def _numero(request: HttpRequest, nome: str) -> int:
    valore = request.POST.get(nome, "")
    return int(valore) if valore.isdecimal() and len(valore) < 19 else 0


def _escludi(request: HttpRequest, lista: MailingList) -> str:
    services.escludi(
        lista, request.POST.get("tipo", ""), _numero(request, "persona"), utente=request.user
    )
    return "La persona resta fuori dalla lista finché non viene riammessa."


def _riammetti(request: HttpRequest, lista: MailingList) -> str:
    services.riammetti(lista, _numero(request, "escluso"), utente=request.user)
    return "La persona può tornare nella lista."


def _chiusura(request: HttpRequest, lista: MailingList) -> str:
    if lista.data_chiusura is None:
        raise ValidationError("Non è una lista temporanea.")
    form = ChiusuraForm(request.POST, attuale=lista.data_chiusura)
    if not form.is_valid():
        raise ValidationError("La data non è valida.")
    temporanee.sposta_chiusura(lista, form.cleaned_data["data_chiusura"], utente=request.user)
    return "Data di chiusura spostata."


spegni = _azione(_spegni)
aggiorna = _azione(_aggiorna)
rimuovi = _azione(_rimuovi)
escludi = _azione(_escludi, "gruppi_google:membri")
riammetti = _azione(_riammetti)
chiusura = _azione(_chiusura)


# --- File di Esploratori e Guide ----------------------------------------------------------


@richiede(e_segreteria)
@require_POST
def carica_file(request: HttpRequest, pk: int) -> HttpResponse:
    lista = _lista(request, pk)
    form = FileForm(request.POST, request.FILES)
    try:
        if not form.is_valid():
            raise ValidationError("Scegli il file da caricare.")
        file = form.cleaned_data["file"]
        if file.size > ragazzi_xlsx.DIMENSIONE_MASSIMA:
            raise FileNonValido("Il file è troppo grande.")
        caricato = temporanee.carica(lista, file.read(), utente=request.user)
    except ERRORI as errore:
        messages.error(request, _testo(errore))
        return redirect("gruppi_google:lista", pk=pk)
    return redirect("gruppi_google:file", pk=pk, file=caricato.pk)


@richiede(e_segreteria)
@never_cache
def file_ragazzi(request: HttpRequest, pk: int, file: int) -> HttpResponse:
    """Anteprima del file caricato, poi conferma o annullamento."""
    lista = _lista(request, pk)
    caricato = get_object_or_404(FileRagazzi, pk=file, lista=lista, confermato_il__isnull=True)
    if request.method == "POST":
        try:
            if "conferma" in request.POST:
                quanti = temporanee.conferma(caricato, utente=request.user)
                messages.success(request, f"File confermato. Persone nella lista: {quanti}.")
            else:
                temporanee.annulla(caricato, utente=request.user)
                messages.success(request, "File scartato: non è stato salvato niente.")
        except ERRORI as errore:
            messages.error(request, _testo(errore))
        return redirect("gruppi_google:lista", pk=pk)
    lettura = temporanee.rileggi(caricato)
    codici = {r.codice_socio for r in lettura.righe}
    return render(
        request,
        "gruppi_google/file.html",
        {
            "lista": lista,
            "lettura": lettura,
            "tolti": lista.ragazzi.exclude(codice_socio__in=codici).count(),
        },
    )
