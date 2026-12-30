from django.apps import AppConfig


class NoteSpeseConfig(AppConfig):
    name = "timone.note_spese"
    verbose_name = "Note spese"

    def ready(self) -> None:
        from timone.anagrafica.anonimizzazione import ANONIMIZZA_ANCHE, TRATTIENI
        from timone.bilanci.ganci import NOTE_LIQUIDATE
        from timone.centri.budget import FONTI_IMPEGNATO, FONTI_SPESO
        from timone.core import cose_da_fare
        from timone.core.management.commands.dati_iniziali import CARICAMENTI
        from timone.core.menu import Sezione, Voce, registra_sezione
        from timone.core.testi import registra_modello
        from timone.eventi.services import UNIONE

        from . import caricamento, compilazione, conti, visibilita
        from .compiti import da_fare
        from .interfacce import piattaforma
        from .testi import MODELLI
        from .transizioni import puo_cambiare_regola, sposta_evento

        CARICAMENTI.append(caricamento.note_spese)
        NOTE_LIQUIDATE.append(conti.totale_liquidato_evento)
        UNIONE.append(sposta_evento)
        FONTI_SPESO.append(conti.speso)
        FONTI_IMPEGNATO.append(conti.impegnato)

        for modello in MODELLI:
            registra_modello(modello)
        cose_da_fare.registra(da_fare)
        TRATTIENI.append(conti.capo_trattenuto)
        ANONIMIZZA_ANCHE.append(lambda capo: compilazione.cancella_iban_profilo(capo.pk))

        p = piattaforma()

        def capo(utente) -> bool:
            return p.capo_id(utente) is not None

        registra_sezione(
            Sezione(
                "Note spese",
                "note_spese:panoramica",
                visibilita.accede,
                20,
                (
                    Voce("Nuova nota", "note_spese:nuova", capo),
                    Voce("Il mio IBAN", "note_spese:profilo", capo),
                    Voce("Da lavorare", "note_spese:lavoro", visibilita.lavora),
                    Voce("Tutte le note", "note_spese:elenco", visibilita.vede_oltre_alle_proprie),
                    Voce("Nota per altri", "note_spese:nuova_per_altri", p.e_segreteria),
                    Voce("Chiusura dell'anno", "note_spese:chiusura", p.e_segreteria),
                    Voce("Impostazioni", "note_spese:impostazioni", puo_cambiare_regola),
                ),
            )
        )
