"""Conservazione automatica (A-08): tempi, registro e pagina."""

import datetime
import os

from axes.models import AccessLog
from django.urls import reverse
from django.utils import timezone

from timone.accounts.anonimizzazione import anonimizza_account_scaduti, elimina_richieste_vecchie
from timone.accounts.models import RichiestaAccesso, Ruolo, User
from timone.anagrafica.anonimizzazione import anonimizza_scaduti
from timone.anagrafica.models import BeneficiarioEsterno, Censimento
from timone.core import conservazione
from timone.core.anno import anno_scout
from timone.core.log import NOME_FILE
from timone.core.models import RegistroConservazione, Storico
from timone.core.storico import elimina_scaduto, registra
from timone.pubblici.models import SocioGiovane
from timone.pubblici.services import elimina_giovani_scaduti


def _giorni_fa(giorni):
    return timezone.now() - datetime.timedelta(days=giorni)


def test_capi_dopo_24_mesi_dall_ultimo_anno(crea_capo):
    ancora, scaduto, attivo = crea_capo(attivo=False), crea_capo(attivo=False), crea_capo()
    Censimento.objects.filter(codice__capo=ancora).update(anno_scout=anno_scout() - 2)
    Censimento.objects.filter(codice__capo__in=[scaduto, attivo]).update(
        anno_scout=anno_scout() - 3
    )
    assert anonimizza_scaduti() == 1
    for capo in (ancora, scaduto, attivo):
        capo.refresh_from_db()
    assert scaduto.anonimizzato_il and not ancora.anonimizzato_il and not attivo.anonimizzato_il
    assert anonimizza_scaduti() == 0


def test_rover_e_scolte_dopo_12_mesi(crea_capo):
    gruppo = crea_capo().censimento.gruppo
    for n, giorni in enumerate((360, 370)):
        SocioGiovane.objects.create(
            codice_socio=str(n),
            nome="Nome",
            cognome=str(giorni),
            sesso="F",
            gruppo=gruppo,
            data_nascita=datetime.date(2008, 1, 1),
            anno_scout=anno_scout(),
            ultimo_import_il=_giorni_fa(giorni),
        )
    assert elimina_giovani_scaduti() == 1
    assert SocioGiovane.objects.get().cognome == "360"


def test_log_degli_accessi_dopo_12_mesi(db, settings, tmp_path):
    settings.LOG_DIR = tmp_path
    for nome, giorni in ((NOME_FILE, 400), (f"{NOME_FILE}.1", 300), (f"{NOME_FILE}.2", 400)):
        (tmp_path / nome).write_text("riga")
        momento = _giorni_fa(giorni).timestamp()
        os.utime(tmp_path / nome, (momento, momento))
        voce = AccessLog.objects.create(username="x")
        AccessLog.objects.filter(pk=voce.pk).update(attempt_time=_giorni_fa(giorni))
    assert conservazione.togli_accessi_vecchi() == 3  # due accessi e un file
    assert {f.name for f in tmp_path.iterdir()} == {NOME_FILE, f"{NOME_FILE}.1"}


def test_account_senza_capo_dopo_24_mesi(crea_capo):
    def crea(nome, giorni, **campi):
        return User.objects.create_user(
            f"{nome}@example.org", first_name="Ada", last_login=_giorni_fa(giorni), **campi
        )

    recente, vecchio = crea("recente", 700), crea("vecchio", 740)
    di_un_capo, con_ruolo = crea("capo", 740, capo=crea_capo()), crea("ruolo", 740)
    emergenza = User.objects.create_superuser("emergenza@example.org", last_login=_giorni_fa(740))
    mai_entrato = User.objects.create_user("mai@example.org")
    # Da Sestante il ruolo si aggiorna solo entrando: a chi lascia la segreteria resterebbe sempre
    Ruolo.objects.create(utente=vecchio, tipo="SEGRETERIA", origine="SESTANTE")
    Ruolo.objects.create(utente=con_ruolo, tipo="REDAZIONE_NEWSLETTER", origine="SEGRETERIA")
    registra("prova", utente=vecchio)

    assert anonimizza_account_scaduti() == 1
    for utente in (recente, di_un_capo, con_ruolo, emergenza, mai_entrato):
        utente.refresh_from_db()
        assert utente.is_active and "@example.org" in utente.email
    vecchio.refresh_from_db()
    assert not vecchio.is_active and not vecchio.first_name and "vecchio" not in vecchio.email
    assert not vecchio.ruoli.attivi().exists()
    assert Storico.objects.get(azione="prova").utente == vecchio
    assert anonimizza_account_scaduti() == 0


def test_richieste_decise_dopo_12_mesi(db):
    vecchia, recente, in_attesa = (
        RichiestaAccesso.objects.create(tipo="ACCESSO", codice_socio=str(n), stato=stato)
        for n, stato in enumerate(("RIFIUTATA", "APPROVATA", "APERTA"))
    )
    for riga, decisa in ((vecchia, 370), (recente, 360)):
        RichiestaAccesso.objects.filter(pk=riga.pk).update(decisa_il=_giorni_fa(decisa))
    RichiestaAccesso.objects.update(ricevuta_il=_giorni_fa(800))
    registra("richiesta.rifiutata", vecchia, descrizione="Motivo con un nome")
    assert elimina_richieste_vecchie() == 1
    assert set(RichiestaAccesso.objects.all()) == {recente, in_attesa}
    assert not Storico.objects.exists()


def test_storico_dopo_10_anni(crea_capo):
    esterno = BeneficiarioEsterno.objects.create(nome="Ada", cognome="Neri")
    registra("recente")
    registra("senza_oggetto")
    registra("di_un_capo", crea_capo())
    registra("esterno.creato", esterno)
    # Dieci anni scout interi: mai prima di dieci anni, al massimo undici
    Storico.objects.update(quando=_giorni_fa(366 * 11))
    Storico.objects.filter(azione="recente").update(quando=_giorni_fa(3650))
    assert elimina_scaduto() == 2
    assert set(Storico.objects.values_list("azione", flat=True)) == {"recente", "esterno.creato"}
    esterno.delete()
    assert elimina_scaduto() == 1


def test_giro_registro_e_pagina(crea_utente, entra, monkeypatch, caplog):
    def fallisce():
        raise ValueError("anna@example.org")

    giri = []
    monkeypatch.setattr(conservazione, "_REGOLE", {})
    monkeypatch.setattr(conservazione, "_ultimo_giro", None)
    conservazione.registra_regola(conservazione.Regola("A rotta", "1 mese", fallisce))
    conservazione.registra_regola(
        conservazione.Regola("Buona", "2 mesi", lambda: giri.append(1) or 5)
    )
    conservazione.registra_regola(conservazione.Regola("Vuota", "3 mesi", lambda: 0))
    conservazione.giro_quotidiano()
    conservazione.giro_quotidiano()
    assert len(giri) == 1  # una volta al giorno
    assert [(v.dati, v.quanti) for v in RegistroConservazione.objects.all()] == [("Buona", 5)]
    assert "A rotta" in caplog.text and "anna@example.org" not in caplog.text
    pagina = reverse("core:conservazione")
    assert "Buona: 5" in entra(crea_utente("SEGRETERIA")).get(pagina).content.decode()
    assert entra(crea_utente("IRO")).get(pagina).status_code == 403
