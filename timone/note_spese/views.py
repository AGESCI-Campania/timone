"""Pagine del modulo. Una nota si prende sempre da `visibili(utente)`; i permessi sulle singole
azioni li controllano i servizi."""

from collections.abc import Callable
from functools import partial, wraps
from typing import Any

from django.contrib import messages
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseBase
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.cache import add_never_cache_headers
from django.utils.http import content_disposition_header
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST, require_safe

from timone.core import storico
from timone.core.anno import anno_scout, etichetta
from timone.core.limiti import consenti
from timone.core.storico import registra

from . import (
    anticipi,
    azioni,
    codice_fiscale,
    compilazione,
    inviti,
    link,
    passaggi,
    pdf,
    ricerca,
    transizioni,
)
from .compiti import aspettano
from .filtri import Filtri
from .forms import (
    CategoriaForm,
    CodiceFiscaleForm,
    CodiceForm,
    EsternoForm,
    EventoForm,
    GiustificativoForm,
    IbanForm,
    ImportoForm,
    ImpostazioniForm,
    IngressoForm,
    InvioForm,
    KmForm,
    PerAltriForm,
    RitornoForm,
    SpesaForm,
    TariffaForm,
    TestataForm,
    ViaggioForm,
)
from .interfacce import piattaforma
from .models import (
    CategoriaSpesa,
    Impostazioni,
    NotaSpese,
    ProfiloPagamento,
    RigaSpesa,
    Stato,
    StatoAnticipo,
    TariffaChilometrica,
)
from .openrouteservice import ServizioNonDisponibile
from .segnalazioni import segnalazioni
from .visibilita import (
    accede,
    anticipi_visibili,
    iban_in_chiaro,
    lavora,
    vede_iban,
    vede_oltre_alle_proprie,
    visibili,
)

PER_PAGINA = 50
CON_DATI = ("capo", "esterno", "evento", "centro")


def richiede(regola: Callable[[Any], bool], *, con_link: bool = False) -> Callable:
    """Come `accounts.permessi.richiede`, senza dipendere da quell'app (D-03).

    Con `con_link` la pagina vale anche per chi è entrato con il link di una nota: `request.user`
    diventa un `Ospite`, e la pagina deve prendere la nota da `visibili`.
    """

    def decoratore(view: Callable[..., HttpResponseBase]) -> Callable[..., HttpResponseBase]:
        @wraps(view)
        def controllata(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponseBase:
            if not request.user.is_authenticated:
                ospite = link.ospite(request) if con_link else None
                if ospite is None:
                    return redirect_to_login(request.get_full_path())
                request.user = ospite
                risposta = view(request, *args, **kwargs)
                add_never_cache_headers(risposta)
                return risposta
            if not regola(request.user):
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return controllata

    return decoratore


def _e_capo(utente: Any) -> bool:
    return piattaforma().capo_id(utente) is not None


def _e_segreteria(utente: Any) -> bool:
    return piattaforma().e_segreteria(utente)


def _e_amministratore(utente: Any) -> bool:
    return piattaforma().e_amministratore(utente)


def _compila(utente: Any) -> bool:
    return _e_capo(utente) or _e_segreteria(utente)


def _nota(request: HttpRequest, pk: int) -> NotaSpese:
    """404 anche se la nota c'è ma non si può vedere."""
    return get_object_or_404(visibili(request.user).select_related(*CON_DATI), pk=pk)


def _ospite(request: HttpRequest) -> bool:
    return isinstance(request.user, link.Ospite)


def _nota_da_compilare(request: HttpRequest, pk: int) -> NotaSpese:
    nota = _nota(request, pk)
    compilazione.richiedi_titolare(request.user, nota)
    return nota


def _percorso(*voci: tuple[str, str]) -> list[dict[str, str]]:
    percorso = [{"label": "Note spese", "url": reverse("note_spese:panoramica")}]
    return percorso + [{"label": e, "url": u} for e, u in voci]


def _percorso_nota(nota: NotaSpese, titolo: str, *, ospite: bool = False) -> list[dict[str, str]]:
    if ospite:  # le altre pagine non le può aprire
        return [{"label": str(nota), "url": nota.percorso}, {"label": titolo, "url": ""}]
    return _percorso((str(nota), reverse("note_spese:dettaglio", args=[nota.pk])), (titolo, ""))


def _errori(form: Any, errore: ValidationError) -> None:
    """Gli errori dei servizi accanto al campo, se il modulo lo ha."""
    if hasattr(errore, "error_dict"):
        for campo, voci in errore.message_dict.items():
            form.add_error(campo if campo in form.fields else None, voci)
    else:
        form.add_error(None, errore.messages)


def _modulo(request: HttpRequest, titolo: str, form: Any, **contesto: Any) -> HttpResponse:
    return render(request, "note_spese/modulo.html", {"titolo": titolo, "form": form, **contesto})


# --- Elenchi ------------------------------------------------------------------------------


def _numero(n: int, uno: str, tanti: str, url: str, icona: str, tono: str = "") -> dict[str, Any]:
    etichetta = uno if n == 1 else tanti
    return {"valore": n, "etichetta": etichetta, "url": url, "icona": icona, "tono": tono}


def _numeri(utente: Any, capo: int | None) -> list[dict[str, Any]]:
    """I riquadri in cima: le proprie cose e, per chi lavora le note, quelle in attesa."""
    numeri = []
    lavora_le_note = lavora(utente)
    if capo is not None:
        # L'elenco di chi vede anche le note altrui non corrisponderebbe al numero: niente link
        solo_proprie = not vede_oltre_alle_proprie(utente)

        def filtrata(pagina: str, stato: str) -> str:
            return f"{reverse(pagina)}?stato={stato}" if solo_proprie else ""

        per_stato = dict(
            visibili(utente)
            .filter(capo=capo)
            .order_by()
            .values_list("stato")
            .annotate(n=Count("pk"))
        )
        bozze = per_stato.get(Stato.BOZZA, 0)
        in_attesa = [s for s in (Stato.DA_INTEGRARE, Stato.DA_CONFERMARE) if s in per_stato]
        risposte = sum(per_stato[s] for s in in_attesa)
        numeri += [
            _numero(
                bozze,
                "Tua nota in bozza",
                "Tue note in bozza",
                filtrata("note_spese:elenco", Stato.BOZZA),
                "pencil-square",
            ),
            _numero(
                risposte,
                "Tua nota che aspetta una risposta",
                "Tue note che aspettano una risposta",
                # L'elenco filtra un solo stato alla volta
                filtrata("note_spese:elenco", in_attesa[0]) if len(in_attesa) == 1 else "",
                "hourglass-split",
                "urgente" if risposte else "",
            ),
        ]
        if not lavora_le_note:
            aperti = anticipi_visibili(utente).filter(capo=capo, stato=StatoAnticipo.EROGATO)
            numeri.append(
                _numero(
                    aperti.count(),
                    "Tuo anticipo ancora aperto",
                    "Tuoi anticipi ancora aperti",
                    filtrata("note_spese:anticipi", StatoAnticipo.EROGATO),
                    "cash-coin",
                )
            )
    if lavora_le_note:
        note, anticipi = aspettano(utente)
        pagina = reverse("note_spese:lavoro")
        numeri += [
            _numero(
                visibili(utente).filter(note).count(),
                "Nota spese da lavorare",
                "Note spese da lavorare",
                pagina,
                "clipboard-check",
            ),
            _numero(
                anticipi_visibili(utente).filter(anticipi).count(),
                "Anticipo da lavorare",
                "Anticipi da lavorare",
                pagina,
                "cash-coin",
            ),
        ]
    return numeri


@require_safe
@richiede(accede)
def panoramica(request: HttpRequest) -> HttpResponse:
    """La pagina del capo: le proprie note, le più recenti prima."""
    capo = piattaforma().capo_id(request.user)
    note = NotaSpese.objects.none()
    if capo is not None:
        note = (
            visibili(request.user)
            .filter(capo=capo)
            .select_related(*CON_DATI)
            .prefetch_related("righe")
        )
    return render(
        request,
        "note_spese/panoramica.html",
        {
            "pagina": Paginator(note, PER_PAGINA).get_page(request.GET.get("pagina")),
            "e_capo": capo is not None,
            "lavora": lavora(request.user),
            "numeri": _numeri(request.user, capo),
            "anticipi": anticipi_visibili(request.user)
            .filter(capo=capo)
            .select_related("evento")[:PER_PAGINA]
            if capo is not None
            else [],
        },
    )


@require_safe
@richiede(accede)
def elenco(request: HttpRequest) -> HttpResponse:
    note = visibili(request.user).select_related(*CON_DATI).prefetch_related("righe")
    filtri = Filtri.da(request.GET)
    note = filtri.note(note)
    parametri = request.GET.copy()
    parametri.pop("pagina", None)
    return render(
        request,
        "note_spese/elenco.html",
        {
            "pagina": Paginator(note, PER_PAGINA).get_page(request.GET.get("pagina")),
            "parametri": parametri.urlencode(),
            "filtri": filtri,
            "filtrato": filtri != Filtri(),
            "e_capo": _e_capo(request.user),
            "stati": Stato.choices,
            "esporta": _e_segreteria(request.user),
            "esportabili": [("note", "Note"), ("righe", "Spese")],
            "anni": [(str(a), etichetta(a)) for a in range(anno_scout(), anno_scout() - 4, -1)],
            "percorso": _percorso(("Elenco", "")),
        },
    )


@require_safe
@richiede(lavora)
def lavoro(request: HttpRequest) -> HttpResponse:
    """Che cosa aspetta una decisione di chi guarda."""
    gruppi: list[tuple[str, tuple[Stato, ...]]] = [("Da autorizzare", (Stato.APPROVATA,))]
    if _e_segreteria(request.user):
        gruppi = [
            ("Da prendere in carico", (Stato.INVIATA,)),
            ("In verifica", (Stato.IN_VERIFICA,)),
            *gruppi,
            ("Da pagare", (Stato.AUTORIZZATA,)),
            ("In attesa del capo", (Stato.DA_INTEGRARE, Stato.DA_CONFERMARE)),
        ]
    stati_anticipo: list[tuple[str, Q]] = [
        ("Anticipi da autorizzare", Q(stato=StatoAnticipo.APPROVATO))
    ]
    if _e_segreteria(request.user):
        stati_anticipo = [
            (
                "Anticipi da verificare",
                Q(stato__in=(StatoAnticipo.RICHIESTO, StatoAnticipo.IN_VERIFICA)),
            ),
            *stati_anticipo,
            ("Anticipi da versare", Q(stato=StatoAnticipo.AUTORIZZATO)),
            (
                "Anticipi da farsi restituire",
                Q(stato=StatoAnticipo.EROGATO, nota__stato=Stato.LIQUIDATA),
            ),
        ]
    da_vedere = anticipi_visibili(request.user).select_related(*CON_DATI)
    note = visibili(request.user).select_related(*CON_DATI).prefetch_related("righe")
    sezioni = []
    for titolo, stati in gruppi:
        voci = list(note.filter(stato__in=stati).order_by("inviata_il")[:200])
        sezioni.append((titolo, [(n, len(segnalazioni(n))) for n in voci]))
    return render(
        request,
        "note_spese/lavoro.html",
        {
            "sezioni": sezioni,
            "anticipi": [
                (titolo, da_vedere.filter(quali).order_by("creato_il")[:200])
                for titolo, quali in stati_anticipo
            ],
            "percorso": _percorso(("Da lavorare", "")),
        },
    )


# --- Testata ------------------------------------------------------------------------------


def _pagina_testata(
    request: HttpRequest,
    *,
    titolo: str,
    nota: NotaSpese | None = None,
    per_altri: bool = False,
) -> HttpResponse:
    p = piattaforma()
    capo = nota.capo_id if nota else p.capo_id(request.user)
    tipo_form: Any = (
        partial(PerAltriForm, segreteria=p.email_segreteria()) if per_altri else TestataForm
    )
    form = tipo_form(
        request.POST or None,
        centri=p.centri(),
        incarichi=p.incarichi(capo) if capo and not per_altri else [],
        initial={"incarico": nota.incarico, "centro": nota.centro_id} if nota else None,
    )
    dati = request.POST if request.method == "POST" else None
    evento_iniziale = request.GET.get("evento") or (nota.evento_id if nota else None)
    campi = [
        ricerca.campo(
            "eventi",
            "evento",
            "Evento",
            dati,
            iniziali=[evento_iniziale] if evento_iniziale else (),
        )
    ]
    if per_altri:
        campi.insert(
            0,
            ricerca.campo(
                "beneficiari",
                "persona",
                "Beneficiario",
                dati,
                iniziali=[request.GET["persona"]] if "persona" in request.GET else (),
            ),
        )
    if dati is not None and form.is_valid():
        evento = p.eventi().filter(
            pk=dati.get("evento") if dati.get("evento", "").isdecimal() else 0
        )
        persone = ricerca.persone(dati, "persona") if per_altri else []
        if not evento.exists():
            form.add_error(None, "Cerca l'evento e sceglilo dall'elenco.")
        elif per_altri and not persone:
            form.add_error(None, "Cerca il beneficiario e sceglilo dall'elenco.")
        else:
            dati_form = form.cleaned_data
            campi_nota = {
                "evento": evento.get(),
                "incarico": dati_form["incarico"],
                "centro": dati_form["centro"],
            }
            con_link = per_altri and dati_form["compila"] == PerAltriForm.LINK
            email = con_link and (dati_form["email"] or p.email_di(persone[0]))
            if con_link and not email and not inviti.ha_account(persone[0]):
                form.add_error("email", "Per questa persona non c'è nessuna email: scrivila qui.")
                email = None
            try:
                if form.errors:
                    raise ValidationError([])
                if nota:
                    nota = compilazione.modifica_testata(nota, request.user, **campi_nota)
                else:
                    nota = compilazione.crea_nota(
                        request.user, persona=persone[0] if persone else None, **campi_nota
                    )
            except ValidationError as errore:
                _errori(form, errore)
            else:
                if con_link:
                    _invita(request, nota, persone[0], email or "", dati_form)
                return redirect("note_spese:dettaglio", nota.pk)
    return render(
        request,
        "note_spese/testata.html",
        {
            "titolo": titolo,
            "form": form,
            "campi": campi,
            "nota": nota,
            "per_altri": per_altri,
            "ritorno": f"nota={nota.pk}" if nota else ("altri=1" if per_altri else ""),
            "percorso": _percorso_nota(nota, titolo) if nota else _percorso((titolo, "")),
        },
    )


def _invita(
    request: HttpRequest, nota: NotaSpese, persona: Any, email: str, dati: dict[str, Any]
) -> None:
    """La nota c'è già: se l'email non parte si rimanda dalla sua pagina."""
    if inviti.ha_account(persona):
        passaggi.avvisa_titolare(
            nota,
            "Compila la tua nota spese",
            "La segreteria ha preparato una nota spese per te: inserisci le spese e inviala.\n\n"
            + dati["messaggio"],
            "nota_da_compilare",
        )
        messages.success(request, "Nota creata: la persona ha un account e riceve un avviso.")
        return
    try:
        inviti.manda_link(
            nota,
            request.user,
            email,
            messaggio=dati["messaggio"],
            copia=dati.get("copia", False),
        )
    except ValidationError as errore:
        messages.error(request, f"La nota è creata. {' '.join(errore.messages)}")
    else:
        messages.success(request, f"Nota creata. Il link è stato mandato a {email}.")


@richiede(_e_capo)
def nuova(request: HttpRequest) -> HttpResponse:
    return _pagina_testata(request, titolo="Nuova nota spese")


@richiede(_e_segreteria)
def nuova_per_altri(request: HttpRequest) -> HttpResponse:
    return _pagina_testata(request, titolo="Nota spese per un'altra persona", per_altri=True)


@richiede(accede)
def testata(request: HttpRequest, pk: int) -> HttpResponse:
    nota = _nota_da_compilare(request, pk)
    if nota.stato != Stato.BOZZA:
        return redirect("note_spese:dettaglio", pk)
    return _pagina_testata(request, titolo="Modifica i dati della nota", nota=nota)


@richiede(_e_segreteria)
def nuovo_esterno(request: HttpRequest) -> HttpResponse:
    form = EsternoForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            persona = piattaforma().crea_esterno(form.cleaned_data, request.user)
        except ValidationError as errore:
            _errori(form, errore)
        else:
            ritorno = "anticipo_per_altri" if "anticipo" in request.GET else "nuova_per_altri"
            return redirect(f"{reverse(f'note_spese:{ritorno}')}?persona={persona.chiave}")
    return _modulo(
        request,
        "Nuovo beneficiario non socio",
        form,
        spiegazione="Per relatori, formatori di altre regioni e persone non socie.",
    )


@richiede(_compila)
def nuovo_evento(request: HttpRequest) -> HttpResponse:
    """L'evento creato da un capo si usa subito; la segreteria lo convalida dopo."""
    if "altri" in request.GET and not _e_segreteria(request.user):
        # Ruolo scaduto mentre si compilava: l'evento non deve nascere come quello di un capo
        raise PermissionDenied
    form = EventoForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            evento = piattaforma().crea_evento(form.cleaned_data, request.user)
        except ValidationError as errore:
            _errori(form, errore)
        else:
            nota = request.GET.get("nota", "")
            if nota.isdecimal() and len(nota) < 18:
                ritorno = reverse("note_spese:testata", args=[int(nota)])
            elif "anticipo" in request.GET:
                per_altri = "altri" in request.GET
                ritorno = reverse(
                    "note_spese:anticipo_per_altri" if per_altri else "note_spese:nuovo_anticipo"
                )
            elif "altri" in request.GET:
                ritorno = reverse("note_spese:nuova_per_altri")
            elif _e_capo(request.user):
                ritorno = reverse("note_spese:nuova")
            else:
                ritorno = reverse("note_spese:nuova_per_altri")
            return redirect(f"{ritorno}?evento={evento.pk}")
    return _modulo(
        request,
        "Nuovo evento",
        form,
        spiegazione="Prima di crearlo controlla che non ci sia già, magari con un nome simile.",
    )


# --- Ricerca (htmx) -----------------------------------------------------------------------


def _nome_campo(dati: Any) -> str:
    nome = dati.get("campo", "")
    if nome not in ("evento", "persona", "partenza", "arrivo", "passeggeri"):
        raise Http404
    return nome


@require_safe
@richiede(_compila, con_link=True)
def cerca(request: HttpRequest, tipo: str) -> HttpResponse:
    if tipo not in ricerca.CERCA:
        raise Http404
    if tipo == "beneficiari" and not _e_segreteria(request.user):
        raise PermissionDenied
    if _ospite(request) and tipo != "localita":  # mai nomi di persone o di eventi
        raise PermissionDenied
    contesto = ricerca.campo(tipo, _nome_campo(request.GET), "", request.GET)
    return render(request, "note_spese/_scelte.html", {"campo": contesto})


def _chi_cerca(request: HttpRequest) -> str:
    utente: Any = request.user
    return f"link-{utente.link.pk}" if _ospite(request) else str(utente.pk)


RICERCHE_ESTERE = 30  # all'ora per persona: il servizio ha una quota giornaliera per tutti


@require_POST
@richiede(_compila, con_link=True)
def cerca_estero(request: HttpRequest) -> HttpResponse:
    contesto = ricerca.campo("localita", _nome_campo(request.GET), "", request.POST)
    try:
        if contesto["cercato"] and not consenti(
            "cerca_estero", _chi_cerca(request), massimo=RICERCHE_ESTERE, secondi=3600
        ):
            raise ServizioNonDisponibile("Troppe ricerche: riprova fra un'ora.")
        contesto["trovate"] = ricerca.cerca_estero(contesto["testo"]) if contesto["cercato"] else []
    except ServizioNonDisponibile as errore:
        contesto |= {"trovate": [], "errore": str(errore)}
    contesto["estero"] = True
    return render(request, "note_spese/_scelte.html", {"campo": contesto})


# --- La nota ------------------------------------------------------------------------------


@richiede(accede, con_link=True)
def dettaglio(request: HttpRequest, pk: int) -> HttpResponse:
    """GET mostra la nota; POST la invia, con la dichiarazione."""
    nota = _nota(request, pk)
    titolare = compilazione.agisce_come_titolare(request.user, nota)
    ente = piattaforma().ente
    form = InvioForm(request.POST or None, testo=ente.dichiarazione)
    if request.method == "POST":
        if form.is_valid():
            try:
                if _ospite(request):
                    return _invia_dal_link(request, nota)
                nota = transizioni.invia(nota, request.user, dichiarazione=True)
            except ValidationError as errore:
                messages.error(request, " ".join(errore.messages))
            else:
                messages.success(request, f"Nota inviata: è la numero {nota.numero}.")
        else:
            messages.error(request, "Per inviare la nota serve la dichiarazione.")
        return redirect("note_spese:dettaglio", pk)

    righe = list(
        nota.righe.select_related("categoria", "partenza", "arrivo").prefetch_related(
            "passeggeri", "allegati"
        )
    )
    segreteria = _e_segreteria(request.user)
    decide = passaggi.puo_decidere(request.user, nota)
    verifica = nota.numero is not None and (
        segreteria or decide or piattaforma().e_organizzazione(request.user)
    )
    viaggi = [r for r in righe if r.categoria.calcolo == CategoriaSpesa.Calcolo.ANDATA_RITORNO]
    anno = nota.anno_pagamento or nota.anno_spesa
    return render(
        request,
        "note_spese/dettaglio.html",
        {
            "nota": nota,
            "righe": righe,
            "conto_nota": anticipi.conto(nota),
            "in_bozza": titolare and nota.stato == Stato.BOZZA,
            "corregge": segreteria and nota.stato == Stato.IN_VERIFICA,
            "manca_ritorno": viaggi[0].pk if len(viaggi) == 1 else None,
            "da_integrare": titolare
            and nota.stato == Stato.DA_INTEGRARE
            and not transizioni.integrazione_pronta(nota),
            "cambia_iban": (titolare and nota.stato == Stato.BOZZA)
            or (segreteria and nota.stato == Stato.IN_VERIFICA),
            "form": form,
            "ente": ente,
            "azioni": [(n, azioni.AZIONI[n]) for n in azioni.possibili(nota, request.user)],
            "segnalazioni": segnalazioni(nota) if verifica else [],
            "propria": decide and compilazione.e_beneficiario(request.user, nota),
            "regola": Impostazioni.correnti().get_regola_display() if decide else "",
            "collegio": piattaforma().collegio() if decide else None,
            "firme": nota.autorizzazioni.filter(giro=nota.giro),
            "conto": piattaforma().conto_centro(nota.centro_id, anno)
            if verifica and nota.centro_id and anno
            else None,
            "anno": anno,
            "storico": storico.di(nota),
            **_dati_del_link(request, nota),
            "percorso": [] if _ospite(request) else _percorso((str(nota), "")),
        },
    )


def _dati_del_link(request: HttpRequest, nota: NotaSpese) -> dict[str, Any]:
    attuale, ospite = link.di(nota), _ospite(request)
    fiscale = piattaforma().codice_fiscale(nota) if ospite or _e_segreteria(request.user) else ""
    return {
        "ospite": ospite,
        "codice_fiscale": codice_fiscale.mascherato(fiscale) if ospite else fiscale,
        "manca_fiscale": ospite and inviti.manca_codice_fiscale(nota),
        "link": attuale if _e_segreteria(request.user) else None,
        "da_confermare": ospite
        and nota.numero
        and nota.stato not in link.FINITE
        and inviti.da_verificare(nota),
        "form_codice": CodiceForm(),
        "email_segreteria": piattaforma().email_segreteria() if ospite else "",
    }


def _invia_dal_link(request: HttpRequest, nota: NotaSpese) -> HttpResponse:
    """Prima l'invio, poi il codice: se l'email non arriva la nota è comunque in segreteria."""
    if inviti.manca_codice_fiscale(nota):
        raise ValidationError("Prima di inviare scrivi il tuo codice fiscale.")
    nota = transizioni.invia(nota, request.user, dichiarazione=True)
    messages.success(request, f"Nota inviata: è la numero {nota.numero}.")
    if inviti.da_verificare(nota):
        try:
            inviti.manda_codice(nota, request.user)
        except ValidationError:
            messages.warning(
                request, "Il codice di conferma non è partito: puoi fartelo mandare di nuovo."
            )
    return redirect("note_spese:dettaglio", nota.pk)


@require_POST
@richiede(accede, con_link=True)
def codice(request: HttpRequest, pk: int) -> HttpResponse:
    """Conferma il codice ricevuto, o ne chiede un altro. Solo con il link."""
    nota = _nota(request, pk)
    if not _ospite(request):
        raise PermissionDenied
    try:
        if "nuovo" in request.POST:
            inviti.manda_codice(nota, request.user)
            messages.success(request, "Ti abbiamo mandato un altro codice: vale solo l'ultimo.")
        else:
            form = CodiceForm(request.POST)
            scritto = form.cleaned_data["codice"] if form.is_valid() else ""
            inviti.conferma_codice(nota, request.user, scritto)
            messages.success(request, "Grazie, l'invio della nota è confermato.")
    except ValidationError as errore:
        messages.error(request, " ".join(errore.messages))
    return redirect("note_spese:dettaglio", pk)


@never_cache
@sensitive_post_parameters("codice_fiscale")
@richiede(accede, con_link=True)
def dati_fiscali(request: HttpRequest, pk: int) -> HttpResponse:
    nota = _nota(request, pk)
    if not _ospite(request) or nota.stato != Stato.BOZZA or not inviti.manca_codice_fiscale(nota):
        return redirect("note_spese:dettaglio", pk)
    form = CodiceFiscaleForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            inviti.salva_codice_fiscale(nota, request.user, form.cleaned_data["codice_fiscale"])  # type: ignore[arg-type]
        except ValidationError as errore:
            _errori(form, errore)
        else:
            messages.success(request, "Codice fiscale salvato.")
            return redirect("note_spese:dettaglio", pk)
    return _modulo(
        request,
        "Il tuo codice fiscale",
        form,
        spiegazione="Controllalo bene: dopo averlo salvato lo può correggere solo la segreteria.",
        percorso=_percorso_nota(nota, "Codice fiscale", ospite=True),
    )


# --- Ingresso con il link -------------------------------------------------------------------


@never_cache
@sensitive_post_parameters("chiave")
def entra(request: HttpRequest) -> HttpResponse:
    """Aprire il link non basta: i controlli antivirus delle caselle lo aprono da soli. Si entra con
    il pulsante, dopo l'informativa."""
    trovato = link.trova(request.GET.get("chiave", "")[:100])
    if trovato is None:
        contesto = {"email_segreteria": piattaforma().email_segreteria()}
        return render(request, "note_spese/link_non_valido.html", contesto, status=404)
    nota = trovato.nota
    if request.user.is_authenticated:
        if visibili(request.user).filter(pk=nota.pk).exists():
            return redirect("note_spese:dettaglio", nota.pk)
        return render(request, "note_spese/link_con_account.html", status=403)
    form = IngressoForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        link.apri(request, trovato)
        return redirect("note_spese:dettaglio", nota.pk)
    return render(
        request,
        "note_spese/link.html",
        {
            "nota": nota,
            "nome": link.nome_di(nota),
            "form": form,
            "bozza": nota.stato == Stato.BOZZA,
        },
    )


@require_POST
def esci_dal_link(request: HttpRequest) -> HttpResponse:
    if not request.user.is_authenticated:
        request.session.flush()
    return render(request, "note_spese/link_chiuso.html")


def esegui_azione(
    request: HttpRequest,
    documento: Any,
    nome: str,
    elenco: dict[str, azioni.Azione],
    possibili: list[str],
    **contesto: Any,
) -> HttpResponse:
    """GET chiede conferma (o i dati che servono); POST esegue. Per note e anticipi."""
    if nome not in elenco:
        raise Http404
    scelta = elenco[nome]
    if nome not in possibili:
        messages.error(request, "In questo momento non puoi fare questa operazione.")
        return redirect(documento.percorso)
    form = scelta.form(documento, data=request.POST or None) if scelta.form else None
    if request.method == "POST" and (form is None or form.is_valid()):
        try:
            scelta.esegui(documento, request.user, form.cleaned_data if form else {})
        except ValidationError as errore:
            if form is None:
                messages.error(request, " ".join(errore.messages))
                return redirect(documento.percorso)
            _errori(form, errore)
        else:
            messages.success(request, scelta.fatto)
            return redirect(documento.percorso)
    return render(
        request,
        "note_spese/azione.html",
        {"documento": documento, "azione": scelta, "form": form, **contesto},
    )


@never_cache  # quella del pagamento mostra l'IBAN
@richiede(accede, con_link=True)
def azione(request: HttpRequest, pk: int, nome: str) -> HttpResponse:
    nota = _nota(request, pk)
    return esegui_azione(
        request,
        nota,
        nome,
        azioni.AZIONI,
        azioni.possibili(nota, request.user),
        importo=nota.totale,
        conto_nota=anticipi.conto(nota),
        iban=iban_in_chiaro(request.user, nota) if nome == "pagamento" else "",
        segnalazioni=segnalazioni(nota) if nome in ("pagamento", "approva", "autorizza") else [],
        percorso=_percorso_nota(
            nota,
            azioni.AZIONI[nome].etichetta if nome in azioni.AZIONI else "",
            ospite=_ospite(request),
        ),
    )


@never_cache
@sensitive_post_parameters("iban")
@richiede(accede, con_link=True)
def iban_nota(request: HttpRequest, pk: int) -> HttpResponse:
    nota = _nota(request, pk)
    segreteria = _e_segreteria(request.user) and nota.stato == Stato.IN_VERIFICA
    if not segreteria:
        compilazione.richiedi_titolare(request.user, nota)
        if nota.stato != Stato.BOZZA:
            return redirect("note_spese:dettaglio", pk)
    form = IbanForm(
        request.POST or None,
        # La segreteria in verifica corregge solo la nota, e così chi è entrato con il link
        profilo=segreteria or _ospite(request),
        initial={
            "iban": iban_in_chiaro(request.user, nota) if vede_iban(request.user, nota) else "",
            "intestatario": nota.intestatario or nota.beneficiario,
        },
    )
    if request.method == "POST" and form.is_valid():
        dati = form.cleaned_data
        try:
            compilazione.imposta_iban(
                nota,
                request.user,
                dati["iban"],
                dati["intestatario"],
                anche_profilo=dati.get("anche_profilo", False),
            )
        except ValidationError as errore:
            _errori(form, errore)
        else:
            messages.success(request, "IBAN salvato.")
            return redirect("note_spese:dettaglio", pk)
    return _modulo(
        request,
        "IBAN per il rimborso",
        form,
        percorso=_percorso_nota(nota, "IBAN", ospite=_ospite(request)),
    )


@never_cache
@sensitive_post_parameters("iban")
@richiede(_e_capo)
def profilo(request: HttpRequest) -> HttpResponse:
    capo = piattaforma().capo_id(request.user)
    attuale = ProfiloPagamento.objects.filter(capo=capo).first()
    persona = piattaforma().persona(f"capo-{capo}")
    form = IbanForm(
        request.POST or None,
        profilo=True,
        initial={
            "iban": iban_in_chiaro(request.user, attuale) if attuale else "",
            "intestatario": attuale.intestatario if attuale else (persona.nome if persona else ""),
        },
    )
    if request.method == "POST" and form.is_valid():
        dati = form.cleaned_data
        compilazione.salva_profilo(
            request.user, dati["iban"], dati["intestatario"], di={"capo_id": capo or 0}
        )
        messages.success(request, "IBAN salvato: lo troverai già scritto nelle nuove note.")
        return redirect("note_spese:panoramica")
    return _modulo(
        request,
        "Il mio IBAN",
        form,
        spiegazione="Lo vedi solo tu e la segreteria. Cambiarlo qui non modifica le note già create.",
        percorso=_percorso(("Il mio IBAN", "")),
    )


@require_safe
@richiede(accede, con_link=True)
def pdf_nota(request: HttpRequest, pk: int) -> HttpResponse:
    nota = _nota(request, pk)
    completo = vede_iban(request.user, nota)
    risposta = HttpResponse(pdf.genera(nota, completo=completo), content_type="application/pdf")
    risposta["Content-Disposition"] = (
        content_disposition_header(False, pdf.nome_file(nota)) or "inline"
    )
    risposta["Cache-Control"] = "private, no-store"
    return risposta


# --- Righe --------------------------------------------------------------------------------


@require_safe
@richiede(accede, con_link=True)
def scegli_categoria(request: HttpRequest, pk: int) -> HttpResponse:
    nota = _nota_da_compilare(request, pk)
    if nota.stato != Stato.BOZZA:
        return redirect("note_spese:dettaglio", pk)
    attive = list(CategoriaSpesa.objects.filter(attiva=True))
    padri = {c.padre_id for c in attive}
    gruppi: dict[str, list[CategoriaSpesa]] = {}
    nomi = {c.pk: c.nome for c in attive}
    for categoria in attive:
        if categoria.pk not in padri:  # si sceglie una voce, non il suo gruppo
            gruppi.setdefault(nomi.get(categoria.padre_id or 0, "Altro"), []).append(categoria)
    return render(
        request,
        "note_spese/categorie.html",
        {
            "nota": nota,
            "gruppi": gruppi,
            "percorso": _percorso_nota(nota, "Nuova spesa", ospite=_ospite(request)),
        },
    )


@richiede(accede, con_link=True)
def riga(
    request: HttpRequest, pk: int, categoria: int | None = None, riga_pk: int | None = None
) -> HttpResponse:
    nota = _nota_da_compilare(request, pk)
    if nota.stato != Stato.BOZZA:
        return redirect("note_spese:dettaglio", pk)
    esistente = get_object_or_404(nota.righe, pk=riga_pk) if riga_pk else None
    voce = (
        esistente.categoria
        if esistente
        else get_object_or_404(CategoriaSpesa, pk=categoria, attiva=True, figlie=None)
    )
    if voce.in_auto:
        return _riga_auto(request, nota, voce, esistente)
    iniziali = (
        {c: getattr(esistente, c) for c in ("data", "importo", "tratta", "descrizione")}
        if esistente
        else None
    )
    form = SpesaForm(request.POST or None, categoria=voce, initial=iniziali)
    if request.method == "POST" and form.is_valid():
        try:
            salvata = compilazione.salva_spesa(
                nota, request.user, categoria=voce, riga=esistente, **form.cleaned_data
            )
        except ValidationError as errore:
            _errori(form, errore)
        else:
            if voce.richiede_giustificativo and not salvata.allegati.exists():
                return redirect(f"{reverse('note_spese:carica', args=[pk])}?riga={salvata.pk}")
            return redirect("note_spese:dettaglio", pk)
    return _modulo(
        request, voce.nome, form, percorso=_percorso_nota(nota, voce.nome, ospite=_ospite(request))
    )


def _passeggeri(dati: Any, gia_scelti: list[str], *, ospite: bool) -> list[Any]:
    """Un ospite non può aggiungere capi: scrivendone il numero ne scoprirebbe il nome."""
    if ospite:
        trovati = [piattaforma().persona(chiave) for chiave in gia_scelti]
        return [p for p in trovati if p]
    return [p for p in ricerca.persone(dati, "passeggeri") if p.chiave.startswith("capo-")]


def _riga_auto(
    request: HttpRequest, nota: NotaSpese, categoria: CategoriaSpesa, esistente: RigaSpesa | None
) -> HttpResponse:
    dati = request.POST if request.method == "POST" else None
    presenti = list(esistente.passeggeri.all()) if esistente else []
    ospite = _ospite(request)
    gia_scelti = [f"capo-{p.capo_id}" for p in presenti if p.capo_id]
    form = ViaggioForm(
        dati,
        initial={
            "data": esistente.data,
            "targa": esistente.targa,
            "altri": ", ".join(p.nome for p in presenti if not p.capo_id),
        }
        if esistente
        else None,
    )
    if dati is not None and form.is_valid():
        try:
            salvata = compilazione.salva_viaggio(
                nota,
                request.user,
                categoria=categoria,
                riga=esistente,
                passeggeri=_passeggeri(dati, gia_scelti, ospite=ospite),
                **form.cleaned_data,
            )
        except ValidationError as errore:
            _errori(form, errore)
        else:
            if salvata.importo is None:
                messages.warning(
                    request,
                    "Il viaggio è salvato, ma l'importo non si può ancora calcolare. Puoi riprovare "
                    "dalla nota, o inviarla: lo completerà la segreteria.",
                )
            return redirect("note_spese:dettaglio", nota.pk)
    campi = [
        ricerca.campo(
            "localita",
            "partenza",
            "Partenza",
            dati,
            iniziali=[esistente.partenza_id] if esistente else (),
        ),
        ricerca.campo(
            "localita",
            "arrivo",
            "Arrivo",
            dati,
            iniziali=[esistente.arrivo_id] if esistente else (),
        ),
        ricerca.campo(
            "capi",
            "passeggeri",
            "Passeggeri, oltre a chi guida",
            dati,
            iniziali=gia_scelti,
        ),
    ]
    if ospite:
        campi.pop()  # chi non ha un account non cerca nell'anagrafica
        form.fields["altri"].label = "Passeggeri, oltre a chi guida"
        form.fields["altri"].help_text = "Nome e cognome, separati da una virgola."
    for campo in campi:
        campo["errori"] = form.errors.get(campo["nome"], []) if dati is not None else []
    return render(
        request,
        "note_spese/viaggio.html",
        {
            "nota": nota,
            "categoria": categoria,
            "andata_ritorno": categoria.calcolo == CategoriaSpesa.Calcolo.ANDATA_RITORNO,
            "form": form,
            "campi": campi,
            "percorso": _percorso_nota(nota, categoria.nome, ospite=_ospite(request)),
        },
    )


@richiede(accede, con_link=True)
def ritorno(request: HttpRequest, pk: int, riga_pk: int) -> HttpResponse:
    nota = _nota_da_compilare(request, pk)
    andata = get_object_or_404(nota.righe, pk=riga_pk)
    form = RitornoForm(request.POST or None, initial={"data": nota.evento.al or andata.data})
    if request.method == "POST" and form.is_valid():
        try:
            compilazione.aggiungi_ritorno(andata, request.user, form.cleaned_data["data"])
        except ValidationError as errore:
            _errori(form, errore)
        else:
            return redirect("note_spese:dettaglio", pk)
    return _modulo(
        request,
        "Aggiungi il ritorno",
        form,
        spiegazione=f"Da {andata.arrivo} a {andata.partenza}, con la stessa auto e gli stessi "
        "passeggeri. Se qualcosa cambia, dopo puoi modificarlo.",
        percorso=_percorso_nota(nota, "Ritorno", ospite=_ospite(request)),
    )


@require_POST
@richiede(accede, con_link=True)
def elimina_riga(request: HttpRequest, pk: int, riga_pk: int) -> HttpResponse:
    nota = _nota_da_compilare(request, pk)
    try:
        compilazione.elimina_riga(get_object_or_404(nota.righe, pk=riga_pk), request.user)
    except ValidationError as errore:
        messages.error(request, " ".join(errore.messages))
    else:
        messages.success(request, "Spesa eliminata.")
    return redirect("note_spese:dettaglio", pk)


@richiede(_e_segreteria)
def correggi(request: HttpRequest, pk: int, riga_pk: int) -> HttpResponse:
    """Durante la verifica: importo, o chilometri con ?km=1 per le righe auto."""
    nota = _nota(request, pk)
    voce = get_object_or_404(nota.righe.select_related("categoria"), pk=riga_pk)
    chilometri = "km" in request.GET and voce.categoria.in_auto
    form: Any
    if chilometri:
        form = KmForm(request.POST or None, initial={"km": voce.km})
    else:
        form = ImportoForm(request.POST or None, initial={"importo": voce.importo})
    if request.method == "POST" and form.is_valid():
        dati = form.cleaned_data
        try:
            if chilometri:
                transizioni.correggi_km(voce, request.user, dati["km"], dati["motivo"])
            else:
                transizioni.correggi_importo(voce, request.user, dati["importo"], dati["motivo"])
        except ValidationError as errore:
            _errori(form, errore)
        else:
            messages.success(request, "Correzione salvata.")
            return redirect("note_spese:dettaglio", pk)
    return _modulo(
        request,
        "Correggi i chilometri" if chilometri else "Correggi l'importo",
        form,
        spiegazione=f"{voce}. L'importo chiesto dal capo resta visibile.",
        percorso=_percorso_nota(nota, "Correzione"),
    )


# --- Giustificativi -----------------------------------------------------------------------


@richiede(accede, con_link=True)
def carica(request: HttpRequest, pk: int) -> HttpResponse:
    nota = _nota_da_compilare(request, pk)
    righe = nota.righe.select_related("categoria")
    if nota.stato == Stato.DA_INTEGRARE:
        righe = righe.filter(pk=nota.rilievo_riga_id or 0)
    elif nota.stato != Stato.BOZZA:
        return redirect("note_spese:dettaglio", pk)
    scelta = request.GET.get("riga", "")
    iniziali = [scelta] if scelta.isdecimal() else [r.pk for r in righe[:2]]
    form = GiustificativoForm(
        request.POST or None,
        request.FILES or None,
        righe=righe,
        initial={"righe": iniziali if scelta or len(iniziali) == 1 else []},
    )
    if request.method == "POST" and form.is_valid():
        try:
            compilazione.carica(
                nota, request.user, form.cleaned_data["file"], list(form.cleaned_data["righe"])
            )
        except ValidationError as errore:
            _errori(form, errore)
        else:
            messages.success(request, "Giustificativo caricato.")
            return redirect("note_spese:dettaglio", pk)
    return _modulo(
        request,
        "Carica un giustificativo",
        form,
        spiegazione=f"Le fatture vanno intestate a: {piattaforma().ente.intestazione_fatture}.",
        con_file=True,
        percorso=_percorso_nota(nota, "Giustificativo", ospite=_ospite(request)),
    )


@require_safe
@richiede(accede, con_link=True)
def allegato(request: HttpRequest, pk: int, allegato: int) -> HttpResponseBase:
    file = get_object_or_404(_nota(request, pk).allegati, pk=allegato)
    return piattaforma().servi_file(file.file, file.nome, file.tipo)


@require_POST
@richiede(accede, con_link=True)
def elimina_allegato(request: HttpRequest, pk: int, allegato: int) -> HttpResponse:
    nota = _nota_da_compilare(request, pk)
    try:
        compilazione.elimina_allegato(get_object_or_404(nota.allegati, pk=allegato), request.user)
    except ValidationError as errore:
        messages.error(request, " ".join(errore.messages))
    else:
        messages.success(request, "Giustificativo eliminato.")
    return redirect("note_spese:dettaglio", pk)


# --- Segreteria: chiusura dell'anno ----------------------------------------------------------


@richiede(_e_segreteria)
def chiusura(request: HttpRequest) -> HttpResponse:
    if request.method == "POST":
        anno, viste = request.POST.get("anno", ""), request.POST.get("bozze", "")
        if not (anno.isdecimal() and len(anno) == 4 and viste.isdecimal() and len(viste) < 9):
            raise Http404
        try:
            n = transizioni.chiudi_anno(int(anno), request.user, bozze_viste=int(viste))
        except ValidationError as errore:
            messages.error(request, " ".join(errore.messages))
        else:
            messages.success(request, f"Anno {etichetta(int(anno))} chiuso. Bozze decadute: {n}.")
        return redirect("note_spese:chiusura")
    return render(
        request,
        "note_spese/chiusura.html",
        {
            "anni": [
                (a, transizioni.bozze_che_decadono(a)) for a in transizioni.anni_da_chiudere()
            ],
            "corrente": anno_scout(),
            "percorso": _percorso(("Chiusura dell'anno", "")),
        },
    )


# --- Impostazioni: la regola la cambiano anche gli Incaricati, il resto l'amministratore --------


@richiede(transizioni.puo_cambiare_regola)
def impostazioni(request: HttpRequest) -> HttpResponse:
    form = ImpostazioniForm(request.POST or None, instance=Impostazioni.correnti())
    if request.method == "POST" and form.is_valid():
        transizioni.cambia_impostazioni(request.user, **form.cleaned_data)
        messages.success(request, "Impostazioni salvate.")
        return redirect("note_spese:impostazioni")
    amministratore = _e_amministratore(request.user)
    return render(
        request,
        "note_spese/impostazioni.html",
        {
            "form": form,
            "amministratore": amministratore,
            "categorie": CategoriaSpesa.objects.select_related("padre") if amministratore else [],
            "tariffe": TariffaChilometrica.objects.all(),
            "percorso": _percorso(("Impostazioni", "")),
        },
    )


def _modifica_modello(
    request: HttpRequest, titolo: str, classe_form: Any, oggetto: Any
) -> HttpResponse:
    form = classe_form(request.POST or None, instance=oggetto)
    if request.method == "POST" and form.is_valid():
        salvato = form.save()
        registra(
            "note.configurazione",
            salvato,
            utente=request.user,
            descrizione=f"{titolo}: {salvato}",
            campi=form.changed_data,
        )
        messages.success(request, "Salvato.")
        return redirect("note_spese:impostazioni")
    return _modulo(
        request,
        titolo,
        form,
        percorso=_percorso(("Impostazioni", reverse("note_spese:impostazioni")), (titolo, "")),
    )


@richiede(_e_amministratore)
def categoria(request: HttpRequest, pk: int | None = None) -> HttpResponse:
    oggetto = get_object_or_404(CategoriaSpesa, pk=pk) if pk else None
    return _modifica_modello(request, "Categoria di spesa", CategoriaForm, oggetto)


@richiede(_e_amministratore)
def tariffa(request: HttpRequest, pk: int | None = None) -> HttpResponse:
    oggetto = get_object_or_404(TariffaChilometrica, pk=pk) if pk else None
    return _modifica_modello(request, "Tariffa chilometrica", TariffaForm, oggetto)
