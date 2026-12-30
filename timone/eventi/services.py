"""Regole degli eventi: capicampo, deleghe, convalida e unione (D-41, D-42).

Ogni funzione è una transazione, blocca la riga dell'evento e scrive lo storico. Nei dettagli dello
storico vanno gli identificativi delle persone, mai nomi o email.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import QuerySet
from django.urls import reverse
from django.utils import timezone

from timone.accounts import permessi
from timone.accounts.inviti import EmailGiaUsata, assicura_accesso
from timone.accounts.models import Ruolo, User
from timone.anagrafica.models import Capo
from timone.core.notifiche import Avviso, avvisa
from timone.core.storico import registra

from .models import CapoCampo, DelegaEvento, Evento
from .visibilita import capocampo_di


class RegolaViolata(Exception):
    """Operazione non ammessa. Il messaggio è per l'utente."""


# Agganci per gli altri moduli, da estendere in ready() con .append(...)
# Chiamata quando capicampo o delegati di un evento cambiano: (evento, utente)
SOGGETTI_CAMBIATI: list[Callable[[Evento, Any], object]] = []
# Controlla la modifica dei campi di un evento, sollevando RegolaViolata: (evento, valori nuovi)
CONTROLLI_MODIFICA: list[Callable[[Evento, dict[str, Any]], object]] = []
# Sposta i propri riferimenti quando un evento si unisce a un altro: (origine, destinazione, utente)
UNIONE: list[Callable[[Evento, Evento, Any], object]] = []
# Dice perché un evento non si può unire a un altro ("" se si può): (origine)
IMPEDIMENTI_UNIONE: list[Callable[[Evento], str]] = []


@dataclass(frozen=True)
class Persona:
    capo: Capo
    email: str


def segreteria() -> QuerySet[User]:
    ruoli = Ruolo.objects.attivi().filter(tipo=Ruolo.Tipo.SEGRETERIA)  # type: ignore[attr-defined]
    return User.objects.filter(is_active=True, ruoli__in=ruoli).distinct()


def pagina(evento: Evento) -> str:
    return reverse("bilanci:evento", args=[evento.pk])


def blocca(evento: Evento) -> Evento:
    return Evento.objects.select_for_update().get(pk=evento.pk)


def _solo_segreteria(utente: Any) -> None:
    if not permessi.e_segreteria(utente):
        raise RegolaViolata("Può farlo solo la segreteria.")


def _soggetti_cambiati(evento: Evento, utente: Any) -> None:
    for funzione in SOGGETTI_CAMBIATI:
        funzione(evento, utente)


# --- Capicampo -------------------------------------------------------------------------------


def _chiudi_deleghe(deleghe: Iterable[DelegaEvento], motivo: str, utente: Any) -> None:
    for delega in deleghe:
        delega.chiusa_il, delega.motivo_chiusura = timezone.now(), motivo
        delega.save(update_fields=["chiusa_il", "motivo_chiusura"])
        registra(
            "evento.delega_chiusa",
            delega.capocampo.evento,
            utente=utente,
            delegato=delega.delegato_id,
            motivo=motivo,
        )


@transaction.atomic
def imposta_capicampo(
    evento: Evento, persone: list[Persona], *, utente: Any, togli_altri: bool = True
) -> None:
    """Porta i capicampo a `persone`. A chi non ha un account lo pre-registra (parte l'invito)."""
    _solo_segreteria(utente)
    evento = blocca(evento)
    voluti = {p.capo.pk for p in persone}
    if len(voluti) != len(persone) or len(persone) > 2:
        raise RegolaViolata("I capicampo sono al massimo due, e devono essere persone diverse.")
    attuali = {
        c.capo_id: c
        for c in evento.capicampo.attivi().select_related("evento")  # type: ignore[attr-defined]
    }
    cambiati = False
    for capo_id, capocampo in list(attuali.items()):
        if togli_altri and capo_id not in voluti:
            capocampo.tolto_il = timezone.now()
            capocampo.save(update_fields=["tolto_il"])
            aperte = capocampo.deleghe.filter(chiusa_il__isnull=True).select_related(
                "capocampo__evento"
            )
            _chiudi_deleghe(aperte, DelegaEvento.Motivo.CAPOCAMPO_TOLTO, utente)
            registra("evento.capocampo_tolto", evento, utente=utente, capo=capo_id)
            del attuali[capo_id]
            cambiati = True
    nuovi = [p for p in persone if p.capo.pk not in attuali]
    if len(attuali) + len(nuovi) > 2:
        raise RegolaViolata("L'evento ha già due capicampo: prima va tolto uno dei due.")
    liberi = [posto for posto in (1, 2) if posto not in {c.posto for c in attuali.values()}]
    for persona, posto in zip(nuovi, liberi, strict=False):
        # Un capocampo non può essere anche il delegato dell'altro
        doppie = DelegaEvento.objects.aperte().filter(  # type: ignore[attr-defined]
            capocampo__evento=evento, delegato=persona.capo
        )
        _chiudi_deleghe(
            doppie.select_related("capocampo__evento"), DelegaEvento.Motivo.REVOCATA, utente
        )
        CapoCampo.objects.create(evento=evento, capo=persona.capo, posto=posto)
        registra("evento.capocampo", evento, utente=utente, capo=persona.capo.pk)
        _dai_accesso(evento, persona, utente)
        cambiati = True
    if cambiati:
        _soggetti_cambiati(evento, utente)


def _dai_accesso(evento: Evento, persona: Persona, utente: Any) -> None:
    ha_account = User.objects.filter(capo=persona.capo).exists()
    if not ha_account and not persona.email:
        raise RegolaViolata(f"Indica l'email di {persona.capo.nome_completo}: non ha un account.")
    try:
        accesso = assicura_accesso(persona.capo, persona.email, richiesto_da=utente)
    except EmailGiaUsata:
        raise RegolaViolata(
            f"L'email indicata per {persona.capo.nome_completo} è già dell'account di un altro "
            "capo: indicane un'altra."
        ) from None
    if not accesso.nuovo:  # chi è nuovo riceve l'invito
        avvisa(
            [accesso.utente],
            Avviso(
                "Sei capocampo di un evento",
                f"Puoi seguire il bilancio di «{evento.titolo}» su Timone.",
                pagina(evento),
            ),
        )


# --- Eventi ----------------------------------------------------------------------------------


CAMPI = (
    "titolo",
    "codice_buonacaccia",
    "tipo",
    "dal",
    "al",
    "localita",
    "centro",
    "scadenza_preventivo",
    "scadenza_consuntivo",
)


def aggiorna_campi(evento: Evento, dati: dict[str, Any], *, utente: Any) -> None:
    """Salva i campi cambiati e li annota nello storico. Chi può farlo lo decide chi chiama."""
    cambiati = [c for c, valore in dati.items() if c in CAMPI and getattr(evento, c) != valore]
    if not cambiati:
        return
    for controllo in CONTROLLI_MODIFICA:
        controllo(evento, {c: dati[c] for c in cambiati})
    for campo in cambiati:
        setattr(evento, campo, dati[campo])
    try:
        evento.full_clean(exclude=["creato_da", "unito_a"])
    except ValidationError as errore:
        raise RegolaViolata(" ".join(errore.messages)) from None
    evento.save(update_fields=cambiati)
    registra(
        "evento.modificato",
        evento,
        utente=utente,
        campi={c: str(getattr(evento, c) or "") for c in cambiati},
    )


@transaction.atomic
def salva_evento(
    evento: Evento | None, dati: dict[str, Any], persone: list[Persona], *, utente: Any
) -> Evento:
    """Creazione o correzione a mano della segreteria."""
    _solo_segreteria(utente)
    if evento is None:
        evento = Evento(creato_da=utente, **{c: v for c, v in dati.items() if c in CAMPI})
        try:
            evento.full_clean(exclude=["creato_da"])
        except ValidationError as errore:
            raise RegolaViolata(" ".join(errore.messages)) from None
        evento.save()
        registra("evento.creato", evento, utente=utente)
    else:
        evento = blocca(evento)
        aggiorna_campi(evento, dati, utente=utente)
    imposta_capicampo(evento, persone, utente=utente)
    return evento


def crea_provvisorio(titolo: str, *, utente: Any, **dati: Any) -> Evento:
    """Evento creato da un capo dalla nota spese (D-17): lo convalida o lo unisce la segreteria."""
    with transaction.atomic():
        evento = Evento(titolo=titolo, convalidato=False, creato_da=utente, **dati)
        try:
            evento.full_clean(exclude=["creato_da"])
        except ValidationError as errore:
            raise RegolaViolata(" ".join(errore.messages)) from None
        evento.save()
        registra("evento.creato_da_capo", evento, utente=utente)
        return evento


@transaction.atomic
def convalida(evento: Evento, *, utente: Any) -> None:
    _solo_segreteria(utente)
    evento = blocca(evento)
    if evento.unito_a_id:
        raise RegolaViolata("Questo evento è già stato unito a un altro.")
    if not evento.convalidato:
        evento.convalidato = True
        evento.save(update_fields=["convalidato"])
        registra("evento.convalidato", evento, utente=utente)


@transaction.atomic
def unisci(origine: Evento, destinazione: Evento, *, utente: Any) -> None:
    """Unisce un evento da convalidare a uno già presente: le note spese passano al secondo."""
    _solo_segreteria(utente)
    if origine.pk == destinazione.pk:
        raise RegolaViolata("Scegli un evento diverso da quello da unire.")
    # Sempre nello stesso ordine: due unioni incrociate non si bloccano a vicenda
    righe = {
        e.pk: e
        for e in Evento.objects.select_for_update()
        .filter(pk__in=(origine.pk, destinazione.pk))
        .order_by("pk")
    }
    origine, destinazione = righe[origine.pk], righe[destinazione.pk]
    if origine.unito_a_id or destinazione.unito_a_id:
        raise RegolaViolata("Uno dei due eventi è già stato unito a un altro.")
    if origine.convalidato:
        raise RegolaViolata("Si possono unire solo gli eventi ancora da convalidare.")
    if origine.capicampo.exists():
        raise RegolaViolata("L'evento ha già dei capicampo: non si può unire a un altro.")
    for impedimento in IMPEDIMENTI_UNIONE:
        if messaggio := impedimento(origine):
            raise RegolaViolata(messaggio)
    if origine.codice_buonacaccia:
        codice = origine.codice_buonacaccia
        if destinazione.codice_buonacaccia:
            raise RegolaViolata("I due eventi hanno codici BuonaCaccia diversi.")
        origine.codice_buonacaccia = None
        origine.save(update_fields=["codice_buonacaccia"])
        destinazione.codice_buonacaccia = codice
        destinazione.save(update_fields=["codice_buonacaccia"])
    for sposta in UNIONE:
        sposta(origine, destinazione, utente)
    Evento.objects.filter(unito_a=origine).update(unito_a=destinazione)
    origine.unito_a = destinazione
    origine.save(update_fields=["unito_a"])
    registra("evento.unito", origine, utente=utente, a=destinazione.pk)
    registra("evento.ricevuto", destinazione, utente=utente, da=origine.pk)


# --- Deleghe ---------------------------------------------------------------------------------


def trova_capo(codice: str, cognome: str) -> Capo:
    """Il capo attivo con quel codice socio e quel cognome. Mai suggerimenti a chi sbaglia."""
    capo = (
        Capo.objects.attivi()  # type: ignore[attr-defined]
        .filter(codici__codice=codice.strip(), cognome__iexact=cognome.strip())
        .first()
    )
    if capo is None:
        raise RegolaViolata("Nessun capo censito ha questo codice socio e questo cognome.")
    return capo


@transaction.atomic
def delega(evento: Evento, delegato: Capo, *, utente: Any) -> DelegaEvento:
    evento = blocca(evento)
    capocampo = capocampo_di(utente, evento)
    if capocampo is None:
        raise RegolaViolata("Può delegare solo un capocampo dell'evento.")
    if evento.capicampo.attivi().filter(capo=delegato).exists():  # type: ignore[attr-defined]
        raise RegolaViolata("Questa persona è già capocampo dell'evento.")
    aperta = capocampo.deleghe.filter(chiusa_il__isnull=True).first()
    if aperta and DelegaEvento.objects.attive().filter(pk=aperta.pk).exists():  # type: ignore[attr-defined]
        raise RegolaViolata("Hai già una delega attiva per questo evento: prima revocala.")
    if aperta:
        _chiudi_deleghe([aperta], DelegaEvento.Motivo.SCADUTA, None)
    nuova = DelegaEvento.objects.create(capocampo=capocampo, delegato=delegato)
    if not DelegaEvento.objects.attive().filter(pk=nuova.pk).exists():  # type: ignore[attr-defined]
        raise RegolaViolata("Sono passati più di 90 giorni dalla fine dell'evento: niente deleghe.")
    registra(
        "evento.delega", evento, utente=utente, capocampo=capocampo.capo_id, delegato=delegato.pk
    )
    _accesso_delegato(nuova, delegato.email, utente)
    return nuova


def _accesso_delegato(delega: DelegaEvento, email: str, utente: Any) -> None:
    evento, capo = delega.capocampo.evento, delega.delegato
    accesso = None
    if email or User.objects.filter(capo=capo).exists():
        try:
            accesso = assicura_accesso(capo, email, richiesto_da=utente)
        except EmailGiaUsata:
            accesso = None
    delega.email_da_indicare = accesso is None
    delega.save(update_fields=["email_da_indicare"])
    if accesso is None:
        avvisa(
            segreteria(),
            Avviso(
                "Delega da sistemare",
                f"Per «{evento.titolo}» serve un'altra email per invitare la persona delegata.",
                reverse("eventi:deleghe"),
            ),
        )
    elif not accesso.nuovo:
        avvisa(
            [accesso.utente],
            Avviso(
                "Hai ricevuto una delega",
                f"Puoi seguire il bilancio di «{evento.titolo}» su Timone.",
                pagina(evento),
            ),
        )


@transaction.atomic
def sistema_delega(delega: DelegaEvento, email: str, *, utente: Any) -> None:
    """La segreteria indica l'email con cui invitare il delegato."""
    _solo_segreteria(utente)
    blocca(delega.capocampo.evento)
    delega = DelegaEvento.objects.select_related("capocampo__evento", "delegato").get(pk=delega.pk)
    if delega.chiusa_il or not delega.email_da_indicare:
        raise RegolaViolata("Questa delega non è più da sistemare.")
    email = User.objects.normalize_email(email)
    if (
        User.objects.filter(email__iexact=email)
        .exclude(capo=delega.delegato)
        .exclude(capo__isnull=True, is_superuser=False)
        .exists()
    ):
        raise RegolaViolata("Anche questa email è dell'account di un'altra persona.")
    _accesso_delegato(delega, email, utente)
    registra("evento.delega_sistemata", delega.capocampo.evento, utente=utente)


@transaction.atomic
def revoca_delega(delega: DelegaEvento, *, utente: Any) -> None:
    evento = blocca(delega.capocampo.evento)
    delega = DelegaEvento.objects.select_related("capocampo__evento").get(pk=delega.pk)
    capocampo = capocampo_di(utente, evento)
    if not permessi.e_segreteria(utente) and (
        capocampo is None or capocampo.pk != delega.capocampo_id
    ):
        raise RegolaViolata("La delega può revocarla solo chi l'ha data o la segreteria.")
    if delega.chiusa_il:
        return
    _chiudi_deleghe([delega], DelegaEvento.Motivo.REVOCATA, utente)
    _soggetti_cambiati(evento, utente)


def chiudi_deleghe_scadute() -> None:
    """Lavoro periodico. La delega scaduta non vale già prima: qui la si chiude con lo storico."""
    aperte = DelegaEvento.objects.filter(chiusa_il__isnull=True)
    attive = DelegaEvento.objects.attive()  # type: ignore[attr-defined]
    for pk in list(aperte.exclude(pk__in=attive.values("pk")).values_list("pk", flat=True)):
        with transaction.atomic():
            trovata = DelegaEvento.objects.select_related("capocampo__evento").get(pk=pk)
            evento = blocca(trovata.capocampo.evento)
            ancora = aperte.filter(pk=pk).exclude(pk__in=attive.values("pk"))
            if ancora.exists():
                _chiudi_deleghe([trovata], DelegaEvento.Motivo.SCADUTA, None)
                _soggetti_cambiati(evento, None)
