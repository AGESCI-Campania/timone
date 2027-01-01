from django.apps import AppConfig


class CoreConfig(AppConfig):
    name = "timone.core"
    label = "core"
    verbose_name = "Nucleo"

    def ready(self) -> None:
        from timone.accounts.permessi import e_segreteria

        from . import (
            aggiornamenti,
            canali,
            collegamenti,
            conservazione,
            cose_da_fare,
            impostazioni,
            informativa,
            notifiche,
            sezioni,
            storico,
        )
        from .management.commands.dati_iniziali import CARICAMENTI
        from .management.commands.scheduler import LAVORI
        from .menu import Sezione, registra_sezione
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

        for pannello in sezioni.PANNELLI:
            impostazioni.registra_pannello(pannello)
        registra_sezione(
            Sezione(
                "Impostazioni",
                "core:impostazioni",
                e_segreteria,
                ordine=900,
                icona="gear",
            )
        )
