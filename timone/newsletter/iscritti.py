"""Chi deve essere iscritto e chi non lo sarà mai più (D-49, D-52, D-76). Solo database.

Chi va tolto da OneSignal si mette in coda (`Rimozione`): la rete la usa solo lo scheduler.
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone
from django.utils.crypto import salted_hmac

from timone.anagrafica.models import Capo, Censimento, Incarico, TipoIncarico
from timone.gruppi_google.membri import canonico
from timone.pubblici.models import Destinatari, SocioGiovane
from timone.pubblici.ricerca_soci import nati_entro

from . import etichette as tag
from .models import AppOneSignal, Escluso, EsitoCapo, Iscritto, Rimozione

S = Iscritto.Stato


def impronta(email: str) -> str:
    """Riconosce un indirizzo disiscritto senza conservarlo. Usa la chiave di cifratura, che non si
    cambia mai: con un'altra i disiscritti non si riconoscerebbero più."""
    if not settings.TIMONE_CHIAVE_CIFRATURA:
        raise ImproperlyConfigured("Manca TIMONE_CHIAVE_CIFRATURA.")
    return salted_hmac(
        "newsletter.escluso",
        canonico(email),
        secret=settings.TIMONE_CHIAVE_CIFRATURA,
        algorithm="sha256",
    ).hexdigest()


def campo_di(persona: Any) -> str:
    return "capo" if isinstance(persona, Capo) else "giovane"


# --- Persone ed etichette ---------------------------------------------------------


@dataclass
class Candidato:
    persona: Any
    attivo: bool
    etichette: dict[str, str]


def _capi() -> Iterable[Candidato]:
    """Solo chi ha dato il consenso per iscrizione e attività, che copre la newsletter (D-14)."""
    ultimi: dict[int, Censimento] = {}
    censimenti = Censimento.objects.select_related("gruppo__zona", "codice")
    for censimento in censimenti.order_by("anno_scout", "pk"):
        ultimi[censimento.codice.capo_id] = censimento
    principali: dict[int, TipoIncarico] = {}
    incarichi = Incarico.objects.attivi(timezone.localdate()).select_related("tipo")
    for incarico in incarichi.order_by("-tipo__ordine", "-tipo__nome"):
        principali[incarico.capo_id] = incarico.tipo
    capi = Capo.objects.filter(anonimizzato_il__isnull=True, unito_a__isnull=True)
    for capo in capi.exclude(email="").order_by("pk"):
        ultimo = ultimi.get(capo.pk)
        if ultimo is None or not ultimo.consenso_2a:
            continue
        yield Candidato(
            capo,
            capo.attivo,
            tag.componi(
                Destinatari.CAPI,
                gruppo=ultimo.gruppo,
                anno=ultimo.anno_scout,
                attivo=capo.attivo,
                incarico=principali.get(capo.pk),
            ),
        )


def _giovani() -> Iterable[Candidato]:
    """Il consenso l'ha già controllato l'import; l'età si ricontrolla sempre."""
    persone = SocioGiovane.objects.filter(data_nascita__lte=nati_entro(timezone.localdate()))
    for persona in persone.exclude(email="").select_related("gruppo__zona").order_by("pk"):
        yield Candidato(
            persona,
            persona.attivo,
            tag.componi(
                Destinatari.RS,
                gruppo=persona.gruppo,
                anno=persona.anno_scout,
                attivo=persona.attivo,
            ),
        )


def candidati(destinatari: str) -> dict[str, list[Candidato]]:
    """Indirizzo -> persone che lo usano."""
    trovati: dict[str, list[Candidato]] = defaultdict(list)
    for candidato in _capi() if destinatari == Destinatari.CAPI else _giovani():
        trovati[candidato.persona.email.strip().lower()].append(candidato)
    return trovati


def _preferito(iscritto: Iscritto, possibili: Sequence[Candidato]) -> Candidato | None:
    """Vale la scelta della segreteria; se manca, la prima persona se i dati sono tutti uguali,
    altrimenti None: va scelta."""
    if iscritto.scelta_il:
        for candidato in possibili:
            if getattr(iscritto, f"{campo_di(candidato.persona)}_id") == candidato.persona.pk:
                return candidato
    if all(c.etichette == possibili[0].etichette for c in possibili):
        return possibili[0]
    return None


# --- Disiscritti ------------------------------------------------------------------


class Fuori:
    """I disiscritti di tutte le app: chi lo è da una non viene aggiunto a nessun'altra."""

    def __init__(self) -> None:
        self.impronte: set[str] = set()
        self.persone: set[tuple[str, int | None]] = set()
        for riga in Escluso.objects.values_list("impronta", "capo", "giovane"):
            self.impronte.add(riga[0])
            self.persone |= {("capo", riga[1]), ("giovane", riga[2])}

    def comprende(self, email: str, persone: Iterable[Any]) -> bool:
        return impronta(email) in self.impronte or any(
            (campo_di(p), p.pk) in self.persone for p in persone
        )


def _persone_con(emails: Iterable[str]) -> dict[str, list[Any]]:
    """Casella -> tutte le persone conosciute che la usano, anche di altre app."""
    cercate = {canonico(e) for e in emails}
    trovate: dict[str, list[Any]] = defaultdict(list)
    if not cercate:
        return trovate
    fonti: tuple[QuerySet[Any], ...] = (
        Capo.objects.filter(anonimizzato_il__isnull=True),
        SocioGiovane.objects.all(),
    )
    for fonte in fonti:
        for persona in fonte.exclude(email="").only("pk", "email"):
            if (casella := canonico(persona.email)) in cercate:
                trovate[casella].append(persona)
    return trovate


@transaction.atomic
def escludi(app: AppOneSignal, emails: Iterable[str], fonte: str) -> int:
    """Segna i disiscritti. Ripeterlo non cambia nulla. Restituisce quanti sono nuovi."""
    AppOneSignal.objects.select_for_update().get(pk=app.pk)  # due avvisi insieme: uno alla volta
    per_impronta = {impronta(e): e for e in emails}
    noti = set(app.esclusi.filter(impronta__in=per_impronta).values_list("impronta", flat=True))
    nuovi = {i: e for i, e in per_impronta.items() if i not in noti}
    persone = _persone_con(nuovi.values())
    righe = []
    for chiave, email in nuovi.items():
        comuni = {"app": app, "impronta": chiave, "fonte": fonte}
        righe += [
            Escluso(**comuni, **{campo_di(p): p}) for p in persone.get(canonico(email), [])
        ] or [Escluso(**comuni)]
    Escluso.objects.bulk_create(righe)
    if per_impronta:
        caselle = {canonico(e) for e in per_impronta.values()}
        aperti = app.iscritti.exclude(stato=S.DISISCRITTO)
        chiavi = [i.pk for i in aperti.only("pk", "email") if canonico(i.email) in caselle]
        app.iscritti.filter(pk__in=chiavi).update(stato=S.DISISCRITTO)
    return len(nuovi)


def escludi_identificativo(app: AppOneSignal, identificativo: Any, fonte: str) -> bool:
    """Da un avviso di OneSignal, che non contiene l'indirizzo. Falso se non è di Timone."""
    iscritto = app.iscritti.filter(identificativo=identificativo).first()
    if iscritto is None:
        return False
    escludi(app, [iscritto.email], fonte)
    return True


# --- Preparare gli iscritti ---------------------------------------------------------


@dataclass
class Preparati:
    uscite: list[Iscritto] = field(default_factory=list)
    totale: int = 0


@transaction.atomic
def prepara(app: AppOneSignal) -> Preparati:
    """Mette in pari gli iscritti con l'anagrafica. Chi deve uscire è solo restituito.

    Chi non rinnova resta, con l'ultimo anno; un nuovo indirizzo entra solo se la persona è attiva.
    """
    per_email = candidati(app.destinatari)
    righe = {i.email: i for i in app.iscritti.all()}
    fuori = Fuori()
    nuovi: list[Iscritto] = []
    cambiati: list[Iscritto] = []
    for email, possibili in per_email.items():
        iscritto = righe.get(email)
        if iscritto is None:
            if not any(c.attivo for c in possibili):
                continue
            if fuori.comprende(email, [c.persona for c in possibili]):
                continue
            iscritto = Iscritto(app=app, email=email)
        prima = (iscritto.capo_id, iscritto.giovane_id, iscritto.da_scegliere, iscritto.etichette)
        scelto = _preferito(iscritto, possibili)
        iscritto.da_scegliere = scelto is None
        if scelto is None:
            iscritto.scelta_il = None  # la persona scelta non usa più questo indirizzo
        else:
            iscritto.capo = iscritto.giovane = None
            setattr(iscritto, campo_di(scelto.persona), scelto.persona)
            iscritto.etichette = scelto.etichette
        dopo = (iscritto.capo_id, iscritto.giovane_id, iscritto.da_scegliere, iscritto.etichette)
        if iscritto.pk is None:
            nuovi.append(iscritto)
        elif prima != dopo:
            cambiati.append(iscritto)
    Iscritto.objects.bulk_create(nuovi, ignore_conflicts=True)
    # Mai lo stato: nel frattempo può essere arrivata una disiscrizione
    Iscritto.objects.bulk_update(
        cambiati, ["capo", "giovane", "da_scegliere", "scelta_il", "etichette"], batch_size=500
    )
    return Preparati([i for e, i in righe.items() if e not in per_email], len(righe))


# --- Togliere da OneSignal --------------------------------------------------------------


def metti_in_coda(iscritto: Iscritto) -> None:
    """Toglie l'iscritto da Timone e lo mette in coda per OneSignal, se può esserci arrivato."""
    if iscritto.stato not in (S.DA_CREARE, S.RIFIUTATO):
        Rimozione.objects.get_or_create(
            app_id=iscritto.app_id,
            alias=Rimozione.Alias.NOSTRO,
            valore=str(iscritto.identificativo),
        )
    iscritto.delete()


@transaction.atomic
def togli(iscritti: Iterable[Iscritto]) -> int:
    quanti = 0
    chiavi = [i.pk for i in iscritti]
    for iscritto in Iscritto.objects.select_for_update().filter(pk__in=chiavi):
        metti_in_coda(iscritto)
        quanti += 1
    return quanti


def togli_orfani() -> int:
    """Chi non ha più una persona, perché i suoi dati sono scaduti: senza chiedere conferma."""
    return togli(Iscritto.objects.filter(capo=None, giovane=None, da_scegliere=False))


def dimentica(capo: Capo) -> None:
    """In `ANONIMIZZA_ANCHE`: gira nella transazione che toglie i dati del capo (A-08)."""
    EsitoCapo.objects.filter(capo=capo).delete()
    Escluso.objects.filter(capo=capo).update(capo=None)  # resta solo l'impronta
    email = capo.email.strip().lower()
    di_altri = email and (
        Capo.objects.filter(email__iexact=email, anonimizzato_il__isnull=True, unito_a__isnull=True)
        .exclude(pk=capo.pk)
        .exists()
    )
    suoi = Iscritto.objects.select_for_update(of=("self",)).filter(
        Q(capo=capo) | Q(email=email, app__destinatari=Destinatari.CAPI)
    )
    for iscritto in suoi:
        if di_altri and iscritto.email == email:
            # L'indirizzo è anche di un'altra persona: al prossimo giro valgono i suoi dati
            Iscritto.objects.filter(pk=iscritto.pk).update(
                capo=None, scelta_il=None, da_scegliere=True
            )
        else:
            metti_in_coda(iscritto)
