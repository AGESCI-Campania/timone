"""Azioni della pattuglia sulle voci da aggiornare (D-81). Ognuna finisce nello storico."""

import datetime
from typing import Any

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from timone.core.models import Storico
from timone.core.storico import registra

from .models import Presa, Rinvio, SenzaAvvisi
from .quadro import RIMANDATA, Riga, Voce, componi

RINVIO_MASSIMO = datetime.timedelta(days=183)


def _trova(piattaforma: str, voce: str, versione: str) -> tuple[Riga, Voce]:
    """La voce com'è adesso: se nel frattempo è uscita un'altra versione non si tocca niente."""
    riga = componi().riga(piattaforma)
    trovata = next((v for v in riga.voci if v.codice == voce), None) if riga else None
    if riga is None or trovata is None or not versione or trovata.ultima != versione:
        raise ValidationError("Questa voce nel frattempo è cambiata: ricontrolla la pagina.")
    return riga, trovata


def _annota(azione: str, riga: Riga, voce: Voce, utente: Any, testo: str) -> None:
    registra(
        f"piattaforme.{azione}",
        utente=utente,
        descrizione=f"{riga.piattaforma.nome}, {voce.nome} {voce.ultima}: {testo}",
        piattaforma=riga.piattaforma.codice,
        voce=voce.codice,
        versione=voce.ultima,
    )


@transaction.atomic
def prendi(piattaforma: str, voce: str, versione: str, *, utente: Any) -> None:
    riga, trovata = _trova(piattaforma, voce, versione)
    if not trovata.aperta:
        raise ValidationError("Non c'è niente da aggiornare.")
    try:
        with transaction.atomic():
            Presa.objects.create(
                piattaforma=piattaforma, voce=voce, versione=versione, utente=utente
            )
    except IntegrityError:
        raise ValidationError("Se ne sta già occupando qualcuno.") from None
    _annota("presa", riga, trovata, utente, "presa in carico")


@transaction.atomic
def lascia(piattaforma: str, voce: str, versione: str, *, utente: Any) -> None:
    """Può farlo chiunque nella pattuglia: chi se ne occupava può non essere disponibile."""
    riga, trovata = _trova(piattaforma, voce, versione)
    if not Presa.objects.filter(
        piattaforma=piattaforma, voce=voce, versione=versione, chiuso_il__isnull=True
    ).update(chiuso_il=timezone.now()):
        raise ValidationError("Non se ne stava occupando nessuno.")
    _annota("lasciata", riga, trovata, utente, "non più in carico")


@transaction.atomic
def rinvia(
    piattaforma: str,
    voce: str,
    versione: str,
    *,
    motivo: str,
    riparlarne_il: datetime.date,
    utente: Any,
) -> None:
    oggi = timezone.localdate()
    motivo = motivo.strip()
    if not motivo:
        raise ValidationError("Scrivi il motivo.")
    if not oggi < riparlarne_il <= oggi + RINVIO_MASSIMO:
        raise ValidationError("Scegli una data da domani a sei mesi da oggi.")
    riga, trovata = _trova(piattaforma, voce, versione)
    if not trovata.aperta:
        raise ValidationError("Non c'è niente da rimandare.")
    # Un rinvio arrivato alla sua data è ancora aperto: qui lascia il posto al nuovo
    Rinvio.objects.filter(
        piattaforma=piattaforma, voce=voce, versione=versione, chiuso_il__isnull=True
    ).update(chiuso_il=timezone.now())
    try:
        with transaction.atomic():
            Rinvio.objects.create(
                piattaforma=piattaforma,
                voce=voce,
                versione=versione,
                motivo=motivo,
                riparlarne_il=riparlarne_il,
                utente=utente,
            )
    except IntegrityError:
        raise ValidationError("È già stata rimandata.") from None
    _annota("rinviata", riga, trovata, utente, f"rimandata al {riparlarne_il:%d/%m/%Y}. {motivo}")


@transaction.atomic
def riapri(piattaforma: str, voce: str, versione: str, *, utente: Any) -> None:
    riga, trovata = _trova(piattaforma, voce, versione)
    if trovata.stato != RIMANDATA:
        raise ValidationError("Questa voce non è rimandata.")
    Rinvio.objects.filter(
        piattaforma=piattaforma, voce=voce, versione=versione, chiuso_il__isnull=True
    ).update(chiuso_il=timezone.now())
    _annota("riaperta", riga, trovata, utente, "di nuovo da aggiornare")


def storico_di(piattaforma: str) -> Any:
    return Storico.objects.filter(
        azione__startswith="piattaforme.", dettagli__piattaforma=piattaforma
    ).select_related("utente__capo")[:30]


def avvisi_accesi(utente: Any) -> bool:
    return not SenzaAvvisi.objects.filter(utente=utente).exists()


def scegli_avvisi(utente: Any, accesi: bool) -> None:
    if accesi:
        SenzaAvvisi.objects.filter(utente=utente).delete()
    else:
        SenzaAvvisi.objects.get_or_create(utente=utente)


def richiesta(riga: Riga, voce: Voce) -> str:
    """Il testo da dare a chi sviluppa la piattaforma: lo copia una persona, Timone non apre issue."""
    righe = [
        f"{riga.piattaforma.nome}: valutare l'aggiornamento di {voce.nome}",
        "",
        f"- Repository: AGESCI-Campania/{riga.piattaforma.repo}",
        f"- In uso: {voce.in_uso or 'non nota'}",
        f"- Versione nuova: {voce.ultima}",
    ]
    if voce.nota:
        righe.append(f"- Nota: {voce.nota}")
    if voce.url:
        righe.append(f"- Novità: {voce.url}")
    righe += [
        "",
        "Prima di aggiornare: leggi le note di versione e conferma i numeri sul sito ufficiale.",
        "Come si verifica: test e CI passano; dopo il rilascio, in Timone la voce risulta aggiornata.",
    ]
    return "\n".join(righe)
