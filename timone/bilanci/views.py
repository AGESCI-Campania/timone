"""Elenco e pagina degli eventi, compilazione, documenti e statistiche.

Ogni pagina parte da `visibili(utente)`: un evento che non si può vedere risponde 404.
"""

from typing import Any

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404, HttpRequest, HttpResponse
from django.http.response import HttpResponseBase
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST, require_safe

from timone.accounts.permessi import e_segreteria, richiede
from timone.anagrafica.models import Capo
from timone.core import anno as anni
from timone.core.file_privati import rispondi
from timone.core.storico import di
from timone.eventi import services as eventi
from timone.eventi.models import DelegaEvento, Evento
from timone.eventi.services import RegolaViolata
from timone.eventi.visibilita import capocampo_di, soggetti, vede_il_modulo, visibili

from . import documenti, services, transizioni
from .calcolo import quadro
from .forms import (
    DatiEventoForm,
    DatiSegreteriaForm,
    DelegaForm,
    EntrateForm,
    FondiForm,
    IntegrazioneForm,
    RiapriForm,
    RigaForm,
)
from .ganci import note_liquidate
from .models import Bilancio, DatiSegreteria, DocumentoGenerato, FondoGestione, RigaPrimaNota
from .transizioni import Stato
from .voci import Fase

FASI = {"preventivo": Fase.PREVENTIVO, "consuntivo": Fase.CONSUNTIVO}


def _evento(request: HttpRequest, pk: int) -> Evento:
    return get_object_or_404(visibili(request.user).select_related("tipo", "centro"), pk=pk)


def _fase(nome: str) -> Fase:
    if nome not in FASI:
        raise Http404
    return FASI[nome]


def _numero(testo: str | None) -> int | None:
    return (
        int(testo) if testo and testo.isascii() and testo.isdecimal() and len(testo) < 10 else None
    )


# --- Elenco ----------------------------------------------------------------------------------


def _con_bilancio(fase: Fase, **condizioni: Any) -> Q:
    return Q(pk__in=Bilancio.objects.filter(fase=fase, **condizioni).values("evento"))


def _numeri(utente: Any, filtri: dict[str, Q]) -> list[dict[str, Any]]:
    """I riquadri in cima all'elenco, contati con gli stessi filtri della pagina a cui portano."""
    voci = [
        ("RITARDO", "Evento in ritardo", "Eventi in ritardo", "exclamation-triangle"),
        (
            Stato.PREVENTIVO_DA_COMPILARE.value,
            "Preventivo da compilare",
            "Preventivi da compilare",
            "pencil-square",
        ),
        (
            Stato.CONSUNTIVO_DA_COMPILARE.value,
            "Consuntivo da compilare",
            "Consuntivi da compilare",
            "clipboard-check",
        ),
    ]
    eventi_visibili = visibili(utente)
    numeri = []
    for stato, uno, tanti, icona in voci:
        n = eventi_visibili.filter(filtri[stato]).count()
        numeri.append(
            {
                "valore": n,
                "etichetta": uno if n == 1 else tanti,
                "url": f"{reverse('bilanci:elenco')}?stato={stato}",
                "icona": icona,
                "tono": "urgente" if stato == "RITARDO" and n else "",
            }
        )
    if e_segreteria(utente):
        n = eventi_visibili.filter(convalidato=False).count()
        numeri.insert(
            0,
            {
                "valore": n,
                "etichetta": "Evento da convalidare" if n == 1 else "Eventi da convalidare",
                "url": reverse("eventi:da_convalidare"),
                "icona": "check-circle",
                "tono": "",
            },
        )
    return numeri


@login_required
@require_safe
def elenco(request: HttpRequest) -> HttpResponse:
    if not vede_il_modulo(request.user):
        raise PermissionDenied
    P, C, oggi = Fase.PREVENTIVO, Fase.CONSUNTIVO, timezone.localdate()
    p_aperto, c_aperto = (_con_bilancio(f, inviato_il__isnull=True) for f in (P, C))
    filtri = {
        Stato.PREVENTIVO_DA_COMPILARE.value: p_aperto,
        Stato.PREVENTIVO_INVIATO.value: ~p_aperto
        & _con_bilancio(C, inviato_il__isnull=True, aperto_il__isnull=True),
        Stato.CONSUNTIVO_DA_COMPILARE.value: ~p_aperto
        & _con_bilancio(C, inviato_il__isnull=True, aperto_il__isnull=False),
        Stato.CONSUNTIVO_INVIATO.value: ~c_aperto,
        "RITARDO": (p_aperto & Q(scadenza_preventivo__lt=oggi))
        | (~p_aperto & c_aperto & Q(scadenza_consuntivo__lt=oggi)),
    }
    trovati = visibili(request.user)
    cerca, scelto = request.GET.get("cerca", "").strip(), request.GET.get("stato", "")
    for parola in cerca.split():
        trovati = trovati.filter(
            Q(titolo__icontains=parola)
            | Q(codice_buonacaccia=parola)
            | Q(localita__icontains=parola)
        )
    if scelto in filtri:
        trovati = trovati.filter(filtri[scelto])
    anno = _numero(request.GET.get("anno"))
    if anno and 2000 < anno < 2100:
        trovati = trovati.filter(al__range=(anni.inizio(anno), anni.fine(anno)))
    pagina = Paginator(
        trovati.select_related("tipo").prefetch_related("bilanci__compilatore", "capicampo__capo"),
        50,
    ).get_page(request.GET.get("pagina"))
    voci = []
    for evento in pagina:
        preventivo, consuntivo = transizioni.fasi(evento)
        corrente = transizioni.fase_corrente(preventivo, consuntivo)
        voci.append(
            {
                "evento": evento,
                "stato": transizioni.stato(preventivo, consuntivo).label,
                "ritardo": transizioni.in_ritardo(preventivo, consuntivo),
                "corrente": corrente,
                "capicampo": [c.capo for c in evento.capicampo.all() if c.tolto_il is None],  # type: ignore[attr-defined]
            }
        )
    corrente_anno = anni.anno_scout()
    contesto = {
        "voci": voci,
        "pagina": pagina,
        "cerca": cerca,
        "stato": scelto,
        "anno": anno,
        "stati": [*Stato.choices, ("RITARDO", "In ritardo")],
        "anni": range(corrente_anno + 1, corrente_anno - 6, -1),
        "segreteria": e_segreteria(request.user),
        "numeri": _numeri(request.user, filtri),
        "filtrato": bool(cerca or scelto in filtri or anno),
    }
    return render(request, "bilanci/elenco.html", contesto)


# --- Pagina dell'evento ----------------------------------------------------------------------


@login_required
@require_safe
def evento(request: HttpRequest, pk: int) -> HttpResponse:
    evento = _evento(request, pk)
    utente = request.user
    segreteria = e_segreteria(utente)
    preventivo, consuntivo = transizioni.fasi(evento)
    capocampo = capocampo_di(utente, evento)
    ammessi = soggetti(evento)
    stato = transizioni.stato(preventivo, consuntivo)
    documenti_evento = DocumentoGenerato.objects.filter(evento=evento).select_related("evento")
    schede = []
    for nome, bilancio in zip(FASI, (preventivo, consuntivo), strict=True):
        puo_indicare = transizioni.puo_indicare(utente, evento, bilancio)
        schede.append(
            {
                "nome": nome,
                "bilancio": bilancio,
                "quadro": quadro(bilancio),
                "chiusa": bilancio.fase == Fase.CONSUNTIVO and not preventivo.inviato_il,
                "compila": transizioni.e_compilatore(utente, bilancio),
                "scelte": [c for c in ammessi if c.pk != bilancio.compilatore_id]
                if puo_indicare
                else [],
                "riapribile": segreteria
                and not transizioni.motivo_blocco_riapertura(preventivo, consuntivo, bilancio.fase),
                "ritardo": transizioni.fase_corrente(preventivo, consuntivo) is bilancio
                and transizioni.in_ritardo(preventivo, consuntivo),
            }
        )
    deleghe = (
        DelegaEvento.objects.attive()  # type: ignore[attr-defined]
        .filter(capocampo__evento=evento)
        .select_related("capocampo__capo", "capocampo__evento", "delegato__utente")
    )
    contesto = {
        "evento": evento,
        "stato": stato,
        "passi": Stato.labels,
        "passo": Stato.values.index(stato.value) + 1,
        "schede": schede,
        "capicampo": evento.capicampo.attivi().select_related("capo__utente"),  # type: ignore[attr-defined]
        "deleghe": [
            {
                "delega": d,
                "revocabile": segreteria or (capocampo and d.capocampo_id == capocampo.pk),
                "entrato": bool(
                    getattr(d.delegato, "utente", None) and d.delegato.utente.last_login
                ),
            }
            for d in deleghe
        ],
        "puo_delegare": capocampo and not any(d.capocampo_id == capocampo.pk for d in deleghe),
        "form_delega": DelegaForm(),
        "form_riapri": RiapriForm(),
        "documenti": [
            {"documento": d, "scaricabile": documenti.puo_scaricare(utente, d)}
            for d in documenti_evento
        ],
        "manca_dichiarazione": documenti.manca_dichiarazione(evento, consuntivo),
        "puo_generare": segreteria or any(c.pk == utente.capo_id for c in ammessi),  # type: ignore[union-attr]
        "segreteria": segreteria,
        "note_liquidate": note_liquidate(evento) if segreteria else None,
        "storico": _storico(preventivo, consuntivo),
    }
    return render(request, "bilanci/evento.html", contesto)


def _storico(*bilanci: Bilancio) -> list[dict[str, Any]]:
    """Passaggi del compilatore, invii e riaperture, con i nomi presi dall'anagrafica."""
    azioni = ("bilancio.compilatore", "bilancio.inviato", "bilancio.riaperto")
    voci = [
        (bilancio, voce)
        for bilancio in bilanci
        for voce in di(bilancio).filter(azione__in=azioni).select_related("utente__capo")
    ]
    nomi = services.nomi_capi(
        {v.dettagli[k] for _, v in voci for k in ("da", "a") if v.dettagli.get(k)}
    )
    righe = []
    for bilancio, voce in sorted(voci, key=lambda coppia: coppia[1].quando, reverse=True):
        fase = bilancio.get_fase_display()
        if voce.azione == "bilancio.inviato":
            testo = f"{fase} inviato"
        elif voce.azione == "bilancio.riaperto":
            testo = f"{fase} riaperto: {voce.descrizione}"
        else:
            da, a = (nomi.get(voce.dettagli.get(k)) for k in ("da", "a"))
            testo = f"{fase}: compila {a}" if a else f"{fase}: senza compilatore"
            if da:
                testo += f" (prima {da})"
        chi = voce.utente.capo.nome_completo if voce.utente and voce.utente.capo else ""
        righe.append({"quando": voce.quando, "testo": testo, "chi": chi})
    return righe


def _esegui(request: HttpRequest, pk: int, azione: Any, fatto: str) -> HttpResponse:
    """Esegue l'azione e torna alla pagina dell'evento con l'esito."""
    try:
        azione()
        messages.success(request, fatto)
    except RegolaViolata as errore:
        messages.error(request, str(errore))
    # Chi si è tolto da solo la visibilità torna all'elenco
    return redirect("bilanci:evento", pk=pk)


@login_required
@require_POST
def compilatore(request: HttpRequest, pk: int, fase: str) -> HttpResponse:
    evento, scelta = _evento(request, pk), _fase(fase)
    capo = get_object_or_404(Capo, pk=_numero(request.POST.get("capo")) or 0)
    return _esegui(
        request,
        pk,
        lambda: transizioni.indica_compilatore(evento, scelta, capo, utente=request.user),
        "Compilatore aggiornato.",
    )


@login_required
@require_POST
def delega(request: HttpRequest, pk: int) -> HttpResponse:
    evento, form = _evento(request, pk), DelegaForm(request.POST)
    if capocampo_di(request.user, evento) is None:
        raise PermissionDenied  # la ricerca per codice socio è solo per i capicampo
    if not form.is_valid():
        messages.error(request, "Indica codice socio e cognome della persona da delegare.")
        return redirect("bilanci:evento", pk=pk)

    def azione() -> None:
        capo = eventi.trova_capo(form.cleaned_data["codice"], form.cleaned_data["cognome"])
        eventi.delega(evento, capo, utente=request.user)

    return _esegui(request, pk, azione, "Delega registrata.")


@login_required
@require_POST
def revoca(request: HttpRequest, pk: int, delega_pk: int) -> HttpResponse:
    evento = _evento(request, pk)
    delega = get_object_or_404(DelegaEvento, pk=delega_pk, capocampo__evento=evento)
    return _esegui(
        request, pk, lambda: eventi.revoca_delega(delega, utente=request.user), "Delega revocata."
    )


@richiede(e_segreteria)
@require_POST
def riapri(request: HttpRequest, pk: int, fase: str) -> HttpResponse:
    evento, scelta = _evento(request, pk), _fase(fase)
    motivo = request.POST.get("motivo", "")[:500]
    return _esegui(
        request,
        pk,
        lambda: transizioni.riapri(evento, scelta, motivo, utente=request.user),
        "Fase riaperta.",
    )


# --- Compilazione ----------------------------------------------------------------------------


def _pagina_fase(
    request: HttpRequest,
    evento: Evento,
    fase: Fase,
    *,
    form_riga: RigaForm | None = None,
    form_entrate: EntrateForm | None = None,
    form_dati: DatiEventoForm | None = None,
    modifica: int | None = None,
) -> HttpResponse:
    preventivo, consuntivo = transizioni.fasi(evento)
    bilancio = preventivo if fase == Fase.PREVENTIVO else consuntivo
    righe = list(bilancio.righe.all())  # type: ignore[attr-defined]
    compila = transizioni.e_compilatore(request.user, bilancio)
    if compila and form_riga is None:
        modifica = _numero(request.GET.get("modifica"))
        dopo = _numero(request.GET.get("dopo"))
        in_modifica = next((r for r in righe if r.pk == modifica), None)
        modifica = in_modifica.pk if in_modifica else None
        form_riga = RigaForm(
            fase=fase, riga=in_modifica, dopo=next((r for r in righe if r.pk == dopo), None)
        )
    contesto: dict[str, Any] = {
        "evento": evento,
        "bilancio": bilancio,
        "fase": fase.value.lower(),
        "consuntivo": fase == Fase.CONSUNTIVO,
        "righe": righe,
        "quadro": quadro(bilancio),
        "prima": quadro(preventivo) if fase == Fase.CONSUNTIVO else None,
        "compila": compila,
        "modifica": modifica,
    }
    contesto["confronto"] = _confronto(contesto["quadro"], contesto["prima"])
    if compila:
        contesto |= {
            "form_riga": form_riga,
            "form_entrate": form_entrate or EntrateForm(bilancio=bilancio),
            "form_dati": form_dati or DatiEventoForm(evento=evento),
            "dati_mancanti": not (evento.tipo_id and evento.dal and evento.al and evento.localita),
        }
    return render(request, "bilanci/fase.html", contesto)


def _confronto(attuale: Any, prima: Any) -> dict[str, list[dict[str, Any]]]:
    """Voci con accanto l'importo a preventivo (D-43). Le uscite a zero in entrambi non servono."""
    entrate = []
    for r in attuale.entrate:
        vecchia = prima.entrata(r.definizione.voce) if prima else None
        entrate.append(
            {
                "etichetta": r.definizione.etichetta,
                "importo": r.totale,
                "prima": vecchia.totale if vecchia else 0,
            }
        )
    uscite = []
    for titolo, righe in attuale.uscite_per_periodo():
        for u in righe:
            vecchio = prima.uscita(u.causale).totale if prima else 0
            if u.totale or vecchio:
                uscite.append(
                    {
                        "etichetta": f"{titolo}: {u.causale.label.lower()}",
                        "importo": u.totale,
                        "prima": vecchio,
                    }
                )
    return {"entrate": entrate, "uscite": uscite}


@login_required
@require_safe
def fase(request: HttpRequest, pk: int, fase: str) -> HttpResponse:
    evento, scelta = _evento(request, pk), _fase(fase)
    preventivo, _ = transizioni.fasi(evento)
    if scelta == Fase.CONSUNTIVO and not preventivo.inviato_il:
        messages.info(request, "Il consuntivo si apre dopo l'invio del preventivo.")
        return redirect("bilanci:evento", pk=pk)
    return _pagina_fase(request, evento, scelta)


def _indirizzo(pk: int, fase: str, coda: str = "") -> str:
    return reverse("bilanci:fase", args=[pk, fase]) + coda


def _non_compila(request: HttpRequest, evento: Evento, fase: Fase) -> HttpResponse | None:
    """La pagina era aperta quando il compito è passato ad altri, o la fase è stata inviata."""
    preventivo, consuntivo = transizioni.fasi(evento)
    bilancio = preventivo if fase == Fase.PREVENTIVO else consuntivo
    if transizioni.e_compilatore(request.user, bilancio):
        return None
    messages.error(request, "Può modificare il bilancio solo chi è indicato come compilatore.")
    return redirect("bilanci:evento", pk=evento.pk)


@login_required
@require_POST
def riga(request: HttpRequest, pk: int, fase: str, riga_pk: int | None = None) -> HttpResponse:
    """Aggiunge o corregge una riga. htmx prende dalla risposta solo la prima nota."""
    evento, scelta = _evento(request, pk), _fase(fase)
    if fuori := _non_compila(request, evento, scelta):
        return fuori
    form = RigaForm(request.POST, fase=scelta)
    if form.is_valid():
        try:
            salvata: RigaPrimaNota = services.salva_riga(
                evento, scelta, form.cleaned_data, utente=request.user, pk=riga_pk
            )
        except RegolaViolata as errore:
            form.add_error(None, str(errore))
        else:
            coda = "#prima-nota" if riga_pk else f"?dopo={salvata.pk}#prima-nota"
            return redirect(_indirizzo(pk, fase, coda))
    return _pagina_fase(request, evento, scelta, form_riga=form, modifica=riga_pk)


@login_required
@require_POST
def togli_riga(request: HttpRequest, pk: int, fase: str, riga_pk: int) -> HttpResponse:
    evento, scelta = _evento(request, pk), _fase(fase)
    try:
        services.togli_riga(evento, scelta, riga_pk, utente=request.user)
        messages.success(request, "Riga tolta.")
    except RegolaViolata as errore:
        messages.error(request, str(errore))
    return redirect(_indirizzo(pk, fase, "#prima-nota"))


@login_required
@require_POST
def entrate(request: HttpRequest, pk: int, fase: str) -> HttpResponse:
    evento, scelta = _evento(request, pk), _fase(fase)
    if fuori := _non_compila(request, evento, scelta):
        return fuori
    preventivo, consuntivo = transizioni.fasi(evento)
    bilancio = preventivo if scelta == Fase.PREVENTIVO else consuntivo
    form = EntrateForm(request.POST, bilancio=bilancio)
    if form.is_valid():
        try:
            services.salva_entrate(
                evento,
                scelta,
                form.voci(),
                note=form.cleaned_data["note"],
                note_fatture=form.cleaned_data.get("note_fatture", ""),
                utente=request.user,
            )
        except RegolaViolata as errore:
            messages.error(request, str(errore))
        else:
            messages.success(request, "Entrate salvate.")
        return redirect(_indirizzo(pk, fase, "#entrate"))
    return _pagina_fase(request, evento, scelta, form_entrate=form)


@login_required
@require_POST
def dati_evento(request: HttpRequest, pk: int, fase: str) -> HttpResponse:
    evento, scelta = _evento(request, pk), _fase(fase)
    if fuori := _non_compila(request, evento, scelta):
        return fuori
    form = DatiEventoForm(request.POST, evento=evento)
    if form.is_valid():
        try:
            services.completa_evento(evento, scelta, form.cleaned_data, utente=request.user)
        except RegolaViolata as errore:
            form.add_error(None, str(errore))
        else:
            messages.success(request, "Dati dell'evento salvati.")
            return redirect(_indirizzo(pk, fase))
    return _pagina_fase(request, evento, scelta, form_dati=form)


@sensitive_post_parameters("iban")
@login_required
def invia(request: HttpRequest, pk: int, fase: str) -> HttpResponse:
    """Riepilogo e conferma. L'IBAN si chiede solo per un consuntivo in perdita."""
    evento, scelta = _evento(request, pk), _fase(fase)
    preventivo, consuntivo = transizioni.fasi(evento)
    bilancio = preventivo if scelta == Fase.PREVENTIVO else consuntivo
    if not transizioni.e_compilatore(request.user, bilancio):
        raise PermissionDenied
    esito = quadro(bilancio)
    perdita = scelta == Fase.CONSUNTIVO and esito.saldo < 0
    form = IntegrazioneForm(request.POST or None) if perdita else None
    if request.method == "POST" and (form is None or form.is_valid()):
        dati = form.cleaned_data if form else {}
        try:
            transizioni.invia(evento, scelta, utente=request.user, **dati)
        except RegolaViolata as errore:
            messages.error(request, str(errore))
            if form is None:
                return redirect(_indirizzo(pk, fase))
        else:
            messages.success(
                request,
                f"{bilancio.get_fase_display()} inviato. Scarica il PDF e caricalo su BuonaCaccia.",
            )
            return redirect("bilanci:evento", pk=pk)
    contesto = {
        "evento": evento,
        "bilancio": bilancio,
        "fase": fase,
        "quadro": esito,
        "form": form,
        "consuntivo": scelta == Fase.CONSUNTIVO,
    }
    return render(request, "bilanci/invia.html", contesto)


# --- Documenti -------------------------------------------------------------------------------


def _pdf(contenuto: bytes, nome: str) -> HttpResponse:
    risposta = HttpResponse(contenuto, content_type="application/pdf")
    risposta["Content-Disposition"] = f'attachment; filename="{nome}"'
    risposta["Cache-Control"] = "private, no-store"
    return risposta


@login_required
@require_safe
def anteprima(request: HttpRequest, pk: int, fase: str) -> HttpResponse:
    evento, scelta = _evento(request, pk), _fase(fase)
    preventivo, consuntivo = transizioni.fasi(evento)
    bilancio = preventivo if scelta == Fase.PREVENTIVO else consuntivo
    if bilancio.inviato_il or (scelta == Fase.CONSUNTIVO and not preventivo.inviato_il):
        raise Http404
    try:
        contenuto = documenti.anteprima(bilancio)
    except RegolaViolata as errore:
        messages.error(request, str(errore))
        return redirect(_indirizzo(pk, fase))
    return _pdf(contenuto, "bozza-" + documenti.nome_file(evento, fase))


@login_required
@require_safe
def documento(request: HttpRequest, pk: int, documento_pk: int) -> HttpResponseBase:
    evento = _evento(request, pk)
    trovato = get_object_or_404(DocumentoGenerato, pk=documento_pk, evento=evento)
    if not documenti.puo_scaricare(request.user, trovato):
        raise PermissionDenied
    nome = documenti.nome_file(evento, trovato.tipo)
    return rispondi(trovato.file, "application/pdf", nome=nome, allegato=True)


@login_required
@require_POST
def dichiarazione(request: HttpRequest, pk: int) -> HttpResponse:
    evento = _evento(request, pk)
    return _esegui(
        request,
        pk,
        lambda: documenti.completa_dichiarazione(evento, utente=request.user),
        "Dichiarazione generata.",
    )


# --- Segreteria: fondi e statistiche ---------------------------------------------------------


@richiede(e_segreteria)
def fondi(request: HttpRequest) -> HttpResponse:
    corrente = anni.anno_scout()
    anno = _numero(request.GET.get("anno")) or corrente
    if not corrente - 10 <= anno <= corrente + 1:
        raise Http404
    presenti = dict(
        FondoGestione.objects.filter(anno_scout=anno).values_list("tipo_id", "importo_cent")
    )
    form = FondiForm(request.POST or None, importi=presenti)
    if request.method == "POST" and form.is_valid():
        services.salva_fondi(anno, form.importi(), utente=request.user)
        messages.success(request, "Fondo gestione salvato.")
        return redirect(f"{reverse('bilanci:fondi')}?anno={anno}")
    contesto = {"form": form, "anno": anno, "anni": range(corrente + 1, corrente - 5, -1)}
    return render(request, "bilanci/fondi.html", contesto)


@richiede(e_segreteria)
@require_safe
def statistiche(request: HttpRequest) -> HttpResponse:
    corrente = anni.anno_scout()
    anno = _numero(request.GET.get("anno")) or corrente
    if not 2000 < anno < 2100:
        raise Http404
    trovati = (
        visibili(request.user)
        .filter(al__range=(anni.inizio(anno), anni.fine(anno)))
        .filter(_con_bilancio(Fase.CONSUNTIVO, inviato_il__isnull=False))
        .select_related("tipo")
        .prefetch_related("bilanci__entrate", "bilanci__righe")
    )
    righe = [{"evento": e, "quadro": quadro(transizioni.fasi(e)[1])} for e in trovati]
    contesto = {
        "righe": righe,
        "anno": anno,
        "anni": range(corrente + 1, corrente - 6, -1),
        "partecipanti": sum(r["quadro"].partecipanti for r in righe),  # type: ignore[attr-defined]
        "staff": sum(r["quadro"].staff for r in righe),  # type: ignore[attr-defined]
        "entrate": sum(r["quadro"].totale_entrate for r in righe),  # type: ignore[attr-defined]
        "uscite": sum(r["quadro"].totale_uscite for r in righe),  # type: ignore[attr-defined]
        "saldo": sum(r["quadro"].saldo for r in righe),  # type: ignore[attr-defined]
    }
    return render(request, "bilanci/statistiche.html", contesto)


@richiede(e_segreteria)
def statistiche_evento(request: HttpRequest, pk: int) -> HttpResponse:
    evento = _evento(request, pk)
    _, consuntivo = transizioni.fasi(evento)
    dati = DatiSegreteria.objects.filter(pk=pk).first() or DatiSegreteria(evento=evento)
    form = DatiSegreteriaForm(request.POST or None, dati=dati)
    if request.method == "POST" and form.is_valid():
        services.salva_dati_segreteria(evento, form.cleaned_data, utente=request.user)
        messages.success(request, "Dati salvati.")
        return redirect("bilanci:statistiche_evento", pk=pk)
    contesto = documenti.contesto_statistiche(evento, consuntivo)
    return render(
        request,
        "bilanci/statistiche_evento.html",
        {**contesto, "form": form, "inviato": bool(consuntivo.inviato_il)},
    )


@richiede(e_segreteria)
@require_safe
def statistiche_pdf(request: HttpRequest, pk: int) -> HttpResponse:
    evento = _evento(request, pk)
    contenuto = documenti.pdf_statistiche(evento, transizioni.fasi(evento)[1])
    return _pdf(contenuto, documenti.nome_file(evento, "statistiche"))
