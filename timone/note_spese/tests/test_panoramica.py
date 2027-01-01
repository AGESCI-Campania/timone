"""I numeri in cima alle pagine: contano solo ciò che chi guarda può vedere."""

import pytest
from django.urls import reverse


def url(nome):
    return reverse(f"note_spese:{nome}")


def numeri(client):
    risposta = client.get(url("panoramica"))
    assert risposta.status_code == 200
    assert risposta.content.decode().count("<h1") == 1
    return {n["etichetta"]: (n["valore"], n["url"], n["tono"]) for n in risposta.context["numeri"]}


def test_un_capo_conta_solo_le_proprie(crea_nota, capo, crea_utente, entra, porta):
    crea_nota(capo)
    altro = crea_utente()
    crea_nota(altro)
    porta(crea_nota(altro), altro, "INVIATA")

    trovati = numeri(entra(capo))

    assert trovati == {
        "Tua nota in bozza": (1, url("elenco") + "?stato=BOZZA", ""),
        "Tue note che aspettano una risposta": (0, "", ""),
        "Tuoi anticipi ancora aperti": (0, url("anticipi") + "?stato=EROGATO", ""),
    }


def test_chi_lavora_le_note_vede_quelle_in_attesa(
    crea_nota, crea_anticipo, capo, segreteria, entra, porta, nomina
):
    porta(crea_nota(capo), capo, "INVIATA")
    porta(crea_nota(capo), capo, "APPROVATA")  # aspetta chi autorizza, non la segreteria
    crea_anticipo(capo)
    nomina("IRO", "F")

    trovati = numeri(entra(segreteria))

    assert trovati["Nota spese da lavorare"] == (1, url("lavoro"), "")
    assert trovati["Anticipo da lavorare"] == (1, url("lavoro"), "")


def test_chi_autorizza_conta_le_approvate(crea_nota, capo, entra, porta, nomina):
    iro = nomina("IRO", "F")
    porta(crea_nota(capo), capo, "INVIATA")
    porta(crea_nota(capo), capo, "APPROVATA")

    trovati = numeri(entra(iro))

    assert trovati["Nota spese da lavorare"][0] == 1
    # L'elenco mostra anche le note altrui: il numero sulle proprie non vi porta
    assert trovati["Tue note in bozza"] == (0, "", "")


def test_un_capo_non_ha_i_numeri_di_chi_lavora(capo, entra):
    assert not any("da lavorare" in etichetta for etichetta in numeri(entra(capo)))


@pytest.mark.parametrize(
    ("pagina", "testo"),
    [
        ("panoramica", "Non hai ancora note spese."),
        ("elenco", "Non c&#x27;è ancora nessuna nota spese."),
        ("anticipi", "Non c&#x27;è ancora nessun anticipo."),
    ],
)
def test_elenchi_vuoti(capo, entra, pagina, testo):
    corpo = entra(capo).get(url(pagina)).content.decode()
    assert "timone-vuoto" in corpo and corpo.count("<h1") == 1
    assert testo in corpo or testo.replace("&#x27;", "'") in corpo


def test_elenco_vuoto_per_i_filtri(capo, entra):
    corpo = entra(capo).get(url("elenco"), {"cerca": "niente"}).content.decode()
    assert "Nessuna nota trovata." in corpo and "Mostra tutte" in corpo
