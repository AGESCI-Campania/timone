"""Soci con due codici (D-68): ricerca, collegamento e annullamento. Decide sempre la segreteria.

Nello storico vanno solo identificativi interni, mai i codici socio: così non resta niente da
togliere quando un capo diventa anonimo.

Il collegamento sposta sulla persona che resta tutto ciò che puntava all'altra: codici, account,
incarichi e ogni relazione verso `Capo`, anche di moduli futuri. La riga dell'altra persona resta,
vuota e non attiva, con `unito_a`: serve ad annullare.
"""

from collections import defaultdict
from collections.abc import Iterable
from itertools import combinations
from typing import Any

from django.db import IntegrityError, models, transaction
from django.db.models import Max
from django.utils import timezone

from timone.core.storico import registra
from timone.organizzazione.models import normalizza

from .blocco import blocca_anagrafica
from .incarichi import avvisa_moduli, sovrapposti
from .models import Capo, CodiceSocio, PossibileDoppione

Esito = PossibileDoppione.Esito


class CollegamentoNonPossibile(Exception):
    """Il messaggio è per l'utente."""


class SceltaNecessaria(CollegamentoNonPossibile):
    """I due codici hanno lo stesso anno di censimento: quale vale lo dice la segreteria."""


def _identita(capo: Capo) -> tuple:
    return normalizza(capo.cognome), normalizza(capo.nome), capo.data_nascita


def cerca_doppioni() -> int:
    """Segnala le coppie nuove; quelle già viste non si riaprono. Restituisce quante sono."""
    capi = list(
        Capo.objects.filter(anonimizzato_il__isnull=True, unito_a__isnull=True)
        .exclude(codice_valido=None)
        .select_related("codice_valido")
    )
    simili: dict[Any, list[Capo]] = defaultdict(list)
    for capo in capi:
        if capo.codice_fiscale:
            simili[capo.codice_fiscale].append(capo)
        if capo.data_nascita:
            simili[_identita(capo)].append(capo)
    # Le coppie già decise valgono fra persone, anche se intanto è cambiato il codice valido
    viste = {
        frozenset(c)
        for c in PossibileDoppione.objects.values_list("codice_a__capo_id", "codice_b__capo_id")
    }
    nuove = 0
    for gruppo in simili.values():
        for uno, altro in combinations(gruppo, 2):
            coppia = frozenset((uno.pk, altro.pk))
            if coppia not in viste:
                viste.add(coppia)
                segnala(uno, altro)
                nuove += 1
    return nuove


def segnala(uno: Capo, altro: Capo) -> PossibileDoppione:
    assert uno.codice_valido and altro.codice_valido
    a, b = sorted((uno.codice_valido, altro.codice_valido), key=lambda c: c.pk)
    fiscale = bool(uno.codice_fiscale) and uno.codice_fiscale == altro.codice_fiscale
    doppione, _ = PossibileDoppione.objects.get_or_create(
        codice_a=a, codice_b=b, defaults={"stesso_codice_fiscale": fiscale}
    )
    return doppione


def segnala_a_mano(capo: Capo, codice: str) -> PossibileDoppione:
    """Coppia indicata dalla segreteria: poi si decide nella stessa pagina delle altre."""
    altro = CodiceSocio.objects.select_related("capo__codice_valido").filter(codice=codice).first()
    if altro is None or altro.capo.anonimizzato_il:
        raise CollegamentoNonPossibile("Nessun capo ha questo codice socio.")
    if altro.capo_id == capo.pk:
        raise CollegamentoNonPossibile("Questo codice è già della stessa persona.")
    doppione = segnala(capo, altro.capo)
    if doppione.esito == Esito.DIVERSI:
        doppione.esito, doppione.deciso_il = Esito.APERTO, None
        doppione.save()
    return doppione


def da_controllare() -> models.QuerySet[PossibileDoppione]:
    return (
        PossibileDoppione.objects.filter(
            esito=Esito.APERTO,
            codice_a__capo__anonimizzato_il__isnull=True,
            codice_b__capo__anonimizzato_il__isnull=True,
        )
        .exclude(codice_a__capo=models.F("codice_b__capo"))
        .select_related("codice_a__capo", "codice_b__capo")
    )


def anni_dei_codici(capo_ids: Iterable[int]) -> dict[int, int]:
    """Anno di censimento più recente di ogni codice (pk) delle persone indicate."""
    return {
        pk: ultimo or 0
        for pk, ultimo in CodiceSocio.objects.filter(capo_id__in=capo_ids)
        .annotate(ultimo=Max("censimenti__anno_scout"))
        .values_list("pk", "ultimo")
    }


def _blocca(pk: int) -> PossibileDoppione:
    blocca_anagrafica()
    return (
        PossibileDoppione.objects.select_for_update(of=("self",))
        .select_related("codice_a__capo", "codice_b__capo")
        .get(pk=pk)
    )


@transaction.atomic
def persone_diverse(pk: int, utente: Any) -> PossibileDoppione:
    doppione = _blocca(pk)
    if doppione.esito != Esito.APERTO:
        raise CollegamentoNonPossibile("Su questa coppia è già stata presa una decisione.")
    doppione.esito, doppione.deciso_il = Esito.DIVERSI, timezone.now()
    doppione.save()
    for uno, altro in (
        (doppione.codice_a, doppione.codice_b),
        (doppione.codice_b, doppione.codice_a),
    ):
        registra(
            "capo.persone_diverse",
            uno.capo,
            utente=utente,
            descrizione="Un possibile doppione è risultato un'altra persona",
            codice=altro.pk,
        )
    return doppione


def _relazioni() -> list[models.Field]:
    """Tutte le chiavi verso Capo, comprese quelle nascoste e delle tabelle molti-a-molti."""
    return [
        relazione.field
        for relazione in Capo._meta.get_fields(include_hidden=True)
        if isinstance(relazione, models.ManyToOneRel)
    ]


def _chiave(campo: models.Field) -> str:
    return f"{campo.model._meta.label_lower}.{campo.name}"


def _account(capo: Capo) -> Any:
    return getattr(capo, "utente", None)


def _controlla_account(persone: Iterable[Capo], utente: Any) -> None:
    """Unire o separare due schede sposta l'account, e con gli incarichi i ruoli: valgono le stesse
    regole della scheda dell'account (D-07, D-82)."""
    from timone.accounts.permessi import chi_agisce, puo_gestire

    for account in filter(None, map(_account, persone)):
        if account.pk in chi_agisce(utente):
            raise CollegamentoNonPossibile("Una delle due schede è la tua: serve un'altra persona.")
        if not puo_gestire(utente, account):
            raise CollegamentoNonPossibile(
                "Una delle due schede è di un amministratore: può farlo solo un amministratore."
            )


@transaction.atomic
def collega(pk: int, utente: Any, *, vale: int | None = None) -> Capo:
    """I due codici sono della stessa persona. `vale` è il codice scelto a parità di anno."""
    doppione = _blocca(pk)
    if doppione.esito != Esito.APERTO:
        raise CollegamentoNonPossibile("Su questa coppia è già stata presa una decisione.")
    persone = [doppione.codice_a.capo, doppione.codice_b.capo]
    if persone[0] == persone[1]:
        raise CollegamentoNonPossibile("I due codici sono già della stessa persona.")
    if any(p.anonimizzato_il for p in persone):
        raise CollegamentoNonPossibile("I dati di una delle due persone sono stati eliminati.")
    if all(_account(p) for p in persone):
        raise CollegamentoNonPossibile(
            f"Tutte e due le persone hanno un account ({_account(persone[0]).email} e "
            f"{_account(persone[1]).email}). Scollega prima quello che non serve più."
        )
    _controlla_account(persone, utente)

    anni = anni_dei_codici(p.pk for p in persone)
    anno_di = {p.pk: anni[p.codice_valido_id] if p.codice_valido_id else 0 for p in persone}
    if anno_di[persone[0].pk] != anno_di[persone[1].pk]:
        resta, lascia = sorted(persone, key=lambda p: anno_di[p.pk], reverse=True)
    else:
        scelta = [p for p in persone if vale is not None and p.codice_valido_id == vale]
        if not scelta:
            raise SceltaNecessaria(
                "I due codici sono censiti nello stesso anno: indica quale vale."
            )
        resta = scelta[0]
        lascia = persone[1] if resta == persone[0] else persone[0]

    prima = {
        "resta": resta.pk,
        "lascia": lascia.pk,
        "attivi": [p.pk for p in persone if p.attivo],
        "codici_validi": {str(p.pk): p.codice_valido_id for p in persone},
    }
    lascia.codice_valido = None
    lascia.attivo = False
    lascia.save()
    relazioni = _sposta(lascia, resta)
    if sovrapposti(resta):
        raise CollegamentoNonPossibile(
            "Le due persone hanno lo stesso incarico nello stesso periodo: chiudine prima uno."
        )
    lascia.unito_a = resta
    lascia.save()
    resta.attivo = bool(prima["attivi"])
    resta.save()

    doppione.esito, doppione.deciso_il = Esito.COLLEGATI, timezone.now()
    doppione.spostati = {**prima, "relazioni": relazioni}
    doppione.save()
    registra(
        "capo.collegato",
        resta,
        utente=utente,
        descrizione="Collegato un altro codice socio della stessa persona",
        doppione=doppione.pk,
        **doppione.spostati,
    )
    avvisa_moduli(resta, lascia)
    return resta


def _sposta(da: Capo, a: Capo) -> dict[str, list]:
    spostate = {}
    for campo in _relazioni():
        righe = campo.model._base_manager.filter(**{campo.name: da})
        chiavi = list(righe.values_list("pk", flat=True))
        if not chiavi:
            continue
        try:
            with transaction.atomic():
                righe.update(**{campo.name: a})
        except IntegrityError:
            raise CollegamentoNonPossibile(
                "Tutte e due le persone hanno dati che possono esserci una volta sola: "
                f"{campo.model._meta.verbose_name_plural}. Sistema prima quelli."
            ) from None
        spostate[_chiave(campo)] = [str(c) if not isinstance(c, int) else c for c in chiavi]
    return spostate


@transaction.atomic
def annulla_collegamento(pk: int, utente: Any) -> Capo:
    """Rimette le due persone com'erano. Ciò che è nato dopo resta alla persona rimasta."""
    doppione = _blocca(pk)
    if doppione.esito != Esito.COLLEGATI:
        raise CollegamentoNonPossibile("Questi codici non sono collegati.")
    spostati = doppione.spostati
    lascia = Capo.objects.get(pk=spostati["lascia"])
    resta = lascia.unito_a
    if resta is None or resta.anonimizzato_il:
        raise CollegamentoNonPossibile("Il collegamento non si può più annullare.")
    if resta.pk != spostati["resta"]:
        raise CollegamentoNonPossibile(
            f"Intanto {resta} è stato collegato a un altro codice: annulla prima quel collegamento."
        )
    _controlla_account((resta, lascia), utente)

    lascia.unito_a = None
    lascia.save()
    for campo in _relazioni():
        chiavi = spostati["relazioni"].get(_chiave(campo))
        if chiavi:
            # Solo ciò che è ancora della persona rimasta: il resto l'ha spostato qualcuno dopo
            campo.model._base_manager.filter(pk__in=chiavi, **{campo.name: resta}).update(
                **{campo.name: lascia}
            )
    ancora_attivo = resta.attivo
    for persona in (resta, lascia):
        persona.codice_valido = None
        persona.save()
    anni = anni_dei_codici([resta.pk, lascia.pk])
    for persona in (resta, lascia):
        codici = list(persona.codici.all())
        preferito = spostati["codici_validi"].get(str(persona.pk))
        persona.codice_valido = max(codici, key=lambda c: (anni[c.pk], c.pk == preferito))
        persona.attivo = ancora_attivo and persona.pk in spostati["attivi"]
        persona.save()

    doppione.esito, doppione.deciso_il = Esito.APERTO, None
    doppione.spostati = {}
    doppione.save()
    for persona in (resta, lascia):
        registra(
            "capo.scollegato",
            persona,
            utente=utente,
            descrizione="Annullato il collegamento con un altro codice socio",
            doppione=doppione.pk,
            **spostati,
        )
    avvisa_moduli(resta, lascia)
    return resta
