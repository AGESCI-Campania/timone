"""Pubblici tradotti in segmenti, pubblicazione, ritiro e limiti (D-51)."""

import httpx
import pytest
from django.core.exceptions import PermissionDenied, ValidationError

from timone.newsletter import etichette, segmenti, services, sincronizzazione
from timone.newsletter.models import AppOneSignal, Segmento
from timone.organizzazione.models import Gruppo, Zona
from timone.pubblici import services as pubblici
from timone.pubblici.models import Pubblico

pytestmark = pytest.mark.django_db


@pytest.fixture
def zone(db):
    return [Zona.objects.create(nome=f"ZONA {n:03}") for n in range(120)]


def gruppi(zona, quanti):
    return Gruppo.objects.bulk_create(
        Gruppo(ordinale=f"G{n:04}", nome=f"GRUPPO {n}", zona=zona) for n in range(quanti)
    )


# --- Traduzione ----------------------------------------------------------------------------


def test_e_dentro_o_fuori(zone, monkeypatch):
    monkeypatch.setattr(etichette, "anno_scout", lambda: 2027)
    p = Pubblico(
        nome="x",
        criteri={
            "blocchi": [
                {"zona": [zone[1].pk, zone[0].pk], "anno": ["CORRENTE"]},
                {"zona": [zone[2].pk]},
            ]
        },
    )
    filtri = etichette.filtri_di(p)
    branca = {"field": "tag", "key": "branca", "relation": "=", "value": "Adulti"}
    assert filtri == [
        branca,
        {"field": "tag", "key": "zona", "relation": "in_array", "value": "ZONA 000,ZONA 001"},
        {"field": "tag", "key": "anno", "relation": "=", "value": "2027"},
        {"operator": "OR"},
        branca,
        {"field": "tag", "key": "zona", "relation": "=", "value": "ZONA 002"},
    ]
    tizio = {"branca": "Adulti", "zona": "ZONA 001", "anno": "2027"}
    assert etichette.corrisponde(filtri, tizio)
    assert etichette.corrisponde(filtri, {"branca": "Adulti", "zona": "ZONA 002"})
    assert not etichette.corrisponde(filtri, {**tizio, "anno": "2026"})
    assert not etichette.corrisponde(filtri, {"zona": "ZONA 002"})


def test_senza_criteri_restano_solo_gli_attivi():
    filtri = etichette.filtri_di(Pubblico(nome="x", destinatari="RS"))
    assert [f["value"] for f in filtri] == ["Branca R/S"]


def test_oltre_50_valori_si_divide_senza_perderne(zone):
    filtri = etichette.filtri_di(
        Pubblico(nome="x", criteri={"blocchi": [{"zona": [z.pk for z in zone]}]})
    )
    elenchi = [f["value"].split(",") for f in filtri if f.get("key") == "zona"]
    assert [len(e) for e in elenchi] == [50, 50, 20]
    assert sum(f == {"operator": "OR"} for f in filtri) == 2
    assert all(etichette.corrisponde(filtri, {"branca": "Adulti", "zona": z.nome}) for z in zone)


def test_oltre_i_limiti_si_spiega(zone):
    tanti = gruppi(zone[0], 1300)
    criteri = {
        "blocchi": [{"zona": [z.pk for z in zone], "gruppo": [g.pk for g in tanti]}],
    }
    with pytest.raises(ValidationError, match="massimo è 200"):
        etichette.filtri_di(Pubblico(nome="x", criteri=criteri))


# --- Pubblicazione -----------------------------------------------------------------------------


def test_pubblica_aggiorna_e_ritira(app, onesignal, pubblico, segretaria, aggiorna):
    aggiorna(app)
    services.pubblica(pubblico, app, utente=segretaria)
    assert onesignal.segmenti == []  # lo fa lo scheduler
    assert pubblici.in_uso(pubblico)
    sincronizzazione.aggiorna_newsletter()
    [remoto] = onesignal.segmenti
    segmento = Segmento.objects.get()
    assert segmento.stato == "PUBBLICATO" and segmento.onesignal_id == remoto["id"]
    assert remoto["name"] == "Capi censiti" and remoto["filters"]
    assert sincronizzazione.aggiorna_newsletter() == 0

    pubblico.nome, pubblico.criteri = "Tutti i capi", {}
    pubblici.salva(pubblico, utente=segretaria)
    sincronizzazione.aggiorna_newsletter()
    assert onesignal.segmenti[0]["name"] == "Tutti i capi"
    assert len(onesignal.segmenti[0]["filters"]) == 1

    services.ritira(segmento, utente=segretaria)
    sincronizzazione.aggiorna_newsletter()
    assert onesignal.segmenti == [] and not Segmento.objects.exists()


def test_al_cambio_di_anno_il_segmento_si_aggiorna(
    app, onesignal, pubblico, segretaria, aggiorna, monkeypatch
):
    aggiorna(app)
    services.pubblica(pubblico, app, utente=segretaria)
    sincronizzazione.aggiorna_newsletter()
    monkeypatch.setattr(etichette, "anno_scout", lambda: 2050)
    sincronizzazione.aggiorna_newsletter()
    assert "2050" in str(onesignal.segmenti)


def test_risposta_persa_non_crea_un_doppione(app, onesignal, pubblico, segretaria, aggiorna):
    aggiorna(app)
    services.pubblica(pubblico, app, utente=segretaria)
    onesignal.guasti["POST", "/segments"] = ["arrivata ma senza risposta"]
    sincronizzazione.aggiorna_newsletter()
    assert "non ha risposto" in Segmento.objects.get().problema
    aggiorna(app)
    segmento = Segmento.objects.get()
    assert segmento.stato == "PUBBLICATO" and segmento.problema == ""
    assert len(onesignal.segmenti) == 1


def test_segmento_rifiutato_non_ferma_gli_altri(app, onesignal, pubblico, segretaria, aggiorna):
    altro = Pubblico.objects.create(nome="Altro")
    aggiorna(app)
    for p in (altro, pubblico):
        services.pubblica(p, app, utente=segretaria)
    onesignal.guasti["POST", "/segments"] = [httpx.Response(422, json={})]
    sincronizzazione.aggiorna_newsletter()
    app.refresh_from_db()
    assert app.problema == "" and len(onesignal.segmenti) == 1
    assert "rifiutato" in Segmento.objects.get(pubblico=altro).problema


def test_dieci_posti_compresi_quelli_creati_a_mano(app, onesignal, pubblico, segretaria, aggiorna):
    onesignal.segmenti = [
        {"id": f"s{n}", "name": f"A mano {n}", "description": None, "is_active": n != 0}
        for n in range(10)
    ]
    aggiorna(app)
    assert AppOneSignal.objects.get().altri_segmenti == 9  # quello in pausa non conta
    segmento = services.pubblica(pubblico, app, utente=segretaria)
    assert segmenti.posti_occupati(AppOneSignal.objects.get()) == 10
    altro = Pubblico.objects.create(nome="Undicesimo")
    with pytest.raises(ValidationError, match="occupati"):
        services.pubblica(altro, app, utente=segretaria)
    services.ritira(segmento, utente=segretaria)
    sincronizzazione.aggiorna_newsletter()
    services.pubblica(altro, app, utente=segretaria)


def test_chi_puo_pubblicare(app, crea_app, pubblico, crea_utente):
    for ruolo in ("SEGRETERIA", "ADMIN", "REDAZIONE_NEWSLETTER"):
        segmento = services.pubblica(pubblico, app, utente=crea_utente(ruolo))
        segmento.delete()
    for ruoli in ((), ("IRO",), ("RR",)):
        with pytest.raises(PermissionDenied):
            services.pubblica(pubblico, app, utente=crea_utente(*ruoli))


def test_mai_capi_nell_app_di_rover_e_scolte(crea_app, pubblico, segretaria):
    with pytest.raises(ValidationError, match="solo per"):
        services.pubblica(pubblico, crea_app("RS"), utente=segretaria)


def test_non_si_pubblica_prima_dell_allineamento(crea_app, pubblico, segretaria):
    with pytest.raises(ValidationError, match="allineamento"):
        services.pubblica(pubblico, crea_app(allineata=False), utente=segretaria)


def test_previsti_e_raggiunti(app, onesignal, pubblico, segretaria, aggiorna, crea_capo):
    crea_capo(email="basta@example.org")
    onesignal.aggiungi("basta@example.org", disiscritta=True)
    aggiorna(app)
    [riga] = services.righe_segmenti(segretaria)
    [voce] = riga["voci"]
    assert int(voce["raggiunti"]) == int(voce["previsti"]) - 1
