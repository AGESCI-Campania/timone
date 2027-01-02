"""Fixture comuni: persone e ruoli inventati."""

import itertools

import pytest

from timone.accounts.models import Ruolo, User
from timone.anagrafica.models import Capo, Censimento, CodiceSocio
from timone.centri.models import CentroDiCosto
from timone.core import configurazione
from timone.core.anno import anno_scout
from timone.core.models import Configurazione
from timone.organizzazione.models import Gruppo, Zona

_numeri = itertools.count(1)


@pytest.fixture
def crea_capo(db):
    """crea_capo(nome=..., sesso=..., gruppo=..., email=...) -> Capo censito quest'anno."""

    def crea(*, gruppo: Gruppo | None = None, anno: int | None = None, **campi) -> Capo:
        n = next(_numeri)
        dati = {"nome": f"Nome{n}", "cognome": f"Cognome{n}", "sesso": "F"}
        dati["email"] = f"capo{n}@example.org"
        capo = Capo.objects.create(**{**dati, **campi})
        if gruppo is None:
            zona, _ = Zona.objects.get_or_create(nome="ZONA PROVA")
            gruppo, _ = Gruppo.objects.get_or_create(
                ordinale="Z0001", defaults={"nome": "PROVA 1", "zona": zona}
            )
        codice = CodiceSocio.objects.create(codice=str(9_000_000 + n), capo=capo)
        Censimento.objects.create(
            codice=codice,
            anno_scout=anno or anno_scout(),
            gruppo=gruppo,
            stato=Censimento.Stato.RINNOVO,
            consenso_2a=True,
            consenso_2b=True,
            consenso_2c=False,
            consenso_riviste=True,
        )
        capo.codice_valido = codice
        capo.save()
        return capo

    return crea


@pytest.fixture
def crea_utente(crea_capo):
    """crea_utente("SEGRETERIA", "IRO") -> utente collegato a un capo, con quei ruoli attivi."""

    def crea(*tipi: str, capo: Capo | None = None, centro: CentroDiCosto | None = None) -> User:
        capo = capo or crea_capo()
        utente = User.objects.create_user(f"utente{next(_numeri)}@example.org")
        utente.capo = capo
        utente.save()
        for tipo in tipi:
            globale = tipo in ("ADMIN", "SEGRETERIA", "TECNICO")
            Ruolo.objects.create(
                utente=utente,
                tipo=tipo,
                origine="SESTANTE" if globale else "SEGRETERIA",
                centro=centro if tipo == "INCARICATO_CDC" else None,
            )
        return utente

    return crea


@pytest.fixture
def configura(db):
    """configura(gruppi_dominio="example.org", drive_chiave="…") -> come se l'avesse salvato un
    amministratore, senza controlli. I nomi dei segreti si cifrano."""

    def fai(**campi) -> Configurazione:
        riga, _ = Configurazione.objects.get_or_create(pk=1)
        for nome, valore in campi.items():
            if nome in configurazione.SEGRETI:
                configurazione.imposta_segreto(riga, nome, valore)
            else:
                setattr(riga, nome, valore)
        riga.save()
        return riga

    return fai


@pytest.fixture
def entra(client):
    """entra(utente) -> client già autenticato, senza passare da Sestante."""

    def fai(utente: User):
        client.force_login(utente, backend="timone.accounts.backends.SestanteBackend")
        return client

    return fai


@pytest.fixture
def superutente_con_totp(db) -> User:
    from allauth.mfa.totp.internal import auth as totp

    utente = User.objects.create_superuser("emergenza@example.org", "password-di-prova")
    totp.TOTP.activate(utente, totp.generate_totp_secret())
    return utente
