"""«Impostazioni» in una sola pagina a sezioni (issue 18)."""

import re

import pytest
from django.urls import reverse

from timone.core import impostazioni, informativa
from timone.core.models import Impostazioni, Storico
from timone.note_spese.models import Impostazioni as ImpostazioniNote

URL = "/impostazioni/"


def sezioni(risposta):
    """{codice: (aperta, contenuto)}"""
    html = risposta.content.decode()
    trovate = re.findall(r'<details id="([^"]+)"( open)?>(.*?)</details>', html, re.S)
    return {codice: (bool(aperta), corpo) for codice, aperta, corpo in trovate}


def test_ognuno_vede_le_sue_sezioni(crea_utente, entra):
    segreteria = sezioni(entra(crea_utente("SEGRETERIA")).get(URL))
    assert set(segreteria) == {
        "generale",
        "collegamenti",
        "testi-delle-email",
        "informativa-sulla-privacy",
        "conservazione-dei-dati",
    }
    # Vede se i servizi sono configurati, ma li configura solo un amministratore
    assert "Notifiche push" in segreteria["collegamenti"][1]
    assert reverse("core:collegamenti") not in segreteria["collegamenti"][1]
    amministratore = sezioni(entra(crea_utente("ADMIN")).get(URL))
    assert set(amministratore) == set(segreteria) | {
        "email",
        "newsletter",
        "note-spese",
        "aggiornamenti",
    }
    for codice in ("email", "collegamenti", "newsletter", "aggiornamenti"):
        assert "Apri<span" in amministratore[codice][1]
    assert not any(aperta for aperta, _ in amministratore.values())


def test_si_salva_una_sezione_alla_volta(crea_utente, entra):
    client = entra(crea_utente("ADMIN"))
    dati = {"sezione": "generale", "email_segreteria": "segreteria@example.org"}
    risposta = client.post(URL, dati)
    assert risposta.url == f"{URL}?apri=generale#generale"
    assert Impostazioni.corrente().email_segreteria == "segreteria@example.org"
    assert Storico.objects.filter(azione="impostazioni.modificate").count() == 1
    prima = ImpostazioniNote.correnti().riepilogo_giorni
    aperte = sezioni(client.get(risposta.url))
    assert [c for c, (aperta, _) in aperte.items() if aperta] == ["generale"]

    client.post(URL, {"sezione": "note-spese", "giorni": ["2"], "ora": "18"})
    assert prima != ImpostazioniNote.correnti().riepilogo_giorni == [2]
    assert Impostazioni.corrente().email_segreteria == "segreteria@example.org"
    assert "Riepilogo: mercoledì dalle 18" in sezioni(client.get(URL))["note-spese"][1]


def test_con_un_errore_la_sezione_resta_aperta(crea_utente, entra):
    risposta = entra(crea_utente("ADMIN")).post(
        URL, {"sezione": "generale", "email_segreteria": "non-valida"}
    )
    aperta, corpo = sezioni(risposta)["generale"]
    assert risposta.status_code == 200 and aperta and "non-valida" in corpo
    assert Impostazioni.corrente().email_segreteria == ""


@pytest.mark.parametrize(
    ("ruolo", "sezione"),
    [("SEGRETERIA", "note-spese"), ("ADMIN", "email"), ("ADMIN", "inventata")],
)
def test_sezioni_che_non_si_possono_salvare(crea_utente, entra, ruolo, sezione):
    client = entra(crea_utente(ruolo))
    assert client.post(URL, {"sezione": sezione, "ora": "3"}).status_code == 404


def test_gli_stati(crea_utente, entra, configura):
    client = entra(crea_utente("ADMIN"))
    corpo = {c: testo for c, (_, testo) in sezioni(client.get(URL)).items()}
    assert "Non configurata" in corpo["email"]
    assert "Da pubblicare" in corpo["informativa-sulla-privacy"]
    assert "Nessuna app collegata" in corpo["newsletter"]
    assert "Originali" in corpo["testi-delle-email"]
    configura(email_modo="SMTP", smtp_server="smtp.example.org", smtp_mittente="t@example.org")
    informativa.salva_bozza("Testo", crea_utente("ADMIN"))
    corpo = {c: testo for c, (_, testo) in sezioni(client.get(URL)).items()}
    assert "Server SMTP" in corpo["email"]
    configura(email_modo="MAILPIT")
    assert "Mailpit: le email non escono" in sezioni(client.get(URL))["email"][1]


def test_ogni_codice_e_unico():
    codici = [p.codice for p in impostazioni._PANNELLI.values()]
    assert len(codici) == len(set(codici)) >= 9
