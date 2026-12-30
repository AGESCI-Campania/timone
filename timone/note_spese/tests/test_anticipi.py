"""Anticipi: passaggi, permessi, conto con la nota, budget, conservazione, pagine."""

import datetime

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from timone.anagrafica.anonimizzazione import trattenuto
from timone.anagrafica.models import BeneficiarioEsterno
from timone.centri.budget import situazione
from timone.centri.models import Budget, CentroDiCosto
from timone.core import storico
from timone.core.models import Storico
from timone.eventi.models import Evento
from timone.note_spese import anticipi, azioni, compilazione, conti, pdf, transizioni
from timone.note_spese.interfacce import piattaforma
from timone.note_spese.models import Anticipo, Impostazioni, NotaSpese
from timone.note_spese.segnalazioni import segnalazioni
from timone.note_spese.visibilita import anticipi_visibili, iban_in_chiaro

from .conftest import ALTRO_IBAN, IBAN
from .test_conti import _testo


def url(nome, *args):
    return reverse(f"note_spese:{nome}", args=args)


@pytest.fixture
def iro(nomina):
    return nomina("IRO", "F")


def _oggi():
    return timezone.localdate()


# --- Richiesta


def test_si_chiede_con_l_iban_del_profilo(capo, evento, centro):
    with pytest.raises(ValidationError, match="IBAN"):
        anticipi.richiedi(capo, evento=evento, importo=50_00, scopo="Caparra")
    compilazione.salva_profilo(capo, IBAN, "Prova", di={"capo_id": capo.capo_id})
    a = anticipi.richiedi(capo, evento=evento, importo=50_00, scopo="Caparra")
    assert a.stato == "RICHIESTO" and a.intestatario == "Prova"
    assert IBAN not in str(a.iban_cifrato) and iban_in_chiaro(capo, a)


@pytest.mark.parametrize("importo", [0, -1])
def test_importo_maggiore_di_zero(capo, evento, importo):
    with pytest.raises(ValidationError):
        anticipi.richiedi(capo, evento=evento, importo=importo, scopo="x", valore_iban=IBAN)


def test_per_altri_solo_la_segreteria(capo, crea_utente, segreteria, evento):
    altro = crea_utente()
    persona = piattaforma().persona(f"capo-{altro.capo_id}")
    dati = {"evento": evento, "importo": 1, "scopo": "x", "valore_iban": IBAN, "persona": persona}
    with pytest.raises(PermissionDenied):
        anticipi.richiedi(capo, **dati)
    a = anticipi.richiedi(segreteria, **dati)
    assert a.per_conto and a.capo_id == altro.capo_id and a.creato_da == segreteria


# --- Passaggi


def test_percorso_completo_e_storico(crea_anticipo, capo, iro):
    a = crea_anticipo(capo, "EROGATO", firma=iro)
    assert [v.azione for v in storico.di(a).order_by("pk")] == [
        "anticipo.richiesto",
        "anticipo.in_verifica",
        "anticipo.approvato",
        "anticipo.firma",
        "anticipo.erogato",
    ]


def test_passaggi_fuori_ordine(crea_anticipo, capo, segreteria, iro):
    a = crea_anticipo(capo)
    for azione in (
        lambda: anticipi.approva(a, segreteria),
        lambda: anticipi.autorizza(a, iro),
        lambda: anticipi.eroga(a, segreteria, data=_oggi(), riferimento="x"),
        lambda: anticipi.registra_restituzione(a, segreteria, data=_oggi(), riferimento="x"),
        lambda: anticipi.respingi(a, segreteria, "x"),
    ):
        with pytest.raises(ValidationError):
            azione()
    assert Anticipo.objects.get().stato == "RICHIESTO"


@pytest.mark.parametrize("ruolo", [None, "IRO", "RR", "INCARICATO_CDC"])
def test_solo_la_segreteria_lavora_gli_anticipi(crea_anticipo, capo, crea_utente, centro, ruolo):
    utente = crea_utente(*[ruolo] if ruolo else [], centro=centro)
    a = crea_anticipo(capo, "IN_VERIFICA")
    for azione in (
        lambda: anticipi.approva(a, utente),
        lambda: anticipi.correggi_importo(a, utente, 1, "x"),
        lambda: anticipi.imposta_centro(a, utente, centro),
        lambda: anticipi.correggi_iban(a, utente, ALTRO_IBAN, "x"),
        lambda: anticipi.respingi(a, utente, "x"),
        lambda: anticipi.eroga(a, utente, data=_oggi(), riferimento="x"),
        lambda: anticipi.registra_restituzione(a, utente, data=_oggi(), riferimento="x"),
    ):
        with pytest.raises(PermissionDenied):
            azione()


def test_chi_annulla_e_quando(crea_anticipo, capo, crea_utente, segreteria, iro):
    a = crea_anticipo(capo)
    with pytest.raises(PermissionDenied):
        anticipi.annulla(a, crea_utente())
    assert anticipi.annulla(a, capo).stato == "ANNULLATO"
    with pytest.raises(ValidationError):
        anticipi.annulla(crea_anticipo(capo, "IN_VERIFICA"), capo)
    a = crea_anticipo(capo, "AUTORIZZATO", firma=iro)
    with pytest.raises(PermissionDenied):
        anticipi.annulla(a, capo, "x")
    with pytest.raises(ValidationError, match="motivo"):
        anticipi.annulla(a, segreteria)
    assert anticipi.annulla(a, segreteria, "Evento saltato").stato == "ANNULLATO"


def test_senza_centro_non_si_approva(crea_anticipo, capo, segreteria):
    a = crea_anticipo(capo, "IN_VERIFICA", centro=None)
    with pytest.raises(ValidationError, match="centro"):
        anticipi.approva(a, segreteria)


def test_importo_corretto_conserva_quello_chiesto(crea_anticipo, capo, segreteria):
    a = crea_anticipo(capo, "IN_VERIFICA")
    with pytest.raises(ValidationError):
        anticipi.correggi_importo(a, segreteria, 0, "x")
    with pytest.raises(ValidationError):
        anticipi.correggi_importo(a, segreteria, 50_00, " ")
    a = anticipi.correggi_importo(a, segreteria, 50_00, "Basta meno")
    assert (a.importo_richiesto, a.importo) == (100_00, 50_00)


def test_firma_doppia_vacante_e_rinvio(crea_anticipo, capo, nomina, segreteria):
    """Le stesse regole delle note: una firma per posto, chi è solo basta, il rinvio azzera."""
    Impostazioni.objects.create(pk=1, regola="DOPPIA")
    lei, lui = nomina("IRO", "F"), nomina("IRO", "M")
    a = anticipi.autorizza(crea_anticipo(capo, "APPROVATO"), lei)
    assert a.stato == "APPROVATO"
    with pytest.raises(ValidationError, match="altro posto"):
        anticipi.autorizza(a, lei)
    a = anticipi.rimanda(a, lui, "Troppo alto")
    assert a.stato == "IN_VERIFICA" and a.giro == 2
    a = anticipi.autorizza(anticipi.approva(a, segreteria), lui)
    assert a.stato == "APPROVATO"  # la firma del primo giro non vale più
    lei.capo.incarichi.all().delete()
    assert anticipi.autorizza(a, lui).stato == "AUTORIZZATO"


def test_chi_non_autorizza(crea_anticipo, capo, segreteria, crea_utente, nomina):
    nomina("IRO", "F")
    responsabile = nomina("RR", "F")
    a = crea_anticipo(capo, "APPROVATO")
    for utente in (capo, segreteria, responsabile):
        with pytest.raises(PermissionDenied):
            anticipi.autorizza(a, utente)
    assert anticipi.autorizza(a, crea_utente("ADMIN")).stato == "AUTORIZZATO"


def test_date_e_riferimento_del_versamento(crea_anticipo, capo, segreteria, iro):
    a = crea_anticipo(capo, "AUTORIZZATO", firma=iro)
    giorno = datetime.timedelta(days=1)
    for data, riferimento in ((_oggi() + giorno, "x"), (_oggi() - giorno, "x"), (_oggi(), " ")):
        with pytest.raises(ValidationError):
            anticipi.eroga(a, segreteria, data=data, riferimento=riferimento)


def test_non_si_versa_se_la_nota_e_gia_approvata(
    crea_anticipo, crea_nota, capo, porta, segreteria, iro
):
    a = crea_anticipo(capo, "AUTORIZZATO", firma=iro)
    nota = porta(crea_nota(capo), capo, "APPROVATA")
    with pytest.raises(ValidationError, match="già approvata"):
        anticipi.eroga(a, segreteria, data=_oggi(), riferimento="x")
    assert any("non ancora versato" in t for t in segnalazioni(nota))


# --- Conto con la nota


def test_totale_meno_anticipo(crea_anticipo, crea_nota, capo, porta, segreteria, iro, centro):
    a = crea_anticipo(capo, "EROGATO", firma=iro, importo=30_00)
    nota = porta(crea_nota(capo), capo, "LIQUIDATA", iro)
    conto = anticipi.conto(nota)
    assert (conto.spese, conto.anticipo, conto.da_pagare, conto.da_restituire) == (
        40_00,
        30_00,
        10_00,
        0,
    )
    a.refresh_from_db()
    assert (a.stato, a.scalato, a.nota) == ("CHIUSO", 30_00, nota)
    testo = _testo(pdf.genera(nota))
    assert "Anticipo ricevuto" in testo and "30,00" in testo and "10,00" in testo


def test_anticipo_piu_alto_delle_spese(crea_anticipo, crea_nota, capo, porta, segreteria, iro):
    a = crea_anticipo(capo, "EROGATO", firma=iro)
    nota = porta(crea_nota(capo), capo, "AUTORIZZATA", iro)
    a.refresh_from_db()
    with pytest.raises(ValidationError, match="Prima registra il pagamento"):
        anticipi.registra_restituzione(a, segreteria, data=_oggi(), riferimento="x")
    nota = transizioni.liquida(nota, segreteria, data=_oggi())  # nessun bonifico
    assert nota.stato == "LIQUIDATA" and nota.riferimento_pagamento == ""
    assert "Saldo da restituire" in _testo(pdf.genera(nota))
    a.refresh_from_db()
    assert (a.stato, a.da_restituire) == ("EROGATO", 60_00)
    with pytest.raises(ValidationError, match="Intanto"):
        anticipi.registra_restituzione(
            a, segreteria, data=_oggi(), riferimento="x", importo_visto=1
        )
    a = anticipi.registra_restituzione(
        a, segreteria, data=_oggi(), riferimento="CRO R", importo_visto=60_00
    )
    assert (a.stato, a.restituito, a.da_restituire) == ("CHIUSO", 60_00, 0)
    assert "CRO R" in _testo(pdf.genera(nota))


def test_anticipo_uguale_alle_spese(crea_anticipo, crea_nota, capo, porta, segreteria, iro):
    a = crea_anticipo(capo, "EROGATO", firma=iro, importo=40_00)
    nota = porta(crea_nota(capo), capo, "AUTORIZZATA", iro)
    transizioni.liquida(nota, segreteria, data=_oggi(), importo_visto=0)
    a.refresh_from_db()
    assert a.stato == "CHIUSO"


def test_con_un_bonifico_il_riferimento_serve(
    crea_anticipo, crea_nota, capo, porta, segreteria, iro
):
    crea_anticipo(capo, "EROGATO", firma=iro, importo=30_00)
    nota = porta(crea_nota(capo), capo, "AUTORIZZATA", iro)
    with pytest.raises(ValidationError, match="riferimento"):
        transizioni.liquida(nota, segreteria, data=_oggi())


def test_piu_anticipi_in_ordine(crea_anticipo, crea_nota, capo, porta, iro):
    primo = crea_anticipo(capo, "EROGATO", firma=iro, importo=30_00)
    secondo = crea_anticipo(capo, "EROGATO", firma=iro, importo=30_00)
    porta(crea_nota(capo), capo, "LIQUIDATA", iro)
    primo.refresh_from_db()
    secondo.refresh_from_db()
    assert (primo.stato, primo.scalato) == ("CHIUSO", 30_00)
    assert (secondo.stato, secondo.scalato, secondo.da_restituire) == ("EROGATO", 10_00, 20_00)


def test_solo_stessa_persona_e_stesso_evento(
    crea_anticipo, crea_nota, capo, crea_utente, porta, iro
):
    altro_evento = Evento.objects.create(titolo="Altro", dal=_oggi(), al=_oggi())
    crea_anticipo(crea_utente(), "EROGATO", firma=iro)
    crea_anticipo(capo, "EROGATO", firma=iro, evento=altro_evento)
    nota = porta(crea_nota(capo), capo, "APPROVATA")
    assert anticipi.conto(nota).anticipo == 0


def test_nota_rimandata_poi_respinta_libera_l_anticipo(
    crea_anticipo, crea_nota, capo, porta, segreteria, iro
):
    a = crea_anticipo(capo, "EROGATO", firma=iro)
    nota = porta(crea_nota(capo), capo, "APPROVATA")
    a.refresh_from_db()
    assert a.nota == nota
    nota = transizioni.rimanda(nota, iro, "Da rivedere")
    a.refresh_from_db()
    assert (a.nota, a.scalato, a.stato) == (None, 0, "EROGATO")
    nota = transizioni.respingi(nota, segreteria, "No")
    assert anticipi.conto(nota).anticipo == 0
    a = anticipi.registra_restituzione(a, segreteria, data=_oggi(), riferimento="x")
    assert a.stato == "CHIUSO" and a.restituito == 100_00


def test_importo_corretto_in_verifica_cambia_il_conto(
    crea_anticipo, crea_nota, capo, porta, segreteria, iro
):
    a = crea_anticipo(capo, "EROGATO", firma=iro, importo=30_00)
    nota = porta(crea_nota(capo), capo, "APPROVATA")
    nota = transizioni.rimanda(nota, iro, "x")
    transizioni.correggi_importo(nota.righe.get(), segreteria, 20_00, "Scontrino")
    transizioni.approva(nota, segreteria)
    a.refresh_from_db()
    assert a.scalato == 20_00


def test_importo_da_pagare_cambiato_mentre_si_conferma(
    crea_anticipo, crea_nota, capo, porta, segreteria, iro, evento
):
    """L'unione di due eventi porta un anticipo dopo che la pagina è stata aperta."""
    altro = Evento.objects.create(titolo="Doppione", dal=_oggi(), al=_oggi())
    crea_anticipo(capo, "EROGATO", firma=iro, importo=30_00, evento=altro)
    nota = porta(crea_nota(capo), capo, "AUTORIZZATA", iro)
    anticipi.sposta_evento(altro, evento, segreteria)
    with pytest.raises(ValidationError, match="Intanto"):
        transizioni.liquida(nota, segreteria, data=_oggi(), riferimento="x", importo_visto=40_00)


# --- Unioni


def test_sposta_evento(crea_anticipo, crea_nota, capo, crea_utente, porta, segreteria, iro, evento):
    altro = Evento.objects.create(titolo="Doppione", dal=_oggi(), al=_oggi())
    a = crea_anticipo(capo, "EROGATO", firma=iro, importo=30_00, evento=altro)
    crea_anticipo(crea_utente(), evento=altro)
    fermo = crea_anticipo(crea_utente())
    nota = porta(crea_nota(capo), capo, "APPROVATA")
    assert anticipi.sposta_evento(altro, evento, segreteria) == 2
    a.refresh_from_db()
    assert (a.evento, a.nota, a.scalato) == (evento, nota, 30_00)
    assert not Anticipo.objects.filter(evento=altro).exists()
    assert Storico.objects.filter(azione="anticipo.evento").count() == 2
    assert not storico.di(fermo).filter(azione="anticipo.evento").exists()
    assert anticipi.sposta_evento(altro, evento, segreteria) == 0


def test_unione_di_due_soci_porta_gli_anticipi(crea_anticipo, capo, crea_capo, segreteria):
    from timone.anagrafica import doppioni

    a = crea_anticipo(capo)
    resta = crea_capo()
    doppioni._sposta(capo.capo, resta)
    a.refresh_from_db()
    assert a.capo == resta


# --- Budget e conservazione


def test_impegnato_senza_contare_due_volte(
    crea_anticipo, crea_nota, capo, porta, segreteria, iro, centro, anno_corrente
):
    Budget.objects.create(centro=centro, anno=anno_corrente, importo=500_00)

    def conto():
        c = situazione(centro.pk, anno_corrente)
        return c.impegnato, c.speso

    a = crea_anticipo(capo, "AUTORIZZATO", firma=iro)
    assert conto() == (0, 0)
    anticipi.eroga(a, segreteria, data=_oggi(), riferimento="x")
    assert conto() == (100_00, 0)
    nota = porta(crea_nota(capo), capo, "AUTORIZZATA", iro)
    assert conto() == (100_00, 0)  # 40 della nota + 60 ancora da restituire
    transizioni.liquida(nota, segreteria, data=_oggi())
    assert conto() == (60_00, 40_00)
    a.refresh_from_db()
    anticipi.registra_restituzione(a, segreteria, data=_oggi(), riferimento="x")
    assert conto() == (0, 40_00)


def test_impegnato_nell_anno_del_versamento(crea_anticipo, capo, iro, centro, e_il):
    e_il(2027, 9, 28)
    crea_anticipo(capo, "EROGATO", firma=iro)
    assert situazione(centro.pk, 2027).impegnato == 100_00
    assert situazione(centro.pk, 2028).impegnato == 0


def test_lo_sforamento_non_conta_due_volte_l_anticipo(
    crea_anticipo, crea_nota, capo, porta, iro, centro, anno_corrente
):
    Budget.objects.create(centro=centro, anno=anno_corrente, importo=100_00)
    crea_anticipo(capo, "EROGATO", firma=iro)
    nota = porta(crea_nota(capo), capo, "IN_VERIFICA")
    assert not [t for t in segnalazioni(nota) if "budget" in t]


def test_segnalazioni(crea_anticipo, crea_nota, capo, porta, centro, anno_corrente, evento):
    Budget.objects.create(centro=centro, anno=anno_corrente, importo=10_00)
    crea_anticipo(capo)
    porta(crea_nota(capo), capo, "INVIATA")
    Evento.objects.filter(pk=evento.pk).update(convalidato=False)
    a = crea_anticipo(capo, intestatario="Altra Persona")
    a = Anticipo.objects.get(pk=a.pk)
    testi = " ".join(anticipi.segnalazioni(a))
    for parola in ("intestato", "da convalidare", "anticipo n.", "nota", "budget"):
        assert parola in testi, parola


def test_conservato_finche_aperto_poi_dieci_anni(crea_anticipo, capo, iro, segreteria, e_il):
    e_il(2027, 1, 10)
    a = crea_anticipo(capo, "EROGATO", firma=iro)
    assert trattenuto(capo.capo)
    dopo = datetime.date(2045, 1, 1)
    assert conti.capo_trattenuto(capo.capo, dopo)  # ancora aperto
    anticipi.registra_restituzione(a, segreteria, data=_oggi(), riferimento="x")
    assert conti.capo_trattenuto(capo.capo, datetime.date(2037, 9, 30))
    assert not conti.capo_trattenuto(capo.capo, datetime.date(2037, 10, 1))
    assert capo.capo_id not in conti.capi_trattenuti(dopo)


@pytest.mark.parametrize(
    "campi",
    [{"scalato": 1}, {"importo": 0}, {"stato": "EROGATO"}, {"capo": None}],
)
def test_vincoli_del_database(crea_anticipo, capo, campi):
    a = crea_anticipo(capo)
    with pytest.raises(IntegrityError), transaction.atomic():
        Anticipo.objects.filter(pk=a.pk).update(**campi)


# --- Visibilità e pagine


def test_visibilita_per_ruolo(crea_anticipo, capo, crea_utente, centro, segreteria, nomina):
    altro_centro = CentroDiCosto.objects.create(codice="C2", nome="Due")
    a = crea_anticipo(capo)
    vedono = [
        capo,
        segreteria,
        crea_utente("ADMIN"),
        nomina("IRO", "F"),
        crea_utente("INCARICATO_CDC", centro=centro),
    ]
    assert all(a in anticipi_visibili(u) for u in vedono)
    non_vedono = [
        crea_utente(),
        nomina("RR", "F"),
        crea_utente("INCARICATO_CDC", centro=altro_centro),
    ]
    assert not any(anticipi_visibili(u).exists() for u in non_vedono)
    assert [iban_in_chiaro(u, a) == IBAN for u in vedono] == [True, True, True, False, False]


def test_dal_browser_dalla_richiesta_alla_restituzione(
    capo, segreteria, iro, evento, centro, entra, crea_nota, porta
):
    client = entra(capo)
    assert client.get(url("nuovo_anticipo")).status_code == 200
    dati = {"evento": evento.pk, "importo": "100", "scopo": "Caparra", "centro": centro.pk}
    risposta = client.post(url("nuovo_anticipo"), dati)
    assert "Indica l" in risposta.content.decode() and not Anticipo.objects.exists()
    dati |= {"iban": IBAN, "intestatario": "Io"}
    senza = client.post(url("nuovo_anticipo"), {**dati, "evento": ""})
    assert "Cerca l&#x27;evento" in senza.content.decode()
    assert client.post(url("nuovo_anticipo"), dati).status_code == 302
    a = Anticipo.objects.get()
    assert IBAN not in client.get(url("anticipo", a.pk)).content.decode()

    def azione(utente, nome, **campi):
        client = entra(utente)
        assert nome in azioni.possibili_anticipo(Anticipo.objects.get(), utente)
        pagina = client.get(url("azione_anticipo", a.pk, nome))
        assert pagina.status_code == 200
        assert client.post(url("azione_anticipo", a.pk, nome), campi).status_code == 302
        a.refresh_from_db()
        return pagina.content.decode()

    oggi = _oggi().isoformat()
    azione(segreteria, "prendi-in-carico")
    assert client.get(url("iban_anticipo", a.pk)).status_code == 200
    client.post(url("iban_anticipo", a.pk), {"iban": ALTRO_IBAN, "intestatario": "Io"})
    azione(segreteria, "importo", importo="90", motivo="Basta")
    azione(segreteria, "centro", centro=centro.pk)
    azione(segreteria, "approva")
    azione(iro, "autorizza")
    pagina = azione(segreteria, "eroga", data=oggi, riferimento="CRO 1")
    assert ALTRO_IBAN in pagina.replace(" ", "")
    assert a.stato == "EROGATO" and a.importo == 90_00

    nota = porta(crea_nota(capo), capo, "AUTORIZZATA", iro)
    pagina = client.get(url("azione", nota.pk, "pagamento")).content.decode()
    assert "Anticipo ricevuto" in pagina and 'name="riferimento"' not in pagina
    client.post(url("azione", nota.pk, "pagamento"), {"data": oggi, "importo_visto": "0"})
    assert NotaSpese.objects.get().stato == "LIQUIDATA"
    assert "Da restituire" in entra(capo).get(url("dettaglio", nota.pk)).content.decode()
    azione(segreteria, "restituzione", data=oggi, riferimento="CRO 2", importo_visto=str(50_00))
    assert a.stato == "CHIUSO"


def test_un_altro_capo_non_vede_ne_tocca(crea_anticipo, capo, crea_utente, entra):
    a = crea_anticipo(capo)
    client = entra(crea_utente())
    for indirizzo in (
        url("anticipo", a.pk),
        url("azione_anticipo", a.pk, "annulla"),
        url("azione_anticipo", a.pk, "approva"),
    ):
        assert client.get(indirizzo).status_code == 404
        assert client.post(indirizzo).status_code in (404, 405)
    assert client.get(url("iban_anticipo", a.pk)).status_code == 403
    assert client.get(url("anticipo_per_altri")).status_code == 403


def test_anticipo_per_una_persona_non_socia(segreteria, evento, entra):
    esterno = BeneficiarioEsterno.objects.create(nome="Ospite", cognome="Esterna")
    client = entra(segreteria)
    assert client.get(url("anticipo_per_altri")).status_code == 200
    client.post(
        url("anticipo_per_altri"),
        {
            "persona": f"esterno-{esterno.pk}",
            "evento": evento.pk,
            "importo": "20",
            "scopo": "Treno",
            "iban": IBAN,
        },
    )
    a = Anticipo.objects.get()
    assert a.esterno == esterno and a.per_conto and a.intestatario == str(esterno)


def test_pagine_senza_codice_inline_ne_sigle(crea_anticipo, capo, segreteria, iro, entra):
    a = crea_anticipo(capo, "EROGATO", firma=iro)
    client = entra(segreteria)
    for indirizzo in (
        url("anticipi"),
        url("anticipo", a.pk),
        url("anticipo_per_altri"),
        url("lavoro"),
        url("report"),
        url("copie"),
        url("panoramica"),
    ):
        risposta = client.get(indirizzo)
        assert risposta.status_code == 200, indirizzo
        testo = risposta.content.decode().split("<main", 1)[-1]
        for vietato in ("style=", "onclick=", "IRO", "CDC", "D-2", IBAN):
            assert vietato not in testo, (indirizzo, vietato)


def test_iban_mai_nello_storico(crea_anticipo, capo, segreteria):
    a = crea_anticipo(capo, "IN_VERIFICA")
    anticipi.correggi_iban(a, segreteria, ALTRO_IBAN, "Io")
    testo = " ".join(f"{v.descrizione} {v.dettagli}" for v in Storico.objects.all())
    assert IBAN not in testo and ALTRO_IBAN not in testo


def test_filtri_dell_elenco(crea_anticipo, capo, segreteria, entra):
    a = crea_anticipo(capo)
    client = entra(segreteria)
    nome = f">{a}<"
    assert nome in client.get(url("anticipi"), {"cerca": capo.capo.cognome}).content.decode()
    assert nome in client.get(url("anticipi"), {"cerca": str(a.pk)}).content.decode()
    assert nome not in client.get(url("anticipi"), {"stato": "CHIUSO"}).content.decode()
    assert nome not in client.get(url("anticipi"), {"anno": "2020"}).content.decode()
    assert nome in client.get(url("anticipi"), {"stato": "x", "centro": "y"}).content.decode()
