"""Ciclo di vita della nota (D-18) e autorizzazione (D-19)."""

import datetime

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from timone.accounts.models import Ruolo
from timone.anagrafica.models import Incarico
from timone.core import storico
from timone.note_spese import compilazione, transizioni
from timone.note_spese.models import AnnoNote, Impostazioni, NotaSpese, Stato

from .conftest import categoria, file


def _doppia():
    Impostazioni.objects.update_or_create(pk=1, defaults={"regola": "DOPPIA"})


def _incarichi(utente):
    return Incarico.objects.filter(capo=utente.capo)


# --- Invio e numerazione


def test_invio_assegna_numero_e_anno(crea_nota, capo, anno_corrente):
    nota = transizioni.invia(crea_nota(capo), capo, dichiarazione=True)
    assert (nota.stato, nota.numero) == (Stato.INVIATA, f"{anno_corrente}/0001")
    assert nota.anno_spesa == anno_corrente
    assert transizioni.invia(crea_nota(capo), capo, dichiarazione=True).numero.endswith("/0002")


def test_invio_fallito_non_consuma_il_numero(crea_nota, capo):
    vuota = crea_nota(capo, importo=None)
    with pytest.raises(ValidationError):
        transizioni.invia(vuota, capo, dichiarazione=True)
    assert transizioni.invia(crea_nota(capo), capo, dichiarazione=True).numero.endswith("/0001")


def test_che_cosa_serve_per_inviare(crea_nota, capo, crea_utente):
    nota = crea_nota(capo)
    with pytest.raises(ValidationError, match="dichiarazione"):
        transizioni.invia(nota, capo, dichiarazione=False)
    with pytest.raises(PermissionDenied):
        transizioni.invia(nota, crea_utente(), dichiarazione=True)
    compilazione.salva_spesa(
        nota, capo, categoria=categoria("parcheggio"), data=timezone.localdate(), importo=1
    )
    with pytest.raises(ValidationError, match="giustificativo"):
        transizioni.invia(nota, capo, dichiarazione=True)
    senza_iban = crea_nota(capo)
    NotaSpese.objects.filter(pk=senza_iban.pk).update(iban_cifrato="")
    with pytest.raises(ValidationError, match="IBAN"):
        transizioni.invia(senza_iban, capo, dichiarazione=True)


def test_dopo_l_invio_non_si_modifica(crea_nota, capo, porta):
    nota = porta(crea_nota(capo), capo, "INVIATA")
    with pytest.raises(ValidationError):
        compilazione.elimina_riga(nota.righe.get(), capo)
    with pytest.raises(ValidationError):
        compilazione.imposta_iban(nota, capo, "DE89370400440532013000", "X")


def test_stato_protetto(crea_nota, capo):
    nota = crea_nota(capo)
    with pytest.raises(AttributeError):
        nota.stato = Stato.LIQUIDATA


# --- Verifica


def test_giro_completo_e_doppio_clic(crea_nota, capo, porta, nomina, segreteria):
    iro = nomina("IRO", "F")
    nota = porta(crea_nota(capo), capo, "LIQUIDATA", iro)
    assert nota.stato == Stato.LIQUIDATA and nota.anno_pagamento == nota.anno_spesa
    for ripeti in (
        lambda: transizioni.invia(nota, capo, dichiarazione=True),
        lambda: transizioni.annulla(nota, capo),
        lambda: transizioni.prendi_in_carico(nota, segreteria),
        lambda: transizioni.approva(nota, segreteria),
        lambda: transizioni.autorizza(nota, iro),
        lambda: transizioni.rimanda(nota, iro, "x"),
        lambda: transizioni.liquida(nota, segreteria, data=nota.pagata_il, riferimento="x"),
    ):
        with pytest.raises(ValidationError):
            ripeti()
    azioni = [v.azione for v in storico.di(nota)]
    for azione in ("inviata", "in_verifica", "approvata", "firma", "liquidata"):
        assert azioni.count(f"nota.{azione}") == 1


def test_integrazione_serve_un_file_nuovo(crea_nota, capo, porta, segreteria):
    nota = porta(crea_nota(capo), capo, "IN_VERIFICA")
    riga = nota.righe.get()
    nota = transizioni.chiedi_integrazione(nota, segreteria, riga, "Non si legge")
    with pytest.raises(ValidationError):
        transizioni.integra(nota, capo)
    compilazione.carica(nota, capo, file(), [riga])
    assert transizioni.integra(nota, capo).stato == Stato.IN_VERIFICA


def test_correzione_conserva_il_primo_importo(crea_nota, capo, porta, segreteria):
    nota = porta(crea_nota(capo), capo, "IN_VERIFICA")
    with pytest.raises(ValidationError):
        transizioni.correggi_importo(nota.righe.get(), segreteria, 1, " ")
    for importo in (30_00, 20_00):
        riga = transizioni.correggi_importo(nota.righe.get(), segreteria, importo, "Fuori quota")
    assert (riga.importo_originale, riga.importo) == (40_00, 20_00)
    assert (nota.totale_richiesto, nota.totale) == (40_00, 20_00)
    nota = transizioni.chiedi_conferma(nota, segreteria, riga, "Ridotto")
    assert transizioni.conferma(nota, capo).stato == Stato.IN_VERIFICA


def test_correzione_dei_km_ricalcola_il_viaggio(crea_nota, capo, porta, segreteria, viaggio):
    nota = crea_nota(capo)
    andata = viaggio(nota, capo, "Napoli", "Roma")
    ritorno = viaggio(nota, capo, "Roma", "Napoli")
    porta(nota, capo, "IN_VERIFICA")
    andata = transizioni.correggi_km(andata, segreteria, 140, "Percorso più lungo")
    ritorno.refresh_from_db()
    assert (andata.importo, andata.importo_originale) == (35_00, 30_00)  # 140 km a 0,25
    assert (ritorno.importo, ritorno.importo_originale) == (25_00, 30_00)


def test_senza_importo_si_invia_ma_non_si_approva(crea_nota, capo, porta, segreteria, viaggio, km):
    km["Napoli"] = None
    nota = crea_nota(capo)
    riga = viaggio(nota, capo, "Napoli", "Roma")
    nota = porta(nota, capo, "IN_VERIFICA")
    with pytest.raises(ValidationError):
        transizioni.approva(nota, segreteria)
    riga = transizioni.correggi_km(riga, segreteria, 10, "Dalla mappa")
    assert (riga.importo, riga.corretta) == (3_00, False)
    assert transizioni.approva(nota, segreteria).stato == Stato.APPROVATA


def test_approvare_richiede_centro_e_totale(crea_nota, capo, porta, segreteria, centro):
    nota = porta(crea_nota(capo), capo, "IN_VERIFICA")
    NotaSpese.objects.filter(pk=nota.pk).update(centro=None)
    with pytest.raises(ValidationError, match="centro"):
        transizioni.approva(nota, segreteria)
    transizioni.imposta_centro(nota, segreteria, centro)
    transizioni.correggi_importo(nota.righe.get(), segreteria, 0, "Non riconosciuta")
    with pytest.raises(ValidationError, match="zero"):
        transizioni.approva(nota, segreteria)


def test_annullare_solo_prima_della_presa_in_carico(crea_nota, capo, porta):
    assert transizioni.annulla(porta(crea_nota(capo), capo, "INVIATA"), capo).stato == "ANNULLATA"
    with pytest.raises(ValidationError):
        transizioni.annulla(porta(crea_nota(capo), capo, "IN_VERIFICA"), capo)


def test_respinta_e_definitiva(crea_nota, capo, porta, segreteria):
    nota = transizioni.respingi(porta(crea_nota(capo), capo, "IN_VERIFICA"), segreteria, "Doppia")
    with pytest.raises(ValidationError):
        transizioni.approva(nota, segreteria)


@pytest.mark.parametrize("ruolo", [None, "IRO", "RR", "REDATTORE"])
def test_solo_la_segreteria_verifica(ruolo, crea_nota, capo, porta, crea_utente):
    altro = crea_utente(*([ruolo] if ruolo else []))
    nota = porta(crea_nota(capo), capo, "IN_VERIFICA")
    for azione in (
        lambda: transizioni.approva(nota, altro),
        lambda: transizioni.respingi(nota, altro, "x"),
        lambda: transizioni.correggi_importo(nota.righe.get(), altro, 1, "x"),
        lambda: transizioni.liquida(nota, altro, data=timezone.localdate(), riferimento="x"),
        lambda: transizioni.chiudi_anno(2020, altro, bozze_viste=0),
    ):
        with pytest.raises(PermissionDenied):
            azione()


def test_pagamento_data_e_riferimento(crea_nota, capo, porta, nomina, segreteria):
    nota = porta(crea_nota(capo), capo, "AUTORIZZATA", nomina("IRO", "F"))
    oggi, giorno = timezone.localdate(), datetime.timedelta(days=1)
    for data, riferimento in ((oggi + giorno, "x"), (oggi - giorno, "x"), (oggi, " ")):
        with pytest.raises(ValidationError):
            transizioni.liquida(nota, segreteria, data=data, riferimento=riferimento)


def test_aggancio_dopo_la_liquidazione(crea_nota, capo, porta, nomina, monkeypatch):
    viste = []
    monkeypatch.setattr(transizioni, "DOPO_LIQUIDAZIONE", [lambda n: viste.append(n.stato)])
    porta(crea_nota(capo), capo, "LIQUIDATA", nomina("IRO", "F"))
    assert viste == [Stato.LIQUIDATA]


# --- Autorizzazione


def test_singola_basta_uno(crea_nota, capo, porta, nomina):
    nomina("IRO", "F")
    nota = porta(crea_nota(capo), capo, "AUTORIZZATA", nomina("IRO", "M"))
    assert nota.stato == Stato.AUTORIZZATA


def test_doppia_servono_entrambi(crea_nota, capo, porta, nomina):
    _doppia()
    lei, lui = nomina("IRO", "F"), nomina("IRO", "M")
    nota = porta(crea_nota(capo), capo, "AUTORIZZATA", lei)
    assert nota.stato == Stato.APPROVATA
    with pytest.raises(ValidationError):
        transizioni.autorizza(nota, lei)
    assert transizioni.autorizza(nota, lui).stato == Stato.AUTORIZZATA


def test_doppia_con_un_posto_vacante_basta_l_altro(crea_nota, capo, porta, nomina):
    _doppia()
    assert porta(crea_nota(capo), capo, "AUTORIZZATA", nomina("IRO", "F")).stato == "AUTORIZZATA"


def test_doppia_se_l_altro_posto_si_libera_si_ripete_il_comando(crea_nota, capo, porta, nomina):
    _doppia()
    lei, lui = nomina("IRO", "F"), nomina("IRO", "M")
    nota = porta(crea_nota(capo), capo, "AUTORIZZATA", lei)
    ieri = timezone.localdate() - datetime.timedelta(days=1)
    _incarichi(lui).update(al=ieri)
    assert transizioni.autorizza(nota, lei).stato == Stato.AUTORIZZATA


def test_posti_vacanti_passano_ai_responsabili_regionali(crea_nota, capo, porta, nomina):
    _doppia()
    lei, lui = nomina("RR", "F"), nomina("RR", "M")
    nota = porta(crea_nota(capo), capo, "AUTORIZZATA", lei)
    assert nota.stato == Stato.APPROVATA
    assert transizioni.autorizza(nota, lui).stato == Stato.AUTORIZZATA


def test_con_un_incaricato_i_responsabili_non_autorizzano(crea_nota, capo, porta, nomina):
    nomina("IRO", "F")
    rr = nomina("RR", "F")
    nota = porta(crea_nota(capo), capo, "APPROVATA")
    with pytest.raises(PermissionDenied):
        transizioni.autorizza(nota, rr)


def test_nessuno_in_carica_resta_l_amministratore(crea_nota, capo, porta, crea_utente, segreteria):
    nota = porta(crea_nota(capo), capo, "APPROVATA")
    with pytest.raises(PermissionDenied):
        transizioni.autorizza(nota, segreteria)
    nota = transizioni.autorizza(nota, crea_utente("ADMIN"))
    assert nota.stato == Stato.AUTORIZZATA
    assert "amministratore" in nota.autorizzazioni.get().nome


def test_il_delegato_firma_per_chi_lo_ha_delegato(crea_nota, capo, porta, nomina, crea_utente):
    _doppia()
    lei, lui, delegato = nomina("IRO", "F"), nomina("IRO", "M"), crea_utente()
    Ruolo.objects.create(
        utente=delegato,
        tipo="IRO",
        origine="DELEGA",
        delegato_da=lei.ruoli.get(tipo="IRO"),
        al=timezone.localdate(),
    )
    nota = porta(crea_nota(capo), capo, "AUTORIZZATA", delegato)
    firma = nota.autorizzazioni.get()
    assert firma.titolare == lei.capo and "delega" in firma.nome
    with pytest.raises(ValidationError):
        transizioni.autorizza(nota, lei)  # il suo posto ha già firmato
    assert transizioni.autorizza(nota, lui).stato == Stato.AUTORIZZATA


def test_rimanda_annulla_le_firme_date(crea_nota, capo, porta, nomina, segreteria):
    _doppia()
    lei, lui = nomina("IRO", "F"), nomina("IRO", "M")
    nota = porta(crea_nota(capo), capo, "AUTORIZZATA", lei)
    with pytest.raises(ValidationError):
        transizioni.rimanda(nota, lui, "")
    nota = transizioni.rimanda(nota, lui, "Importo da rivedere")
    assert nota.stato == Stato.IN_VERIFICA
    nota = transizioni.approva(nota, segreteria)
    assert transizioni.autorizza(nota, lui).stato == Stato.APPROVATA  # serve di nuovo lei
    assert transizioni.autorizza(nota, lei).stato == Stato.AUTORIZZATA


@pytest.mark.parametrize(
    ("ruolo", "puo"), [("IRO", True), ("ADMIN", True), ("SEGRETERIA", False), ("RR", False)]
)
def test_chi_cambia_la_regola(ruolo, puo, crea_utente):
    utente = crea_utente(ruolo)
    if puo:
        transizioni.cambia_impostazioni(utente, regola="DOPPIA", originali=False)
        assert Impostazioni.correnti().regola == "DOPPIA"
    else:
        with pytest.raises(PermissionDenied):
            transizioni.cambia_impostazioni(utente, regola="DOPPIA", originali=False)


# --- Chiusura dell'anno


def test_chiusura_dell_anno(crea_nota, capo, segreteria, porta, e_il):
    e_il(2027, 9, 20)
    vecchia, inviata = crea_nota(capo), crea_nota(capo)
    inviata = porta(inviata, capo, "INVIATA")
    with pytest.raises(ValidationError):
        transizioni.chiudi_anno(2027, segreteria, bozze_viste=1)  # l'anno è in corso
    e_il(2027, 10, 5)
    nuova = crea_nota(capo)
    assert transizioni.anni_da_chiudere() == [2027]
    assert transizioni.bozze_che_decadono(2027) == [vecchia]
    with pytest.raises(ValidationError):
        transizioni.chiudi_anno(2027, segreteria, bozze_viste=0)
    assert transizioni.chiudi_anno(2027, segreteria, bozze_viste=1) == 1
    stati = {n.pk: n.stato for n in NotaSpese.objects.all()}
    assert stati == {
        vecchia.pk: Stato.DECADUTA,
        inviata.pk: Stato.INVIATA,
        nuova.pk: Stato.BOZZA,
    }
    with pytest.raises(ValidationError):
        transizioni.chiudi_anno(2027, segreteria, bozze_viste=0)
    tardiva = crea_nota(capo, giorno=datetime.date(2027, 9, 1))
    with pytest.raises(ValidationError, match="chiuso"):
        transizioni.invia(tardiva, capo, dichiarazione=True)
    assert AnnoNote.objects.get(anno=2027).bozze_decadute == 1


def test_il_numero_segue_l_anno_della_spesa(crea_nota, capo, e_il):
    e_il(2027, 10, 5)
    nota = crea_nota(capo, giorno=datetime.date(2027, 9, 30))
    assert transizioni.invia(nota, capo, dichiarazione=True).numero == "2027/0001"
