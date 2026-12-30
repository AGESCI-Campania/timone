"""Conservazione automatica (A-08): tempi, registro e pagina."""

import datetime
import os

from axes.models import AccessLog
from django.urls import reverse
from django.utils import timezone

from timone.anagrafica.anonimizzazione import anonimizza_scaduti
from timone.anagrafica.models import Censimento
from timone.core import conservazione
from timone.core.anno import anno_scout
from timone.core.log import NOME_FILE
from timone.core.models import RegistroConservazione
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
