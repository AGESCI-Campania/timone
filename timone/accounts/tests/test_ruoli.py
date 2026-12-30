"""Ruoli dagli incarichi, ruoli locali e deleghe: assegnazione, revoca, storico."""

import datetime

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.urls import reverse

from timone.accounts import permessi, ruoli
from timone.accounts.models import InvitoSestante, RichiestaAccesso, Ruolo, User
from timone.anagrafica.models import Incarico, TipoIncarico
from timone.centri.models import CentroDiCosto
from timone.core.models import Storico

pytestmark = pytest.mark.django_db
OGGI = datetime.date.today()
IERI, DOMANI = OGGI - datetime.timedelta(days=1), OGGI + datetime.timedelta(days=1)


def incarico(capo, codice="IRO", dal=IERI, al=None) -> Incarico:
    tipo, _ = TipoIncarico.objects.get_or_create(
        codice=codice, defaults={"nome": f"Tipo {codice}", "posti": "DIARCHIA"}
    )
    return Incarico.objects.create(capo=capo, tipo=tipo, dal=dal, al=al)


def tipi(utente) -> set[str]:
    return set(utente.ruoli.attivi().values_list("tipo", flat=True))


@pytest.fixture
def centro(db):
    return CentroDiCosto.objects.create(codice="FOCA", nome="Formazione Capi")


def test_ruoli_dagli_incarichi_ripetibile(crea_utente):
    utente = crea_utente()
    riga = incarico(utente.capo)
    incarico(utente.capo, "RR", al=IERI)  # concluso
    incarico(utente.capo, "ALTRO")
    ruoli.sincronizza_ruoli_da_incarichi()
    storico = Storico.objects.count()
    ruoli.sincronizza_ruoli_da_incarichi()
    assert tipi(utente) == {"IRO"}
    assert (Ruolo.objects.count(), Storico.objects.count()) == (1, storico)
    riga.al = DOMANI
    riga.save()
    ruoli.sincronizza_ruoli_da_incarichi()
    assert utente.ruoli.get().al == DOMANI
    riga.al = IERI
    riga.save()
    ruoli.sincronizza_ruoli_da_incarichi()
    assert tipi(utente) == set()
    assert Ruolo.objects.count() == 1  # chiuso, non cancellato


def test_incarico_segue_il_capo_se_cambia_account(crea_utente):
    vecchio, nuovo, segreteria = crea_utente(), crea_utente(), crea_utente("SEGRETERIA")
    capo = vecchio.capo
    incarico(capo)
    ruoli.sincronizza_ruoli_da_incarichi()
    from timone.accounts import collegamenti

    with pytest.raises(ValidationError):
        collegamenti.collega(nuovo, capo, da=segreteria)
    collegamenti.collega(nuovo, capo, da=segreteria, sposta=True)
    assert (tipi(vecchio), tipi(nuovo)) == (set(), {"IRO"})
    assert Storico.objects.filter(azione="account.scollegato").exists()


def test_ruolo_globale_non_assegnabile(crea_capo, crea_utente):
    for tipo in ("ADMIN", "SEGRETERIA", "IRO", "RR"):
        with pytest.raises(ValidationError):
            ruoli.assegna(crea_capo(), tipo, assegnato_da=crea_utente("SEGRETERIA"))


def test_assegna_e_revoca_ruolo_locale(crea_utente, crea_capo, centro):
    segreteria, capo = crea_utente("SEGRETERIA"), crea_capo()
    ruolo = ruoli.assegna(capo, "INCARICATO_CDC", assegnato_da=segreteria, centro=centro)
    assert ruolo.utente.email == capo.email
    assert ruolo.utente.invito.motivo == "RUOLO"
    assert permessi.centri_incaricato(ruolo.utente) == {centro.pk}
    with pytest.raises(ValidationError):  # doppione
        ruoli.assegna(capo, "INCARICATO_CDC", assegnato_da=segreteria, centro=centro)
    with pytest.raises(ValidationError):
        ruoli.assegna(capo, "INCARICATO_CDC", assegnato_da=segreteria)
    ruoli.revoca(ruolo, revocato_da=segreteria)
    # Effetto immediato, non a fine giornata; l'invito nato per il ruolo non serve più
    assert permessi.centri_incaricato(ruolo.utente) == frozenset()
    assert InvitoSestante.objects.get().stato == "REVOCATO"
    voce = Storico.objects.get(azione="ruolo.chiuso")
    assert (voce.utente, voce.id_oggetto) == (segreteria, str(ruolo.utente.pk))


def test_ruoli_automatici_non_revocabili_a_mano(crea_utente):
    segreteria = crea_utente("SEGRETERIA")
    with pytest.raises(ValidationError):
        ruoli.revoca(segreteria.ruoli.get(), revocato_da=segreteria)


def test_delega_a_tempo(crea_utente, crea_capo):
    iro = crea_utente("IRO")
    capo = crea_capo()
    delega = ruoli.delega(iro.ruoli.get(), capo, DOMANI, delegante=iro)
    assert delega is not None
    assert tipi(delega.utente) == {"IRO"}
    assert InvitoSestante.objects.get().utente == delega.utente
    # Chi ha ricevuto la delega non può delegare a sua volta
    assert ruoli.delegabili(delega.utente) == []
    with pytest.raises(ValidationError):
        ruoli.delega(delega, crea_capo(), DOMANI, delegante=delega.utente)
    # Vale fino al giorno indicato, compreso
    assert Ruolo.objects.attivi(DOMANI).filter(pk=delega.pk).exists()
    assert not Ruolo.objects.attivi(DOMANI + datetime.timedelta(days=1)).filter(pk=delega.pk)


def test_la_delega_finisce_con_il_ruolo(crea_utente, crea_capo):
    iro = crea_utente("IRO")
    ruolo = iro.ruoli.get()
    delega = ruoli.delega(ruolo, crea_capo(), DOMANI, delegante=iro)
    assert delega is not None
    Ruolo.objects.filter(pk=ruolo.pk).update(dal=IERI, al=IERI)
    assert tipi(delega.utente) == set()  # subito, anche senza il lavoro notturno
    ruoli.sincronizza_ruoli_da_incarichi()
    delega.refresh_from_db()
    assert delega.chiuso_il is not None


def test_deleghe_non_ammesse(crea_utente, crea_capo, centro):
    iro, altro = crea_utente("IRO"), crea_utente("RR")
    ruolo = iro.ruoli.get()
    ruolo.al = DOMANI
    ruolo.save()
    casi = [
        (ruolo, iro.capo, DOMANI, iro),  # a sé stessi
        (altro.ruoli.get(), crea_capo(), DOMANI, iro),  # ruolo di un altro
        (ruolo, crea_capo(), IERI, iro),  # già finita
        (ruolo, crea_capo(), DOMANI + datetime.timedelta(days=1), iro),  # oltre il ruolo
        (ruolo, crea_capo(attivo=False), DOMANI, iro),
    ]
    for r, capo, al, delegante in casi:
        with pytest.raises(ValidationError):
            ruoli.delega(r, capo, al, delegante=delegante)
    segreteria = crea_utente("SEGRETERIA")
    assert ruoli.delegabili(segreteria) == []


def test_delega_a_chi_non_ha_un_email_va_alla_segreteria(crea_utente, crea_capo):
    iro = crea_utente("IRO")
    capo = crea_capo(email="")
    assert ruoli.delega(iro.ruoli.get(), capo, DOMANI, delegante=iro) is None
    richiesta = RichiestaAccesso.objects.get()
    assert (richiesta.tipo, richiesta.capo, richiesta.richiesto_da) == ("DELEGA", capo, iro)
    assert not User.objects.filter(capo=capo).exists()


def test_il_database_rifiuta_deleghe_senza_fine(crea_utente):
    iro = crea_utente("IRO")
    with pytest.raises(IntegrityError), transaction.atomic():
        Ruolo.objects.create(
            utente=crea_utente(), tipo="IRO", origine="DELEGA", delegato_da=iro.ruoli.get()
        )


def test_pagina_deleghe(entra, crea_utente, crea_capo):
    iro, capo = crea_utente("IRO"), crea_capo()
    client, pagina = entra(iro), reverse("accounts:deleghe")
    dati = {
        "ruolo": iro.ruoli.get().pk,
        "codice_socio": capo.codice_socio,
        "cognome": "Sbagliato",
        "al": DOMANI.isoformat(),
    }
    assert "Nessun capo attivo" in client.post(pagina, dati).content.decode()
    client.post(pagina, {**dati, "cognome": capo.cognome.upper()})
    delega = Ruolo.objects.get(origine="DELEGA")
    assert capo.nome_completo in client.get(pagina).content.decode()
    # Un altro incaricato non può revocarla, chi l'ha data sì
    revoca = {"azione": "revoca", "ruolo": delega.pk}
    assert entra(crea_utente("IRO")).post(pagina, revoca).status_code == 404
    entra(iro).post(pagina, revoca)
    assert tipi(delega.utente) == set()


def test_solo_la_segreteria_gestisce_utenti_e_ruoli(entra, crea_utente, crea_capo):
    persona, capo = crea_utente(), crea_capo()
    pagine = [
        reverse("accounts:utenti"),
        reverse("accounts:utente", args=[persona.pk]),
        reverse("accounts:cerca_capo"),
        reverse("accounts:assegna_ruolo", args=[capo.pk]),
        reverse("accounts:richieste"),
        reverse("core:impostazioni"),
        reverse("core:testi"),
        reverse("core:testo", args=["avviso"]),
        reverse("core:informativa_modifica"),
    ]
    for tipo, atteso in {"IRO": 403, "RR": 403, "SEGRETERIA": 200, "ADMIN": 200}.items():
        client = entra(crea_utente(tipo))
        for pagina in pagine:
            assert client.get(pagina).status_code == atteso, (tipo, pagina)


def test_assegna_ruolo_dalla_pagina(entra, crea_utente, crea_capo):
    client, capo = entra(crea_utente("SEGRETERIA")), crea_capo()
    pagina = reverse("accounts:assegna_ruolo", args=[capo.pk])
    dati = {"tipo": "REDAZIONE_NEWSLETTER", "dal": OGGI.isoformat(), "email": crea_utente().email}
    assert "già di un altro account" in client.post(pagina, dati).content.decode()
    assert client.post(pagina, {**dati, "email": "nuova@example.org"}).status_code == 302
    assert permessi.e_redazione(User.objects.get(capo=capo))


def test_la_segreteria_non_gestisce_gli_amministratori(entra, crea_utente):
    admin, segreteria = crea_utente("ADMIN"), crea_utente("SEGRETERIA")
    pagina = reverse("accounts:utente", args=[admin.pk])
    assert entra(segreteria).post(pagina, {"azione": "disattiva"}).status_code == 403
    admin.refresh_from_db()
    assert admin.is_active
    # Né sé stessi
    propria = reverse("accounts:utente", args=[segreteria.pk])
    assert entra(segreteria).post(propria, {"azione": "disattiva"}).status_code == 403


def test_disattivare_chiude_le_sessioni(client, entra, crea_utente):
    from django.test import Client

    persona, segreteria = crea_utente(), crea_utente("SEGRETERIA")
    altra = Client()
    altra.force_login(persona, backend="timone.accounts.backends.SestanteBackend")
    assert altra.get(reverse("accounts:profilo")).status_code == 200
    entra(segreteria).post(reverse("accounts:utente", args=[persona.pk]), {"azione": "disattiva"})
    assert altra.get(reverse("accounts:profilo")).status_code == 302
