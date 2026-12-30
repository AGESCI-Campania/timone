from django.apps import AppConfig


class NoteSpeseConfig(AppConfig):
    name = "timone.note_spese"
    verbose_name = "Note spese"

    def ready(self) -> None:
        from timone.centri.budget import FONTI_IMPEGNATO, FONTI_SPESO
        from timone.core.management.commands.dati_iniziali import CARICAMENTI
        from timone.core.menu import Sezione, Voce, registra_sezione

        from . import caricamento, conti, visibilita
        from .interfacce import piattaforma
        from .transizioni import puo_cambiare_regola

        CARICAMENTI.append(caricamento.note_spese)
        FONTI_SPESO.append(conti.speso)
        FONTI_IMPEGNATO.append(conti.impegnato)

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
                    Voce("Eventi da convalidare", "note_spese:eventi", p.e_segreteria),
                    Voce("Chiusura dell'anno", "note_spese:chiusura", p.e_segreteria),
                    Voce("Impostazioni", "note_spese:impostazioni", puo_cambiare_regola),
                ),
            )
        )
