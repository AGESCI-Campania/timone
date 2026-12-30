"""Saldo, voci delle due versioni, fondo gestione, IBAN."""

import pytest

from timone.bilanci import calcolo, ganci, services, transizioni
from timone.bilanci.iban import normalizza
from timone.bilanci.models import Bilancio, FondoGestione, RigaPrimaNota
from timone.bilanci.voci import Causale, entrate
from timone.core.anno import anno_scout
from timone.eventi import services as eventi
from timone.eventi.models import TipoEvento
from timone.eventi.services import RegolaViolata

from .conftest import IBAN, OGGI

P, C = "PREVENTIVO", "CONSUNTIVO"


def quadro(evento, fase=C):
    return calcolo.quadro(Bilancio.objects.get(evento=evento, fase=fase))


def test_voci_del_modello():
    def causali(variante):
        return sorted({d.causale for d in entrate(variante, C)})

    assert causali("METODO") == ["A1", "A2", "A3", "A4", "A5"]
    assert causali("FOCA") == ["A1", "A2", "A3", "A4", "A5", "A6"]
    assert [c.value for c in Causale] == [
        [
            "B11",
            "B12",
            "B13",
            "B21",
            "B22",
            "B23",
            "B24",
            "B25",
            "B26",
            "B27",
            "B28",
            "B31",
            "B32",
            "B33",
        ][i]
        for i in range(14)
    ]


@pytest.mark.parametrize(
    ("costo", "quantita", "atteso"), [(333, "1.5", 500), (1, "0.5", 1), (1, "0.49", 0)]
)
def test_importo_della_riga_al_centesimo(crea_evento, costo, quantita, atteso):
    riga = RigaPrimaNota.objects.create(
        bilancio=crea_evento().bilanci.first(),
        descrizione="x",
        costo_unitario_cent=costo,
        quantita=quantita,
        causale="B11",
    )
    assert riga.importo_cent == atteso


def test_saldo_e_cassa_e_banca(al_consuntivo, riga, quota):
    evento, utente = al_consuntivo()
    quota(evento, C, utente, numero=20, euro=15, conto="B")
    altre = {"ALTRE_1": {"descrizione": "Dono", "cassa_cent": 1000, "banca_cent": 550}}
    services.salva_entrate(evento, C, altre, utente=utente)
    riga(evento, C, utente, 100, "B23", "C", quantita=2)
    riga(evento, C, utente, 15.5, "B11", "B")
    q = quadro(evento)
    assert (q.entrate_cassa, q.entrate_banca) == (1000, 30550)
    assert (q.uscite_cassa, q.uscite_banca) == (20000, 1550)
    assert q.saldo == 31550 - 21550 == 10000
    assert q.partecipanti == 20
    # Righe separate: il preventivo non cambia
    assert quadro(evento, P).saldo == 0


def test_a_preventivo_solo_cassa(crea_evento, capocampo, riga, quota):
    utente = capocampo()
    evento = crea_evento(utente)
    transizioni.indica_compilatore(evento, P, utente.capo, utente=utente)
    riga(evento, P, utente, conto="B")
    quota(evento, P, utente, conto="B")
    q = quadro(evento, P)
    assert q.uscite_banca == q.entrate_banca == 0


def test_fondo_proposto_del_tipo_giusto(crea_evento, capocampo, segreteria):
    """Nel foglio 8 del modello CFM E/G legge il valore di CFM L/C: qui no."""
    utente = capocampo()
    evento = crea_evento(utente, tipo="cfm-eg")
    tipi = {t.codice: t.pk for t in TipoEvento.objects.all()}
    importi = {tipi["cfm-lc"]: 100, tipi["cfm-eg"]: 200, tipi["cfm-rs"]: 300}
    services.salva_fondi(anno_scout(OGGI), importi, utente=segreteria)
    assert quadro(evento, P).saldo == quadro(evento, C).saldo == 200
    # Con l'invio diventa un dato del bilancio
    transizioni.indica_compilatore(evento, P, utente.capo, utente=utente)
    transizioni.invia(evento, P, utente=utente)
    FondoGestione.objects.update(importo_cent=999)
    assert quadro(evento, P).saldo == 200
    with pytest.raises(RegolaViolata):
        services.salva_fondi(2027, importi, utente=utente)


def test_senza_tabella_il_fondo_e_zero(crea_evento):
    assert quadro(crea_evento(), P).saldo == 0


def test_voce_non_prevista_rifiutata(crea_evento, capocampo, quota):
    utente = capocampo()
    evento = crea_evento(utente, tipo="cfa")
    transizioni.indica_compilatore(evento, P, utente.capo, utente=utente)
    with pytest.raises(RegolaViolata, match="ricarica"):
        quota(evento, P, utente, voce="BUONACACCIA")


def test_dopo_l_invio_la_versione_non_cambia(al_consuntivo, segreteria):
    evento, _ = al_consuntivo()
    altra = TipoEvento.objects.get(codice="cfa")
    with pytest.raises(RegolaViolata, match="riaprirlo"):
        eventi.salva_evento(evento, {"tipo": altra}, [], utente=segreteria)
    evento.tipo.variante = "FOCA"
    evento.tipo.save()
    assert quadro(evento, P).variante == quadro(evento, C).variante == "METODO"


def test_note_liquidate_dal_punto_di_aggancio(crea_evento, monkeypatch):
    evento = crea_evento()
    monkeypatch.setattr(ganci, "NOTE_LIQUIDATE", [])
    assert ganci.note_liquidate(evento) is None
    monkeypatch.setattr(ganci, "NOTE_LIQUIDATE", [lambda e: 1234])
    assert ganci.note_liquidate(evento) == 1234


def test_non_si_unisce_un_evento_con_il_bilancio_iniziato(crea_evento, segreteria, capocampo):
    provvisorio = eventi.crea_provvisorio("Campetto", utente=capocampo())
    provvisorio.bilanci.first().entrate.create(voce="CAMPO")
    with pytest.raises(RegolaViolata, match="già iniziato"):
        eventi.unisci(provvisorio, crea_evento(), utente=segreteria)


def test_iban():
    assert normalizza(" it60 x054 2811 1010 0000 0123 456") == IBAN
    for sbagliato in (IBAN[:-1] + "7", IBAN[:-1], "ciao", ""):
        with pytest.raises(ValueError) as errore:
            normalizza(sbagliato)
        assert not sbagliato or sbagliato not in str(errore.value)
