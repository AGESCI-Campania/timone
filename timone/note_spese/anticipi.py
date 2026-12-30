"""Anticipi (D-23): l'unico punto che ne cambia lo stato, e il conto fra anticipi e nota.

Un anticipo erogato si scala dalla prima nota approvata della stessa persona per lo stesso evento.
Il legame nasce con l'approvazione e si scioglie se la nota torna in verifica: una nota respinta o
annullata non ha quindi mai anticipi collegati, che restano aperti e da restituire o scalare.

Ordine dei blocchi, sempre: prima le note, poi gli anticipi.
"""

import datetime
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q, QuerySet
from django.utils import timezone

from timone.core.anno import anno_scout
from timone.core.denaro import in_euro
from timone.core.storico import registra

from . import iban, passaggi
from .compilazione import blocca_evento, campi_persona, richiedi_titolare
from .interfacce import Persona, piattaforma
from .models import Anticipo, NotaSpese, ProfiloPagamento, Stato, StatoAnticipo
from .passaggi import (
    avvisa_titolare,
    blocca,
    controlla_data,
    motivo_scritto,
    passa,
    richiedi_segreteria,
    riferimento_scritto,
)
from .visibilita import e_beneficiario

# Funzioni eseguite quando si registra una restituzione, con la nota collegata: solo database
DOPO_RESTITUZIONE: list[Callable[[NotaSpese], object]] = []

IN_ATTESA_DI_PAGAMENTO = (Stato.APPROVATA, Stato.AUTORIZZATA)
_NOTA_FINITA = (Stato.LIQUIDATA, Stato.RESPINTA, Stato.ANNULLATA, Stato.DECADUTA)
NON_EROGATI = (
    StatoAnticipo.RICHIESTO,
    StatoAnticipo.IN_VERIFICA,
    StatoAnticipo.APPROVATO,
    StatoAnticipo.AUTORIZZATO,
)


# --- Il conto della nota ------------------------------------------------------------------


@dataclass(frozen=True)
class Conto:
    """Totale = spese − anticipo. Uno solo fra `da_pagare` e `da_restituire` è maggiore di zero."""

    spese: int
    anticipi: tuple[Anticipo, ...]

    @property
    def anticipo(self) -> int:
        return sum(a.importo for a in self.anticipi)

    @property
    def da_pagare(self) -> int:
        return max(0, self.spese - self.anticipo)

    @property
    def da_restituire(self) -> int:
        return max(0, self.anticipo - self.spese)

    @property
    def restituito(self) -> int:
        return sum(a.restituito for a in self.anticipi)


def stessa_occasione(documento: NotaSpese | Anticipo) -> dict[str, Any]:
    """Filtro: stessa persona, stesso evento."""
    persona = (
        {"capo": documento.capo_id} if documento.capo_id else {"esterno": documento.esterno_id}
    )
    return {**persona, "evento": documento.evento_id}


def _liberi(nota: NotaSpese) -> QuerySet[Anticipo]:
    return Anticipo.objects.filter(
        stato=StatoAnticipo.EROGATO, nota=None, **stessa_occasione(nota)
    ).order_by("erogato_il", "pk")


def conto(nota: NotaSpese) -> Conto:
    """Finché la nota è in lavorazione conta anche gli anticipi che le si collegheranno."""
    anticipi = list(nota.anticipi.order_by("erogato_il", "pk"))
    if nota.stato not in _NOTA_FINITA:
        anticipi += _liberi(nota)
    return Conto(nota.totale, tuple(anticipi))


def aggancia(nota: NotaSpese) -> None:
    """Collega gli anticipi liberi e scrive quanta spesa coprono. La nota è già bloccata."""
    liberi = list(_liberi(nota).select_for_update(of=("self",)))
    if not liberi:
        return
    residuo = nota.totale - sum(nota.anticipi.values_list("scalato", flat=True))
    for anticipo in liberi:
        anticipo.nota, anticipo.scalato = nota, min(anticipo.importo, residuo)
        residuo -= anticipo.scalato
        anticipo.save()
        registra(
            "anticipo.scalato",
            anticipo,
            descrizione=f"Scalato dalla {str(nota).lower()}: {in_euro(anticipo.scalato)}",
            nota=nota.pk,
            scalato=anticipo.scalato,
        )


def stacca(nota: NotaSpese) -> None:
    """La nota è tornata in verifica: gli anticipi tornano liberi."""
    for anticipo in nota.anticipi.select_for_update(of=("self",)).order_by("pk"):
        anticipo.nota, anticipo.scalato = None, 0
        anticipo.save()
        registra(
            "anticipo.liberato",
            anticipo,
            descrizione=f"Non più collegato alla {str(nota).lower()}, tornata in verifica",
            nota=nota.pk,
        )


def chiudi_coperti(nota: NotaSpese, utente: Any) -> None:
    """Alla liquidazione si chiudono gli anticipi spesi del tutto; gli altri aspettano il resto."""
    for anticipo in nota.anticipi.select_for_update(of=("self",)).order_by("pk"):
        if anticipo.scalato == anticipo.importo:
            _chiudi(anticipo, utente, nota.anno_pagamento or anno_scout(), f"Chiuso con {nota}")


def _chiudi(anticipo: Anticipo, utente: Any, anno: int, descrizione: str, **dettagli: Any) -> None:
    anticipo.ultimo_anno = max(anticipo.ultimo_anno, anno)
    passa(anticipo, anticipo._chiudi)
    registra("anticipo.chiuso", anticipo, utente=utente, descrizione=descrizione, **dettagli)


# --- Il titolare --------------------------------------------------------------------------


@transaction.atomic
def richiedi(
    utente: Any,
    *,
    evento: Any,
    importo: int,
    scopo: str,
    centro: Any = None,
    persona: Persona | None = None,
    valore_iban: str = "",
    intestatario: str = "",
) -> Anticipo:
    """Per sé stessi, o per `persona` se è la segreteria. Senza IBAN vale quello già salvato."""
    p = piattaforma()
    capo = p.capo_id(utente)
    per_conto = persona is not None and persona.chiave != f"capo-{capo}"
    if per_conto:
        richiedi_segreteria(utente)
    elif capo is None:
        raise PermissionDenied
    blocca_evento(evento)
    if importo <= 0:
        raise ValidationError({"importo": "L'importo deve essere maggiore di zero."})
    campi: dict[str, Any] = campi_persona(persona) if persona else {"capo_id": capo}
    anticipo = Anticipo(
        **campi,
        evento=evento,
        centro=centro,
        scopo=scopo.strip(),
        importo=importo,
        importo_richiesto=importo,
        creato_da=utente,
        per_conto=per_conto,
        gruppo=p.gruppo(campi["capo_id"]) if campi.get("capo_id") else "",
        ultimo_anno=anno_scout(),
    )
    if valore_iban:
        anticipo.imposta_iban(iban.normalizza(valore_iban))
        anticipo.intestatario = intestatario.strip() or anticipo.beneficiario
    elif profilo := ProfiloPagamento.objects.filter(**campi).first():
        anticipo.iban_cifrato, anticipo.intestatario = profilo.iban_cifrato, profilo.intestatario
    if not anticipo.iban_cifrato or not anticipo.intestatario:
        raise ValidationError({"iban": "Indica l'IBAN su cui ricevere l'anticipo."})
    anticipo.full_clean(exclude=["stato"])
    anticipo.save()
    registra(
        "anticipo.richiesto",
        anticipo,
        utente=utente,
        descrizione=f"Richiesto un anticipo di {in_euro(importo)}",
        importo=importo,
    )
    return anticipo


@transaction.atomic
def annulla(anticipo: Anticipo, utente: Any, motivo: str = "") -> Anticipo:
    """Il titolare finché nessuno lo ha preso in carico; la segreteria se è autorizzato e non serve
    più (per esempio l'evento è saltato), con un motivo: il denaro non è ancora uscito."""
    anticipo = blocca(anticipo)
    if anticipo.stato == StatoAnticipo.AUTORIZZATO:
        richiedi_segreteria(utente)
        anticipo.motivo_respinta = motivo_scritto(motivo)
    else:
        richiedi_titolare(utente, anticipo)
    dalla_segreteria = anticipo.stato == StatoAnticipo.AUTORIZZATO
    passa(anticipo, anticipo._annulla)
    descrizione = f"Annullato: {anticipo.motivo_respinta}" if dalla_segreteria else "Annullato"
    registra("anticipo.annullato", anticipo, utente=utente, descrizione=descrizione)
    if dalla_segreteria:
        avvisa_titolare(
            anticipo,
            "Annullato dalla segreteria",
            f"Motivo: {anticipo.motivo_respinta}",
            "anticipo_annullato",
        )
    return anticipo


# --- La segreteria ------------------------------------------------------------------------


@transaction.atomic
def prendi_in_carico(anticipo: Anticipo, utente: Any) -> Anticipo:
    richiedi_segreteria(utente)
    anticipo = blocca(anticipo)
    passa(anticipo, anticipo._prendi_in_carico)
    registra("anticipo.in_verifica", anticipo, utente=utente, descrizione="Preso in carico")
    return anticipo


def _in_verifica(anticipo: Anticipo, utente: Any) -> Anticipo:
    richiedi_segreteria(utente)
    anticipo = blocca(anticipo)
    if anticipo.stato != StatoAnticipo.IN_VERIFICA:
        raise ValidationError("Si può fare solo mentre l'anticipo è in verifica.")
    return anticipo


@transaction.atomic
def correggi_importo(anticipo: Anticipo, utente: Any, importo: int, motivo: str) -> Anticipo:
    """L'importo chiesto dal capo resta. Zero non si può: in quel caso si respinge."""
    anticipo = _in_verifica(anticipo, utente)
    motivo = motivo_scritto(motivo)
    if importo <= 0:
        raise ValidationError({"importo": "Per non dare l'anticipo usa «Respingi»."})
    prima = anticipo.importo
    if prima != importo:
        anticipo.importo = importo
        anticipo.save()
        registra(
            "anticipo.importo_corretto",
            anticipo,
            utente=utente,
            descrizione=f"Importo da {in_euro(prima)} a {in_euro(importo)}. {motivo}",
            importo=[prima, importo],
        )
    return anticipo


@transaction.atomic
def imposta_centro(anticipo: Anticipo, utente: Any, centro: Any) -> Anticipo:
    anticipo = _in_verifica(anticipo, utente)
    prima = anticipo.centro
    if prima != centro:
        anticipo.centro = centro
        anticipo.save()
        registra(
            "anticipo.centro",
            anticipo,
            utente=utente,
            descrizione=f"Centro di costo: da «{prima or 'nessuno'}» a «{centro}»",
            centro=[prima.pk if prima else None, centro.pk],
        )
    return anticipo


@transaction.atomic
def correggi_iban(anticipo: Anticipo, utente: Any, valore: str, intestatario: str) -> Anticipo:
    """Solo la segreteria e solo in verifica, come per le note; il capo viene avvisato."""
    anticipo = _in_verifica(anticipo, utente)
    valore = iban.normalizza(valore)
    if (anticipo._iban(), anticipo.intestatario) != (valore, intestatario):
        anticipo.imposta_iban(valore)
        anticipo.intestatario = intestatario
        anticipo.save()
        registra("anticipo.iban", anticipo, utente=utente, descrizione="IBAN modificato")
        avvisa_titolare(
            anticipo,
            "IBAN modificato",
            "La segreteria ha cambiato l'IBAN su cui riceverai l'anticipo.",
            "anticipo_iban",
        )
    return anticipo


@transaction.atomic
def respingi(anticipo: Anticipo, utente: Any, motivo: str) -> Anticipo:
    anticipo = _in_verifica(anticipo, utente)
    anticipo.motivo_respinta = motivo_scritto(motivo)
    passa(anticipo, anticipo._respingi)
    registra(
        "anticipo.respinto",
        anticipo,
        utente=utente,
        descrizione=f"Respinto: {anticipo.motivo_respinta}",
    )
    avvisa_titolare(
        anticipo, "Respinto", f"Motivo: {anticipo.motivo_respinta}", "anticipo_respinto"
    )
    return anticipo


@transaction.atomic
def approva(anticipo: Anticipo, utente: Any) -> Anticipo:
    anticipo = _in_verifica(anticipo, utente)
    if anticipo.centro_id is None:
        raise ValidationError("Prima scegli il centro di costo.")
    anticipo.approvata_da = utente
    passa(anticipo, anticipo._approva)
    registra(
        "anticipo.approvato",
        anticipo,
        utente=utente,
        descrizione="Approvato dalla segreteria",
        importo=anticipo.importo,
        propria=e_beneficiario(utente, anticipo),
    )
    testo = f"Importo: {in_euro(anticipo.importo)}"
    if anticipo.corretto:
        testo += f" (avevi chiesto {in_euro(anticipo.importo_richiesto)})"
    avvisa_titolare(
        anticipo,
        "Approvato",
        f"{testo}.\nOra deve essere autorizzato, poi verrà versato.",
        "anticipo_approvato",
    )
    return anticipo


def autorizza(anticipo: Anticipo, utente: Any) -> Anticipo:
    return passaggi.autorizza(anticipo, utente)


def rimanda(anticipo: Anticipo, utente: Any, motivo: str) -> Anticipo:
    return passaggi.rimanda(anticipo, utente, motivo)


def nota_in_pagamento(anticipo: Anticipo) -> NotaSpese | None:
    """Una nota già approvata e non pagata per la stessa occasione: l'anticipo non serve più."""
    return NotaSpese.objects.filter(
        stato__in=IN_ATTESA_DI_PAGAMENTO, **stessa_occasione(anticipo)
    ).first()


@transaction.atomic
def eroga(anticipo: Anticipo, utente: Any, *, data: datetime.date, riferimento: str) -> Anticipo:
    """Registra un bonifico già fatto. Da qui l'importo è impegnato sul budget."""
    richiedi_segreteria(utente)
    occasione = stessa_occasione(anticipo)
    # Note bloccate prima dell'anticipo: un'approvazione contemporanea aspetta e poi lo scala
    list(
        NotaSpese.objects.select_for_update(of=("self",))
        .filter(**occasione)
        .order_by("pk")
        .values_list("pk", flat=True)
    )
    anticipo = blocca(anticipo)
    if stessa_occasione(anticipo) != occasione:
        raise ValidationError("L'anticipo nel frattempo è cambiato: ricarica la pagina.")
    if anticipo.stato == StatoAnticipo.AUTORIZZATO and (nota := nota_in_pagamento(anticipo)):
        raise ValidationError(
            f"Per lo stesso evento la {str(nota).lower()} è già approvata: paga quella e annulla "
            "l'anticipo."
        )
    controlla_data(data, timezone.localdate(anticipo.creato_il), "della richiesta")
    anticipo.erogato_il, anticipo.riferimento = data, riferimento_scritto(riferimento)
    anticipo.anno_erogazione = anno_scout(data)
    anticipo.ultimo_anno = max(anticipo.ultimo_anno, anticipo.anno_erogazione)
    passa(anticipo, anticipo._eroga)
    registra(
        "anticipo.erogato",
        anticipo,
        utente=utente,
        descrizione=f"Versato il {data:%d/%m/%Y}, riferimento {anticipo.riferimento}",
        importo=anticipo.importo,
    )
    avvisa_titolare(
        anticipo,
        "Versato",
        f"Bonifico di {in_euro(anticipo.importo)} del {data:%d/%m/%Y}.\nDopo l'evento compila la "
        "nota spese: l'anticipo si scala da solo.",
        "anticipo_erogato",
    )
    return anticipo


def si_puo_restituire(anticipo: Anticipo) -> bool:
    """Ciò che avanza da una nota pagata, o tutto se non c'è una nota collegata."""
    return anticipo.da_restituire > 0 and (
        anticipo.nota is None or anticipo.nota.stato == Stato.LIQUIDATA
    )


@transaction.atomic
def registra_restituzione(
    anticipo: Anticipo,
    utente: Any,
    *,
    data: datetime.date,
    riferimento: str,
    importo_visto: int | None = None,
) -> Anticipo:
    """Il capo ha restituito tutto ciò che avanzava: l'anticipo si chiude."""
    richiedi_segreteria(utente)
    if anticipo.nota_id:
        NotaSpese.objects.select_for_update(of=("self",)).get(pk=anticipo.nota_id)
    anticipo = blocca(anticipo)
    if anticipo.stato == StatoAnticipo.EROGATO and not si_puo_restituire(anticipo):
        raise ValidationError(
            f"Prima registra il pagamento della {str(anticipo.nota).lower()}: solo allora si sa "
            "quanto va restituito."
        )
    importo = anticipo.da_restituire
    if importo_visto is not None and importo and importo_visto != importo:
        raise ValidationError(
            f"Intanto l'importo da restituire è diventato {in_euro(importo)}: controlla e riprova."
        )
    controlla_data(data, anticipo.erogato_il, "del versamento dell'anticipo")
    anticipo.restituito_il = data
    anticipo.riferimento_restituzione = riferimento_scritto(riferimento)
    _chiudi(
        anticipo,
        utente,
        anno_scout(data),
        f"Restituiti {in_euro(importo)} il {data:%d/%m/%Y}, riferimento "
        f"{anticipo.riferimento_restituzione}",
        restituito=importo,
    )
    if anticipo.nota:
        for funzione in DOPO_RESTITUZIONE:
            funzione(anticipo.nota)
    avvisa_titolare(
        anticipo,
        "Restituzione registrata",
        f"Restituiti {in_euro(importo)}: l'anticipo è chiuso.",
        "anticipo_chiuso",
    )
    return anticipo


# --- Unione di eventi ---------------------------------------------------------------------


@transaction.atomic
def sposta_evento(da: Any, a: Any, utente: Any) -> int:
    """Per l'unione di due eventi: sposta gli anticipi e li scala dalle note già approvate.

    Va chiamata dopo aver spostato le note. Se una nota arrivasse dopo, l'anticipo si scala comunque
    al momento del pagamento.
    """
    note = list(
        NotaSpese.objects.select_for_update(of=("self",))
        .filter(evento=a, stato__in=IN_ATTESA_DI_PAGAMENTO)
        .order_by("pk")
    )
    anticipi = list(
        Anticipo.objects.select_for_update(of=("self",)).filter(evento=da).order_by("pk")
    )
    for anticipo in anticipi:
        anticipo.evento = a
        anticipo.save()
        registra(
            "anticipo.evento",
            anticipo,
            utente=utente,
            descrizione=f"Evento «{da}» unito a «{a}»",
            evento=[da.pk, a.pk],
        )
    if anticipi:
        for nota in note:
            aggancia(nota)
    return len(anticipi)


# --- Da controllare -----------------------------------------------------------------------


def segnalazioni(anticipo: Anticipo) -> list[str]:
    """Avvisi non bloccanti per chi verifica, autorizza ed eroga."""
    testi = []
    if anticipo.intestatario_diverso:
        testi.append(
            f"Il conto è intestato a {anticipo.intestatario}, il beneficiario è "
            f"{anticipo.beneficiario}."
        )
    if not anticipo.evento.convalidato:
        testi.append(f"L'evento «{anticipo.evento}» è da convalidare.")
    if anticipo.stato == StatoAnticipo.EROGATO and anticipo.nota_id is None:
        in_corso = NotaSpese.objects.filter(
            numero__isnull=False, **stessa_occasione(anticipo)
        ).exclude(stato__in=_NOTA_FINITA)
        testi += [f"Si scalerà dalla {str(n).lower()}, ancora in lavorazione." for n in in_corso]
    if anticipo.stato in NON_EROGATI:
        occasione = stessa_occasione(anticipo)
        altri = Anticipo.objects.filter(
            Q(stato__in=NON_EROGATI) | Q(stato=StatoAnticipo.EROGATO), **occasione
        ).exclude(pk=anticipo.pk)
        testi += [f"Per lo stesso evento c'è anche l'{str(a).lower()}, aperto." for a in altri]
        note = NotaSpese.objects.filter(numero__isnull=False, **occasione).exclude(
            stato__in=(Stato.RESPINTA, Stato.ANNULLATA)
        )
        testi += [f"Per lo stesso evento c'è già la {str(n).lower()}." for n in note]
        if anticipo.centro_id:
            conto_centro = piattaforma().conto_centro(anticipo.centro_id, anno_scout())
            residuo = conto_centro.residuo_indicativo
            if residuo is not None and residuo < anticipo.importo:
                testi.append(f"Con questo anticipo il centro «{anticipo.centro}» supera il budget.")
    return testi
