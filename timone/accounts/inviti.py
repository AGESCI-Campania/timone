"""Dare l'accesso a un capo (D-65): contratto usato da eventi e deleghe.

`assicura_accesso` e `invita_delegato` pre-registrano l'utente; dopo la conferma della transazione
Timone chiede a Sestante un invito (contratto SSO § 10) e manda il link. Un errore non annulla
niente e non si ritenta da soli: la segreteria lo vede e può rimandare l'invito.

Il token del servizio e quello dell'invito non finiscono mai nei log.
"""

import contextlib
import logging
import re
import secrets
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

import httpx
from allauth.socialaccount.models import SocialAccount
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from timone.anagrafica.models import Capo
from timone.core import configurazione, posta
from timone.core.notifiche import Avviso, avvisa
from timone.core.storico import registra

from .models import InvitoSestante, RichiestaAccesso, Ruolo, User
from .permessi import chi_agisce, e_amministratore, ruoli_da_proteggere

log = logging.getLogger("timone.inviti")

PROVIDER = "sestante"
PIATTAFORMA = "timone"
FLUSSO = "sestante-iscrizione-invito"
DURATA = timedelta(days=7)
MARGINE = timedelta(days=1)  # sotto questo margine si manda un invito nuovo, non lo stesso link
RIPETIZIONE = timedelta(minutes=2)  # doppio clic
Stato = InvitoSestante.Stato
Motivo = InvitoSestante.Motivo


class EmailGiaUsata(Exception):
    """L'email è di un account che non si può collegare: la segreteria deve indicarne un'altra."""


class ErroreSestante(Exception):
    """Sestante non raggiungibile o richiesta rifiutata. Il messaggio si può mostrare."""


@dataclass(frozen=True)
class Accesso:
    utente: User
    nuovo: bool  # True = appena pre-registrato: serve l'invito


def segreteria() -> list[User]:
    """Chi riceve gli avvisi della segreteria; se non c'è nessuno, gli amministratori."""
    for tipo in (Ruolo.Tipo.SEGRETERIA, Ruolo.Tipo.ADMIN):
        pk = Ruolo.objects.attivi().filter(tipo=tipo).values("utente")
        if utenti := list(User.objects.filter(pk__in=pk, is_active=True).select_related("capo")):
            return utenti
    return []


def mai_entrato(utente: User) -> bool:
    """Nessun accesso con Sestante: l'invito può servire."""
    return not SocialAccount.objects.filter(user=utente, provider=PROVIDER).exists()


# --- Contratto per gli altri moduli -------------------------------------------------------


@transaction.atomic
def assicura_accesso(
    capo: Capo, email: str, *, richiesto_da: Any, motivo: str = Motivo.ACCESSO
) -> Accesso:
    """L'account del capo; se non c'è lo pre-registra con quell'email. Un account che c'è non cambia."""
    esistente = User.objects.filter(capo=capo).first()
    if esistente:
        return Accesso(esistente, nuovo=False)
    email = User.objects.normalize_email(email)
    utente = User.objects.select_for_update().filter(email__iexact=email).first()
    if utente and (utente.capo_id or utente.is_superuser):
        raise EmailGiaUsata
    # Il proprio collegamento lo cambia un'altra persona, quello di un amministratore solo un pari
    if utente and (
        utente.pk in chi_agisce(richiesto_da)
        or (Ruolo.Tipo.ADMIN in ruoli_da_proteggere(utente) and not e_amministratore(richiesto_da))
    ):
        raise EmailGiaUsata
    if utente is None:
        utente = User.objects.create_user(email)
    utente.capo = capo
    utente.first_name, utente.last_name = capo.nome[:150], capo.cognome[:150]
    utente.save()
    registra("accesso.preregistrato", utente, utente=richiesto_da, capo=capo.pk)
    if mai_entrato(utente):
        _prepara(utente, richiesto_da, motivo)
    return Accesso(utente, nuovo=True)


@transaction.atomic
def invita_delegato(
    capo: Capo, richiesto_da: Any, *, motivo: str = Motivo.ACCESSO
) -> Accesso | None:
    """Accesso per un delegato con l'email di BuonaStrada, senza approvazione (D-42).

    None = l'email manca o è di un altro account: la segreteria trova la richiesta in coda e
    sistema l'indirizzo; la delega va rifatta (o vale) quando il capo ha un account.
    """
    esistente = User.objects.filter(capo=capo).first()
    if esistente:
        return Accesso(esistente, nuovo=False)
    try:
        if not capo.email:
            raise EmailGiaUsata
        return assicura_accesso(capo, capo.email, richiesto_da=richiesto_da, motivo=motivo)
    except EmailGiaUsata:
        _, nuova = RichiestaAccesso.objects.get_or_create(
            tipo=RichiestaAccesso.Tipo.DELEGA,
            stato=RichiestaAccesso.Stato.APERTA,
            capo=capo,
            defaults={
                "codice_socio": capo.codice_socio,
                "email_dichiarata": capo.email,
                "email_accesso": capo.email,
                "richiesto_da": richiesto_da if richiesto_da.is_authenticated else None,
            },
        )
        if nuova:
            avvisa(
                segreteria(),
                Avviso(
                    "Email da sistemare per una delega",
                    "Un capo delegato non può essere invitato: la sua email manca o è già usata.",
                    url=reverse("accounts:richieste"),
                ),
            )
        return None


# --- Vita dell'invito ---------------------------------------------------------------------


def _prepara(utente: User, richiesto_da: Any, motivo: str) -> None:
    invito, _ = InvitoSestante.objects.update_or_create(
        utente=utente,
        defaults={
            "stato": Stato.DA_INVIARE,
            "motivo": motivo,
            "richiesto_da": richiesto_da,
            "errore": "",
        },
    )
    transaction.on_commit(lambda: _spedisci(invito.pk))


def _spedisci(pk: int) -> None:
    """Dopo la conferma della transazione. Non solleva: l'esito resta sull'invito."""
    # Un solo processo prende in carico l'invito
    if not InvitoSestante.objects.filter(pk=pk, stato=Stato.DA_INVIARE).update(
        stato=Stato.IN_CORSO
    ):
        return
    invito = InvitoSestante.objects.select_related("utente__capo", "richiesto_da").get(pk=pk)
    if not configurazione.segreto("inviti_token"):
        _concludi(invito, Stato.SENZA_TOKEN, "Gli inviti su Sestante non sono configurati.")
        return
    try:
        vecchio = invito.token
        if not (vecchio and invito.scade_il and invito.scade_il - timezone.now() > MARGINE):
            invito.token, invito.scade_il = _crea_su_sestante(invito)
            # Subito: se poi l'email non parte, l'invito resta revocabile
            invito.save(update_fields=["token", "scade_il"])
            if vecchio:
                _elimina_su_sestante(vecchio)
        # Revocato mentre Sestante rispondeva
        invito.refresh_from_db(fields=["stato"])
        if invito.stato != Stato.IN_CORSO:
            _elimina_su_sestante(invito.token)
            InvitoSestante.objects.filter(pk=pk).update(token="", scade_il=None)
            return
        _manda_email(invito)
    except ErroreSestante as errore:
        _concludi(invito, Stato.ERRORE, str(errore))
    except Exception as errore:  # posta: niente testo dell'errore, può contenere indirizzi
        log.error("Invito %s: email non inviata (%s)", invito.pk, type(errore).__name__)
        _concludi(invito, Stato.ERRORE, "L'email con il link non è partita.")
    else:
        _concludi(invito, Stato.INVIATO, "")


def _concludi(invito: InvitoSestante, stato: str, errore: str) -> None:
    campi: dict[str, Any] = {"stato": stato, "errore": errore}
    if stato == Stato.INVIATO:
        campi["inviato_il"] = timezone.now()
    aggiornato = InvitoSestante.objects.filter(pk=invito.pk, stato=Stato.IN_CORSO).update(**campi)
    if aggiornato and stato != Stato.INVIATO:
        avvisa(
            segreteria(),
            Avviso(
                "Un invito non è partito",
                f"L'invito per {invito.utente.nome_visibile} non è partito. {errore}",
                url=reverse("accounts:utente", args=[invito.utente_id]),
                modello="invito_non_partito",
                valori={"persona": invito.utente.nome_visibile, "motivo": errore},
            ),
        )


@transaction.atomic
def rimanda(utente: User, *, richiesto_da: Any) -> None:
    """Chiesto a mano: lo stesso link se vale ancora almeno un giorno, altrimenti un invito nuovo."""
    User.objects.select_for_update().get(pk=utente.pk)
    if not mai_entrato(utente):
        raise ValidationError("Questa persona è già entrata con Sestante: non serve un invito.")
    if utente.is_superuser or not utente.is_active or utente.capo_id is None:
        raise ValidationError("Questo account non si può invitare.")
    invito = InvitoSestante.objects.filter(utente=utente).first()
    if (
        invito
        and invito.stato == Stato.INVIATO
        and invito.inviato_il
        and timezone.now() - invito.inviato_il < RIPETIZIONE
    ):
        raise ValidationError("L'invito è appena partito: aspetta un paio di minuti.")
    registra("invito.rimandato", utente, utente=richiesto_da)
    _prepara(utente, richiesto_da, invito.motivo if invito else Motivo.ACCESSO)


@transaction.atomic
def revoca(utente: User, *, revocato_da: Any) -> None:
    """Il link smette di valere. Nessun effetto se l'invito non c'è o è già stato usato."""
    invito = InvitoSestante.objects.select_for_update().filter(utente=utente).first()
    if invito is None or invito.stato in (Stato.REVOCATO, Stato.USATO):
        return
    token, scade_il = invito.token, invito.scade_il
    invito.stato, invito.token, invito.scade_il, invito.errore = Stato.REVOCATO, "", None, ""
    invito.save()
    registra("invito.revocato", utente, utente=revocato_da)
    if token and scade_il and scade_il > timezone.now():
        transaction.on_commit(lambda: _elimina_su_sestante(token))


def revoca_se_per_ruolo(utente: User, *, revocato_da: Any) -> None:
    """Tolto l'ultimo ruolo prima dell'iscrizione: l'invito nato per quel ruolo non serve più."""
    invito = InvitoSestante.objects.filter(utente=utente, motivo=Motivo.RUOLO).first()
    if invito and mai_entrato(utente) and not utente.ruoli.anche_sospesi().exists():
        revoca(utente, revocato_da=revocato_da)


def segna_usato(utente: User) -> None:
    InvitoSestante.objects.filter(utente=utente).exclude(stato=Stato.USATO).update(
        stato=Stato.USATO, token="", errore=""
    )


# --- Sestante -----------------------------------------------------------------------------


def _url_sestante() -> str:
    """Sempre l'indirizzo pubblico, ricavato dall'issuer."""
    parti = urlsplit(settings.SOCIAL_SESTANTE_SERVER_URL)
    return f"{parti.scheme}://{parti.netloc}"


def _client() -> httpx.Client:
    return httpx.Client(
        base_url=f"{_url_sestante()}/api/v3/",
        headers={
            "Authorization": f"Bearer {configurazione.segreto('inviti_token')}",
            "Accept": "application/json",
        },
        timeout=10,
    )


def _senza_segreti(testo: str, *segreti: str) -> str:
    for segreto in (configurazione.segreto("inviti_token"), *segreti):
        if segreto:
            testo = testo.replace(segreto, "[…]")
    # Una parola per volta: con «@» nell'espressione un testo lungo richiederebbe troppo tempo
    testo = re.sub(r"[\w.+@-]+", lambda p: "[email]" if "@" in p[0] else p[0], testo)
    return re.sub(r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}", "[id]", testo)


def _chiama(azione: str, metodo: str, percorso: str, *segreti: str, **opzioni: Any) -> Any:
    """`azione` è ciò che finisce nel log al posto dell'URL, che può contenere l'invito."""
    try:
        with _client() as client:
            risposta = client.request(metodo, percorso, **opzioni)
        if risposta.is_success:
            return risposta.json() if risposta.content else None
    except (httpx.HTTPError, ValueError) as errore:
        log.warning("Sestante, %s: %s", azione, type(errore).__name__)
        raise ErroreSestante("Sestante non è raggiungibile.") from None
    log.warning(
        "Sestante, %s: HTTP %s %s",
        azione,
        risposta.status_code,
        _senza_segreti(risposta.text, *segreti)[:500],
    )
    raise ErroreSestante(f"Sestante ha risposto con l'errore {risposta.status_code}.")


def _crea_su_sestante(invito: InvitoSestante) -> tuple[str, Any]:
    flusso = _chiama("lettura del flusso", "GET", f"flows/instances/{FLUSSO}/")
    scadenza = timezone.now() + DURATA
    utente, richiesto_da = invito.utente, invito.richiesto_da
    dati: dict[str, Any] = {"email": utente.email, "username": utente.email}
    if nome := utente.get_full_name():
        dati["name"] = nome
    dati["attributes.invito"] = {
        "piattaforma": PIATTAFORMA,
        "richiesto_da": richiesto_da.email if richiesto_da else "",
    }
    creato = _chiama(
        "creazione dell'invito",
        "POST",
        "stages/invitation/invitations/",
        json={
            "name": f"{PIATTAFORMA}-{secrets.token_hex(8)}",
            "flow": (flusso or {}).get("pk"),
            "single_use": False,
            "expires": scadenza.isoformat(),
            "fixed_data": dati,
        },
    )
    token = str((creato or {}).get("pk") or "")
    if not re.fullmatch(r"[0-9a-fA-F-]{16,64}", token):
        log.warning("Sestante, creazione dell'invito: risposta senza identificativo")
        raise ErroreSestante("Sestante ha dato una risposta inattesa.")
    return token, scadenza


def _elimina_su_sestante(token: str) -> None:
    """Se non riesce resta nel log: l'invito vale solo per Timone e scade da sé."""
    if not configurazione.segreto("inviti_token"):
        return
    with contextlib.suppress(ErroreSestante):
        _chiama("revoca dell'invito", "DELETE", f"stages/invitation/invitations/{token}/", token)


def _manda_email(invito: InvitoSestante) -> None:
    utente, richiesto_da = invito.utente, invito.richiesto_da
    assert invito.scade_il is not None
    posta.invia(
        "invito_accesso",
        utente.email,
        {
            "nome": utente.first_name or utente.email,
            "richiesto_da": richiesto_da.nome_visibile
            if richiesto_da
            else "La segreteria regionale",
            "link_invito": f"{_url_sestante()}/if/flow/{FLUSSO}/?itoken={invito.token}",
            "scadenza": f"{timezone.localtime(invito.scade_il):%d/%m/%Y alle %H:%M}",
            "pagina_accesso": posta.indirizzo_completo(reverse("account_login")),
        },
    )
