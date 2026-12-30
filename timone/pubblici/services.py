"""Pubblici e import di Rover e Scolte: regole, permessi e scritture."""

import datetime
from collections.abc import Callable
from typing import Any

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q, QuerySet
from django.db.models.functions import Lower
from django.utils import timezone

from timone.accounts.permessi import e_redazione, e_segreteria
from timone.core.conservazione import un_anno_fa
from timone.core.storico import registra
from timone.organizzazione.models import Gruppo, Zona, normalizza

from . import criteri
from .models import ImportGiovani, Pubblico, SocioGiovane
from .ricerca_soci import FileNonValido, leggi, nati_entro

DIMENSIONE_MASSIMA = 20 * 1024 * 1024  # come client_max_body_size dell'nginx interno
DURATA_ANTEPRIMA = datetime.timedelta(days=1)
SOGLIA_PICCOLI_NUMERI = 5  # D-76: sotto, i totali dei minorenni non si mostrano

# Altri moduli possono impedire alla redazione di cambiare un pubblico che usano.
SOLO_SEGRETERIA: list[Callable[[Pubblico], bool]] = []


# --- Permessi ---------------------------------------------------------------


def gestisce_pubblici(utente: Any) -> bool:
    """Segreteria, amministratore e redazione (§ 8, D-55)."""
    return e_segreteria(utente) or e_redazione(utente)


def visibili(utente: Any) -> QuerySet[Pubblico]:
    return Pubblico.objects.all() if gestisce_pubblici(utente) else Pubblico.objects.none()


def puo_modificare(utente: Any, pubblico: Pubblico) -> bool:
    if e_segreteria(utente):
        return True
    return e_redazione(utente) and not any(vincolo(pubblico) for vincolo in SOLO_SEGRETERIA)


def numero_visibile(utente: Any, numero: int, *, minori: bool) -> str:
    """Il numero, o «meno di 5» quando chi guarda non può vedere le persone e sono minorenni."""
    if minori and 0 < numero < SOGLIA_PICCOLI_NUMERI and not e_segreteria(utente):
        return f"meno di {SOGLIA_PICCOLI_NUMERI}"
    return str(numero)


# --- Pubblici ---------------------------------------------------------------


def membri(pubblico: Pubblico) -> QuerySet[Any]:
    """L'unica funzione che dice chi fa parte di un pubblico: `Capo` oppure `SocioGiovane`.

    Un R/S sotto i 16 anni non c'è mai, qualunque cosa sia salvata nel database.
    """
    persone = criteri.seleziona(pubblico.destinatari, pubblico.criteri)
    if pubblico.minori:
        persone = persone.filter(data_nascita__lte=nati_entro(timezone.localdate()))
    return persone


def numero_previsto(pubblico: Pubblico) -> int:
    """Indirizzi diversi: un'email usata da più persone è un solo destinatario (D-49)."""
    indirizzi = membri(pubblico).exclude(email="").order_by()
    return indirizzi.annotate(_email=Lower("email")).values("_email").distinct().count()


def descrizione(pubblico: Pubblico) -> str:
    return criteri.descrivi(pubblico.destinatari, pubblico.criteri)


def in_uso(pubblico: Pubblico) -> bool:
    """Collegato a qualcosa (mailing list, segmenti): vale per ogni modulo che lo riferisce."""
    return any(
        relazione.related_model._default_manager.filter(**{relazione.field.name: pubblico}).exists()
        for relazione in Pubblico._meta.related_objects
    )


@transaction.atomic
def salva(pubblico: Pubblico, *, utente: Any) -> Pubblico:
    nuovo = pubblico.pk is None
    if not gestisce_pubblici(utente):
        raise PermissionDenied
    if not nuovo:
        attuale = Pubblico.objects.select_for_update().get(pk=pubblico.pk)
        if not puo_modificare(utente, attuale):
            raise PermissionDenied
        if attuale.destinatari != pubblico.destinatari and in_uso(attuale):
            raise ValidationError("Il pubblico è in uso: i destinatari non si possono cambiare.")
    criteri.valida(pubblico.criteri, pubblico.destinatari)
    if nuovo:
        pubblico.creato_da = utente
    pubblico.save()
    registra(
        "pubblico.creato" if nuovo else "pubblico.modificato",
        pubblico,
        utente=utente,
        nome=pubblico.nome,
        destinatari=pubblico.destinatari,
        criteri=pubblico.criteri,
    )
    return pubblico


@transaction.atomic
def elimina(pubblico: Pubblico, *, utente: Any) -> None:
    pubblico = Pubblico.objects.select_for_update().get(pk=pubblico.pk)
    if not puo_modificare(utente, pubblico):
        raise PermissionDenied
    if in_uso(pubblico):
        raise ValidationError("Il pubblico è in uso: prima va scollegato.")
    registra("pubblico.eliminato", pubblico, utente=utente, nome=pubblico.nome)
    pubblico.delete()


# --- Import di Rover e Scolte -------------------------------------------------


def _richiedi_segreteria(utente: Any) -> None:
    if not e_segreteria(utente):
        raise PermissionDenied


def _struttura() -> tuple[dict[str, frozenset[str]], set[str]]:
    """Ordinale -> nomi della sua zona, e tutti i nomi di zona. Solo ciò che esiste già."""
    nomi = {
        zona.pk: frozenset({normalizza(zona.nome), *(a.nome for a in zona.alias.all())})
        for zona in Zona.objects.prefetch_related("alias")
    }
    gruppi = {
        ordinale.upper(): nomi[zona]
        for ordinale, zona in Gruppo.objects.filter(zona__isnull=False).values_list(
            "ordinale", "zona"
        )
    }
    return gruppi, set().union(*nomi.values())


def _usciranno(anno: int | None, codici: set[str]) -> QuerySet[SocioGiovane]:
    """Chi oggi è attivo e non è nel file. Un file di un anno passato non toglie nessuno."""
    if anno is None:
        return SocioGiovane.objects.none()
    return SocioGiovane.objects.filter(attivo=True, anno_scout__lte=anno).exclude(
        codice_socio__in=codici
    )


@transaction.atomic
def prepara_import(contenuto: bytes, *, utente: Any) -> ImportGiovani:
    """L'anteprima. Non salva nessuna persona fra i Rover e le Scolte."""
    _richiedi_segreteria(utente)
    if len(contenuto) > DIMENSIONE_MASSIMA:
        raise FileNonValido("Il file è troppo grande.")
    gruppi, zone = _struttura()
    lettura = leggi(contenuto, oggi=timezone.localdate(), gruppi=gruppi, zone=zone)
    codici = {g.codice_socio for g in lettura.giovani}
    presenti = set(
        SocioGiovane.objects.filter(codice_socio__in=codici).values_list("codice_socio", flat=True)
    )
    # Una sola anteprima alla volta: quelle lasciate a metà non restano nel database
    _scarta(ImportGiovani.objects.filter(stato=ImportGiovani.Stato.ANTEPRIMA))
    return ImportGiovani.objects.create(
        caricato_da=utente,
        anno_scout=lettura.anno_scout,
        righe=[
            {
                "codice_socio": g.codice_socio,
                "nome": g.nome,
                "cognome": g.cognome,
                "sesso": g.sesso,
                "data_nascita": g.data_nascita.isoformat(),
                "email": g.email,
                "ordinale": g.ordinale,
            }
            for g in lettura.giovani
        ],
        anomalie=[[a.riga, a.motivo] for a in lettura.anomalie],
        riepilogo={
            "righe": lettura.totale,
            "validi": len(lettura.giovani),
            "nuovi": len(codici - presenti),
            "gia_presenti": len(presenti),
            "senza_email": sum(not g.email for g in lettura.giovani),
            "anomalie": len(lettura.anomalie),
            "altre_branche": dict(lettura.altre_branche),
            "non_piu_presenti": _usciranno(lettura.anno_scout, codici).count(),
            "attivi_prima": SocioGiovane.objects.filter(attivo=True).count(),
        },
    )


def _in_anteprima(pk: int) -> ImportGiovani:
    importazione = ImportGiovani.objects.select_for_update().get(pk=pk)
    if importazione.stato != ImportGiovani.Stato.ANTEPRIMA:
        raise ValidationError("Questo import è già stato concluso.")
    return importazione


@transaction.atomic
def conferma_import(pk: int, *, utente: Any) -> ImportGiovani:
    """Tutto o niente. Ripeterlo con lo stesso file non cambia nulla."""
    _richiedi_segreteria(utente)
    importazione = _in_anteprima(pk)
    if not importazione.righe or importazione.anno_scout is None:
        raise ValidationError("Nel file non c'è nessun Rover e nessuna Scolta da caricare.")
    adesso, anno = timezone.now(), importazione.anno_scout
    gruppi = dict(Gruppo.objects.values_list("ordinale", "pk"))
    gruppi = {ordinale.upper(): chiave for ordinale, chiave in gruppi.items()}
    if any(riga["ordinale"] not in gruppi for riga in importazione.righe):
        raise ValidationError("La struttura è cambiata: carica di nuovo il file.")
    codici = {riga["codice_socio"] for riga in importazione.righe}
    # Un file vecchio non sovrascrive dati più recenti
    piu_recenti = set(
        SocioGiovane.objects.filter(codice_socio__in=codici, anno_scout__gt=anno).values_list(
            "codice_socio", flat=True
        )
    )
    usciti = _usciranno(anno, codici).update(attivo=False)
    for riga in importazione.righe:
        if riga["codice_socio"] in piu_recenti:
            continue
        SocioGiovane.objects.update_or_create(
            codice_socio=riga["codice_socio"],
            defaults={
                "nome": riga["nome"],
                "cognome": riga["cognome"],
                "sesso": riga["sesso"],
                "data_nascita": datetime.date.fromisoformat(riga["data_nascita"]),
                "email": riga["email"],
                "gruppo_id": gruppi[riga["ordinale"]],
                "anno_scout": anno,
                "attivo": True,
                "ultimo_import_il": adesso,
            },
        )
    importazione.riepilogo = {
        **importazione.riepilogo,
        "non_piu_presenti": usciti,
        "piu_recenti": len(piu_recenti),
    }
    importazione.righe = []
    importazione.stato = ImportGiovani.Stato.CONFERMATO
    importazione.concluso_il = adesso
    importazione.save()
    registra(
        "import_giovani.confermato", importazione, utente=utente, **_numeri(importazione.riepilogo)
    )
    return importazione


def _numeri(riepilogo: dict) -> dict[str, Any]:
    return {chiave: valore for chiave, valore in riepilogo.items() if isinstance(valore, int)}


def _scarta(importazioni: QuerySet[ImportGiovani]) -> int:
    return importazioni.update(
        stato=ImportGiovani.Stato.ANNULLATO, righe=[], concluso_il=timezone.now()
    )


@transaction.atomic
def annulla_import(pk: int, *, utente: Any) -> None:
    _richiedi_segreteria(utente)
    importazione = _in_anteprima(pk)
    _scarta(ImportGiovani.objects.filter(pk=pk))
    registra("import_giovani.annullato", importazione, utente=utente)


def giovani_visibili(utente: Any) -> QuerySet[SocioGiovane]:
    """Li vedono solo segreteria e amministratore (A-09)."""
    if not e_segreteria(utente):
        return SocioGiovane.objects.none()
    return SocioGiovane.objects.select_related("gruppo__zona")


def cerca_giovani(persone: QuerySet[SocioGiovane], testo: str) -> QuerySet[SocioGiovane]:
    for parola in testo.split():
        persone = persone.filter(
            Q(nome__icontains=parola)
            | Q(cognome__icontains=parola)
            | Q(codice_socio__startswith=parola)
        )
    return persone


# --- Lavoro periodico ---------------------------------------------------------


def scarta_anteprime_vecchie() -> None:
    """Un'anteprima mai confermata contiene dati di minorenni: dopo un giorno si svuota."""
    _scarta(
        ImportGiovani.objects.filter(
            stato=ImportGiovani.Stato.ANTEPRIMA,
            caricato_il__lt=timezone.now() - DURATA_ANTEPRIMA,
        )
    )


def elimina_giovani_scaduti() -> int:
    """12 mesi dall'ultimo import che li contiene (A-08)."""
    scaduti = SocioGiovane.objects.filter(ultimo_import_il__lt=un_anno_fa())
    quanti = scaduti.count()
    scaduti.delete()
    return quanti
