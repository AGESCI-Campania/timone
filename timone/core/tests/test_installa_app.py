"""Suggerimento di installare l'app (issue 22)."""

from django.urls import reverse

AREA = 'id="installa-app" hidden'
NASCONDI = "accounts:nascondi_installazione"


def test_il_suggerimento_parte_nascosto_e_si_puo_chiudere(crea_utente, entra):
    html = entra(crea_utente()).get(reverse("home")).content.decode()
    assert AREA in html and reverse(NASCONDI) in html
    assert "Aggiungi alla schermata Home" in html and "Installa Timone" in html


def test_chi_lo_chiude_non_lo_vede_piu_ma_lo_ritrova_nel_profilo(crea_utente, entra):
    utente = crea_utente()
    client = entra(utente)
    assert client.post(reverse(NASCONDI)).url == reverse("home")
    utente.refresh_from_db()
    assert utente.suggerimento_app_nascosto
    assert "installa-app" not in client.get(reverse("home")).content.decode()
    profilo = client.get(reverse("accounts:profilo")).content.decode()
    assert AREA in profilo and reverse(NASCONDI) not in profilo


def test_si_chiude_solo_con_post_e_solo_per_se(crea_utente, entra):
    altro = crea_utente()
    assert entra(crea_utente()).get(reverse(NASCONDI)).status_code == 405
    entra(crea_utente()).post(reverse(NASCONDI))
    altro.refresh_from_db()
    assert not altro.suggerimento_app_nascosto


def test_senza_accesso_niente_suggerimento(client, db):
    assert "installa-app" not in client.get(reverse("home")).content.decode()
    assert reverse("account_login") in client.post(reverse(NASCONDI)).url
