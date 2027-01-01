from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = "timone.core"
    label = "core"
    verbose_name = "Nucleo"

    def ready(self) -> None:
        from timone.accounts.permessi import e_amministratore, e_segreteria

        from . import (
            aggiornamenti,
            canali,
            collegamenti,
            conservazione,
            cose_da_fare,
            impostazioni,
            informativa,
            notifiche,
            storico,
        )
        from .management.commands.dati_iniziali import CARICAMENTI
        from .management.commands.scheduler import LAVORI
        from .menu import Sezione, Voce, registra_sezione
        from .testi import ModelloTesto, Variabile, registra_modello

        registra_modello(
            ModelloTesto(
                canali.GENERICO,
                "Avviso generico",
                "{titolo}",
                "Ciao {nome},\n\n{testo}",
                {
                    "titolo": Variabile("Titolo dell'avviso", "Nota da controllare"),
                    "testo": Variabile(
                        "Testo dell'avviso", "C'è una nota che aspetta te.", obbligatoria=True
                    ),
                },
            )
        )
        for canale in (canali.email, canali.push):
            if canale not in notifiche.CANALI:
                notifiche.CANALI.append(canale)
        CARICAMENTI.append(informativa.carica_prima_bozza)
        LAVORI.append(aggiornamenti.controllo_periodico)
        LAVORI.append(conservazione.giro_quotidiano)
        conservazione.registra_regola(
            conservazione.Regola("Log degli accessi", "12 mesi", conservazione.togli_accessi_vecchi)
        )
        conservazione.registra_regola(
            conservazione.Regola(
                "Storico delle operazioni",
                "10 anni dalla fine dell'anno scout",
                storico.elimina_scaduto,
            )
        )

        cose_da_fare.registra(collegamenti.cose_da_fare)

        for pannello in (
            impostazioni.Pannello(
                "Email",
                "Da dove partono le email, con una prova di invio.",
                "core:email",
                e_amministratore,
                4,
            ),
            impostazioni.Pannello(
                "Collegamenti",
                "Mailing list, copie su Drive, distanze, newsletter, inviti e avvisi degli errori.",
                "core:collegamenti",
                e_amministratore,
                5,
            ),
            impostazioni.Pannello(
                "Testi delle email",
                "Cambia i messaggi che Timone manda, con anteprima e ritorno all'originale.",
                "core:testi",
                e_segreteria,
                10,
            ),
            impostazioni.Pannello(
                "Informativa sulla privacy",
                "Prepara una nuova versione. La pubblica un amministratore.",
                "core:informativa_modifica",
                e_segreteria,
                20,
            ),
            impostazioni.Pannello(
                "Conservazione dei dati",
                "Quanto durano i dati e che cosa è già stato tolto.",
                "core:conservazione",
                e_segreteria,
                30,
            ),
            impostazioni.Pannello(
                "Aggiornamenti",
                "Versione installata e aggiornamento del server.",
                "core:aggiornamenti",
                e_amministratore,
                90,
            ),
        ):
            impostazioni.registra_pannello(pannello)
        registra_sezione(
            Sezione(
                "Impostazioni",
                "core:impostazioni",
                e_segreteria,
                ordine=900,
                voci=(
                    Voce("Email", "core:email", e_amministratore),
                    Voce("Collegamenti", "core:collegamenti", e_amministratore),
                    Voce("Testi delle email", "core:testi", e_segreteria),
                    Voce("Informativa", "core:informativa_modifica", e_segreteria),
                    Voce("Aggiornamenti", "core:aggiornamenti", e_amministratore),
                ),
                icona="gear",
            )
        )
