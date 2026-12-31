"""Copie delle note pagate sul Drive condiviso (D-25): coda nel database e lavoro periodico.

Cartelle «anno scout / centro di costo / numero della nota»; nei nomi di cartelle e file nessun nome
di persona. Se Drive non è configurato la coda si riempie lo stesso e parte quando lo sarà.
Per la conservazione (A-08): `cancella_copia(nota)`, prima di eliminare o anonimizzare la nota.
"""

import datetime
import logging
import time
from typing import Any

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from timone.core.anno import etichetta
from timone.core.configurazione import drive_condiviso_id

from . import pdf
from .drive import ClientDrive, ErroreDrive, configurato
from .models import CartellaDrive, CopiaDrive, NotaSpese

log = logging.getLogger("timone.note_spese")

Stato = CopiaDrive.Stato
PRENOTAZIONE = datetime.timedelta(minutes=30)
ATTESA_MASSIMA = datetime.timedelta(hours=12)
DURATA_GIRO = 120  # secondi: lo scheduler ha anche altri lavori


# --- Coda ---------------------------------------------------------------------------------


def accoda(nota: NotaSpese) -> None:
    """Nella transazione del pagamento o della restituzione: solo database.

    Una seconda chiamata aggiorna la copia; una copia già cancellata non rinasce.
    """
    copia, nuova = CopiaDrive.objects.get_or_create(numero=nota.numero, defaults={"nota": nota})
    if not nuova:
        CopiaDrive.objects.filter(pk=copia.pk, stato__in=(Stato.DA_FARE, Stato.FATTA)).update(
            stato=Stato.DA_FARE,
            versione=F("versione") + 1,
            tentativi=0,
            errore="",
            prossimo_tentativo=timezone.now(),
        )


def cancella_copia(nota: NotaSpese) -> None:
    """Alla scadenza (A-08). La cancellazione vera la fa lo scheduler, anche se intanto la nota è
    stata eliminata. Si può ripetere."""
    if not configurato():  # mai copiata e Drive spento: non c'è niente da cancellare
        CopiaDrive.objects.filter(numero=nota.numero, cartella="").update(stato=Stato.CANCELLATA)
    CopiaDrive.objects.filter(numero=nota.numero).exclude(stato=Stato.CANCELLATA).update(
        stato=Stato.DA_CANCELLARE,
        versione=F("versione") + 1,
        tentativi=0,
        errore="",
        prossimo_tentativo=timezone.now(),
    )


def riprova_adesso() -> int:
    """Per il pulsante della segreteria: solo le copie già fallite, non quelle in corso."""
    return (
        CopiaDrive.objects.filter(stato__in=(Stato.DA_FARE, Stato.DA_CANCELLARE))
        .exclude(errore="")
        .update(prossimo_tentativo=timezone.now())
    )


def situazione() -> dict[str, Any]:
    numeri = {s: CopiaDrive.objects.filter(stato=s).count() for s in Stato}
    return {
        "configurato": configurato(),
        "numeri": [(s.label, numeri[s]) for s in Stato],
        "errori": CopiaDrive.objects.exclude(errore="").select_related("nota")[:100],
    }


# --- Lavoro periodico ---------------------------------------------------------------------


@transaction.atomic
def _prenota() -> CopiaDrive | None:
    copia = (
        CopiaDrive.objects.select_for_update(skip_locked=True, of=("self",))
        .filter(
            stato__in=(Stato.DA_FARE, Stato.DA_CANCELLARE), prossimo_tentativo__lte=timezone.now()
        )
        .first()
    )
    if copia:
        copia.tentativi += 1
        copia.prossimo_tentativo = timezone.now() + PRENOTAZIONE
        copia.save(update_fields=["tentativi", "prossimo_tentativo"])
    return copia


def _aggiorna(copia: CopiaDrive, **campi: Any) -> bool:
    """Falso se intanto è arrivata una richiesta nuova: allora vale quella."""
    return bool(CopiaDrive.objects.filter(pk=copia.pk, versione=copia.versione).update(**campi))


def copie_su_drive() -> int:
    """Una riga alla volta, con la rete fuori da ogni transazione."""
    if not configurato():
        return 0
    client, fine, fatte = ClientDrive(), time.monotonic() + DURATA_GIRO, 0
    while time.monotonic() < fine and (copia := _prenota()):
        try:
            if copia.stato == Stato.DA_FARE:
                _copia(client, copia)
                _aggiorna(copia, stato=Stato.FATTA, fatta_il=timezone.now(), **_A_POSTO)
            else:
                _cancella(client, copia)
                _aggiorna(copia, stato=Stato.CANCELLATA, cartella="", file={}, **_A_POSTO)
            fatte += 1
        except Exception as errore:
            messaggio = (
                str(errore)
                if isinstance(errore, ErroreDrive)
                else "Errore imprevisto: Timone riproverà da solo."
            )
            if not isinstance(errore, ErroreDrive):
                log.error("Copia %s non riuscita: %s", copia.numero, type(errore).__name__)
            attesa = min(
                datetime.timedelta(minutes=5) * 2 ** min(copia.tentativi, 10), ATTESA_MASSIMA
            )
            _aggiorna(copia, errore=messaggio, prossimo_tentativo=timezone.now() + attesa)
    return fatte


_A_POSTO: dict[str, Any] = {"errore": "", "tentativi": 0}


def _nome_pulito(testo: str) -> str:
    return " ".join(testo.replace("/", "-").replace("\\", "-").split())


def _cartella_comune(client: ClientDrive, chiave: str, nome: str, dentro: str) -> str:
    """Quella già creata, se su Drive c'è ancora; altrimenti una nuova."""
    riga = CartellaDrive.objects.filter(chiave=chiave).first()
    if riga and client.esiste(riga.id_drive):
        return riga.id_drive
    nuovo = client.nuovo_id()
    CartellaDrive.objects.update_or_create(chiave=chiave, defaults={"id_drive": nuovo})
    client.crea_cartella(nuovo, nome, dentro)
    return nuovo


def _cartella_della_nota(client: ClientDrive, copia: CopiaDrive, nota: NotaSpese) -> str:
    if copia.cartella and client.esiste(copia.cartella):
        return copia.cartella
    assert nota.anno_spesa and nota.centro  # una nota pagata li ha sempre
    anno = _cartella_comune(
        client,
        str(nota.anno_spesa),
        _nome_pulito(etichetta(nota.anno_spesa)),
        drive_condiviso_id(),
    )
    centro = _cartella_comune(
        client,
        f"{nota.anno_spesa}/{nota.centro_id}",
        _nome_pulito(f"{nota.centro.codice} {nota.centro}"),
        anno,
    )
    # Prima si salva l'identificativo, poi si crea: anche se ci si ferma a metà la si ritrova
    copia.cartella, copia.file = client.nuovo_id(), {}
    _salva_posizione(copia)
    client.crea_cartella(copia.cartella, _nome_pulito(copia.numero), centro)
    return copia.cartella


def _salva_posizione(copia: CopiaDrive) -> None:
    """Sempre, anche se intanto è arrivata la richiesta di cancellare: serve a trovare i file."""
    CopiaDrive.objects.filter(pk=copia.pk).update(cartella=copia.cartella, file=copia.file)


def _copia(client: ClientDrive, copia: CopiaDrive) -> None:
    nota = copia.nota
    if nota is None:
        raise ErroreDrive("La nota non c'è più: la copia non si può fare.")
    cartella = _cartella_della_nota(client, copia, nota)
    _file(client, copia, cartella, pdf.nome_file(nota), pdf.genera(nota), "application/pdf", True)
    for n, allegato in enumerate(nota.allegati.order_by("pk"), start=1):
        estensione = "pdf" if allegato.tipo == "application/pdf" else "jpg"
        nome = f"giustificativo-{n:02d}.{estensione}"  # mai il nome dato dal capo
        try:
            with allegato.file.open("rb") as file:
                contenuto = file.read()
        except OSError:
            raise ErroreDrive(f"Il giustificativo {n} non si legge dal server.") from None
        _file(client, copia, cartella, nome, contenuto, allegato.tipo, False)


def _file(
    client: ClientDrive,
    copia: CopiaDrive,
    cartella: str,
    nome: str,
    contenuto: bytes,
    tipo: str,
    puo_cambiare: bool,
) -> None:
    if nome in copia.file and not client.esiste(copia.file[nome]):
        # Mai arrivato (ci si era fermati prima) o tolto a mano: si crea con un identificativo nuovo
        del copia.file[nome]
    if nome not in copia.file:
        copia.file[nome] = client.nuovo_id()
        _salva_posizione(copia)
        client.crea_file(copia.file[nome], nome, cartella, contenuto, tipo)
    elif puo_cambiare:
        client.aggiorna_file(copia.file[nome], contenuto, tipo)


def _cancella(client: ClientDrive, copia: CopiaDrive) -> None:
    """I file uno per uno, poi la cartella con tutto ciò che contiene."""
    for id_drive in [*copia.file.values(), copia.cartella]:
        if id_drive:
            client.elimina(id_drive)
