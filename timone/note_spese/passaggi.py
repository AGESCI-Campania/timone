"""Ciò che note e anticipi hanno in comune (D-18, D-19): blocco, passaggi, firme, rinvio.

Un documento è una `NotaSpese` o un `Anticipo`. Le regole proprie stanno in `transizioni.py` e in
`anticipi.py`, che sono gli unici a chiamare queste funzioni.
"""

import datetime
from collections.abc import Callable
from typing import Any

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from django_fsm import can_proceed

from timone.core.storico import registra

from . import link
from .interfacce import Collegio, piattaforma
from .models import Anticipo, Impostazioni, NotaSpese
from .visibilita import e_beneficiario


def richiedi_segreteria(utente: Any) -> None:
    if not piattaforma().e_segreteria(utente):
        raise PermissionDenied


def blocca[D: (NotaSpese, Anticipo)](documento: D) -> D:
    """Il documento riletto e bloccato fino alla fine della transazione."""
    return type(documento).objects.select_for_update(of=("self",)).get(pk=documento.pk)


def passa(documento: NotaSpese | Anticipo, passaggio: Callable[[], None]) -> None:
    if not can_proceed(passaggio):
        raise ValidationError(
            f"Non si può fare: {documento.articolo} ora è «{documento.get_stato_display()}»."  # type: ignore[union-attr]
        )
    passaggio()
    documento.save()


def motivo_scritto(testo: str) -> str:
    if not testo.strip():
        raise ValidationError("Scrivi il motivo.")
    return testo.strip()


def controlla_data(data: datetime.date, non_prima: datetime.date | None, prima_di: str) -> None:
    if data > timezone.localdate():
        raise ValidationError({"data": "La data è nel futuro."})
    if non_prima and data < non_prima:
        raise ValidationError({"data": f"La data viene prima {prima_di}."})


def riferimento_scritto(testo: str) -> str:
    if not testo.strip():
        raise ValidationError({"riferimento": "Scrivi il riferimento del bonifico."})
    return testo.strip()


def avvisa_titolare(documento: NotaSpese | Anticipo, titolo: str, testo: str, modello: str) -> None:
    """Senza account l'avviso va a chi segue la nota con il link; se non c'è, lo informa la segreteria."""
    p = piattaforma()
    titolo = f"{documento}: {titolo.lower()}" if documento.numero else titolo
    testo = f"{testo}\n\nEvento: {documento.evento}"
    utente = p.utente_del_capo(documento.capo_id) if documento.capo_id else None
    if utente is None or not utente.is_active:
        if isinstance(documento, NotaSpese):
            link.avvisa(documento, modello, titolo, testo)
        return
    p.avvisa(
        [utente],
        titolo,
        testo,
        documento.percorso,
        modello,
    )


# --- Chi autorizza (D-19) -----------------------------------------------------------------


def _firme_sufficienti(documento: NotaSpese | Anticipo, collegio: Collegio) -> bool:
    """Singola: ne basta una. Doppia: tutti quelli in carica oggi, quindi uno solo se è solo."""
    firme = list(documento.autorizzazioni.filter(giro=documento.giro))
    if any(f.organo == "ADMIN" for f in firme):
        return True
    if Impostazioni.correnti().regola == Impostazioni.Regola.SINGOLA:
        return bool(firme)
    in_carica = {t.capo_id for t in collegio.titolari}
    return bool(in_carica) and in_carica <= {f.titolare_id for f in firme}


def _decide_di_persona(utente: Any) -> bool:
    """Chi impersona non firma al posto di un altro, o darebbe da solo le due firme. Fa eccezione
    l'amministratore, che può sempre autorizzare (§ 8)."""
    reale = getattr(utente, "utente_reale", None)
    return reale is None or piattaforma().e_amministratore(reale)


def puo_decidere(utente: Any, documento: NotaSpese | Anticipo) -> bool:
    """Può autorizzare o rimandare adesso. L'amministratore può sempre (§ 8)."""
    p = piattaforma()
    return (
        documento.stato == documento.DA_AUTORIZZARE
        and _decide_di_persona(utente)
        and (p.titolare_per(utente, p.collegio()) is not None or p.e_amministratore(utente))
    )


@transaction.atomic
def autorizza[D: (NotaSpese, Anticipo)](documento: D, utente: Any) -> D:
    """Registra la firma; il documento passa di stato quando le firme bastano.

    Chi ha già firmato può ripetere il comando: serve se nel frattempo è cambiata la regola o un
    posto è rimasto vacante.
    """
    p = piattaforma()
    collegio = p.collegio()
    titolare = p.titolare_per(utente, collegio)
    if titolare is None and not p.e_amministratore(utente):
        raise PermissionDenied
    if not _decide_di_persona(utente):
        raise PermissionDenied
    documento = blocca(documento)
    if documento.stato == documento.DA_AUTORIZZARE:
        firme = documento.autorizzazioni.filter(giro=documento.giro)
        gia_firmato = firme.filter(utente=utente).exists() or (
            titolare is not None and firme.filter(titolare=titolare.capo_id).exists()
        )
        if not gia_firmato:
            firma = documento.autorizzazioni.create(
                giro=documento.giro,
                organo=collegio.organo if titolare else "ADMIN",
                titolare_id=titolare.capo_id if titolare else None,
                utente=utente,
                nome=_nome_firma(utente, titolare.capo_id if titolare else None, collegio),
            )
            registra(
                f"{documento.PREFISSO}.firma",
                documento,
                utente=utente,
                descrizione=f"Autorizzazione di {firma.nome}",
                propria=e_beneficiario(utente, documento),
            )
        if not _firme_sufficienti(documento, collegio):
            if gia_firmato:
                raise ValidationError(
                    "La tua autorizzazione c'è già: manca quella dell'altro posto."
                )
            return documento
    passa(documento, documento._autorizza)
    return documento


def _nome_firma(utente: Any, titolare: int | None, collegio: Collegio) -> str:
    p = piattaforma()
    capo = p.capo_id(utente)
    persona = p.persona(f"capo-{capo}") if capo else None
    nome = persona.nome if persona else "Amministratore"
    if titolare is None:
        return f"{nome} (amministratore)" if persona else nome
    if titolare != capo:
        delegante = next(t.nome for t in collegio.titolari if t.capo_id == titolare)
        return f"{nome}, delega di {delegante}"
    return nome


@transaction.atomic
def rimanda[D: (NotaSpese, Anticipo)](documento: D, utente: Any, motivo: str) -> D:
    """Torna alla segreteria; le firme già date non valgono per il giro successivo."""
    p = piattaforma()
    if p.titolare_per(utente, p.collegio()) is None and not p.e_amministratore(utente):
        raise PermissionDenied
    if not _decide_di_persona(utente):
        raise PermissionDenied
    documento = blocca(documento)
    documento.motivo_rinvio = motivo_scritto(motivo)
    documento.giro += 1
    passa(documento, documento._rimanda)
    registra(
        f"{documento.PREFISSO}.{documento.RIMANDATO}",
        documento,
        utente=utente,
        descrizione=f"Ritorno in verifica: {documento.motivo_rinvio}",
    )
    if chi := documento.approvata_da:
        p.avvisa(
            [chi] if p.riceve_avvisi_di_segreteria(chi) else p.utenti_segreteria(),
            f"{documento}: di nuovo in verifica",
            f"Motivo: {documento.motivo_rinvio}",
            documento.percorso,
            f"{documento.PREFISSO}_{documento.RIMANDATO}",
        )
    return documento
