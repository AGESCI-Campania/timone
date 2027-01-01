"""Aggiornamento delle app su OneSignal (D-49…D-53). Lo esegue lo scheduler, mai una pagina.

L'ordine conta. Prima di aggiungere qualcuno si rilegge sempre l'elenco completo di OneSignal: un
indirizzo che c'è già non si ricrea, gli si assegna solo l'identificativo, perché crearlo di nuovo
potrebbe reiscriverlo (D-52). Timone non scrive mai lo stato di iscrizione.

Mai indirizzi, chiavi o risposte di OneSignal in log e problemi.
"""

import datetime
import logging
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager, suppress
from typing import Any

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from timone.accounts.models import Ruolo, User
from timone.anagrafica.models import ImportAnagrafica
from timone.core.cifratura import ValoreIllegibile, decifra
from timone.core.notifiche import Avviso, avvisa
from timone.pubblici.models import Destinatari, ImportGiovani

from . import client, segmenti, statistiche
from .client import NOSTRO, ONESIGNAL, ErroreOneSignal, EsitoIncerto, NonTrovato, Rifiutato, Utente
from .etichette import NOSTRE
from .iscritti import Fuori, candidati, escludi, impronta, prepara, togli, togli_orfani
from .models import Allineamento, AppOneSignal, Escluso, Iscritto, Rimozione

log = logging.getLogger("timone.newsletter")

S = Iscritto.Stato
ORA_CONTROLLO = 3
RIPROVA_DOPO = datetime.timedelta(minutes=30)
# Un import porta l'ora in cui è cominciata la sua transazione, non quella in cui si vede
MARGINE_IMPORT = datetime.timedelta(minutes=10)
# Chi è stato appena aggiunto o tolto può non risultare subito nell'elenco
TEMPO_PER_COMPARIRE = datetime.timedelta(hours=24)
TEMPO_PER_RIPROVARE = datetime.timedelta(hours=1)
TEMPO_PER_SPARIRE = datetime.timedelta(days=7)
DURATA_ANTEPRIMA = datetime.timedelta(days=7)
# Oltre 5 persone e oltre il 20% ci si ferma: può essere un import sbagliato o un elenco incompleto
SOGLIA_MINIMA, SOGLIA_PERCENTO = 5, 20
_TURNO = 7_314_208  # chiave del blocco di PostgreSQL


class Fermata(Exception):
    """Serve la conferma della segreteria. Il messaggio è per l'utente."""


class Interrotta(Exception):
    """L'app è stata sospesa nel frattempo."""


def chiave_di(app: AppOneSignal) -> str:
    try:
        chiave = decifra(app.chiave_cifrata)
    except ValoreIllegibile:
        raise ErroreOneSignal("La chiave dell'app va inserita di nuovo.") from None
    if not chiave:
        raise ErroreOneSignal("Manca la chiave dell'app: la inserisce l'amministratore.")
    return chiave


def collega(app: AppOneSignal, **opzioni: Any) -> client.ClientOneSignal:
    return client.ClientOneSignal(app.app_id, chiave_di(app), **opzioni)


def troppi(quanti: int, totale: int) -> bool:
    return quanti > SOGLIA_MINIMA and quanti * 100 > SOGLIA_PERCENTO * totale


@contextmanager
def _turno() -> Iterator[bool]:
    """Un solo aggiornamento alla volta: OneSignal prepara un file per volta per tutto l'account.
    Se il processo muore PostgreSQL libera il blocco da solo."""
    with connection.cursor() as cursore:
        cursore.execute("SELECT pg_try_advisory_lock(%s)", [_TURNO])
        preso = cursore.fetchone()[0]
    try:
        yield preso
    finally:
        if preso:
            with connection.cursor() as cursore:
                cursore.execute("SELECT pg_advisory_unlock(%s)", [_TURNO])


def _battito() -> None:
    # Un aggiornamento lungo non deve far sembrare fermo lo scheduler
    with suppress(OSError):
        settings.SCHEDULER_BATTITO.touch()


def avvisa_segreteria(titolo: str, testo: str, app: AppOneSignal) -> None:
    """Alla segreteria o, se non c'è nessuno, agli amministratori."""
    for tipo in (Ruolo.Tipo.SEGRETERIA, Ruolo.Tipo.ADMIN):
        ruoli = Ruolo.objects.attivi().filter(tipo=tipo)
        utenti = list(User.objects.filter(is_active=True, ruoli__in=ruoli).distinct())
        if utenti:
            pagina = reverse("newsletter:app", args=[app.pk])
            avvisa(
                utenti,
                Avviso(titolo, testo, pagina, "newsletter", {"titolo": titolo, "testo": testo}),
            )
            return


# --- Allineamento iniziale -------------------------------------------------------------


def _segna_disiscritti(
    app: AppOneSignal, elenco: Iterable[Utente], fonte: str, fuori_posto: Callable[[Utente], bool]
) -> int:
    disiscritti = [u for u in elenco if u.disiscritto]
    return escludi(
        app,
        {u.email for u in disiscritti},
        fonte,
        fuori_posto={u.email for u in disiscritti if fuori_posto(u)},
    )


def prepara_allineamento(allineamento: Allineamento) -> None:
    """Legge l'elenco e prepara l'anteprima. Su OneSignal non cambia nulla; i disiscritti passano
    subito fra gli esclusi (D-53)."""
    app = allineamento.app
    elenco = collega(app).utenti()
    altri = Destinatari.RS if app.destinatari == Destinatari.CAPI else Destinatari.CAPI
    qui, altrove = candidati(app.destinatari), candidati(altri)
    _segna_disiscritti(
        app,
        elenco,
        Escluso.Fonte.ALLINEAMENTO,
        lambda u: u.email in altrove and u.email not in qui,
    )
    righe, vecchie, quanti = [], Counter[str](), Counter[str]()
    visti: set[str] = set()
    for utente in elenco:
        quanti["totale"] += 1
        quanti["disiscritti"] += utente.disiscritto
        quanti["etichette_illeggibili"] += not utente.etichette_leggibili
        quanti["ripetuti"] += utente.email in visti
        visti.add(utente.email)
        vecchie.update(k for k in utente.etichette if k not in NOSTRE)
        if utente.email in qui:
            tipo = "conosciuti"
        else:
            tipo = "spostare" if utente.email in altrove else "sconosciuti"
            righe.append({"onesignal_id": utente.onesignal_id, "email": utente.email, "tipo": tipo})
        quanti[tipo] += 1
    fuori = Fuori(app.destinatari)
    quanti["nuovi"] = sum(
        any(c.attivo for c in possibili)
        and email not in visti
        and not fuori.comprende(email, [c.persona for c in possibili])
        for email, possibili in qui.items()
    )
    # Annullato mentre si leggeva: non si riapre
    pronto = Allineamento.objects.filter(pk=allineamento.pk, stato=Allineamento.Stato.RICHIESTO)
    pronto.update(
        stato=Allineamento.Stato.PRONTO,
        pronto_il=timezone.now(),
        righe=righe,
        etichette=dict(vecchie),
        riepilogo=dict(quanti),
    )


# --- Una app ---------------------------------------------------------------------------------


class _Aggiornamento:
    """Un'app, dall'inizio alla fine. Ogni passo si scrive subito: ciò che è già su OneSignal non si
    può annullare."""

    def __init__(self, app: AppOneSignal, *, notte: bool) -> None:
        self.app = app
        self.notte = notte
        self.onesignal = collega(app)
        self.rifiutate = 0  # richieste che OneSignal non accetta: si va avanti con gli altri

    def esegui(self) -> str:
        """Un avviso da mostrare, vuoto se è tutto a posto."""
        self.togli_in_coda()
        elenco = self._leggi() if self.notte else None
        preparati = prepara(self.app)
        if troppi(len(preparati.uscite), preparati.totale) and not self.app.confermato:
            raise Fermata(
                f"L'aggiornamento toglierebbe da OneSignal {len(preparati.uscite)} iscritti su "
                f"{preparati.totale}."
            )
        if togli(preparati.uscite):
            self.togli_in_coda()
        da_aggiungere = self.app.iscritti.filter(
            stato__in=(S.DA_CREARE, S.INCERTO), da_scegliere=False
        )
        if elenco is None and da_aggiungere.exists():
            elenco = self._leggi()
        if elenco is not None:
            self.confronta(elenco)
        self.etichette()
        segmenti.aggiorna(self.app, self.onesignal, completo=self.notte)
        if self.notte:
            self._statistiche()
        if self.rifiutate:
            return (
                f"Modifiche rifiutate da OneSignal: {self.rifiutate}. Timone riproverà al prossimo "
                "aggiornamento."
            )
        return ""

    def _leggi(self) -> list[Utente]:
        """L'elenco completo. I disiscritti si segnano subito, anche se poi ci si ferma."""
        _battito()
        elenco = self.onesignal.utenti()
        da_spostare = set(
            self.app.rimozioni.exclude(destinazione="").values_list("valore", flat=True)
        )
        _segna_disiscritti(
            self.app, elenco, Escluso.Fonte.CONTROLLO, lambda u: u.onesignal_id in da_spostare
        )
        return elenco

    def _statistiche(self) -> None:
        """Se mancano le statistiche gli iscritti sono comunque a posto: si riprova domani."""
        _battito()
        problema = ""
        try:
            statistiche.aggiorna(self.app, self.onesignal)
        except ErroreOneSignal as errore:
            problema = str(errore)
        AppOneSignal.objects.filter(pk=self.app.pk).update(problema_statistiche=problema)

    def _passo(self) -> None:
        _battito()
        if not AppOneSignal.objects.filter(pk=self.app.pk, attiva=True).exists():
            raise Interrotta

    # --- Uscite ---

    def togli_in_coda(self) -> None:
        coda = list(self.app.rimozioni.filter(fatta_il__isnull=True))
        attesi = self._non_ancora_arrivati(coda)
        for voce in coda:
            if voce.impronta in attesi:
                continue
            self._passo()
            try:
                self.onesignal.elimina_utente(voce.alias, voce.valore)
            except Rifiutato:
                self.rifiutate += 1
                continue
            Rimozione.objects.filter(pk=voce.pk).update(fatta_il=timezone.now())

    @staticmethod
    def _non_ancora_arrivati(coda: list[Rimozione]) -> set[str]:
        """Chi è nell'app sbagliata si toglie solo quando nell'altra c'è già. Non si aspetta chi è
        disiscritto, non è più attivo o non è più in anagrafica: nell'altra non arriverà."""
        attesi: set[str] = set()
        for destinazione in {v.destinazione for v in coda if v.destinazione}:
            presenti = Iscritto.objects.filter(app__destinatari=destinazione, stato=S.PRESENTE)
            arrivati = {impronta(e) for e in presenti.values_list("email", flat=True)}
            attesi |= (
                {
                    impronta(email)
                    for email, possibili in candidati(destinazione).items()
                    if any(c.attivo for c in possibili)
                }
                - arrivati
                - Fuori(destinazione).impronte
            )
        return attesi

    # --- Confronto con l'elenco di OneSignal ---

    def confronta(self, elenco: list[Utente]) -> None:
        app = self.app
        per_id = {u.external_id: u for u in elenco if u.external_id}
        per_email: dict[str, list[Utente]] = defaultdict(list)
        for utente in elenco:
            per_email[utente.email].append(utente)
        adesso = timezone.now()
        attesi = app.iscritti.filter(stato=S.PRESENTE)
        spariti = [
            i.pk
            for i in attesi
            if str(i.identificativo) not in per_id
            and i.email not in per_email
            and (i.presente_dal is None or i.presente_dal < adesso - TEMPO_PER_COMPARIRE)
        ]
        totale = attesi.count()
        if troppi(len(spariti), totale) and not app.confermato:
            # Con un elenco incompleto un disiscritto sembrerebbe un indirizzo nuovo
            raise Fermata(
                f"Nell'elenco di OneSignal mancano {len(spariti)} iscritti su {totale}: può essere "
                "un guasto, quindi non è stato aggiunto nessuno."
            )
        app.iscritti.filter(pk__in=spariti, stato=S.PRESENTE).update(stato=S.ASSENTE)

        fuori = Fuori(app.destinatari)
        in_uscita = set(app.rimozioni.values_list("valore", flat=True))
        nostri: set[str] = set()  # id di OneSignal degli iscritti di Timone
        stati = [S.DA_CREARE, S.INCERTO, S.PRESENTE, S.ASSENTE]
        if self.notte:
            stati.append(S.RIFIUTATO)
        for iscritto in app.iscritti.filter(stato__in=stati).select_related("capo", "giovane"):
            trovato = per_id.get(str(iscritto.identificativo))
            noti = [trovato] if trovato else per_email.get(iscritto.email, [])
            if any({u.onesignal_id, u.external_id} & in_uscita for u in noti):
                continue  # lo si sta togliendo: si vedrà quando non c'è più
            if noti:
                nostri.add(noti[0].onesignal_id)
                self._adotta(iscritto, noti[0], assegna=trovato is None)
            elif iscritto.stato not in (S.PRESENTE, S.ASSENTE) and not iscritto.da_scegliere:
                self._crea(iscritto, fuori)
        self._pulisci(u for u in elenco if u.onesignal_id not in nostri)

    def _adotta(self, iscritto: Iscritto, utente: Utente, *, assegna: bool) -> None:
        """OneSignal conosce già l'indirizzo: mai una creazione, solo identificativo ed etichette."""
        if not utente.onesignal_id:
            self._stato(iscritto, S.RIFIUTATO)
            return
        if assegna:
            self._passo()
            try:
                self.onesignal.assegna_identificativo(
                    utente.onesignal_id, str(iscritto.identificativo)
                )
            except Rifiutato, NonTrovato:
                self._stato(iscritto, S.RIFIUTATO)
                return
        da_cancellare = {*NOSTRE, *self.app.etichette_vecchie}
        self._stato(
            iscritto,
            S.PRESENTE,
            etichette_inviate={k: v for k, v in utente.etichette.items() if k in da_cancellare},
            presente_dal=iscritto.presente_dal or timezone.now(),
        )

    def _crea(self, iscritto: Iscritto, fuori: Fuori) -> None:
        """Solo un indirizzo che non è nell'elenco appena letto e non è mai stato disiscritto."""
        persona = iscritto.capo or iscritto.giovane
        if fuori.comprende(iscritto.email, [persona] if persona else []):
            Iscritto.objects.filter(pk=iscritto.pk).delete()
            return
        adesso = timezone.now()
        if (
            iscritto.stato == S.INCERTO
            and iscritto.tentato_il
            and iscritto.tentato_il > adesso - TEMPO_PER_RIPROVARE
        ):
            return  # può essere arrivato e non comparire ancora
        self._passo()
        if not self._stato(iscritto, S.INCERTO, tentato_il=adesso):
            return  # si è disiscritto proprio ora
        try:
            self.onesignal.crea_utente(
                str(iscritto.identificativo), iscritto.email, iscritto.etichette
            )
        except EsitoIncerto:
            return  # al prossimo giro l'elenco dirà se c'è
        except Rifiutato:
            self._stato(iscritto, S.RIFIUTATO)
            return
        self._stato(
            iscritto,
            S.PRESENTE,
            etichette_inviate=iscritto.etichette,
            presente_dal=adesso,
        )

    @staticmethod
    def _stato(iscritto: Iscritto, stato: str, **campi: Any) -> bool:
        """Falso se intanto è arrivata una disiscrizione, che vince sempre."""
        righe = Iscritto.objects.filter(pk=iscritto.pk).exclude(stato=S.DISISCRITTO)
        cambiato = bool(righe.update(stato=stato, **campi))
        if cambiato:
            iscritto.stato = stato
        return cambiato

    # --- Etichette ---

    def etichette(self) -> None:
        for iscritto in self.app.iscritti.filter(stato=S.PRESENTE, da_scegliere=False):
            volute, inviate = iscritto.etichette, iscritto.etichette_inviate
            if volute == inviate:
                continue
            diverse = {k: v for k, v in volute.items() if inviate.get(k) != v}
            diverse |= {k: "" for k in inviate if k not in volute}
            self._passo()
            try:
                self.onesignal.cambia_etichette(NOSTRO, str(iscritto.identificativo), diverse)
            except NonTrovato:
                # Appena aggiunto può non vedersi ancora; altrimenti lo dirà il controllo
                continue
            except Rifiutato:
                self.rifiutate += 1
                continue
            Iscritto.objects.filter(pk=iscritto.pk).update(etichette_inviate=volute)

    def _pulisci(self, altri: Iterable[Utente]) -> None:
        """Chi non è gestito da Timone non deve avere né le etichette di prima né le nostre:
        entrerebbe nei segmenti."""
        da_cancellare = {*NOSTRE, *self.app.etichette_vecchie}
        for utente in altri:
            presenti = da_cancellare & utente.etichette.keys()
            if presenti and utente.onesignal_id:
                self._passo()
                try:
                    self.onesignal.cambia_etichette(
                        ONESIGNAL, utente.onesignal_id, dict.fromkeys(sorted(presenti), "")
                    )
                except NonTrovato:
                    continue
                except Rifiutato:
                    self.rifiutate += 1


# --- Quando ---------------------------------------------------------------------------------------


def _notte_dovuta(app: AppOneSignal) -> bool:
    adesso = timezone.localtime()
    return app.controllata_il is None or (
        app.controllata_il < adesso.date() and adesso.hour >= ORA_CONTROLLO
    )


def _ultimo_import(app: AppOneSignal) -> datetime.datetime | None:
    modello: Any = ImportGiovani if app.minori else ImportAnagrafica
    return (
        modello.objects.filter(stato="CONFERMATO", concluso_il__isnull=False)
        .order_by("-concluso_il")
        .values_list("concluso_il", flat=True)
        .first()
    )


def _da_fare(app: AppOneSignal) -> bool:
    if app.da_confermare and not app.confermato and not _notte_dovuta(app):
        return False
    ultimo = _ultimo_import(app)
    return (
        app.in_attesa_dal is not None
        or app.ultimo_giro_il is None
        or _notte_dovuta(app)
        or (ultimo is not None and app.ultimo_giro_il < ultimo + MARGINE_IMPORT)
        or segmenti.da_aggiornare(app)
    )


def _esegui(app: AppOneSignal, lavoro: Callable[[], str | None]) -> bool:
    """Esegue e registra l'eventuale problema sull'app. Vero se è arrivato in fondo."""
    campi: dict[str, Any] = {"problema": "", "riprova_dal": None, "da_confermare": False}
    riuscito = False
    try:
        campi["problema"] = lavoro() or ""
        riuscito = True
    except Interrotta:
        campi["problema"] = "Aggiornamento interrotto prima della fine."
    except Fermata as errore:
        campi |= {"problema": str(errore), "da_confermare": True}
    except ErroreOneSignal as errore:
        attesa = max(RIPROVA_DOPO, datetime.timedelta(seconds=errore.attesa))
        campi |= {"problema": str(errore), "riprova_dal": timezone.now() + attesa}
    except Exception as errore:
        log.error("Newsletter, app %s: errore imprevisto (%s)", app.pk, type(errore).__name__)
        campi |= {
            "problema": "Aggiornamento interrotto da un errore imprevisto.",
            "riprova_dal": timezone.now() + RIPROVA_DOPO,
        }
    if riuscito:
        campi |= {"avvisata_il": None, "confermato": False}
    elif campi["da_confermare"] and app.avvisata_il is None:
        campi["avvisata_il"] = timezone.now()
    with transaction.atomic():
        AppOneSignal.objects.filter(pk=app.pk).update(**campi)
        if "avvisata_il" in campi and not riuscito:
            avvisa_segreteria(f"Newsletter «{app.nome}» da controllare", campi["problema"], app)
    return riuscito


def _aggiorna(app: AppOneSignal) -> bool:
    inizio, in_attesa_dal, notte = timezone.now(), app.in_attesa_dal, _notte_dovuta(app)
    if app.da_confermare and not app.confermato:
        notte = True
    riuscito = _esegui(app, lambda: _Aggiornamento(app, notte=notte).esegui())
    righe = AppOneSignal.objects.filter(pk=app.pk)
    if riuscito:
        righe.update(ultimo_giro_il=inizio)
        # Una richiesta arrivata durante l'aggiornamento resta in attesa
        righe.filter(in_attesa_dal=in_attesa_dal).update(in_attesa_dal=None)
    ferma = righe.filter(da_confermare=True).exists()
    if notte and (riuscito or ferma):
        righe.update(controllata_il=timezone.localdate())
    return riuscito


def aggiorna_newsletter() -> int:
    """Lavoro periodico. Restituisce quante app ha aggiornato."""
    togli_orfani()
    adesso = timezone.now()
    aperte = AppOneSignal.objects.filter(attiva=True).exclude(chiave_cifrata="")
    aperte = aperte.filter(Q(riprova_dal__isnull=True) | Q(riprova_dal__lte=adesso))
    richiesti = Allineamento.objects.filter(stato=Allineamento.Stato.RICHIESTO, app__in=aperte)
    pronte = [a for a in aperte.filter(allineata_il__isnull=False) if _da_fare(a)]
    if not pronte and not richiesti.exists():
        return 0
    completate = 0
    with _turno() as preso:
        if not preso:
            return 0
        for allineamento in richiesti.select_related("app"):
            _battito()
            _esegui(allineamento.app, lambda a=allineamento: prepara_allineamento(a))  # type: ignore[misc]
        for app in pronte:
            app.refresh_from_db()
            if app.pronta:
                completate += _aggiorna(app)
    return completate


def pulisci() -> None:
    """Lavoro periodico (A-08): anteprime dimenticate, coda già smaltita."""
    adesso = timezone.now()
    Allineamento.objects.filter(
        stato=Allineamento.Stato.PRONTO, pronto_il__lt=adesso - DURATA_ANTEPRIMA
    ).update(stato=Allineamento.Stato.ANNULLATO, righe=[], concluso_il=adesso)
    Rimozione.objects.filter(fatta_il__lt=adesso - TEMPO_PER_SPARIRE).delete()
