"""Import dell'anagrafica: anteprima, conferma, annullamento, file."""

import datetime

import pytest
from django.core.files.storage import default_storage
from django.utils import timezone

from timone.anagrafica import importazione as imp
from timone.anagrafica.models import (
    Capo,
    Censimento,
    CodiceSocio,
    ImportAnagrafica,
    PossibileDoppione,
    TipoIncarico,
)
from timone.core import storico
from timone.organizzazione import services
from timone.organizzazione.models import Gruppo, Zona

from .csv_finto import adulto, csv, ragazzo


@pytest.fixture(autouse=True)
def oggi(monkeypatch):
    """L'anno scout corrente è il 2027, qualunque giorno girino i test."""
    monkeypatch.setattr(imp, "anno_scout", lambda: 2027)


@pytest.fixture
def importa(crea_utente, django_capture_on_commit_callbacks):
    utente = crea_utente("SEGRETERIA")
    # La persona della segreteria non deve entrare nei conti
    utente.capo.attivo = False
    utente.capo.save()

    def fai(*persone, **opzioni) -> ImportAnagrafica:
        nuovo = imp.carica(csv(*persone, **opzioni), utente)
        piano = imp.piano_di(nuovo)
        with django_capture_on_commit_callbacks(execute=True):
            return imp.conferma(nuovo.pk, piano.impronta, utente)

    fai.utente = utente  # type: ignore[attr-defined]
    return fai


def anteprima(importa, *persone, **opzioni):
    nuovo = imp.carica(csv(*persone, **opzioni), importa.utente)
    return nuovo, imp.piano_di(nuovo)


def capo(n):
    return Capo.objects.get(codici__codice=str(1000 + n))


def test_primo_import(importa):
    fatto = importa(adulto(1), adulto(2, CODICE_STATUS_SOCIO="P", SESSO="M"))
    assert fatto.riepilogo["nuovi"] == 2 and fatto.stato == "CONFERMATO"
    uno = capo(1)
    assert uno.attivo and uno.codice_socio == "1001" and uno.email == "persona1@example.org"
    assert uno.censimento.gruppo.nome == "AVELLINO 1" and uno.censimento.consenso_2c is False
    assert Gruppo.objects.get(ordinale="E0001").zona.nome == "ZONA HIRPINIA"
    assert capo(2).censimento.stato == "P" and capo(2).attivo
    assert storico.di(fatto).filter(azione="import.confermato").exists()


def test_l_anteprima_non_scrive_niente(importa):
    _, piano = anteprima(importa, adulto(1))
    assert len(piano.nuovi) == 1 and piano.zone_nuove == (("+ZONA HIRPINIA", "ZONA HIRPINIA"),)
    assert [g.ordinale for g in piano.gruppi_nuovi] == ["E0001"]
    assert not CodiceSocio.objects.filter(codice="1001").exists()
    assert not Zona.objects.filter(nome="ZONA HIRPINIA").exists()


def test_import_ripetuto_senza_effetti(importa):
    persone = (adulto(1), adulto(2))
    importa(*persone)
    prima = list(Capo.objects.order_by("pk").values("pk", "nome", "attivo", "codice_valido"))
    censimenti = list(Censimento.objects.order_by("pk").values())
    voci = storico.di(capo(1)).count()
    fatto = importa(*persone)
    assert not any(
        fatto.riepilogo[c]
        for c in ("nuovi", "aggiornati", "disattivati", "riattivati", "censimenti_nuovi")
    )
    assert prima == list(
        Capo.objects.order_by("pk").values("pk", "nome", "attivo", "codice_valido")
    )
    assert censimenti == list(Censimento.objects.order_by("pk").values())
    assert storico.di(capo(1)).count() == voci


def test_dati_cambiati_con_storico_senza_valori(importa):
    importa(adulto(1))
    fatto = importa(adulto(1, EMAIL="nuova@example.org", CONSENSO_2B="NO"))
    assert fatto.riepilogo["aggiornati"] == fatto.riepilogo["censimenti_cambiati"] == 1
    assert capo(1).email == "nuova@example.org" and capo(1).censimento.consenso_2b is False
    voce = storico.di(capo(1)).get(azione="capo.aggiornato")
    assert "email" in voce.descrizione and "nuova@example.org" not in voce.descrizione


def test_chi_manca_diventa_non_attivo_solo_nelle_zone_del_file(importa):
    altra = {"ZONA": "ZONA NAPOLI", "ORDINALE": "N0001", "GRUPPO": "NAPOLI 1"}
    importa(adulto(1), adulto(2), adulto(3, **altra))
    _, piano = anteprima(importa, adulto(1))
    assert [p.codice for p in piano.disattivati] == ["1002"]
    assert piano.zone_coperte == ("ZONA HIRPINIA",) and piano.gruppi_assenti == ()
    imp.conferma(ImportAnagrafica.objects.get(stato="ANTEPRIMA").pk, piano.impronta, None)
    assert [capo(n).attivo for n in (1, 2, 3)] == [True, False, True]
    assert storico.di(capo(2)).filter(azione="capo.disattivato").exists()
    # Se ricompare torna attivo
    fatto = importa(adulto(1), adulto(2))
    assert fatto.riepilogo["riattivati"] == 1 and capo(2).attivo


def test_gruppo_intero_assente_e_incarico_in_corso_si_vedono(importa):
    importa(adulto(1), adulto(2, ORDINALE="E0002", GRUPPO="AVELLINO 2"))
    tipo = TipoIncarico.objects.create(codice="x", nome="X", posti="LIBERO")
    capo(2).incarichi.create(tipo=tipo, dal=datetime.date(2020, 1, 1))
    _, piano = anteprima(importa, adulto(1))
    assert piano.gruppi_assenti == ("AVELLINO 2",) and piano.disattivati[0].con_incarico


def test_riga_esclusa_non_disattiva(importa):
    importa(adulto(1), adulto(2))
    fatto = importa(adulto(1), adulto(2, SESSO="?"))
    assert fatto.riepilogo["disattivati"] == 0 and fatto.riepilogo["righe_escluse"] == 1
    assert capo(2).attivo


def test_righe_senza_codice_bloccano_le_disattivazioni(importa):
    importa(adulto(1), adulto(2))
    _, piano = anteprima(importa, adulto(1), extra=('="rotta"',))
    assert piano.disattivati == () and "restano attivi" in piano.avvisi[0]


def test_import_di_un_anno_passato_non_degrada(importa):
    importa(adulto(1, GRUPPO="NOME NUOVO"), adulto(2))
    importa(adulto(1, GRUPPO="NOME NUOVO"))  # il 2 non è più censito
    vecchi = [
        adulto(n, ANNO_SCOUT="2026", EMAIL=f"vecchia{n}@example.org", GRUPPO="NOME VECCHIO")
        for n in (1, 2, 3)
    ]
    _, piano = anteprima(importa, *vecchi)
    assert piano.zone_superate == ("ZONA HIRPINIA",) and piano.disattivati == ()
    imp.conferma(ImportAnagrafica.objects.get(stato="ANTEPRIMA").pk, piano.impronta, None)
    assert capo(1).email == "persona1@example.org" and capo(1).attivo
    assert capo(1).censimento.anno_scout == 2027
    assert Censimento.objects.filter(codice__codice="1001").count() == 2
    assert not capo(2).attivo
    assert not capo(3).attivo  # censito solo in passato
    assert Gruppo.objects.get(ordinale="E0001").nome == "NOME NUOVO"


def test_zone_con_anni_diversi(importa):
    """Una zona già passata al 2027 non impedisce di aggiornare un'altra ferma al 2026."""
    napoli = {"ZONA": "ZONA NAPOLI", "ORDINALE": "N0001", "GRUPPO": "NAPOLI 1"}
    importa(adulto(1, ANNO_SCOUT="2026", **napoli), adulto(2, ANNO_SCOUT="2026", **napoli))
    importa(adulto(3))
    importa(adulto(1, ANNO_SCOUT="2026", EMAIL="ok@example.org", **napoli))
    assert capo(1).email == "ok@example.org" and not capo(2).attivo and capo(3).attivo


def test_nome_equivalente_della_zona(importa):
    zona = Zona.objects.create(nome="Hirpinia")
    nuovo, piano = anteprima(importa, adulto(1))
    assert piano.zone_nuove  # mai per somiglianza
    services.aggiungi_alias(zona, "zona  hirpinia", importa.utente)
    # La decisione presa sull'anteprima di prima non vale più
    with pytest.raises(imp.PianoCambiato):
        imp.conferma(nuovo.pk, piano.impronta, importa.utente)
    assert not CodiceSocio.objects.filter(codice="1001").exists()
    piano = imp.piano_di(nuovo)
    assert not piano.zone_nuove
    imp.conferma(nuovo.pk, piano.impronta, importa.utente)
    assert capo(1).censimento.gruppo.zona == zona


def test_gruppo_che_cambia_nome_e_zona(importa):
    importa(adulto(1))
    _, piano = anteprima(importa, adulto(1, GRUPPO="AVELLINO UNO", ZONA="ZONA SAMNIUM"))
    (cambiato,) = piano.gruppi_cambiati
    assert (cambiato.nome_prima, cambiato.nome_dopo) == ("AVELLINO 1", "AVELLINO UNO")
    assert (cambiato.zona_prima, cambiato.zona_dopo) == ("ZONA HIRPINIA", "ZONA SAMNIUM")
    imp.conferma(ImportAnagrafica.objects.get(stato="ANTEPRIMA").pk, piano.impronta, None)
    gruppo = Gruppo.objects.get(ordinale="E0001")
    assert (gruppo.nome, gruppo.zona.nome) == ("AVELLINO UNO", "ZONA SAMNIUM")


def test_comitati(importa):
    importa(
        adulto(1, GRUPPO="COM REG CAMPANIA", ORDINALE="R1", ZONA=""),
        adulto(2, GRUPPO="COM ZONA BENEVENTO", ORDINALE="Z1", ZONA="ZONA SAMNIUM"),
    )
    regionale, di_zona = Gruppo.objects.get(ordinale="R1"), Gruppo.objects.get(ordinale="Z1")
    assert (regionale.tipo, regionale.zona) == ("COMITATO_REGIONALE", None)
    assert (di_zona.tipo, di_zona.zona.nome) == ("COMITATO_ZONA", "ZONA SAMNIUM")
    # Chi è nel Comitato regionale si disattiva solo se il file lo comprende
    importa(adulto(2, GRUPPO="COM ZONA BENEVENTO", ORDINALE="Z1", ZONA="ZONA SAMNIUM"))
    assert capo(1).attivo


def test_un_solo_import_alla_volta(importa):
    primo, _ = anteprima(importa, adulto(1))
    with pytest.raises(imp.ImportNonPossibile, match="già un import"):
        imp.carica(csv(adulto(2)), importa.utente)
    imp.annulla(primo.pk, importa.utente)
    assert imp.carica(csv(adulto(2)), importa.utente)


def test_conferma_o_annullamento_una_volta_sola(importa):
    fatto = importa(adulto(1))
    for azione in (lambda: imp.conferma(fatto.pk, "", None), lambda: imp.annulla(fatto.pk)):
        with pytest.raises(imp.ImportNonPossibile, match="già stato"):
            azione()


def test_un_errore_annulla_tutto(importa, monkeypatch):
    nuovo, piano = anteprima(importa, adulto(1))

    def rotto():
        raise RuntimeError

    monkeypatch.setattr(imp, "cerca_doppioni", rotto)
    with pytest.raises(RuntimeError):
        imp.conferma(nuovo.pk, piano.impronta, importa.utente)
    nuovo.refresh_from_db()
    assert nuovo.stato == "ANTEPRIMA" and not CodiceSocio.objects.filter(codice="1001").exists()


@pytest.mark.parametrize("come", ["conferma", "annulla"])
def test_file_con_ragazzi_eliminato_subito(importa, django_capture_on_commit_callbacks, come):
    nuovo, piano = anteprima(importa, adulto(1), ragazzo(2), ragazzo(3))
    percorso = nuovo.file.name
    assert piano.ragazzi == 2 and default_storage.exists(percorso)
    with django_capture_on_commit_callbacks(execute=True):
        if come == "conferma":
            imp.conferma(nuovo.pk, piano.impronta, importa.utente)
        else:
            imp.annulla(nuovo.pk, importa.utente)
    nuovo.refresh_from_db()
    assert not default_storage.exists(percorso) and not nuovo.file and nuovo.righe_ragazzi == 2
    assert not Capo.objects.filter(cognome="Minorenni").exists()


def test_file_eliminato_dopo_30_giorni(importa):
    fatto = importa(adulto(1))
    percorso = fatto.file.name
    imp.elimina_file_scaduti()
    assert default_storage.exists(percorso)
    ImportAnagrafica.objects.update(caricato_il=timezone.now() - datetime.timedelta(days=31))
    imp.elimina_file_scaduti()
    fatto.refresh_from_db()
    assert not default_storage.exists(percorso) and fatto.stato == "CONFERMATO"


def test_anteprima_dimenticata(importa):
    nuovo, _ = anteprima(importa, adulto(1), ragazzo(2))
    imp.elimina_file_scaduti()
    assert default_storage.exists(nuovo.file.name)
    ImportAnagrafica.objects.update(caricato_il=timezone.now() - datetime.timedelta(hours=25))
    imp.elimina_file_scaduti()
    percorso = nuovo.file.name
    nuovo.refresh_from_db()
    assert nuovo.stato == "ANNULLATO" and not default_storage.exists(percorso)


def test_anteprima_dimenticata_senza_ragazzi_resta_trenta_giorni(importa):
    nuovo, _ = anteprima(importa, adulto(1))
    for giorni, resta in ((29, True), (31, False)):
        ImportAnagrafica.objects.update(
            caricato_il=timezone.now() - datetime.timedelta(days=giorni)
        )
        imp.elimina_file_scaduti()
        assert ImportAnagrafica.objects.filter(stato="ANTEPRIMA").exists() is resta


def test_lo_scheduler_ritenta_i_file_con_ragazzi(importa):
    nuovo, _ = anteprima(importa, adulto(1), ragazzo(2))
    imp.annulla(nuovo.pk)  # senza le funzioni dopo il commit, come se il processo fosse caduto
    imp.elimina_file_scaduti()
    assert not default_storage.exists(nuovo.file.name)


def test_dopo_import(importa, monkeypatch, caplog):
    esiti = []

    def rotta(esito):
        raise RuntimeError("anna@example.org")

    monkeypatch.setattr(imp, "DOPO_IMPORT", [rotta, esiti.append])
    importa(adulto(1), adulto(2))
    importa(adulto(1))
    assert esiti[0].capi_presenti == {capo(1).pk, capo(2).pk} and esiti[0].anno == 2027
    assert esiti[1].capi_disattivati == {capo(2).pk}
    assert "rotta" in caplog.text and "anna@example.org" not in caplog.text


def test_doppioni_cercati_alla_conferma(importa):
    fatto = importa(
        adulto(1),
        adulto(2, CODICE_FISCALE="AAAAAB80C45F839X"),  # lo stesso del numero 1
        adulto(3, NOME="Eva", COGNOME="D'Orta"),
        adulto(4, NOME="EVA", COGNOME="D'ORTA"),
    )
    assert fatto.riepilogo["doppioni"] == 2
    assert sorted(PossibileDoppione.objects.values_list("stesso_codice_fiscale", flat=True)) == [
        False,
        True,
    ]
    assert importa(adulto(1), adulto(2), adulto(3), adulto(4)).riepilogo["doppioni"] == 0


def test_persona_con_due_codici(importa):
    """Vale il codice con l'anno più alto; l'altro resta collegato e non crea una persona nuova."""
    importa(adulto(1, ANNO_SCOUT="2026"))
    persona = capo(1)
    CodiceSocio.objects.create(codice="1002", capo=persona)
    importa(adulto(2, EMAIL="due@example.org"))
    persona.refresh_from_db()
    assert persona.codice_socio == "1002" and persona.email == "due@example.org" and persona.attivo
    # A parità di anno resta quello scelto
    importa(adulto(1, EMAIL="uno@example.org"), adulto(2, EMAIL="due@example.org"))
    persona.refresh_from_db()
    assert persona.codice_socio == "1002" and persona.email == "due@example.org"
    assert Censimento.objects.filter(codice__capo=persona, anno_scout=2027).count() == 2


def test_tanti_capi_con_poche_query(importa, django_assert_max_num_queries):
    importa(*(adulto(n) for n in range(300)))
    nuovo = imp.carica(csv(*(adulto(n) for n in range(300))), importa.utente)
    with django_assert_max_num_queries(20):
        imp.piano_di(nuovo)
