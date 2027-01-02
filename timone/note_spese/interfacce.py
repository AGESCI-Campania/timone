"""Ciò che il modulo chiede alla piattaforma che lo ospita (D-03).

Il modulo non importa anagrafica, ruoli, centri, eventi né struttura: passa sempre da
`piattaforma()`, la classe indicata in NOTE_SPESE_PIATTAFORMA. Per usarlo altrove si scrive
un'altra classe. Dal nucleo comune (`timone.core`) usa solo importi, anno scout, cifratura e storico.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache
from typing import Any, Protocol

from django.conf import settings
from django.utils.module_loading import import_string


@dataclass(frozen=True)
class Persona:
    """Beneficiario o passeggero. `chiave` è «capo-12» o «esterno-3»."""

    chiave: str
    nome: str
    dettaglio: str = ""


@dataclass(frozen=True)
class Titolare:
    """Chi occupa un posto che autorizza."""

    capo_id: int
    nome: str


@dataclass(frozen=True)
class Collegio:
    """Chi autorizza oggi (D-19). Vuoto se tutti i posti sono vacanti."""

    organo: str  # "IRO" o "RR"
    nome: str
    titolari: tuple[Titolare, ...]


@dataclass(frozen=True)
class Ente:
    nome: str
    codice_fiscale: str
    indirizzo: str
    dichiarazione: str

    @property
    def intestazione_fatture(self) -> str:
        return f"{self.nome}, C.F. {self.codice_fiscale}, {self.indirizzo}"


class Piattaforma(Protocol):
    ente: Ente

    # Permessi
    def e_segreteria(self, utente: Any) -> bool: ...
    def e_amministratore(self, utente: Any) -> bool: ...
    def e_organizzazione(self, utente: Any) -> bool:
        """Incaricati all'Organizzazione: leggono tutte le note inviate e scelgono la regola."""
        ...

    def capo_id(self, utente: Any) -> int | None: ...
    def centri_incaricato(self, utente: Any) -> frozenset[int]: ...

    # Autorizzazione
    def collegio(self) -> Collegio: ...
    def titolare_per(self, utente: Any, collegio: Collegio) -> Titolare | None:
        """Il posto per cui l'utente può firmare: il proprio o quello di chi lo ha delegato."""
        ...

    # Persone
    def persona(self, chiave: str) -> Persona | None: ...
    def cerca_capi(self, testo: str) -> list[Persona]: ...
    def cerca_beneficiari(self, testo: str) -> list[Persona]: ...
    def crea_esterno(self, dati: dict[str, str], utente: Any) -> Persona: ...
    def email_di(self, persona: Persona) -> str: ...
    def codice_fiscale(self, nota: Any) -> str: ...
    def salva_codice_fiscale(self, esterno_id: int, codice: str) -> None:
        """Scritto dalla persona stessa, che lo può indicare solo se manca."""
        ...

    def email_segreteria(self) -> str:
        """L'indirizzo istituzionale scritto nelle impostazioni; può essere vuoto."""
        ...

    def gruppo(self, capo_id: int) -> str: ...
    def incarichi(self, capo_id: int) -> list[str]: ...

    # Eventi e centri di costo
    def eventi(self) -> Any:
        """QuerySet degli eventi che si possono scegliere."""
        ...

    def crea_evento(self, dati: dict[str, Any], utente: Any) -> Any: ...
    def centri(self) -> Any:
        """QuerySet dei centri attivi."""
        ...

    def conto_centro(self, centro_id: int, anno: int) -> Any: ...

    # Avvisi e file
    def avvisa(
        self, utenti: Iterable[Any], titolo: str, testo: str, url: str, modello: str
    ) -> None: ...
    def utente_del_capo(self, capo_id: int) -> Any: ...
    def utenti_collegio(self, collegio: Collegio) -> list[Any]: ...

    def riceve_avvisi_di_segreteria(self, utente: Any) -> bool: ...
    def capi_non_piu_censiti(self) -> Any:
        """Da almeno 24 mesi (A-08), anche se un documento li tiene ancora identificabili."""
        ...

    def utenti_segreteria(self) -> list[Any]: ...
    def utenti_che_autorizzano(self) -> list[Any]:
        """Titolari e loro delegati; gli amministratori se tutti i posti sono vacanti."""
        ...

    def servi_file(self, file: Any, nome: str, tipo: str) -> Any:
        """Risposta HTTP con un file privato: chi chiama ha già controllato i permessi."""
        ...


@cache
def piattaforma() -> Piattaforma:
    return import_string(settings.NOTE_SPESE_PIATTAFORMA)()
