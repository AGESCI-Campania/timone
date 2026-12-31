import time

from timone.accounts.inviti import _senza_segreti


def test_toglie_email_identificativi_e_segreti(settings):
    settings.SESTANTE_INVITI_TOKEN = "gettone-inventato"
    testo = (
        '{"email":"anna.rossi+prova@example.org","token":"gettone-inventato",'
        '"id":"3f2b8c1e-0000-4000-8000-123456789abc","motivo":"già usata","codice":"segreto-uno"}'
    )
    assert _senza_segreti(testo, "segreto-uno") == (
        '{"email":"[email]","token":"[…]","id":"[id]","motivo":"già usata","codice":"[…]"}'
    )


def test_testo_lungo_senza_rallentare():
    inizio = time.monotonic()
    assert _senza_segreti("a" * 200_000) == "a" * 200_000
    assert time.monotonic() - inizio < 2
