"""OneSignal (D-48): l'unico file che ne conosce indirizzi e formati. Nessuna regola di Timone.

I messaggi di `ErroreOneSignal` li legge l'utente: mai indirizzi, chiavi, URL o risposte. Le
eccezioni di httpx contengono l'URL: si fermano tutte qui.

La documentazione non mostra tutte le risposte: dove manca un esempio la lettura è tollerante, ma se
non si capisce chi è disiscritto ci si ferma, perché sbagliare vorrebbe dire reiscriverlo (D-52).
"""

import csv
import datetime
import gzip
import io
import json
import re
import time
import zlib
from collections.abc import Iterator, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

import httpx
from django.utils.dateparse import parse_datetime

BASE = "https://api.onesignal.com"
TEMPO_MASSIMO = 20
ATTESE = (2, 5, 15)
ATTESE_BREVI = (1,)  # nelle pagine non si può far aspettare
ATTESA_MASSIMA = 60  # oltre, si riprende al giro successivo
LETTURE_OGNI = 1.0  # secondi: una lettura al secondo per app
ATTESA_FILE = 5
TENTATIVI_FILE = 48  # 4 minuti
DIMENSIONE_FILE = 200 * 1024 * 1024
MESSAGGI_PER_PAGINA = 50
SEGMENTI_PER_PAGINA = 300
TIPO_EMAIL = {"11", "email"}
CODICI_DISISCRITTO = {"-2", "-22", "-31"}

NOSTRO, ONESIGNAL = "external_id", "onesignal_id"

_NON_RISPONDE = "OneSignal non risponde o ha ricevuto troppe richieste: Timone riproverà da solo."


class ErroreOneSignal(Exception):
    """Il messaggio è per l'utente. `attesa`: secondi chiesti da OneSignal prima di riprovare."""

    def __init__(self, messaggio: str, attesa: int = 0) -> None:
        super().__init__(messaggio)
        self.attesa = attesa


class EsitoIncerto(ErroreOneSignal):
    """La richiesta può essere arrivata: non si ripete senza aver riletto la situazione."""


class Rifiutato(ErroreOneSignal):
    """OneSignal non accetta proprio questa richiesta (400, 409, 422)."""


class NonTrovato(ErroreOneSignal):
    pass


class FormatoIgnoto(ErroreOneSignal):
    """La risposta è arrivata, ma non è fatta come Timone si aspetta."""

    def __init__(self, messaggio: str = "OneSignal ha dato una risposta che non si legge.") -> None:
        super().__init__(messaggio)


@dataclass(frozen=True)
class Utente:
    """Una riga dell'elenco degli iscritti."""

    onesignal_id: str
    external_id: str
    email: str
    disiscritto: bool
    etichette: dict[str, str] = field(default_factory=dict)
    etichette_leggibili: bool = True


@dataclass(frozen=True)
class SegmentoRemoto:
    id: str
    nome: str
    descrizione: str
    attivo: bool


@dataclass(frozen=True)
class Messaggio:
    id: str
    nome: str
    inviato_il: datetime.datetime
    segmenti: list[str]
    numeri: dict[str, int | None]


@dataclass
class Attivita:
    """Che cosa ha fatto un destinatario. None: il file non lo dice."""

    consegnato: bool | None = None
    aperto: bool | None = None
    cliccato: bool | None = None
    disiscritto: bool | None = None


# --- Lettura tollerante ---------------------------------------------------------


def _colonna(nome: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (nome or "").strip().lower()).strip("_")


def _vero(valore: str) -> bool:
    return valore.strip().lower() not in {"", "0", "f", "false", "no", "none", "null", "nan", "-"}


def _numero(valore: Any) -> int | None:
    if isinstance(valore, bool) or not isinstance(valore, int | float | str):
        return None
    try:
        return max(int(valore), 0)
    except ValueError, OverflowError:
        return None


def _data(valore: Any) -> datetime.datetime | None:
    """Secondi dal 1970 oppure ISO 8601."""
    with suppress(ValueError, OverflowError, OSError, TypeError):
        if isinstance(valore, int | float) or str(valore).isdecimal():
            secondi = float(valore)
            return datetime.datetime.fromtimestamp(secondi, datetime.UTC) if secondi else None
        letta = parse_datetime(str(valore))
        if letta is not None:
            return letta if letta.tzinfo else letta.replace(tzinfo=datetime.UTC)
    return None


_COPPIA = re.compile(r'"((?:[^"\\]|\\.)*)"\s*=>\s*(?:"((?:[^"\\]|\\.)*)"|NULL)')


def leggi_etichette(testo: str) -> dict[str, str] | None:
    """JSON o la forma `"a"=>"b"`: il formato nel file non è documentato. None se non si legge."""
    testo = testo.strip()
    if not testo or testo in ("{}", "null"):
        return {}
    with suppress(ValueError):
        dati = json.loads(testo)
        if isinstance(dati, dict):
            return {str(k): str(v) for k, v in dati.items() if v not in (None, "")}
        return None
    coppie = _COPPIA.findall(testo)
    return {k: v for k, v in coppie if v} if coppie else None


def _righe(contenuto: bytes) -> list[dict[str, str]]:
    """Le righe del CSV, con i nomi delle colonne normalizzati."""
    try:
        testo = contenuto.decode("utf-8-sig")
        lettore = csv.reader(io.StringIO(testo, newline=""), strict=True)
        colonne = [_colonna(c) for c in next(lettore)]
        righe = []
        for valori in lettore:
            if not valori:
                continue
            if len(valori) != len(colonne):
                raise FormatoIgnoto
            righe.append(dict(zip(colonne, valori, strict=True)))
    except UnicodeDecodeError, csv.Error, StopIteration:
        raise FormatoIgnoto from None
    if not righe and not colonne:
        raise FormatoIgnoto
    return [{"": "", **r} for r in righe] or [dict.fromkeys(colonne, "")]


def _disiscritto(riga: dict[str, str]) -> bool:
    """Basta un segnale. Un valore mai visto ferma tutto: non si tira a indovinare."""
    valore = riga["invalid_identifier"].strip().lower()
    if valore not in {"t", "true", "1", "f", "false", "0"}:
        raise FormatoIgnoto(
            "Nell'elenco di OneSignal non si capisce chi è disiscritto: per prudenza Timone si ferma."
        )
    return (
        _vero(valore)
        or _vero(riga.get("unsubscribed_at", ""))
        or riga.get("notification_types", "").strip().removesuffix(".0") in CODICI_DISISCRITTO
    )


def leggi_utenti(contenuto: bytes) -> list[Utente]:
    righe = _righe(contenuto)
    if not {"identifier", "invalid_identifier", ONESIGNAL, NOSTRO} <= righe[0].keys():
        raise FormatoIgnoto("Nell'elenco di OneSignal mancano delle colonne necessarie.")
    utenti = []
    for riga in righe:
        email = riga["identifier"].strip().lower()
        if "@" not in email or riga.get("device_type", "11").strip().lower() not in TIPO_EMAIL:
            continue  # notifiche push e SMS, o elenco vuoto
        etichette = leggi_etichette(riga.get("tags", ""))
        utenti.append(
            Utente(
                riga[ONESIGNAL].strip(),
                riga[NOSTRO].strip(),
                email,
                _disiscritto(riga),
                etichette or {},
                etichette is not None,
            )
        )
    return utenti


_EVENTI = {
    "consegnato": ("delivered", "confirmed_receipt", "received"),
    "aperto": ("opened", "open"),
    "cliccato": ("clicked", "click"),
    "disiscritto": ("unsubscribed", "unsubscribe"),
}
_COLONNE_PERSONA = (NOSTRO, "external_user_id", "externalid")
_COLONNE_EVENTO = ("event", "event_type", "event_kind", "event_name", "kind", "activity")


def leggi_attivita(contenuto: bytes) -> dict[str, Attivita]:
    """Identificativo nostro -> attività. Il formato non è documentato: si accetta sia una riga per
    persona con una colonna per evento, sia una riga per evento."""
    righe = _righe(contenuto)
    colonne = righe[0].keys()
    persona = next((c for c in _COLONNE_PERSONA if c in colonne), None)
    evento = next((c for c in _COLONNE_EVENTO if c in colonne), None)
    presenti = {
        campo: next((c for c in nomi if c in colonne), None) for campo, nomi in _EVENTI.items()
    }
    if persona is None or not (evento or any(presenti.values())):
        raise FormatoIgnoto
    esiti: dict[str, Attivita] = {}
    visti: set[str] = set()
    for riga in righe:
        chi = riga[persona].strip()
        if not chi:
            continue
        esito = esiti.setdefault(chi, Attivita())
        for campo, nomi in _EVENTI.items():
            if evento:
                if _colonna(riga[evento]).rsplit("_", 1)[-1] in nomi:
                    setattr(esito, campo, True)
                    visti.add(campo)
            elif colonna := presenti[campo]:
                setattr(esito, campo, bool(getattr(esito, campo)) or _vero(riga[colonna]))
    # Con una riga per evento, l'assenza vuol dire «no» solo se quel tipo di evento nel file c'è
    for esito in esiti.values() if evento else ():
        for campo in visti:
            setattr(esito, campo, bool(getattr(esito, campo)))
    return esiti


def _messaggio(dati: dict) -> Messaggio | None:
    """None se non è un'email già inviata."""
    per_canale = dati.get("platform_delivery_stats")
    stats = per_canale.get("email") if isinstance(per_canale, dict) else None
    if not isinstance(stats, dict):
        if not dati.get("email_subject"):
            return None
        stats = {}
    quando = (
        _data(dati.get("completed_at"))
        or _data(dati.get("send_after"))
        or _data(dati.get("queued_at"))
    )
    if not dati.get("id") or dati.get("canceled") or quando is None:
        return None
    if not dati.get("completed_at") and dati.get("remaining") != 0:
        return None
    segmenti = dati.get("included_segments")
    return Messaggio(
        str(dati["id"]),
        str(dati.get("name") or dati.get("email_subject") or "Senza nome"),
        quando,
        [str(s) for s in segmenti] if isinstance(segmenti, list) else [],
        {
            "inviati": _numero(stats.get("successful")),
            "consegnati": _numero(stats.get("received")),
            "aperture": _numero(stats.get("unique_opens")),
            "clic": _numero(stats.get("unique_clicks")),
            "disiscritti": _numero(stats.get("unsubscribed")),
            "rimbalzati": _numero(stats.get("bounced")),
        },
    )


class ClientOneSignal:
    """Uno per app e per esecuzione."""

    def __init__(
        self,
        app_id: object,
        chiave: str,
        attese: Sequence[float] = ATTESE,
        trasporto: httpx.BaseTransport | None = None,
    ) -> None:
        self.app_id = str(app_id)
        self.attese = attese
        self._chiave = chiave
        self._trasporto = trasporto
        self._http = httpx.Client(base_url=BASE, timeout=TEMPO_MASSIMO, transport=trasporto)
        self._ultima_lettura = 0.0

    # --- Trasporto ---

    def _chiama(
        self, metodo: str, percorso: str, *, ripetibile: bool = True, **kwargs: Any
    ) -> httpx.Response:
        """Un 429 non è stato eseguito e si ripete sempre. Dopo un errore di rete o un 5xx si ripete
        solo se farlo due volte non cambia nulla; altrimenti `EsitoIncerto`."""
        attese = iter(self.attese)
        while True:
            risposta = None
            with suppress(httpx.HTTPError):
                risposta = self._http.request(
                    metodo, percorso, headers={"Authorization": f"Key {self._chiave}"}, **kwargs
                )
            stato = risposta.status_code if risposta is not None else 0
            if stato and stato != 429 and stato < 500:
                assert risposta is not None
                self._verifica(risposta)
                return risposta
            if stato != 429 and not ripetibile:
                raise EsitoIncerto(_NON_RISPONDE)
            chiesta = self._attesa_chiesta(risposta)
            attesa = next(attese, None)
            if attesa is None or chiesta > ATTESA_MASSIMA:
                raise ErroreOneSignal(_NON_RISPONDE, chiesta)
            time.sleep(max(attesa, chiesta))

    @staticmethod
    def _attesa_chiesta(risposta: httpx.Response | None) -> int:
        valore = risposta.headers.get("Retry-After", "") if risposta is not None else ""
        return min(int(valore), 86400) if valore.isdecimal() and len(valore) < 10 else 0

    @staticmethod
    def _verifica(risposta: httpx.Response) -> None:
        stato = risposta.status_code
        if stato == 401:
            raise ErroreOneSignal("OneSignal non accetta la chiave: la controlla l'amministratore.")
        if stato == 403:
            raise ErroreOneSignal(
                "OneSignal non permette questa operazione: controlla la chiave e il piano."
            )
        if stato == 404:
            raise NonTrovato("Su OneSignal non c'è più.")
        if stato >= 300:
            raise Rifiutato(f"OneSignal ha rifiutato la richiesta (errore {stato}).")

    @staticmethod
    def _dati(risposta: httpx.Response) -> dict:
        with suppress(ValueError):
            dati = risposta.json()
            if isinstance(dati, dict):
                return dati
        raise FormatoIgnoto

    def _leggi(self, percorso: str, **params: Any) -> dict:
        manca = LETTURE_OGNI - (time.monotonic() - self._ultima_lettura)
        if self._ultima_lettura and manca > 0:
            time.sleep(manca)
        risposta = self._chiama("GET", percorso, params=params)
        self._ultima_lettura = time.monotonic()
        return self._dati(risposta)

    def _app(self, *parti: str) -> str:
        return "/".join(["/apps", self.app_id, *(quote(p, safe="") for p in parti)])

    def prova(self) -> None:
        """Solo lettura: la chiave è giusta e apre quest'app."""
        self._leggi(self._app("segments"), offset=0, limit=1)

    # --- Utenti ---

    def crea_utente(self, identificativo: str, email: str, etichette: dict[str, str]) -> None:
        """SOLO per un indirizzo che OneSignal non conosce: è l'unica richiesta che contiene una
        sottoscrizione, e per un indirizzo già noto lo reiscriverebbe (D-52)."""
        self._chiama(
            "POST",
            self._app("users"),
            ripetibile=False,
            json={
                "identity": {NOSTRO: identificativo},
                "properties": {"tags": etichette},
                "subscriptions": [{"type": "Email", "token": email}],
            },
        )

    def assegna_identificativo(self, onesignal_id: str, identificativo: str) -> None:
        """A un utente che c'è già. Non tocca le sue sottoscrizioni."""
        self._chiama(
            "PATCH",
            self._app("users", "by", ONESIGNAL, onesignal_id, "identity"),
            json={"identity": {NOSTRO: identificativo}},
        )

    def cambia_etichette(self, alias: str, valore: str, etichette: dict[str, str]) -> None:
        """Un valore vuoto cancella l'etichetta. Non tocca le sottoscrizioni."""
        self._chiama(
            "PATCH",
            self._app("users", "by", alias, valore),
            json={"properties": {"tags": etichette}},
        )

    def elimina_utente(self, alias: str, valore: str) -> None:
        """Irreversibile. Chi non c'è più va bene lo stesso."""
        with suppress(NonTrovato):
            self._chiama("DELETE", self._app("users", "by", alias, valore))

    # --- File ---

    def _scarica(self, percorso: str, **kwargs: Any) -> bytes:
        """Chiede un file, aspetta che sia pronto e lo tiene solo in memoria."""
        try:
            dati = self._dati(self._chiama("POST", percorso, ripetibile=False, **kwargs))
        except Rifiutato:
            raise ErroreOneSignal(
                "OneSignal sta già preparando un altro file: Timone riproverà."
            ) from None
        url = str(dati.get("csv_file_url") or "")
        if not url.startswith("https://"):
            raise FormatoIgnoto
        # Un altro client: la chiave non va al server dei file
        with httpx.Client(
            timeout=TEMPO_MASSIMO, transport=self._trasporto, follow_redirects=True
        ) as http:
            for _ in range(TENTATIVI_FILE):
                risposta = None
                with suppress(httpx.HTTPError):
                    risposta = http.get(url)
                if risposta is not None and risposta.status_code == 200:
                    return self._espandi(risposta.content)
                time.sleep(ATTESA_FILE)
        raise ErroreOneSignal("OneSignal non ha preparato il file in tempo: Timone riproverà.")

    @staticmethod
    def _espandi(contenuto: bytes) -> bytes:
        """Un file troncato non passa: mancherebbero dei disiscritti."""
        if contenuto[:2] != b"\x1f\x8b":
            return contenuto
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(contenuto)) as file:
                testo = file.read(DIMENSIONE_FILE + 1)
        except OSError, EOFError, zlib.error:
            raise FormatoIgnoto from None
        if len(testo) > DIMENSIONE_FILE:
            raise ErroreOneSignal("Il file di OneSignal è troppo grande.")
        return testo

    def utenti(self) -> list[Utente]:
        """Tutti gli indirizzi dell'app, compresi i disiscritti."""
        return leggi_utenti(
            self._scarica(
                "/players/csv_export",
                params={"app_id": self.app_id},
                json={"extra_fields": [NOSTRO, ONESIGNAL, "unsubscribed_at", "notification_types"]},
            )
        )

    def attivita(self, messaggio_id: str) -> dict[str, Attivita]:
        percorso = f"/notifications/{quote(messaggio_id, safe='')}/export_events"
        return leggi_attivita(self._scarica(percorso, params={"app_id": self.app_id}))

    # --- Segmenti ---

    def segmenti(self) -> list[SegmentoRemoto]:
        trovati: list[SegmentoRemoto] = []
        while True:
            dati = self._leggi(
                self._app("segments"), offset=len(trovati), limit=SEGMENTI_PER_PAGINA
            )
            pagina = dati.get("segments")
            if not isinstance(pagina, list):
                raise FormatoIgnoto
            trovati += [
                SegmentoRemoto(
                    str(s.get("id", "")),
                    str(s.get("name", "")),
                    str(s.get("description") or ""),
                    s.get("is_active") is not False,
                )
                for s in pagina
            ]
            if len(pagina) < SEGMENTI_PER_PAGINA:
                return trovati

    def crea_segmento(self, nome: str, descrizione: str, filtri: list[dict]) -> str:
        corpo = {"name": nome, "description": descrizione, "filters": filtri}
        dati = self._dati(self._chiama("POST", self._app("segments"), ripetibile=False, json=corpo))
        if not dati.get("id"):
            raise EsitoIncerto(_NON_RISPONDE)
        return str(dati["id"])

    def modifica_segmento(self, id_: str, nome: str, filtri: list[dict]) -> None:
        self._chiama("PATCH", self._app("segments", id_), json={"name": nome, "filters": filtri})

    def elimina_segmento(self, id_: str) -> None:
        with suppress(NonTrovato):
            self._chiama("DELETE", self._app("segments", id_))

    # --- Messaggi ---

    def messaggi(self, dal: datetime.datetime) -> Iterator[Messaggio]:
        """Le email inviate, dalla più recente."""
        offset = 0
        while True:
            dati = self._leggi(
                "/notifications", app_id=self.app_id, limit=MESSAGGI_PER_PAGINA, offset=offset
            )
            pagina = dati.get("notifications")
            if not isinstance(pagina, list):
                raise FormatoIgnoto
            for voce in pagina:
                # L'ordine è quello di creazione: un invio programmato può essere più recente
                creato = _data(voce.get("queued_at"))
                if creato is not None and creato < dal:
                    return
                messaggio = _messaggio(voce)
                if messaggio is not None and messaggio.inviato_il >= dal:
                    yield messaggio
            if len(pagina) < MESSAGGI_PER_PAGINA:
                return
            offset += len(pagina)
