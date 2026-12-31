"""Aggiornamento delle liste su Google (D-60, D-61). Lo esegue lo scheduler, mai una pagina.

Una lista si aggiorna dopo un import confermato, quando cambia il suo pubblico, quando lo chiede la
segreteria e ogni notte. Le uscite sono sempre per ultime.

Mai indirizzi, token o risposte di Google in log, esiti e problemi: di un errore imprevisto si
registra solo il tipo, senza la traccia.
"""

import datetime
import logging
import uuid
from collections.abc import Callable
from contextlib import suppress
from functools import wraps
from typing import Any

from django.conf import settings
from django.db import transaction
from django.db.models import F, Q, QuerySet
from django.urls import reverse
from django.utils import timezone

from timone.accounts.models import Ruolo, User
from timone.anagrafica.models import ImportAnagrafica
from timone.core import configurazione
from timone.core.notifiche import Avviso, avvisa
from timone.pubblici.models import ImportGiovani

from . import client
from .client import (
    CONSEGNA_NESSUNA,
    CONSEGNA_TUTTO,
    MEMBER,
    OWNER,
    ErroreGoogle,
    GiaMembro,
    GruppoSparito,
    IndirizzoOccupato,
    IndirizzoRifiutato,
    Membro,
)
from .membri import (
    Atteso,
    Confronto,
    canonico,
    in_anagrafica,
    membri_attesi,
    proprietario,
    segna_escluso,
)
from .models import Escluso, Esito, Iscritto, MailingList, Turno
from .profili import diverse, impostazioni_di

log = logging.getLogger("timone.gruppi_google")

ORA_CONTROLLO = 3
DURATA_TURNO = datetime.timedelta(minutes=30)
RIPROVA_DOPO = datetime.timedelta(minutes=30)
# Un import porta l'ora in cui è cominciata la sua transazione, non quella in cui si vede
MARGINE_IMPORT = datetime.timedelta(minutes=10)


def mancanze() -> list[str]:
    """Che cosa impedisce di usare le liste. Vuoto se è tutto pronto."""
    problemi = []
    if not client.configurato():
        problemi.append(
            "Timone non è collegato a Google: manca la chiave dell'account di servizio."
        )
    if not proprietario():
        problemi.append("Manca la casella proprietaria delle mailing list.")
    elif not proprietario().endswith(f"@{configurazione.gruppi_dominio()}"):
        problemi.append("La casella proprietaria non è del dominio delle mailing list.")
    return problemi


def senza_traccia(lavoro: Callable[[], object]) -> Callable[[], object]:
    """Per i lavori periodici: lo scheduler scriverebbe nel log il testo dell'eccezione."""

    @wraps(lavoro)
    def protetto() -> object:
        try:
            return lavoro()
        except Exception as errore:
            log.error("Lavoro %s non riuscito (%s)", lavoro.__name__, type(errore).__name__)
            return None

    return protetto


def avvisa_segreteria(titolo: str, testo: str, lista: MailingList | None = None) -> None:
    """Alla segreteria o, se non c'è nessuno, agli amministratori. Senza indirizzi."""
    for tipo in (Ruolo.Tipo.SEGRETERIA, Ruolo.Tipo.ADMIN):
        ruoli = Ruolo.objects.attivi().filter(tipo=tipo)
        utenti = list(User.objects.filter(is_active=True, ruoli__in=ruoli).distinct())
        if utenti:
            pagina = (
                reverse("gruppi_google:lista", args=[lista.pk])
                if lista
                else reverse("gruppi_google:elenco")
            )
            avvisa(utenti, Avviso(titolo, testo, pagina, "mailing_list"))
            return


# --- Un solo aggiornamento alla volta --------------------------------------------


def prendi_turno() -> str | None:
    Turno.objects.get_or_create(pk=1)
    adesso, chi = timezone.now(), uuid.uuid4().hex
    libero = Turno.objects.filter(pk=1).filter(Q(fino_al__isnull=True) | Q(fino_al__lte=adesso))
    return chi if libero.update(preso_da=chi, fino_al=adesso + DURATA_TURNO) else None


def rinnova_turno(chi: str) -> bool:
    # Un aggiornamento lungo non deve far sembrare fermo lo scheduler
    with suppress(OSError):
        settings.SCHEDULER_BATTITO.touch()
    return bool(
        Turno.objects.filter(pk=1, preso_da=chi).update(fino_al=timezone.now() + DURATA_TURNO)
    )


def lascia_turno(chi: str) -> None:
    Turno.objects.filter(pk=1, preso_da=chi).update(preso_da="", fino_al=None)


# --- Una lista ---------------------------------------------------------------------


class _Fermata(Exception):
    """Serve una conferma: il messaggio è per l'utente."""


class _Interrotto(Exception):
    """Lista spenta nel frattempo, o turno passato ad altri."""


class _Aggiornamento:
    """Una lista, dall'inizio alla fine. Ogni riga si scrive subito, senza una transazione unica:
    ciò che è già su Google non si può annullare."""

    def __init__(self, lista: MailingList, turno: str, *, completo: bool) -> None:
        self.lista = lista
        self.turno = turno
        self.completo = completo
        self.google = client.ClientGruppi(configurazione.gruppi_dominio())
        self.esito = Esito(lista=lista)
        self.da_non_togliere: set[str] = set()
        self.non_riconosciuti = 0
        self.appena_creato = False

    def esegui(self) -> str:
        """Un avviso da mostrare, vuoto se è tutto a posto."""
        membri = self._leggi_membri()
        attesi = membri_attesi(self.lista)
        confronto = Confronto(attesi, list(self.lista.iscritti.all()), membri)
        motivo = confronto.motivo_per_fermarsi(self.lista.conferma)
        if motivo:
            raise _Fermata(motivo)
        self._impostazioni()
        self._proprietario(membri)
        self._usciti_da_soli(confronto.usciti_da_soli)
        self.lista.iscritti.filter(pk__in=[r.pk for r in confronto.da_dimenticare]).delete()
        a_posto = set(
            self.lista.iscritti.filter(rifiutato=False, in_uscita=False).values_list(
                "indirizzo", "google_id"
            )
        )
        for atteso, membro in confronto.trovati:
            if (atteso.indirizzo, membro.id) not in a_posto:
                self._scrivi(atteso, membro.id)
        for atteso in confronto.entrano:
            self._entra(atteso)
        self._completa_id()
        if self.non_riconosciuti:
            return (
                "Di qualche membro Google usa un indirizzo che Timone non riconosce: per prudenza "
                "non è stato tolto nessuno."
            )
        self._uscite(confronto.escono)
        return ""

    def _passo(self) -> None:
        """Prima di ogni scrittura su Google: tiene il turno e si ferma se la lista è spenta."""
        accesa = MailingList.objects.filter(
            pk=self.lista.pk, accesa=True, in_distruzione_dal__isnull=True
        )
        if not rinnova_turno(self.turno) or not accesa.exists():
            raise _Interrotto

    def _salva(self, **campi: Any) -> None:
        MailingList.objects.filter(pk=self.lista.pk).update(**campi)
        for nome, valore in campi.items():
            setattr(self.lista, nome, valore)

    # --- Gruppo ---

    @property
    def _da_impostare(self) -> bool:
        return self.lista.gestisce_impostazioni and self.lista.impostazioni_applicate_il is None

    def _leggi_membri(self) -> list[Membro]:
        if not self.lista.gruppo_id:
            if self.lista.adottata:
                raise GruppoSparito
            self._crea_gruppo()
            return []
        # Creato da poco: Google può non vederlo ancora ovunque
        nuovo = self._da_impostare and not self.lista.adottata
        gruppo = self.google.cerca(self.lista.gruppo_id, nuovo=nuovo)[0]
        if gruppo is None:
            if nuovo:
                raise ErroreGoogle("Google non mostra ancora il gruppo appena creato.")
            raise GruppoSparito
        if gruppo.indirizzo != self.lista.indirizzo:
            raise ErroreGoogle(
                "Su Google l'indirizzo del gruppo è stato cambiato: va rimesso com'era."
            )
        return self.google.membri(gruppo.id)

    def _crea_gruppo(self) -> None:
        if not self.lista.segno:
            self._salva(segno=uuid.uuid4().hex)
        self._passo()
        try:
            gruppo = self.google.crea(
                self.lista.indirizzo,
                self.lista.nome,
                f"Mailing list gestita da Timone ({self.lista.segno}). "
                "I membri si aggiornano da soli.",
            )
        except IndirizzoOccupato:
            # Un tentativo precedente può averlo creato senza che la risposta arrivasse
            trovato = self.google.cerca(self.lista.indirizzo)[0]
            if trovato is None or self.lista.segno not in trovato.descrizione:
                raise
            gruppo = trovato
        self._salva(gruppo_id=gruppo.id)

    def _impostazioni(self) -> None:
        """Prima di qualsiasi membro: un gruppo appena creato può essere aperto a chiunque."""
        if not self.lista.gestisce_impostazioni:
            return
        indirizzo = self.lista.indirizzo
        if self._da_impostare:
            self._passo()
            self.appena_creato = not self.lista.adottata
            self.google.imposta(indirizzo, impostazioni_di(self.lista), nuovo=self.appena_creato)
            self._salva(impostazioni_applicate_il=timezone.now())
        elif self.completo:
            da_cambiare = diverse(self.lista, self.google.impostazioni(indirizzo))
            if da_cambiare:
                self._passo()
                self.google.imposta(indirizzo, da_cambiare)

    def _proprietario(self, membri: list[Membro]) -> None:
        """La casella della segreteria, senza copia dei messaggi. Gli altri proprietari restano."""
        casella = proprietario()
        gruppo_id = self.lista.gruppo_id
        membro = next((m for m in membri if canonico(m.indirizzo) == canonico(casella)), None)
        try:
            if membro is None:
                self._passo()
                try:
                    self.google.aggiungi(
                        gruppo_id, casella, OWNER, CONSEGNA_NESSUNA, nuovo=self.appena_creato
                    )
                    return
                except GiaMembro:
                    membro = self.google.membro(gruppo_id, casella)
            if membro.ruolo != OWNER:
                self._passo()
                self.google.modifica(gruppo_id, membro, OWNER, CONSEGNA_NESSUNA)
        except IndirizzoRifiutato:
            raise ErroreGoogle(
                "Google non accetta la casella proprietaria: controllala nella configurazione."
            ) from None

    # --- Membri ---

    def _scrivi(self, atteso: Atteso, google_id: str, *, rifiutato: bool = False) -> None:
        """Una riga per casella: di due grafie dello stesso Gmail ne resta una."""
        if google_id:
            altre = self.lista.iscritti.filter(google_id=google_id)
            altre.exclude(indirizzo=atteso.indirizzo).delete()
        Iscritto.objects.update_or_create(
            lista=self.lista,
            indirizzo=atteso.indirizzo,
            defaults={
                "google_id": google_id,
                "rifiutato": rifiutato,
                "in_uscita": False,
                "aggiunto_il": timezone.now(),
            },
        )

    def _usciti_da_soli(self, righe: list[Iscritto]) -> None:
        """Mai rimessi (D-61). Prima si chiede a Google di ciascuno: l'elenco può essere indietro."""
        conosciuti = in_anagrafica(self.lista, [r.indirizzo for r in righe])
        for riga in righe:
            try:
                membro = self.google.membro(self.lista.gruppo_id, riga.google_id or riga.indirizzo)
            except IndirizzoRifiutato:
                pass
            else:
                self.lista.iscritti.filter(pk=riga.pk).update(google_id=membro.id or riga.google_id)
                continue
            with transaction.atomic():
                segna_escluso(
                    self.lista,
                    riga.indirizzo,
                    conosciuti.get(canonico(riga.indirizzo), []),
                    Escluso.Motivo.USCITO,
                )
                riga.delete()
            self.esito.usciti_da_soli += 1

    def _entra(self, atteso: Atteso) -> None:
        self._passo()
        gruppo_id = self.lista.gruppo_id
        try:
            membro = self.google.aggiungi(
                gruppo_id, atteso.indirizzo, MEMBER, CONSEGNA_TUTTO, nuovo=self.appena_creato
            )
            self.esito.entrati += 1
        except IndirizzoRifiutato:
            self.esito.rifiutati += 1
            self._scrivi(atteso, "", rifiutato=True)
            return
        except GiaMembro:
            # C'è già con un'altra grafia: serve il suo id, o fra le uscite si toglierebbe lui
            try:
                membro = self.google.membro(gruppo_id, atteso.indirizzo)
            except IndirizzoRifiutato:
                self.non_riconosciuti += 1
                return
        self.da_non_togliere.add(membro.id)
        self._scrivi(atteso, membro.id)

    def _completa_id(self) -> None:
        """Degli indirizzi esterni Google non dà subito l'id. Chi ancora non compare, un'altra volta."""
        senza = list(self.lista.iscritti.filter(google_id="", rifiutato=False))
        if not senza:
            return
        membri = {canonico(m.indirizzo): m for m in self.google.membri(self.lista.gruppo_id)}
        for riga in senza:
            membro = membri.get(canonico(riga.indirizzo))
            if membro is not None:
                self.da_non_togliere.add(membro.id)
                self.lista.iscritti.filter(pk=riga.pk).update(google_id=membro.id)

    def _uscite(self, escono: list[tuple[Iscritto, Membro]]) -> None:
        for riga, membro in escono:
            if membro.id not in self.da_non_togliere:
                self._passo()
                # Se ci si ferma qui, chi manca non va scambiato per uno uscito da solo
                self.lista.iscritti.filter(pk=riga.pk).update(in_uscita=True)
                self.google.togli(self.lista.gruppo_id, membro.id)
                self.esito.usciti += 1
            self.lista.iscritti.filter(pk=riga.pk).delete()


def _notte_dovuta(lista: MailingList) -> bool:
    """Controllo completo, impostazioni comprese: una volta per notte, o quando lo si chiede."""
    adesso = timezone.localtime()
    return lista.controllata_il is None or (
        lista.controllata_il < adesso.date() and adesso.hour >= ORA_CONTROLLO
    )


def _registra(esito: Esito) -> None:
    """Un errore che si ripete identico resta una riga sola."""

    def contenuto(e: Esito) -> tuple:
        return (e.riuscito, e.messaggio, e.entrati, e.usciti, e.usciti_da_soli, e.rifiutati)

    ultimo = esito.lista.esiti.order_by("-pk").first()
    if ultimo is not None and not esito.riuscito and contenuto(ultimo) == contenuto(esito):
        Esito.objects.filter(pk=ultimo.pk).update(quando=esito.quando)
    else:
        esito.save()


def _aggiorna(lista: MailingList, turno: str) -> bool:
    """Aggiorna una lista e registra com'è andata. Falso se resta da rifare."""
    inizio, in_attesa_dal = timezone.now(), lista.in_attesa_dal
    completo = _notte_dovuta(lista)
    lavoro = _Aggiornamento(lista, turno, completo=completo)
    campi: dict[str, Any] = {}
    fatto = da_avvisare = False
    try:
        campi["problema"] = lavoro.esegui()
    except _Interrotto:
        campi["problema"] = "Aggiornamento interrotto prima della fine."
    except _Fermata as errore:
        campi |= {"problema": str(errore), "da_riconfermare": True, "conferma": None}
        fatto = da_avvisare = True
    except GruppoSparito as errore:
        campi["problema"] = str(errore)
        fatto = da_avvisare = True
    except IndirizzoOccupato as errore:
        # Il gruppo non è nato: si torna a scegliere l'indirizzo
        campi |= {"problema": str(errore), "accesa": False, "segno": "", "conferma": None}
        fatto = da_avvisare = True
    except ErroreGoogle as errore:
        campi["problema"] = str(errore)
    except Exception as errore:
        log.error("Mailing list %s: errore imprevisto (%s)", lista.pk, type(errore).__name__)
        campi["problema"] = "Aggiornamento interrotto da un errore imprevisto."
    else:
        fatto = True
        lavoro.esito.riuscito = not campi["problema"]
        campi |= {
            "aggiornata_il": timezone.now(),
            "da_riconfermare": False,
            "conferma": None,
            "avvisata_il": None,
        }
    if "aggiornata_il" not in campi:
        log.warning("Mailing list %s: aggiornamento non completato", lista.pk)
    lavoro.esito.messaggio = campi["problema"]
    _registra(lavoro.esito)
    if da_avvisare and lista.avvisata_il is None:
        campi["avvisata_il"] = timezone.now()
    if fatto:
        campi |= {"ultimo_giro_il": inizio, "riprova_dal": None}
        if completo:
            campi["controllata_il"] = timezone.localdate()
    else:
        campi["riprova_dal"] = timezone.now() + RIPROVA_DOPO
    with transaction.atomic():
        # Se nel frattempo qualcuno l'ha spenta non c'è più nulla da segnalare
        ancora = MailingList.objects.filter(pk=lista.pk, accesa=True).update(**campi)
        if fatto:
            # Una richiesta arrivata durante l'aggiornamento resta in attesa
            MailingList.objects.filter(pk=lista.pk, in_attesa_dal=in_attesa_dal).update(
                in_attesa_dal=None
            )
        if ancora and "avvisata_il" in campi and da_avvisare:
            avvisa_segreteria(
                f"Mailing list «{lista.nome}» da controllare", campi["problema"], lista
            )
    return fatto


# --- Quando si aggiorna ----------------------------------------------------------------


def in_funzione() -> QuerySet[MailingList]:
    return MailingList.objects.filter(accesa=True, in_distruzione_dal__isnull=True)


def _ultimo_import() -> datetime.datetime | None:
    date = [
        modello._default_manager.filter(stato="CONFERMATO", concluso_il__isnull=False)
        .order_by("-concluso_il")
        .values_list("concluso_il", flat=True)
        .first()
        for modello in (ImportAnagrafica, ImportGiovani)
    ]
    return max((d for d in date if d is not None), default=None)


def _segna_dovute() -> None:
    dovute = Q(ultimo_giro_il__isnull=True) | Q(pubblico__aggiornato_il__gte=F("ultimo_giro_il"))
    ultimo = _ultimo_import()
    if ultimo is not None:
        dovute |= Q(pubblico__isnull=False, ultimo_giro_il__lt=ultimo + MARGINE_IMPORT)
    ferme = in_funzione().filter(in_attesa_dal__isnull=True)
    chiavi = set(ferme.filter(dovute).values_list("pk", flat=True))
    chiavi |= {lista.pk for lista in ferme if _notte_dovuta(lista)}
    MailingList.objects.filter(pk__in=chiavi).update(in_attesa_dal=timezone.now())


def aggiorna_liste() -> int:
    """Lavoro periodico: le liste con qualcosa da fare. Restituisce quante ne ha completate."""
    if mancanze():
        return 0
    _segna_dovute()

    def pronte() -> QuerySet[MailingList]:
        return (
            in_funzione()
            .filter(in_attesa_dal__isnull=False)
            .filter(Q(riprova_dal__isnull=True) | Q(riprova_dal__lte=timezone.now()))
            .select_related("pubblico")
            .order_by("in_attesa_dal", "pk")
        )

    if not pronte().exists() or (turno := prendi_turno()) is None:
        return 0
    completate = 0
    provate: set[int] = set()
    try:
        while (lista := pronte().exclude(pk__in=provate).first()) and rinnova_turno(turno):
            provate.add(lista.pk)
            completate += _aggiorna(lista, turno)
    finally:
        lascia_turno(turno)
    return completate


def chiedi_aggiornamento(lista: MailingList, *, completo: bool = False) -> None:
    """Lo farà lo scheduler al prossimo giro."""
    campi: dict[str, Any] = {"in_attesa_dal": timezone.now(), "riprova_dal": None}
    if completo:
        campi["controllata_il"] = None
    MailingList.objects.filter(pk=lista.pk, accesa=True).update(**campi)
