"""Le quattro fasi del bilancio e il compilatore unico (D-42, D-45).

È l'unico modulo che cambia `compilatore`, `aperto_il` e `inviato_il`. Ogni operazione blocca le due
righe del bilancio dell'evento, sempre nello stesso ordine, e poi ricontrolla le condizioni.

    PREVENTIVO_DA_COMPILARE → PREVENTIVO_INVIATO → CONSUNTIVO_DA_COMPILARE → CONSUNTIVO_INVIATO

Il consuntivo diventa «da compilare» quando se ne indica il primo compilatore.
"""

from typing import Any

from django.db import models, transaction
from django.utils import timezone

from timone.accounts import permessi
from timone.anagrafica.models import Capo
from timone.core.notifiche import Avviso, avvisa
from timone.core.storico import registra
from timone.eventi.models import Evento
from timone.eventi.services import RegolaViolata, pagina, segreteria
from timone.eventi.services import blocca as blocca_evento
from timone.eventi.visibilita import capocampo_di, soggetti

from .calcolo import quadro, variante_di
from .models import Bilancio, DocumentoGenerato, EntrataBilancio
from .voci import Fase, Voce

P, C = Fase.PREVENTIVO, Fase.CONSUNTIVO


class Stato(models.TextChoices):
    PREVENTIVO_DA_COMPILARE = "PREVENTIVO_DA_COMPILARE", "Preventivo da compilare"
    PREVENTIVO_INVIATO = "PREVENTIVO_INVIATO", "Preventivo inviato"
    CONSUNTIVO_DA_COMPILARE = "CONSUNTIVO_DA_COMPILARE", "Consuntivo da compilare"
    CONSUNTIVO_INVIATO = "CONSUNTIVO_INVIATO", "Consuntivo inviato"


def fasi(evento: Evento) -> tuple[Bilancio, Bilancio]:
    """(preventivo, consuntivo), con `evento` già collegato."""
    righe = {b.fase: b for b in evento.bilanci.all()}  # type: ignore[attr-defined]
    for bilancio in righe.values():
        bilancio.evento = evento
    return righe[P], righe[C]


def stato(preventivo: Bilancio, consuntivo: Bilancio) -> Stato:
    if not preventivo.inviato_il:
        return Stato.PREVENTIVO_DA_COMPILARE
    if consuntivo.inviato_il:
        return Stato.CONSUNTIVO_INVIATO
    return Stato.CONSUNTIVO_DA_COMPILARE if consuntivo.aperto_il else Stato.PREVENTIVO_INVIATO


def fase_corrente(preventivo: Bilancio, consuntivo: Bilancio) -> Bilancio | None:
    """La fase ancora da inviare; None se è tutto inviato."""
    if not preventivo.inviato_il:
        return preventivo
    return None if consuntivo.inviato_il else consuntivo


def in_ritardo(preventivo: Bilancio, consuntivo: Bilancio) -> bool:
    corrente = fase_corrente(preventivo, consuntivo)
    if corrente is None or corrente.scadenza is None:
        return False
    return corrente.scadenza < timezone.localdate()


def blocca(evento: Evento) -> tuple[Bilancio, Bilancio]:
    righe = list(
        Bilancio.objects.select_for_update(of=("self",)).filter(evento=evento).order_by("pk")
    )
    # Riletto dopo il blocco: tipo, date e soggetti possono essere cambiati nell'attesa
    fresco = Evento.objects.select_related("tipo").get(pk=evento.pk)
    per_fase = {}
    for bilancio in righe:
        bilancio.evento = fresco
        per_fase[bilancio.fase] = bilancio
    return per_fase[P], per_fase[C]


def _scegli(evento: Evento, fase: str) -> tuple[Bilancio, Bilancio, Bilancio]:
    preventivo, consuntivo = blocca(evento)
    return preventivo, consuntivo, preventivo if fase == P else consuntivo


def _pretendi_aperta(preventivo: Bilancio, bilancio: Bilancio) -> None:
    if bilancio.inviato_il:
        raise RegolaViolata(f"Il {bilancio.get_fase_display().lower()} è già stato inviato.")
    if bilancio.fase == C and not preventivo.inviato_il:
        raise RegolaViolata("Il consuntivo si apre solo dopo l'invio del preventivo.")


# --- Compilatore -----------------------------------------------------------------------------


def e_compilatore(utente: Any, bilancio: Bilancio) -> bool:
    """Compilatore attuale e ancora capocampo o delegato, in una fase aperta."""
    if not permessi.e_capo(utente) or bilancio.compilatore_id != utente.capo_id:
        return False
    if bilancio.inviato_il:
        return False
    preventivo, _ = fasi(bilancio.evento)
    if bilancio.fase == C and not preventivo.inviato_il:
        return False
    return utente.capo_id in {c.pk for c in soggetti(bilancio.evento)}


def per_modifica(evento: Evento, fase: str, utente: Any) -> Bilancio:
    """Blocca la fase e controlla che `utente` ne sia il compilatore. Dentro una transazione."""
    preventivo, _, bilancio = _scegli(evento, fase)
    _pretendi_aperta(preventivo, bilancio)
    if not e_compilatore(utente, bilancio):
        raise RegolaViolata("Può modificare il bilancio solo chi è indicato come compilatore.")
    return bilancio


def puo_indicare(utente: Any, evento: Evento, bilancio: Bilancio) -> bool:
    """Senza compilatore: un capocampo. Poi solo il compilatore attuale. Sempre la segreteria."""
    preventivo, _ = fasi(evento)
    if bilancio.inviato_il or (bilancio.fase == C and not preventivo.inviato_il):
        return False
    if permessi.e_segreteria(utente):
        return True
    if bilancio.compilatore_id is None:
        return capocampo_di(utente, evento) is not None
    return e_compilatore(utente, bilancio)


@transaction.atomic
def indica_compilatore(evento: Evento, fase: str, capo: Capo, *, utente: Any) -> Bilancio:
    preventivo, _, bilancio = _scegli(evento, fase)
    _pretendi_aperta(preventivo, bilancio)
    if not puo_indicare(utente, bilancio.evento, bilancio):
        if bilancio.compilatore:
            raise RegolaViolata(
                f"Il compilatore è già {bilancio.compilatore.nome_completo}: "
                "solo questa persona o la segreteria può passare il compito."
            )
        raise RegolaViolata("Il compilatore lo indica uno dei capicampo.")
    if capo.pk not in {c.pk for c in soggetti(bilancio.evento)}:
        raise RegolaViolata(
            "Il compilatore può essere un capocampo o un delegato che è già entrato in Timone."
        )
    if bilancio.compilatore_id == capo.pk:
        return bilancio
    precedente = bilancio.compilatore_id
    bilancio.compilatore = capo
    bilancio.aperto_il = bilancio.aperto_il or timezone.now()
    bilancio.save(update_fields=["compilatore", "aperto_il"])
    registra("bilancio.compilatore", bilancio, utente=utente, da=precedente, a=capo.pk)
    account = getattr(capo, "utente", None)
    if account and account.pk != utente.pk:
        avvisa(
            [account],
            Avviso(
                f"Compili tu il {bilancio.get_fase_display().lower()}",
                f"Sei il compilatore per «{evento.titolo}».",
                pagina(evento),
            ),
        )
    return bilancio


@transaction.atomic
def ricontrolla_compilatori(evento: Evento, utente: Any = None) -> None:
    """Chiamata quando cambiano capicampo o deleghe: chi non è più ammesso lascia il compito."""
    ammessi = None
    for bilancio in blocca(evento):
        if bilancio.inviato_il or bilancio.compilatore_id is None:
            continue
        if ammessi is None:
            ammessi = {c.pk for c in soggetti(bilancio.evento)}
        if bilancio.compilatore_id in ammessi:
            continue
        precedente, bilancio.compilatore = bilancio.compilatore_id, None
        bilancio.save(update_fields=["compilatore"])
        registra("bilancio.compilatore", bilancio, utente=utente, da=precedente, a=None)
        avvisa(
            _utenti_capicampo(evento),
            Avviso(
                f"Il {bilancio.get_fase_display().lower()} è senza compilatore",
                f"Per «{evento.titolo}» indica chi continua la compilazione.",
                pagina(evento),
            ),
        )


def _utenti_capicampo(evento: Evento) -> list[Any]:
    attivi = evento.capicampo.attivi().select_related("capo__utente")  # type: ignore[attr-defined]
    return [u for c in attivi if (u := getattr(c.capo, "utente", None))]


def destinatari(bilancio: Bilancio) -> list[Any]:
    """Il compilatore, o i capicampo se manca (D-45)."""
    account = getattr(bilancio.compilatore, "utente", None) if bilancio.compilatore else None
    return [account] if account else _utenti_capicampo(bilancio.evento)


# --- Invio e riapertura ----------------------------------------------------------------------


@transaction.atomic
def invia(
    evento: Evento, fase: str, *, utente: Any, iban: str = "", intestatario: str = ""
) -> Bilancio:
    """Chiude la fase e produce i PDF definitivi. Con disavanzo servono IBAN e intestatario."""
    from . import documenti

    blocca_evento(evento)  # prima l'evento e poi il bilancio, come chi lo corregge
    bilancio = per_modifica(evento, fase, utente)
    dati = bilancio.evento
    mancanti = [
        nome
        for nome, valore in (
            ("tipo di evento", dati.tipo_id),
            ("data di inizio", dati.dal),
            ("data di fine", dati.al),
            ("località", dati.localita),
        )
        if not valore
    ]
    if mancanti:
        raise RegolaViolata("Prima di inviare completa: " + ", ".join(mancanti) + ".")
    if not dati.capicampo.attivi().exists():  # type: ignore[attr-defined]
        raise RegolaViolata("L'evento non ha capicampo.")
    esito = quadro(bilancio)
    # Il fondo proposto diventa un dato del bilancio: la tabella può cambiare in seguito
    fondo = esito.entrata(Voce.FONDO)
    if fondo:
        EntrataBilancio.objects.get_or_create(
            bilancio=bilancio, voce=Voce.FONDO, defaults={"cassa_cent": fondo.cassa}
        )
    if fase == C and esito.saldo < 0:
        documenti.imposta_iban(bilancio, iban, intestatario)
    else:
        bilancio.iban_cifrato = bilancio.intestatario = ""
    bilancio.variante = variante_di(bilancio)
    bilancio.inviato_il = timezone.now()
    bilancio.inviato_da = utente
    bilancio.save()
    registra("bilancio.inviato", bilancio, utente=utente, saldo_cent=esito.saldo)
    documenti.genera_definitivo(bilancio, utente=utente)
    if fase == C and not documenti.genera_dichiarazione(bilancio, utente=utente):
        avvisa(
            segreteria(),
            Avviso(
                "Manca l'IBAN della Regione",
                f"La dichiarazione sul saldo di «{evento.titolo}» non si può generare.",
                pagina(evento),
            ),
        )
    return bilancio


def motivo_blocco_riapertura(preventivo: Bilancio, consuntivo: Bilancio, fase: str) -> str:
    """Perché la fase non si può riaprire; "" se si può."""
    bilancio = preventivo if fase == P else consuntivo
    if not bilancio.inviato_il:
        return "Questa fase è già aperta."
    if fase == P:
        if consuntivo.inviato_il:
            return "Il consuntivo è già stato inviato: il preventivo non si riapre."
        if consuntivo.righe.exists() or consuntivo.entrate.exists():  # type: ignore[attr-defined]
            return "Il consuntivo contiene già delle righe: il preventivo non si riapre."
    return ""


@transaction.atomic
def riapri(evento: Evento, fase: str, motivo: str, *, utente: Any) -> Bilancio:
    if not permessi.e_segreteria(utente):
        raise RegolaViolata("Può riaprire una fase solo la segreteria.")
    motivo = motivo.strip()
    if not motivo:
        raise RegolaViolata("Scrivi il motivo della riapertura.")
    preventivo, consuntivo, bilancio = _scegli(evento, fase)
    if blocco := motivo_blocco_riapertura(preventivo, consuntivo, fase):
        raise RegolaViolata(blocco)
    bilancio.inviato_il = bilancio.inviato_da = None
    bilancio.variante = ""
    bilancio.save(update_fields=["inviato_il", "inviato_da", "variante"])
    T = DocumentoGenerato.Tipo
    superati = [T.PREVENTIVO] if fase == P else [T.CONSUNTIVO, T.DICHIARAZIONE]
    DocumentoGenerato.objects.filter(
        evento=evento, tipo__in=superati, superato_il__isnull=True
    ).update(superato_il=timezone.now())
    registra("bilancio.riaperto", bilancio, utente=utente, descrizione=motivo)
    avvisa(
        [*destinatari(bilancio), *_utenti_capicampo(evento)],
        Avviso(
            f"Il {bilancio.get_fase_display().lower()} è stato riaperto",
            f"Riguarda «{evento.titolo}».",
            pagina(evento),
            valori={"testo": f"«{evento.titolo}»: {motivo}"},  # il motivo solo nell'email
        ),
    )
    # Nel frattempo il compilatore può aver perso la delega
    ricontrolla_compilatori(evento, utente)
    return bilancio
