"""Regole e modifiche dei centri di costo (D-24, § 8)."""

import datetime
from typing import Any

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from timone.accounts.inviti import EmailGiaUsata, assicura_accesso
from timone.accounts.models import Ruolo
from timone.accounts.permessi import centri_incaricato, e_iro, e_segreteria
from timone.anagrafica.models import Capo
from timone.core.storico import registra

from .models import Budget, CentroDiCosto


def gestisce(utente: Any) -> bool:
    """Centri e budget: Incaricati all'Organizzazione, segreteria, amministratore."""
    return e_segreteria(utente) or e_iro(utente)


def accede(utente: Any) -> bool:
    return gestisce(utente) or bool(centri_incaricato(utente))


def visibili(utente: Any) -> QuerySet[CentroDiCosto]:
    """L'unica regola di visibilità di centri e budget. Un incaricato vede solo i propri."""
    if gestisce(utente):
        return CentroDiCosto.objects.all()
    return CentroDiCosto.objects.filter(pk__in=centri_incaricato(utente))


def _richiedi_gestione(utente: Any) -> None:
    if not gestisce(utente):
        raise PermissionDenied


def in_albero(centri: QuerySet[CentroDiCosto]) -> list[tuple[CentroDiCosto, int]]:
    """(centro, livello): i figli sotto il padre. Un figlio visibile senza il padre sta in cima."""
    presenti = {c.pk: c for c in centri}
    figli: dict[int | None, list[CentroDiCosto]] = {}
    for centro in presenti.values():
        padre = centro.padre_id if centro.padre_id in presenti else None
        figli.setdefault(padre, []).append(centro)
    ordine: list[tuple[CentroDiCosto, int]] = []

    def scendi(padre: int | None, livello: int) -> None:
        for centro in sorted(figli.get(padre, []), key=lambda c: c.codice):
            ordine.append((centro, livello))
            scendi(centro.pk, livello + 1)

    scendi(None, 0)
    return ordine


@transaction.atomic
def salva_centro(centro: CentroDiCosto, utente: Any) -> CentroDiCosto:
    _richiedi_gestione(utente)
    prima = CentroDiCosto.objects.select_for_update().filter(pk=centro.pk).first()
    centro.full_clean()
    centro.save()
    campi = ("codice", "nome", "padre_id", "attivo")
    cambi = {
        c: [getattr(prima, c) if prima else None, getattr(centro, c)]
        for c in campi
        if prima is None or getattr(prima, c) != getattr(centro, c)
    }
    if cambi:
        registra(
            "centro.modificato" if prima else "centro.creato",
            centro,
            utente=utente,
            descrizione="Centro modificato" if prima else "Centro creato",
            **cambi,
        )
    return centro


@transaction.atomic
def imposta_budget(
    centro: CentroDiCosto, anno: int, *, importo: int | None, speso_prima: int, utente: Any
) -> Budget:
    _richiedi_gestione(utente)
    # Il centro bloccato mette in fila due modifiche contemporanee, anche al primo inserimento
    CentroDiCosto.objects.select_for_update().get(pk=centro.pk)
    budget = Budget.objects.filter(centro=centro, anno=anno).first() or Budget(
        centro=centro, anno=anno
    )
    prima = (budget.importo, budget.speso_prima)
    if budget.pk and prima == (importo, speso_prima):
        return budget
    budget.importo, budget.speso_prima = importo, speso_prima
    budget.full_clean()
    budget.save()
    registra(
        "centro.budget",
        centro,
        utente=utente,
        descrizione="Budget modificato",
        anno=anno,
        importo=[prima[0], importo],
        speso_prima=[prima[1], speso_prima],
    )
    return budget


# --- Incaricati: il ruolo locale lo assegna solo la segreteria (§ 8) -------------------------


def incaricati(centro: CentroDiCosto) -> QuerySet[Ruolo]:
    return (
        Ruolo.objects.attivi()
        .filter(tipo=Ruolo.Tipo.INCARICATO_CDC, centro=centro)
        .select_related("utente__capo")
    )


@transaction.atomic
def assegna_incaricato(centro: CentroDiCosto, capo: Capo, utente: Any) -> Ruolo:
    """Se il capo non ha un account lo si prepara con l'email dell'anagrafica."""
    if not e_segreteria(utente):
        raise PermissionDenied
    CentroDiCosto.objects.select_for_update().get(pk=centro.pk)
    account = getattr(capo, "utente", None)
    if account is None:
        if not capo.email:
            raise ValidationError("Questo capo non ha un account né un'email in anagrafica.")
        try:
            account = assicura_accesso(capo, capo.email, richiesto_da=utente).utente
        except EmailGiaUsata:
            raise ValidationError(
                "L'email di questo capo è già usata dall'account di un'altra persona: "
                "prima va dato l'accesso con un'altra email."
            ) from None
    if incaricati(centro).filter(utente=account).exists():
        raise ValidationError("È già incaricato di questo centro.")
    ruolo = Ruolo.objects.create(
        utente=account,
        tipo=Ruolo.Tipo.INCARICATO_CDC,
        origine=Ruolo.Origine.SEGRETERIA,
        centro=centro,
    )
    registra(
        "centro.incaricato_assegnato",
        centro,
        utente=utente,
        descrizione=f"Incaricato assegnato: {capo.nome_completo}",
        ruolo=ruolo.pk,
    )
    return ruolo


@transaction.atomic
def togli_incaricato(ruolo: Ruolo, utente: Any) -> None:
    """Il ruolo si chiude da subito e resta nello storico."""
    if not e_segreteria(utente):
        raise PermissionDenied
    ruolo = Ruolo.objects.select_for_update(of=("self",)).get(
        pk=ruolo.pk, tipo=Ruolo.Tipo.INCARICATO_CDC
    )
    ieri = timezone.localdate() - datetime.timedelta(days=1)
    if ruolo.al is not None and ruolo.al <= ieri:
        return
    ruolo.dal, ruolo.al = min(ruolo.dal, ieri), ieri
    ruolo.save(update_fields=["dal", "al"])
    registra(
        "centro.incaricato_tolto",
        ruolo.centro,
        utente=utente,
        descrizione=f"Incaricato tolto: {ruolo.utente.capo or ruolo.utente}",
        ruolo=ruolo.pk,
    )
