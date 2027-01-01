"""Pubblici: criteri, numeri, permessi; import di Rover e Scolte."""

import datetime

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.urls import reverse
from django.utils import timezone

from timone.anagrafica.models import Incarico, TipoIncarico
from timone.core.anno import anno_scout
from timone.core.models import Storico
from timone.organizzazione.models import AliasZona, Gruppo, Zona
from timone.pubblici import services
from timone.pubblici.criteri import CORRENTE
from timone.pubblici.models import ImportGiovani, Pubblico, SocioGiovane

from .csv_finto import SENSIBILI, csv, persona

pytestmark = pytest.mark.django_db


@pytest.fixture
def segretaria(crea_utente):
    return crea_utente("SEGRETERIA")


@pytest.fixture
def struttura():
    # Zona e gruppo di `crea_capo`, che può averli già creati
    prova, _ = Zona.objects.get_or_create(nome="ZONA PROVA")
    altra = Zona.objects.create(nome="ZONA ALTRA")
    primo = {"nome": "PROVA 1", "zona": prova}
    return {
        "prova": prova,
        "altra": altra,
        "g1": Gruppo.objects.get_or_create(ordinale="Z0001", defaults=primo)[0],
        "g2": Gruppo.objects.create(ordinale="Z0002", nome="PROVA 2", zona=prova),
        "g3": Gruppo.objects.create(ordinale="Z0003", nome="ALTRA 1", zona=altra),
    }


def pubblico(*blocchi, destinatari="CAPI"):
    return Pubblico(nome="x", destinatari=destinatari, criteri={"blocchi": list(blocchi)})


def corrente(numero, **campi):
    return persona(numero, **{"ANNO_SCOUT": str(anno_scout()), **campi})


def importa(utente, *righe):
    return services.conferma_import(
        services.prepara_import(csv(*righe), utente=utente).pk, utente=utente
    )


# --- Criteri -----------------------------------------------------------------


def test_e_fra_i_criteri_o_fra_i_blocchi(crea_capo, struttura):
    s = struttura
    uno, due = crea_capo(gruppo=s["g1"]), crea_capo(gruppo=s["g2"])
    tre = crea_capo(gruppo=s["g3"])
    vecchio = crea_capo(gruppo=s["g1"], anno=anno_scout() - 1)
    crea_capo(gruppo=s["g1"], attivo=False)
    zona, ora = {"zona": [s["prova"].pk]}, {"anno": [CORRENTE]}
    assert set(services.membri(pubblico(zona))) == {uno, due, vecchio}
    assert set(services.membri(pubblico(zona | ora))) == {uno, due}
    assert set(services.membri(pubblico({"gruppo": [s["g1"].pk, s["g3"].pk]} | ora))) == {uno, tre}
    assert set(services.membri(pubblico(zona | ora, {"gruppo": [s["g3"].pk]}))) == {uno, due, tre}
    assert set(services.membri(pubblico({"anno": [anno_scout() - 1]}))) == {vecchio}
    assert set(services.membri(Pubblico(nome="tutti"))) == {uno, due, tre, vecchio}


def test_incarico_solo_se_attivo(crea_capo):
    capo, ex = crea_capo(), crea_capo()
    tipo = TipoIncarico.objects.create(codice="prova", nome="Incaricato di prova", posti="LIBERO")
    oggi, ieri = timezone.localdate(), timezone.localdate() - datetime.timedelta(days=1)
    Incarico.objects.create(capo=capo, tipo=tipo, dal=oggi)
    Incarico.objects.create(capo=ex, tipo=tipo, dal=ieri, al=ieri)
    assert set(services.membri(pubblico({"incarico": [tipo.pk]}))) == {capo}


def test_numero_previsto_conta_gli_indirizzi(crea_capo):
    crea_capo(email="casa@example.org")
    crea_capo(email="Casa@Example.org")
    crea_capo(email="")
    assert services.numero_previsto(pubblico()) == 1


def test_descrizione_in_italiano(struttura):
    s = struttura
    criteri = pubblico({"anno": [CORRENTE], "zona": [s["prova"].pk]}, {"gruppo": [s["g3"].pk]})
    assert services.descrizione(criteri) == (
        "Capi: zona ZONA PROVA e anno scout in corso; oppure gruppo ALTRA 1"
    )
    assert services.descrizione(Pubblico(destinatari="RS")) == "Rover e Scolte: tutti"


@pytest.mark.parametrize(
    "criteri",
    [
        [],
        {"altro": 1},
        {"blocchi": [{}]},
        {"blocchi": [{"zona": []}]},
        {"blocchi": [{"zona": [999999]}]},
        {"blocchi": [{"zona": ["1"]}]},
        {"blocchi": [{"email": ["x"]}]},
        {"blocchi": [{"anno": ["2027"]}]},
        {"blocchi": [{"anno": [True]}]},
        {"blocchi": [{"anno": [2027]}] * 6},
    ],
)
def test_criteri_non_validi(segretaria, criteri):
    with pytest.raises(ValidationError):
        services.salva(Pubblico(nome="x", criteri=criteri), utente=segretaria)


def test_incarico_non_vale_per_i_giovani(segretaria):
    tipo = TipoIncarico.objects.create(codice="prova", nome="Prova", posti="LIBERO")
    with pytest.raises(ValidationError, match="solo per i capi"):
        services.salva(pubblico({"incarico": [tipo.pk]}, destinatari="RS"), utente=segretaria)


# --- Import di Rover e Scolte ---------------------------------------------------


def test_import_completo_e_ripetibile(segretaria, struttura):
    AliasZona.objects.create(zona=struttura["prova"], nome="Zona di Prova")
    righe = [corrente(1), corrente(2, ZONA="ZONA DI PROVA"), corrente(3, CONSENSO_2A="NO")]
    righe += [corrente(4, BRANCA="Branca E/G"), corrente(5, BRANCA="Adulti")]
    anteprima = services.prepara_import(csv(*righe), utente=segretaria)
    assert SocioGiovane.objects.count() == 0
    assert anteprima.riepilogo["validi"] == 2 and anteprima.riepilogo["anomalie"] == 1
    concluso = services.conferma_import(anteprima.pk, utente=segretaria)
    assert concluso.righe == [] and SocioGiovane.objects.filter(attivo=True).count() == 2
    prima = list(SocioGiovane.objects.values_list("codice_socio", "email", "gruppo", "attivo"))
    importa(segretaria, *righe)
    dopo = list(SocioGiovane.objects.values_list("codice_socio", "email", "gruppo", "attivo"))
    assert prima == dopo
    with pytest.raises(ValidationError):
        services.conferma_import(anteprima.pk, utente=segretaria)


def test_ragazzi_e_dati_riservati_mai_nel_database(segretaria, struttura):
    quindici = (timezone.localdate() - datetime.timedelta(days=365 * 15)).strftime("%d/%m/%Y")
    anteprima = services.prepara_import(
        csv(
            corrente(1),
            corrente(2, BRANCA="Branca E/G", NOME="Esploratore"),
            corrente(3, BRANCA="Branca L/C", NOME="Lupetto"),
            corrente(4, DATA_NASCITA=quindici, NOME="Novizio"),
            corrente(5, CONSENSO_2A="NO", NOME="Contrario"),
        ),
        utente=segretaria,
    )
    services.conferma_import(anteprima.pk, utente=segretaria)
    salvato = repr(
        [
            *ImportGiovani.objects.values(),
            anteprima.righe,
            *SocioGiovane.objects.values(),
            *Storico.objects.values(),
        ]
    )
    for vietato in ("Esploratore", "Lupetto", "Novizio", "Contrario", *SENSIBILI.values()):
        assert vietato not in salvato
    assert SocioGiovane.objects.count() == 1


def test_chi_non_compare_piu_diventa_non_attivo(segretaria, struttura):
    importa(segretaria, corrente(1), corrente(2))
    anteprima = services.prepara_import(csv(corrente(1)), utente=segretaria)
    assert anteprima.riepilogo["non_piu_presenti"] == 1
    assert SocioGiovane.objects.filter(attivo=True).count() == 2
    services.conferma_import(anteprima.pk, utente=segretaria)
    assert list(SocioGiovane.objects.filter(attivo=True).values_list("nome", flat=True)) == [
        "Nome1"
    ]


def test_un_file_vecchio_non_sovrascrive(segretaria, struttura):
    importa(segretaria, corrente(1), corrente(2))
    vecchio = str(anno_scout() - 1)
    importa(segretaria, corrente(1, ANNO_SCOUT=vecchio, EMAIL="vecchia@example.org"))
    giovane = SocioGiovane.objects.get(codice_socio="1000001")
    assert (giovane.email, giovane.anno_scout) == ("rs1@example.org", anno_scout())
    assert SocioGiovane.objects.filter(attivo=True).count() == 2


def test_import_atomico(segretaria, struttura, monkeypatch):
    anteprima = services.prepara_import(csv(corrente(1), corrente(2)), utente=segretaria)

    def guasto(*args, **kwargs):
        raise RuntimeError

    monkeypatch.setattr(services, "registra", guasto)
    with pytest.raises(RuntimeError):
        services.conferma_import(anteprima.pk, utente=segretaria)
    assert SocioGiovane.objects.count() == 0


def test_le_anteprime_non_restano(segretaria, struttura):
    prima = services.prepara_import(csv(corrente(1)), utente=segretaria)
    seconda = services.prepara_import(csv(corrente(1)), utente=segretaria)
    prima.refresh_from_db()
    assert (prima.stato, prima.righe) == ("ANNULLATO", [])
    services.scarta_anteprime_vecchie()
    seconda.refresh_from_db()
    assert seconda.stato == "ANTEPRIMA"
    ImportGiovani.objects.update(caricato_il=timezone.now() - datetime.timedelta(days=2))
    services.scarta_anteprime_vecchie()
    seconda.refresh_from_db()
    assert (seconda.stato, seconda.righe) == ("ANNULLATO", [])


def test_sotto_i_16_anni_mai_fra_i_membri(segretaria, struttura):
    importa(segretaria, corrente(1), corrente(2))
    oggi = timezone.localdate()
    compie_oggi = services.nati_entro(oggi)
    SocioGiovane.objects.filter(codice_socio="1000001").update(data_nascita=compie_oggi)
    SocioGiovane.objects.filter(codice_socio="1000002").update(
        data_nascita=compie_oggi + datetime.timedelta(days=1)
    )
    assert [g.codice_socio for g in services.membri(pubblico(destinatari="RS"))] == ["1000001"]


# --- Permessi --------------------------------------------------------------------

PAGINE = ("pubblici:elenco", "pubblici:nuovo")


@pytest.mark.parametrize(
    ("ruoli", "pubblici", "giovani"),
    [
        (("SEGRETERIA",), 200, 200),
        (("ADMIN",), 200, 200),
        (("REDAZIONE_NEWSLETTER",), 200, 403),
        (("IRO",), 403, 403),
        (("RR",), 403, 403),
        ((), 403, 403),
    ],
)
def test_pagine_per_ruolo(crea_utente, entra, ruoli, pubblici, giovani):
    client = entra(crea_utente(*ruoli))
    for nome in PAGINE:
        assert client.get(reverse(nome)).status_code == pubblici
    assert client.get(reverse("pubblici:giovani")).status_code == giovani
    voce = ImportGiovani.objects.create()
    url = reverse("pubblici:import", args=[voce.pk])
    assert client.get(url).status_code == giovani


def test_incaricato_di_un_centro_non_entra(crea_utente, entra):
    from timone.centri.models import CentroDiCosto

    centro = CentroDiCosto.objects.create(codice="X", nome="X")
    client = entra(crea_utente("INCARICATO_CDC", centro=centro))
    assert client.get(reverse("pubblici:elenco")).status_code == 403


def test_senza_accesso_si_va_al_login(client):
    risposta = client.get(reverse("pubblici:elenco"))
    assert risposta.status_code == 302 and "/accounts/login/" in risposta.url


def test_i_servizi_controllano_il_ruolo(crea_utente, struttura):
    redazione, semplice = crea_utente("REDAZIONE_NEWSLETTER"), crea_utente()
    with pytest.raises(PermissionDenied):
        services.salva(Pubblico(nome="x"), utente=semplice)
    with pytest.raises(PermissionDenied):
        services.prepara_import(csv(corrente(1)), utente=redazione)
    assert not services.giovani_visibili(redazione).exists()
    assert not services.visibili(semplice).exists()


def test_la_redazione_vede_numeri_e_mai_persone(
    crea_utente, crea_capo, entra, segretaria, struttura
):
    importa(segretaria, corrente(1), corrente(2))
    crea_capo(nome="Riservata", email="riservata@example.org")
    Pubblico.objects.create(nome="Capi tutti")
    Pubblico.objects.create(nome="Giovani tutti", destinatari="RS")
    client = entra(crea_utente("REDAZIONE_NEWSLETTER"))
    # Solo il contenuto: nel menù c'è il nome di chi è entrato, per esempio «Nome12»
    testo = client.get(reverse("pubblici:elenco")).content.decode().split("<main")[1]
    assert "meno di 5" in testo  # due minorenni: il numero esatto non si mostra
    for vietato in ("Riservata", "riservata@", "Nome1", "rs1@"):
        assert vietato not in testo
    assert "meno di 5" not in entra(segretaria).get(reverse("pubblici:elenco")).content.decode()


# --- Pagine ----------------------------------------------------------------------


def modulo(*blocchi, **altri):
    dati = {"nome": "Prova", "destinatari": "CAPI", "form-INITIAL_FORMS": 0}
    dati["form-TOTAL_FORMS"] = max(len(blocchi), 1)
    for n, blocco in enumerate(blocchi):
        dati |= {f"form-{n}-{campo}": valori for campo, valori in blocco.items()}
    return dati | altri


def test_creare_dalla_pagina(entra, segretaria, struttura):
    client, s = entra(segretaria), struttura
    dati = modulo({"zona": [s["prova"].pk], "anno": [CORRENTE, 2025]}, {}, {"gruppo": [s["g3"].pk]})
    risposta = client.post(reverse("pubblici:nuovo"), {**dati, "calcola": "1"})
    assert "Destinatari previsti" in risposta.content.decode() and not Pubblico.objects.exists()
    risposta = client.post(reverse("pubblici:nuovo"), {**dati, "aggiungi": "1"})
    assert risposta.context["blocchi"].total_form_count() == 4
    client.post(reverse("pubblici:nuovo"), dati)
    creato = Pubblico.objects.get()
    assert creato.creato_da == segretaria
    assert creato.criteri == {
        "blocchi": [
            {"zona": [s["prova"].pk], "anno": [CORRENTE, 2025]},
            {"gruppo": [s["g3"].pk]},
        ]
    }
    pagina = client.get(reverse("pubblici:modifica", args=[creato.pk])).content.decode()
    assert pagina.count("<fieldset") == 2 and "style=" not in pagina
    client.post(reverse("pubblici:elimina", args=[creato.pk]))
    assert not Pubblico.objects.exists()
    assert Storico.objects.filter(azione="pubblico.eliminato").exists()


def test_import_dalle_pagine(entra, segretaria, struttura):
    from django.core.files.uploadedfile import SimpleUploadedFile

    client, url = entra(segretaria), reverse("pubblici:giovani")
    rotto = client.post(url, {"file": SimpleUploadedFile("x.csv", b"a,b\r\n1,2")})
    assert "mancano le colonne" in rotto.content.decode()
    contenuto = csv(corrente(1), corrente(2, CONSENSO_2A="NO"))
    risposta = client.post(url, {"file": SimpleUploadedFile("x.csv", contenuto)})
    pagina = client.get(risposta.url)
    testo = pagina.content.decode().split("<main")[1]
    assert "Nome1" in testo and "Nome2" not in testo and "consenso" in testo
    assert "no-store" in pagina["Cache-Control"]
    client.post(risposta.url, {"conferma": "1"})
    assert "rs1@example.org" in client.get(url, {"cerca": "nome1"}).content.decode()
    assert "Nessuna persona" in client.get(url, {"cerca": "inesistente"}).content.decode()
