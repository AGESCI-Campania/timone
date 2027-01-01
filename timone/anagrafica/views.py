"""Anagrafica, import, doppioni e incarichi: solo segreteria e amministratore."""

from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import formats, timezone
from django.views.decorators.http import require_POST

from timone.accounts.permessi import e_segreteria, richiede
from timone.core.anno import etichetta as anno_in_lettere
from timone.core.models import Storico
from timone.core.storico import di as storico_di
from timone.core.storico import registra
from timone.organizzazione.models import Zona

from . import doppioni, importazione, incarichi
from .forms import (
    FormAltroCodice,
    FormEsterno,
    FormFineIncarico,
    FormImport,
    FormIncarico,
    FormTipo,
)
from .lettore import FileNonValido
from .models import (
    BeneficiarioEsterno,
    Censimento,
    ImportAnagrafica,
    Incarico,
    PossibileDoppione,
    TipoIncarico,
    visibili,
)

PER_PAGINA = 50


@richiede(e_segreteria)
def panoramica(request: HttpRequest) -> HttpResponse:
    attivi = visibili(request.user).attivi().count()
    vacanti = sum(q.vacanti for q in incarichi.quadro())
    da_controllare = doppioni.da_controllare().count()
    ultimo = (
        ImportAnagrafica.objects.filter(stato=ImportAnagrafica.Stato.CONFERMATO)
        .order_by("-concluso_il")
        .first()
    )
    if ultimo:
        quando = formats.date_format(timezone.localtime(ultimo.concluso_il), "d/m/Y")
        anno = anno_in_lettere(ultimo.anno_scout) if ultimo.anno_scout else ""
        testo_import = f"Ultimo: {quando}" + (f", anno scout {anno}" if anno else "")
    else:
        testo_import = "Nessun import finora"
    # Riquadri: (numero, etichetta, indirizzo, icona, tono)
    numeri = (
        (attivi, "Capo attivo" if attivi == 1 else "Capi attivi", "anagrafica:capi", "people"),
        (
            vacanti,
            "Posto vacante negli incarichi regionali"
            if vacanti == 1
            else "Posti vacanti negli incarichi regionali",
            "anagrafica:incarichi",
            "person-badge",
        ),
        (
            da_controllare,
            "Possibile doppione da controllare"
            if da_controllare == 1
            else "Possibili doppioni da controllare",
            "anagrafica:doppioni",
            "search",
        ),
    )
    pagine = (
        ("Zone", "organizzazione:zone", "geo-alt"),
        ("Gruppi", "organizzazione:gruppi", "diagram-3"),
        (
            "Beneficiari esterni: persone non socie a cui si rimborsano le spese",
            "anagrafica:esterni",
            "person-circle",
        ),
        (f"Import da BuonaStrada. {testo_import}", "anagrafica:import_elenco", "cloud-upload"),
    )
    contesto = {
        "numeri": [(n, testo, reverse(url), icona, "") for n, testo, url, icona in numeri],
        "pagine": [(None, testo, reverse(url), icona, "") for testo, url, icona in pagine],
        "in_attesa": ImportAnagrafica.objects.filter(
            stato=ImportAnagrafica.Stato.ANTEPRIMA
        ).first(),
    }
    return render(request, "anagrafica/panoramica.html", contesto)


# --- Capi -------------------------------------------------------------------------------------

STATI = (("attivi", "Attivi"), ("non-attivi", "Non attivi"), ("tutti", "Tutti"))


@richiede(e_segreteria)
def capi(request: HttpRequest) -> HttpResponse:
    q, zona = request.GET.get("q", "").strip(), request.GET.get("zona", "")
    stato = request.GET.get("stato", "attivi")
    elenco = visibili(request.user).con_censimento().select_related("codice_valido")
    if stato == "non-attivi":
        elenco = elenco.filter(attivo=False)
    elif stato != "tutti":
        stato, elenco = "attivi", elenco.filter(attivo=True)
    if zona == "regionale":
        elenco = elenco.filter(cens_gruppo__isnull=False, cens_zona__isnull=True)
    elif zona.isdecimal():
        elenco = elenco.filter(cens_zona=int(zona))
    pagina = Paginator(elenco.cerca(q), PER_PAGINA).get_page(request.GET.get("pagina"))
    censimenti = Censimento.objects.select_related("gruppo__zona").in_bulk(
        [c.cens_id for c in pagina if c.cens_id]
    )
    contesto = {
        "pagina": pagina,
        "righe": [(c, censimenti.get(c.cens_id)) for c in pagina],
        "q": q,
        "zona_scelta": zona,
        "stato_scelto": stato,
        "stati": STATI,
        "zone": Zona.objects.all(),
    }
    return render(request, "anagrafica/capi.html", contesto)


@richiede(e_segreteria)
def capo(request: HttpRequest, pk: int) -> HttpResponse:
    questo = get_object_or_404(visibili(request.user).select_related("codice_valido"), pk=pk)
    codici = list(questo.codici.all())
    oggi = timezone.localdate()
    uniti = [str(p) for p in questo.uniti.values_list("pk", flat=True)]
    contesto = {
        "capo": questo,
        "censimento": questo.censimento,
        "codici": codici,
        "censimenti": Censimento.objects.filter(codice__in=codici).select_related(
            "gruppo__zona", "codice"
        ),
        "incarichi": questo.incarichi.select_related("tipo").order_by("-dal"),
        "oggi": oggi,
        "doppioni": PossibileDoppione.objects.filter(
            Q(codice_a__in=codici) | Q(codice_b__in=codici)
        ).select_related("codice_a", "codice_b"),
        "form_codice": FormAltroCodice(),
        "storico": (
            storico_di(questo)
            | Storico.objects.filter(
                tipo_oggetto__app_label="anagrafica",
                tipo_oggetto__model="capo",
                id_oggetto__in=uniti,
            ).select_related("utente", "utente_reale")
        )[:100],
    }
    return render(request, "anagrafica/capo.html", contesto)


# --- Import -----------------------------------------------------------------------------------


@richiede(e_segreteria)
def import_elenco(request: HttpRequest) -> HttpResponse:
    form = FormImport(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        try:
            nuovo = importazione.carica(form.cleaned_data["file"], request.user)
        except (FileNonValido, importazione.ImportNonPossibile) as errore:
            form.add_error("file", str(errore))
        else:
            return redirect("anagrafica:import", nuovo.pk)
    elenco = ImportAnagrafica.objects.select_related("caricato_da")
    contesto = {
        "form": form,
        "in_attesa": elenco.filter(stato=ImportAnagrafica.Stato.ANTEPRIMA).first(),
        "pagina": Paginator(elenco, PER_PAGINA).get_page(request.GET.get("pagina")),
    }
    return render(request, "anagrafica/import_elenco.html", contesto)


RIEPILOGO = (
    ("righe", "Capi letti"),
    ("nuovi", "Capi nuovi"),
    ("aggiornati", "Capi con dati cambiati"),
    ("riattivati", "Capi di nuovo attivi"),
    ("disattivati", "Capi diventati non attivi"),
    ("censimenti_nuovi", "Censimenti aggiunti"),
    ("censimenti_cambiati", "Censimenti modificati"),
    ("zone_nuove", "Zone nuove"),
    ("gruppi_nuovi", "Gruppi nuovi"),
    ("gruppi_cambiati", "Gruppi con nome o zona diversi"),
    ("anomalie", "Anomalie"),
    ("righe_escluse", "Righe non importate"),
    ("doppioni", "Possibili doppioni segnalati"),
)


@richiede(e_segreteria)
def import_dettaglio(request: HttpRequest, pk: int) -> HttpResponse:
    questo = get_object_or_404(ImportAnagrafica.objects.select_related("caricato_da"), pk=pk)
    contesto: dict = {"importazione": questo}
    if questo.stato == ImportAnagrafica.Stato.ANTEPRIMA:
        try:
            piano = importazione.piano_di(questo)
        except (FileNonValido, importazione.ImportNonPossibile) as errore:
            contesto["errore"] = str(errore)
        else:
            nomi_zone = {str(z.pk): z.nome for z in Zona.objects.all()}
            nomi_zone |= {**dict(piano.zone_nuove), "": "Comitato regionale"}
            contesto |= {
                "piano": piano,
                "gruppi_nuovi": [(g, nomi_zone[g.zona]) for g in piano.gruppi_nuovi],
                "con_incarico": [p for p in piano.disattivati if p.con_incarico],
            }
        return render(request, "anagrafica/import_anteprima.html", contesto)
    contesto["numeri"] = [
        (etichetta, questo.riepilogo[chiave])
        for chiave, etichetta in RIEPILOGO
        if chiave in questo.riepilogo
    ]
    return render(request, "anagrafica/import_dettaglio.html", contesto)


@require_POST
@richiede(e_segreteria)
def import_conferma(request: HttpRequest, pk: int) -> HttpResponse:
    get_object_or_404(ImportAnagrafica, pk=pk)
    try:
        importazione.conferma(pk, request.POST.get("impronta", ""), request.user)
    except (FileNonValido, importazione.ImportNonPossibile) as errore:
        messages.error(request, str(errore))
    else:
        messages.success(request, "Import completato.")
    return redirect("anagrafica:import", pk)


@require_POST
@richiede(e_segreteria)
def import_annulla(request: HttpRequest, pk: int) -> HttpResponse:
    get_object_or_404(ImportAnagrafica, pk=pk)
    try:
        importazione.annulla(pk, request.user)
    except importazione.ImportNonPossibile as errore:
        messages.error(request, str(errore))
    else:
        messages.success(request, "Import annullato: non è cambiato niente.")
    return redirect("anagrafica:import_elenco")


# --- Possibili doppioni -----------------------------------------------------------------------


@richiede(e_segreteria)
def doppioni_elenco(request: HttpRequest) -> HttpResponse:
    decisi = (
        PossibileDoppione.objects.exclude(esito=PossibileDoppione.Esito.APERTO)
        .select_related("codice_a__capo", "codice_b__capo")
        .order_by("-deciso_il")
    )
    contesto = {
        "aperti": doppioni.da_controllare(),
        "pagina": Paginator(decisi, PER_PAGINA).get_page(request.GET.get("pagina")),
    }
    return render(request, "anagrafica/doppioni.html", contesto)


@richiede(e_segreteria)
def doppione(request: HttpRequest, pk: int) -> HttpResponse:
    questo = get_object_or_404(
        PossibileDoppione.objects.select_related(
            "codice_a__capo__codice_valido", "codice_b__capo__codice_valido"
        ),
        pk=pk,
    )
    persone = [questo.codice_a.capo, questo.codice_b.capo]
    anni = doppioni.anni_dei_codici(p.pk for p in persone)
    schede = [
        {
            "capo": p,
            "censimento": p.censimento,
            "anno": anni.get(p.codice_valido_id or 0, 0),
            "account": getattr(p, "utente", None),
            "incarichi": incarichi.incarichi_attivi(p),
        }
        for p in persone
    ]
    contesto = {
        "doppione": questo,
        "schede": schede,
        "stesso_anno": schede[0]["anno"] == schede[1]["anno"],
        "aperto": questo.esito == PossibileDoppione.Esito.APERTO and persone[0] != persone[1],
        "collegati": questo.esito == PossibileDoppione.Esito.COLLEGATI,
    }
    return render(request, "anagrafica/doppione.html", contesto)


@require_POST
@richiede(e_segreteria)
def doppione_decidi(request: HttpRequest, pk: int) -> HttpResponse:
    get_object_or_404(PossibileDoppione, pk=pk)
    decisione, vale = request.POST.get("decisione"), request.POST.get("vale", "")
    try:
        if decisione == "collega":
            resta = doppioni.collega(pk, request.user, vale=int(vale) if vale.isdecimal() else None)
            messages.success(request, "Codici collegati alla stessa persona.")
            return redirect("anagrafica:capo", resta.pk)
        if decisione == "diverse":
            doppioni.persone_diverse(pk, request.user)
            messages.success(request, "Segnate come persone diverse.")
            return redirect("anagrafica:doppioni")
        if decisione == "annulla":
            doppioni.annulla_collegamento(pk, request.user)
            messages.success(request, "Collegamento annullato.")
    except doppioni.CollegamentoNonPossibile as errore:
        messages.error(request, str(errore))
    return redirect("anagrafica:doppione", pk)


@require_POST
@richiede(e_segreteria)
def segnala_doppione(request: HttpRequest, pk: int) -> HttpResponse:
    questo = get_object_or_404(visibili(request.user).select_related("codice_valido"), pk=pk)
    form = FormAltroCodice(request.POST)
    try:
        if not form.is_valid():
            raise doppioni.CollegamentoNonPossibile("Il codice socio è un numero.")
        trovato = doppioni.segnala_a_mano(questo, form.cleaned_data["codice"])
    except doppioni.CollegamentoNonPossibile as errore:
        messages.error(request, str(errore))
        return redirect("anagrafica:capo", pk)
    return redirect("anagrafica:doppione", trovato.pk)


# --- Incarichi --------------------------------------------------------------------------------


@richiede(e_segreteria)
def incarichi_quadro(request: HttpRequest) -> HttpResponse:
    oggi = timezone.localdate()
    contesto = {
        "quadri": incarichi.quadro(oggi),
        "futuri": Incarico.objects.filter(dal__gt=oggi)
        .select_related("tipo", "capo")
        .order_by("dal"),
        "conclusi": Paginator(
            Incarico.objects.filter(al__lt=oggi).select_related("tipo", "capo").order_by("-al"),
            PER_PAGINA,
        ).get_page(request.GET.get("pagina")),
        "oggi": oggi,
    }
    return render(request, "anagrafica/incarichi.html", contesto)


@richiede(e_segreteria)
def incarico_assegna(request: HttpRequest, tipo: int) -> HttpResponse:
    """Prima si cerca il capo, poi si indicano le date: funziona anche senza JavaScript."""
    questo_tipo = get_object_or_404(TipoIncarico, pk=tipo, attivo=True)
    attivi = visibili(request.user).attivi().select_related("codice_valido")
    q, sesso = request.GET.get("q", "").strip(), request.GET.get("sesso", "")
    contesto: dict = {"tipo": questo_tipo, "q": q, "sesso": sesso if sesso in ("M", "F") else ""}
    scelto = request.GET.get("capo", "")
    if scelto.isdecimal():
        contesto["capo"] = persona = get_object_or_404(attivi, pk=int(scelto))
        form = FormIncarico(request.POST or None)
        if request.method == "POST" and form.is_valid():
            try:
                incarichi.assegna(
                    questo_tipo,
                    persona,
                    form.cleaned_data["dal"],
                    form.cleaned_data["al"],
                    request.user,
                )
            except incarichi.IncaricoNonValido as errore:
                form.add_error(None, str(errore))
            else:
                messages.success(request, f"Incarico assegnato a {persona.nome_completo}.")
                return redirect("anagrafica:incarichi")
        contesto["form"] = form
    elif q:
        if contesto["sesso"]:
            attivi = attivi.filter(sesso=contesto["sesso"])
        contesto["trovati"] = attivi.cerca(q)[:30]
    return render(request, "anagrafica/incarico_assegna.html", contesto)


@richiede(e_segreteria)
def incarico(request: HttpRequest, pk: int) -> HttpResponse:
    questo = get_object_or_404(Incarico.objects.select_related("tipo", "capo"), pk=pk)
    form = FormFineIncarico(request.POST or None, instance=questo)
    if request.method == "POST":
        try:
            if "elimina" in request.POST:
                incarichi.elimina_futuro(questo, request.user)
                messages.success(request, "Incarico eliminato.")
                return redirect("anagrafica:incarichi")
            if form.is_valid():
                incarichi.cambia_fine(questo, form.cleaned_data["al"], request.user)
                messages.success(request, "Incarico aggiornato.")
                return redirect("anagrafica:incarichi")
        except incarichi.IncaricoNonValido as errore:
            form.add_error(None, str(errore))
    contesto = {
        "incarico": questo,
        "form": form,
        "futuro": questo.dal > timezone.localdate(),
    }
    return render(request, "anagrafica/incarico.html", contesto)


@richiede(e_segreteria)
def tipi(request: HttpRequest) -> HttpResponse:
    return render(request, "anagrafica/tipi.html", {"tipi": TipoIncarico.objects.all()})


@richiede(e_segreteria)
def tipo(request: HttpRequest, pk: int | None = None) -> HttpResponse:
    questo = get_object_or_404(TipoIncarico, pk=pk) if pk else None
    form = FormTipo(request.POST or None, instance=questo)
    if request.method == "POST" and form.is_valid():
        try:
            incarichi.salva_tipo(form.save(commit=False), request.user)
        except incarichi.IncaricoNonValido as errore:
            form.add_error(None, str(errore))
        else:
            messages.success(request, "Tipo di incarico salvato.")
            return redirect("anagrafica:tipi")
    return render(request, "anagrafica/tipo.html", {"form": form, "tipo": questo})


# --- Beneficiari esterni (D-09) ---------------------------------------------------------------


@richiede(e_segreteria)
def esterni(request: HttpRequest) -> HttpResponse:
    q = request.GET.get("q", "").strip()
    elenco = BeneficiarioEsterno.objects.filter(anonimizzato_il__isnull=True)
    for parola in q.split():
        elenco = elenco.filter(Q(nome__icontains=parola) | Q(cognome__icontains=parola))
    contesto = {"pagina": Paginator(elenco, PER_PAGINA).get_page(request.GET.get("pagina")), "q": q}
    return render(request, "anagrafica/esterni.html", contesto)


@richiede(e_segreteria)
def esterno(request: HttpRequest, pk: int | None = None) -> HttpResponse:
    questo = (
        get_object_or_404(BeneficiarioEsterno, pk=pk, anonimizzato_il__isnull=True) if pk else None
    )
    form = FormEsterno(request.POST or None, instance=questo)
    if request.method == "POST" and form.is_valid():
        if form.has_changed():
            salvato = form.save()
            # Quali campi, mai i valori
            registra(
                "esterno.modificato" if pk else "esterno.creato",
                salvato,
                utente=request.user,
                descrizione="Modificato" if pk else "Registrato",
                campi=form.changed_data,
            )
        messages.success(request, "Beneficiario salvato.")
        return redirect("anagrafica:esterni")
    contesto = {
        "form": form,
        "esterno": questo,
        "storico": storico_di(questo)[:50] if questo else [],
    }
    return render(request, "anagrafica/esterno.html", contesto)
