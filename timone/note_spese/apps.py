from django.apps import AppConfig


class NoteSpeseConfig(AppConfig):
    name = "timone.note_spese"
    verbose_name = "Note spese"

    def ready(self) -> None:
        from timone.anagrafica.anonimizzazione import ANONIMIZZA_ANCHE, TRATTIENI
        from timone.bilanci.ganci import NOTE_LIQUIDATE
        from timone.centri.budget import FONTI_IMPEGNATO, FONTI_SPESO
        from timone.core import cose_da_fare
        from timone.core.conservazione import Regola, registra_regola
        from timone.core.impostazioni import Pannello, registra_pannello
        from timone.core.management.commands.dati_iniziali import CARICAMENTI
        from timone.core.management.commands.scheduler import LAVORI
        from timone.core.menu import Sezione, Voce, registra_personale, registra_sezione
        from timone.core.storico import DURANO_QUANTO_L_OGGETTO
        from timone.core.testi import registra_modello
        from timone.eventi.services import UNIONE

        from . import (
            anticipi,
            caricamento,
            conservazione,
            conti,
            copie,
            promemoria,
            riepilogo,
            visibilita,
        )
        from .compiti import da_fare
        from .interfacce import piattaforma
        from .models import Anticipo, NotaSpese
        from .testi import MODELLI
        from .transizioni import DOPO_LIQUIDAZIONE, puo_cambiare_regola, sposta_evento

        CARICAMENTI.append(caricamento.note_spese)
        DURANO_QUANTO_L_OGGETTO.extend((NotaSpese, Anticipo))
        NOTE_LIQUIDATE.append(conti.totale_liquidato_evento)
        UNIONE.extend((sposta_evento, anticipi.sposta_evento))  # prima le note
        FONTI_SPESO.append(conti.speso)
        FONTI_IMPEGNATO.extend((conti.impegnato, conti.impegnato_anticipi))
        DOPO_LIQUIDAZIONE.append(copie.accoda)
        anticipi.DOPO_RESTITUZIONE.append(copie.accoda)
        LAVORI.extend((promemoria.promemoria, promemoria.riepilogo, copie.copie_su_drive))

        for modello in MODELLI:
            registra_modello(modello)
        cose_da_fare.registra(da_fare)
        TRATTIENI.append(conti.capo_trattenuto)
        ANONIMIZZA_ANCHE.append(lambda capo: conservazione.dimentica_capo(capo.pk))
        registra_regola(
            Regola(
                "Note spese, anticipi, giustificativi e loro copie su Drive",
                "10 anni dalla fine dell'anno scout",
                conservazione.elimina_documenti_scaduti,
            )
        )
        registra_regola(
            Regola(
                "IBAN salvati nel profilo",
                "24 mesi dall'ultimo censimento o, per chi non è socio, dall'ultima richiesta",
                conservazione.elimina_iban_scaduti,
            )
        )

        p = piattaforma()

        registra_pannello(
            Pannello(
                "Note spese",
                "Riepilogo delle note spese: un'email alla segreteria e a chi autorizza con ciò che "
                "aspetta. Parte solo se c'è qualcosa da fare.",
                "note_spese:riepilogo",
                p.e_amministratore,
                60,
                riepilogo.stato,
                riepilogo.modulo,
                riepilogo.salva,
                guida="manuale:amministratore#note-spese",
            )
        )

        def capo(utente) -> bool:
            return p.capo_id(utente) is not None

        registra_personale(40, Voce("Il mio IBAN", "note_spese:profilo", capo, "bank"))
        registra_sezione(
            Sezione(
                "Note spese",
                "note_spese:panoramica",
                visibilita.accede,
                20,
                (
                    Voce("Nuova nota", "note_spese:nuova", capo),
                    Voce("Anticipi", "note_spese:anticipi", visibilita.accede),
                    Voce("Da lavorare", "note_spese:lavoro", visibilita.lavora),
                    Voce("Tutte le note", "note_spese:elenco", visibilita.vede_oltre_alle_proprie),
                    Voce("Nota per altri", "note_spese:nuova_per_altri", p.e_segreteria),
                    Voce("Anticipo per altri", "note_spese:anticipo_per_altri", p.e_segreteria),
                    Voce("Report", "note_spese:report", p.e_segreteria),
                    Voce("Copie su Drive", "note_spese:copie", p.e_segreteria),
                    Voce("Chiusura dell'anno", "note_spese:chiusura", p.e_segreteria),
                    Voce("Impostazioni", "note_spese:impostazioni", puo_cambiare_regola),
                ),
                icona="receipt",
            )
        )
