"""Statistiche degli invii (D-54, D-76).

Per persona solo i capi, 7 giorni dopo l'invio e per 24 mesi. Per Rover e Scolte il file di OneSignal
si legge in memoria e si salvano solo i totali: chi ha aperto o cliccato non si salva mai.
"""

import datetime
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from timone.accounts.permessi import e_segreteria
from timone.organizzazione.models import Gruppo
from timone.pubblici.services import SOGLIA_PICCOLI_NUMERI, gestisce_pubblici

from .client import Attivita, ClientOneSignal, FormatoIgnoto, NonTrovato
from .iscritti import escludi
from .models import AppOneSignal, Escluso, EsitoCapo, Invio, Segmento, TotaleInvio

PRIMA_LETTURA = datetime.timedelta(days=90)
SI_AGGIORNA_PER = datetime.timedelta(days=35)
DETTAGLIO_DOPO = datetime.timedelta(days=7)
DETTAGLIO_ENTRO = datetime.timedelta(days=29)  # OneSignal lo tiene 30 giorni
MESI_PER_PERSONA = 24

AVVERTENZA = (
    "Le aperture sono approssimate: alcuni programmi di posta le segnalano anche se nessuno ha "
    "letto, altri non le segnalano mai. I clic sono più affidabili."
)
MISURE = ("consegnati", "aperture", "clic", "disiscritti")
D = Invio.Dettaglio


# --- Lettura da OneSignal -----------------------------------------------------------


def aggiorna(app: AppOneSignal, onesignal: ClientOneSignal) -> None:
    adesso = timezone.now()
    dal = adesso - (SI_AGGIORNA_PER if app.invii.exists() else PRIMA_LETTURA)
    for messaggio in onesignal.messaggi(dal):
        numeri = {nome: n for nome, n in messaggio.numeri.items() if n is not None}
        Invio.objects.update_or_create(
            app=app,
            messaggio_id=messaggio.id,
            defaults={
                "nome": messaggio.nome[:200],
                "inviato_il": messaggio.inviato_il,
                "segmenti": messaggio.segmenti,
                **numeri,
            },
        )
    da_leggere = app.invii.filter(
        dettaglio__in=(D.IN_ATTESA, D.NON_LEGGIBILE), inviato_il__lte=adesso - DETTAGLIO_DOPO
    )
    for invio in da_leggere.order_by("inviato_il"):
        prima = app.allineata_il is None or invio.inviato_il < app.allineata_il
        if prima or invio.inviato_il < adesso - DETTAGLIO_ENTRO:
            _segna(invio, invio.dettaglio if invio.dettaglio != D.IN_ATTESA else D.NON_DISPONIBILE)
            continue
        try:
            attivita = onesignal.attivita(invio.messaggio_id)
        except NonTrovato:
            _segna(invio, D.NON_DISPONIBILE)
        except FormatoIgnoto:
            _segna(invio, D.NON_LEGGIBILE)
        else:
            salva_dettaglio(invio, attivita)


def _segna(invio: Invio, dettaglio: str) -> None:
    Invio.objects.filter(pk=invio.pk).update(dettaglio=dettaglio)


@dataclass
class _Somma:
    iscritti: int = 0
    valori: dict[str, int | None] = field(default_factory=lambda: dict.fromkeys(MISURE, 0))

    def aggiungi(self, attivita: Attivita) -> None:
        """Se di una persona il dato manca, il totale non si conosce."""
        self.iscritti += 1
        letti = (attivita.consegnato, attivita.aperto, attivita.cliccato, attivita.disiscritto)
        for nome, letto in zip(MISURE, letti, strict=True):
            parziale = self.valori[nome]
            self.valori[nome] = None if letto is None or parziale is None else parziale + letto


@transaction.atomic
def salva_dettaglio(invio: Invio, attivita: dict[str, Attivita]) -> None:
    app = invio.app
    iscritti = {str(i.identificativo): i for i in app.iscritti.all()}
    conosciuti = [(iscritti[chi], esito) for chi, esito in attivita.items() if chi in iscritti]
    escludi(app, [i.email for i, esito in conosciuti if esito.disiscritto], Escluso.Fonte.INVIO)
    somme: dict[tuple[str, str], _Somma] = defaultdict(_Somma)
    for iscritto, esito in conosciuti:
        zona, gruppo = iscritto.etichette.get("zona", ""), iscritto.etichette.get("gruppo", "")
        somme[zona, ""].aggiungi(esito)
        if gruppo:
            somme[zona, gruppo].aggiungi(esito)
    nomi = dict(Gruppo.objects.values_list("ordinale", "nome"))
    totali = [
        TotaleInvio(
            invio=invio,
            zona=zona,
            # L'ordinale distingue due gruppi con lo stesso nome
            gruppo=f"{nomi.get(gruppo, 'Gruppo')} ({gruppo})"[:100] if gruppo else "",
            iscritti=somma.iscritti,
            **somma.valori,
        )
        for (zona, gruppo), somma in somme.items()
    ]
    invio.totali.all().delete()
    TotaleInvio.objects.bulk_create(senza_piccoli_numeri(totali) if app.minori else totali)
    invio.esiti.all().delete()
    if not app.minori:
        EsitoCapo.objects.bulk_create(
            EsitoCapo(
                invio=invio,
                capo_id=iscritto.capo_id,
                consegnato=esito.consegnato,
                aperto=esito.aperto,
                cliccato=esito.cliccato,
            )
            for iscritto, esito in conosciuti
            if iscritto.capo_id
        )
    _segna(invio, D.LETTO)


# --- Piccoli numeri --------------------------------------------------------------------


def _abbastanza_grandi(righe: Iterable[TotaleInvio]) -> list[TotaleInvio]:
    """Toglie le righe sotto la soglia e, se per differenza dal totale si potrebbe ricavare ciò che
    manca, anche la più piccola fra quelle rimaste."""
    ordinate = sorted(righe, key=lambda r: r.iscritti)
    grandi = [r for r in ordinate if r.iscritti >= SOGLIA_PICCOLI_NUMERI]
    nascosti = sum(r.iscritti for r in ordinate) - sum(r.iscritti for r in grandi)
    return grandi[1:] if 0 < nascosti < SOGLIA_PICCOLI_NUMERI else grandi


def senza_piccoli_numeri(totali: Iterable[TotaleInvio]) -> list[TotaleInvio]:
    """Le zone, e i gruppi solo dentro le zone rimaste."""
    totali = list(totali)
    visibili = _abbastanza_grandi(t for t in totali if not t.gruppo)
    for zona in [t.zona for t in visibili]:
        visibili += _abbastanza_grandi(t for t in totali if t.gruppo and t.zona == zona)
    return sorted(visibili, key=lambda t: (t.zona, t.gruppo))


def totali_visibili(invio: Invio, utente: Any) -> list[TotaleInvio]:
    """La redazione non vede dati per persona (D-55): i totali di pochi capi lo sarebbero."""
    totali = invio.totali.all()
    if e_segreteria(utente) and not invio.app.minori:
        return list(totali)
    return senza_piccoli_numeri(totali)


# --- Per le pagine ------------------------------------------------------------------------


def visibili(utente: Any) -> QuerySet[Invio]:
    invii = Invio.objects.select_related("app")
    return invii if gestisce_pubblici(utente) else invii.none()


def esiti_visibili(utente: Any) -> QuerySet[EsitoCapo]:
    """Solo segreteria e amministratore (D-54)."""
    limite = limite_per_persona()
    esiti = EsitoCapo.objects.select_related("invio__app", "capo").filter(
        invio__inviato_il__gte=limite, capo__anonimizzato_il__isnull=True
    )
    return esiti if e_segreteria(utente) else esiti.none()


def percento(parte: int | None, totale: int | None) -> str:
    return "" if parte is None or not totale else f"{round(parte * 100 / totale)}%"


def riga(invio: Invio, utente: Any) -> dict[str, Any]:
    """Un invio per le tabelle; vuoto dove OneSignal non dà il dato."""
    totale = invio.inviati if invio.inviati is not None else invio.consegnati
    piccolo = totale is None or totale < SOGLIA_PICCOLI_NUMERI
    nascosto = piccolo and (invio.app.minori or not e_segreteria(utente))
    dati: dict[str, Any] = {"invio": invio, "nascosto": nascosto}
    if not nascosto:
        arrivati = invio.consegnati or totale
        dati |= {
            "inviati": invio.inviati,
            "consegnati": invio.consegnati,
            "aperture": invio.aperture,
            "clic": invio.clic,
            "disiscritti": invio.disiscritti,
            "aperture_percento": percento(invio.aperture, arrivati),
            "clic_percento": percento(invio.clic, arrivati),
        }
    return dati


def _raccogli(gruppi: dict[Any, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Somma le righe visibili sotto ogni chiave; le percentuali solo su chi ha entrambi i dati."""
    raccolte = []
    for nome, righe in gruppi.items():
        fatte = [r for r in righe if not r["nascosto"]]
        dati: dict[str, Any] = {"nome": nome, "invii": len(righe)}
        dati["consegnati"] = sum(r["consegnati"] or 0 for r in fatte)
        for misura in ("aperture", "clic"):
            noti = [r for r in fatte if r[misura] is not None and r["consegnati"]]
            dati[misura] = percento(
                sum(r[misura] for r in noti), sum(r["consegnati"] for r in noti)
            )
        raccolte.append(dati)
    return raccolte


def riassunto(invii: Iterable[Invio], utente: Any) -> dict[str, list[dict[str, Any]]]:
    """Gli stessi invii per mese, per segmento e per zona."""
    nomi = dict(
        Segmento.objects.exclude(onesignal_id="").values_list("onesignal_id", "nome_inviato")
    )
    per_mese: dict[Any, list] = defaultdict(list)
    per_segmento: dict[Any, list] = defaultdict(list)
    per_zona: dict[Any, list] = defaultdict(list)
    righe = []
    for invio in invii:
        dati = riga(invio, utente)
        dati["segmenti"] = [nomi.get(s, s) for s in invio.segmenti]
        righe.append(dati)
        per_mese[timezone.localtime(invio.inviato_il).date().replace(day=1)].append(dati)
        for segmento in dati["segmenti"]:
            per_segmento[segmento].append(dati)
        for totale in totali_visibili(invio, utente):
            if not totale.gruppo:
                per_zona[totale.zona or "Senza zona"].append(
                    {
                        "nascosto": False,
                        "consegnati": totale.consegnati
                        if totale.consegnati is not None
                        else totale.iscritti,
                        "aperture": totale.aperture,
                        "clic": totale.clic,
                    }
                )
    return {
        "invii": righe,
        "mesi": _raccogli(per_mese),
        "segmenti": sorted(_raccogli(per_segmento), key=lambda r: r["nome"]),
        "zone": sorted(_raccogli(per_zona), key=lambda r: r["nome"]),
    }


# --- Conservazione --------------------------------------------------------------------------


def limite_per_persona() -> datetime.datetime:
    oggi = timezone.localtime()
    anni, mese = divmod(oggi.year * 12 + oggi.month - 1 - MESI_PER_PERSONA, 12)
    try:
        return oggi.replace(year=anni, month=mese + 1)
    except ValueError:  # il 31 di un mese che non lo ha, o il 29 febbraio
        return oggi.replace(year=anni, month=mese + 1, day=28)


def elimina_scaduti() -> int:
    """I dati per persona dopo 24 mesi; i totali restano (A-08)."""
    return EsitoCapo.objects.filter(invio__inviato_il__lt=limite_per_persona()).delete()[0]
