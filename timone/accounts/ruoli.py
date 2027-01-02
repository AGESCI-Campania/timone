"""Assegnazione e chiusura dei ruoli (D-07). I ruoli si chiudono, non si cancellano."""

import datetime
from collections.abc import Iterable
from typing import Any

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from timone.anagrafica.models import Capo, Incarico, TipoIncarico
from timone.centri.models import CentroDiCosto
from timone.core.notifiche import Avviso, avvisa
from timone.core.storico import registra

from . import inviti
from .models import InvitoSestante, Ruolo, User
from .permessi import chi_agisce

T = Ruolo.Tipo
O = Ruolo.Origine  # noqa: E741

GRUPPI_SESTANTE = {
    "admin-multipiattaforma": T.ADMIN,
    "segreteria": T.SEGRETERIA,
    "tecnici": T.TECNICO,
}
RUOLI_DA_INCARICO = {TipoIncarico.IRO: T.IRO, TipoIncarico.RR: T.RR}
RUOLI_LOCALI = (T.INCARICATO_CDC, T.REDAZIONE_NEWSLETTER)  # assegnati dalla segreteria
RUOLI_DELEGABILI = (T.IRO, T.RR, T.INCARICATO_CDC)


def descrivi(ruolo: Ruolo) -> str:
    return f"{ruolo.get_tipo_display()}{f' – {ruolo.centro}' if ruolo.centro else ''}"


def _apri(utente_che_agisce: Any, **campi: Any) -> Ruolo:
    ruolo = Ruolo.objects.create(**campi)
    registra(
        "ruolo.assegnato",
        ruolo.utente,
        utente=utente_che_agisce,
        descrizione=descrivi(ruolo),
        ruolo=ruolo.pk,
        tipo=ruolo.tipo,
        origine=ruolo.origine,
    )
    return ruolo


def _chiudi(ruolo: Ruolo, utente_che_agisce: Any, motivo: str) -> None:
    """Effetto immediato, anche sulle deleghe che dipendono da questo ruolo."""
    ruolo.chiuso_il = timezone.now()
    oggi = timezone.localdate()
    if ruolo.dal <= oggi and (ruolo.al is None or ruolo.al > oggi):
        ruolo.al = oggi
    ruolo.save(update_fields=["chiuso_il", "al"])
    registra(
        "ruolo.chiuso",
        ruolo.utente,
        utente=utente_che_agisce,
        descrizione=f"{descrivi(ruolo)}: {motivo}",
        ruolo=ruolo.pk,
        tipo=ruolo.tipo,
    )
    for delega in ruolo.deleghe.filter(chiuso_il__isnull=True).select_related("utente", "centro"):
        _chiudi(delega, utente_che_agisce, "è finito il ruolo di chi ha delegato")


# --- Ruoli globali: solo da Sestante ------------------------------------------------------


@transaction.atomic
def allinea_ruoli_globali(utente: User, gruppi: Iterable[Any]) -> None:
    """A ogni accesso con Sestante. I gruppi sconosciuti si ignorano, i ruoli locali non si toccano."""
    User.objects.select_for_update().get(pk=utente.pk)  # due accessi insieme: uno alla volta
    voluti = {GRUPPI_SESTANTE[g] for g in gruppi if isinstance(g, str) and g in GRUPPI_SESTANTE}
    presenti = set()
    for ruolo in utente.ruoli.filter(origine=O.SESTANTE, chiuso_il__isnull=True):
        if ruolo.tipo in voluti:
            presenti.add(ruolo.tipo)
        else:
            _chiudi(ruolo, None, "tolto su Sestante")
    for tipo in voluti - presenti:
        _apri(None, utente=utente, tipo=tipo, origine=O.SESTANTE)
    utente.gruppi_letti_il = timezone.now()
    utente.save(update_fields=["gruppi_letti_il"])
    utente.__dict__.pop("_ruoli_letti", None)


def chiudi_globali(utente: User, motivo: str) -> None:
    for ruolo in utente.ruoli.filter(origine=O.SESTANTE, chiuso_il__isnull=True):
        _chiudi(ruolo, None, motivo)


# --- Ruoli dagli incarichi regionali ------------------------------------------------------


@transaction.atomic
def sincronizza_ruoli_da_incarichi() -> None:
    """IRO e Responsabili regionali dagli incarichi attivi oggi; chiude ciò che non vale più.

    Ripetibile senza effetti: la chiamano lo scheduler a ogni giro, il collegamento di un capo e
    chi modifica gli incarichi.
    """
    oggi = timezone.localdate()
    incarichi = {
        i.pk: i
        for i in Incarico.objects.attivi(oggi)
        .filter(tipo__codice__in=RUOLI_DA_INCARICO, capo__utente__isnull=False)
        .select_related("tipo", "capo__utente")
    }
    presenti = set()
    aperti = Ruolo.objects.select_for_update(of=("self",)).filter(chiuso_il__isnull=True)
    for ruolo in aperti.filter(origine=O.INCARICO).select_related("utente", "centro"):
        incarico = incarichi.get(ruolo.incarico_id or 0)
        if (
            incarico is None
            or incarico.pk in presenti
            or incarico.capo.utente != ruolo.utente
            or RUOLI_DA_INCARICO[incarico.tipo.codice] != ruolo.tipo
        ):
            _chiudi(ruolo, None, "incarico concluso o cambiato")
            continue
        presenti.add(incarico.pk)
        if (ruolo.dal, ruolo.al) != (incarico.dal, incarico.al):
            ruolo.dal, ruolo.al = incarico.dal, incarico.al
            ruolo.save(update_fields=["dal", "al"])
    for pk, incarico in incarichi.items():
        if pk not in presenti:
            _apri(
                None,
                utente=incarico.capo.utente,
                tipo=RUOLI_DA_INCARICO[incarico.tipo.codice],
                origine=O.INCARICO,
                incarico=incarico,
                dal=incarico.dal,
                al=incarico.al,
            )
    # Ruoli e deleghe arrivati alla fine del periodo: si chiudono anche nello storico
    for ruolo in aperti.filter(al__lt=oggi).select_related("utente", "centro"):
        ruolo.refresh_from_db()
        if ruolo.chiuso_il is None:
            _chiudi(ruolo, None, "periodo finito")


# --- Ruoli locali, assegnati dalla segreteria ---------------------------------------------


def _controlla_periodo(dal: datetime.date, al: datetime.date | None) -> None:
    if al is not None and al < max(dal, timezone.localdate()):
        raise ValidationError("La data di fine è già passata o viene prima dell'inizio.")


def _gia_attivo(utente: User, tipo: str, centro: CentroDiCosto | None) -> bool:
    return (
        utente.ruoli.filter(tipo=tipo, centro=centro, chiuso_il__isnull=True)
        .filter(delegato_da__isnull=True)
        .exists()
    )


@transaction.atomic
def assegna(
    capo: Capo,
    tipo: str,
    *,
    assegnato_da: Any,
    email: str = "",
    centro: CentroDiCosto | None = None,
    dal: datetime.date | None = None,
    al: datetime.date | None = None,
) -> Ruolo:
    """Ruolo locale a un capo; se non ha un account lo pre-registra e parte l'invito.

    Solleva ValidationError, oppure EmailGiaUsata se `email` è di un altro account.
    """
    if tipo not in RUOLI_LOCALI:
        raise ValidationError("Questo ruolo non si assegna da Timone.")
    if (tipo == T.INCARICATO_CDC) != (centro is not None):
        raise ValidationError("Indica il centro di costo, solo per gli incaricati.")
    dal = dal or timezone.localdate()
    _controlla_periodo(dal, al)
    utente = User.objects.filter(capo=capo).first()
    if utente is not None and utente.pk in chi_agisce(assegnato_da):
        # Resterebbe anche dopo aver perso il ruolo su Sestante (D-82)
        raise ValidationError("Un ruolo per te lo deve assegnare un'altra persona.")
    if utente is None:
        if not (email := email or capo.email):
            raise ValidationError("Questo capo non ha un'email: indicane una per l'accesso.")
        utente = inviti.assicura_accesso(
            capo, email, richiesto_da=assegnato_da, motivo=InvitoSestante.Motivo.RUOLO
        ).utente
    User.objects.select_for_update().get(pk=utente.pk)
    if _gia_attivo(utente, tipo, centro):
        raise ValidationError(f"{capo.nome_completo} ha già questo ruolo.")
    ruolo = _apri(
        assegnato_da, utente=utente, tipo=tipo, origine=O.SEGRETERIA, centro=centro, dal=dal, al=al
    )
    if not inviti.mai_entrato(utente):  # altrimenti riceve già l'invito
        avvisa(
            [utente],
            Avviso(
                "Hai un nuovo ruolo su Timone",
                f"Ora sei: {descrivi(ruolo)}.",
                url="/",
                modello="ruolo_assegnato",
                valori={"ruolo": descrivi(ruolo)},
            ),
        )
    return ruolo


@transaction.atomic
def revoca(ruolo: Ruolo, *, revocato_da: Any) -> None:
    """Ruoli locali e deleghe. Globali e da incarico si tolgono dove nascono."""
    ruolo = (
        Ruolo.objects.select_for_update(of=("self",))
        .select_related("utente", "centro")
        .get(pk=ruolo.pk)
    )
    if ruolo.origine not in (O.SEGRETERIA, O.DELEGA):
        raise ValidationError("Questo ruolo si toglie su Sestante o chiudendo l'incarico.")
    if ruolo.chiuso_il is not None:
        raise ValidationError("Il ruolo è già chiuso.")
    _chiudi(ruolo, revocato_da, "revocato")
    inviti.revoca_se_per_ruolo(ruolo.utente, revocato_da=revocato_da)


# --- Deleghe a tempo ----------------------------------------------------------------------


def delegabili(utente: User) -> list[Ruolo]:
    """I ruoli propri che l'utente può delegare: chi ha una delega non delega a sua volta."""
    return list(
        utente.ruoli.attivi()
        .filter(tipo__in=RUOLI_DELEGABILI, delegato_da__isnull=True)
        .select_related("centro")
    )


@transaction.atomic
def delega(ruolo: Ruolo, capo: Capo, al: datetime.date, *, delegante: User) -> Ruolo | None:
    """Delega a tempo fino ad `al` compreso. None = l'email del capo va sistemata dalla segreteria."""
    proprio = (
        Ruolo.objects.select_for_update(of=("self",))
        .select_related("centro")
        .filter(pk__in=[r.pk for r in delegabili(delegante)], pk=ruolo.pk)
    )
    ruolo_delegato = proprio.first()
    if ruolo_delegato is None:
        raise ValidationError("Puoi delegare solo un tuo ruolo attivo.")
    if capo.pk == delegante.capo_id:
        raise ValidationError("Non puoi delegare te stesso.")
    if not capo.attivo or capo.anonimizzato_il:
        raise ValidationError("Puoi delegare solo un capo attivo.")
    _controlla_periodo(timezone.localdate(), al)
    if ruolo_delegato.al is not None and al > ruolo_delegato.al:
        raise ValidationError(f"Il tuo ruolo finisce il {ruolo_delegato.al:%d/%m/%Y}.")
    if ruolo_delegato.deleghe.attivi().filter(utente__capo=capo).exists():
        raise ValidationError(f"{capo.nome_completo} ha già questa delega.")
    accesso = inviti.invita_delegato(
        capo, richiesto_da=delegante, motivo=InvitoSestante.Motivo.RUOLO
    )
    if accesso is None:
        return None
    nuovo = _apri(
        delegante,
        utente=accesso.utente,
        tipo=ruolo_delegato.tipo,
        origine=O.DELEGA,
        centro=ruolo_delegato.centro,
        delegato_da=ruolo_delegato,
        al=al,
    )
    if not inviti.mai_entrato(accesso.utente):
        avvisa(
            [accesso.utente],
            Avviso(
                "Hai ricevuto una delega",
                f"{delegante.nome_visibile} ti ha delegato fino al {al:%d/%m/%Y}.",
                url="/",
                modello="delega_ricevuta",
                valori={
                    "delegante": delegante.nome_visibile,
                    "ruolo": descrivi(ruolo_delegato),
                    "fine": f"{al:%d/%m/%Y}",
                },
            ),
        )
    return nuovo


def puo_revocare(utente: Any, ruolo: Ruolo) -> bool:
    """Chi ha dato la delega può sempre riprenderla."""
    return ruolo.delegato_da is not None and ruolo.delegato_da.utente_id == utente.pk
