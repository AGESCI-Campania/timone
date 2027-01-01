from django.apps import AppConfig


class NewsletterConfig(AppConfig):
    name = "timone.newsletter"
    verbose_name = "Newsletter"

    def ready(self) -> None:
        from timone.accounts.permessi import e_amministratore, e_segreteria
        from timone.anagrafica.anonimizzazione import ANONIMIZZA_ANCHE
        from timone.core import cose_da_fare
        from timone.core.conservazione import Regola, registra_regola
        from timone.core.impostazioni import Pannello, registra_pannello
        from timone.core.management.commands.scheduler import LAVORI
        from timone.core.menu import Sezione, Voce, registra_sezione
        from timone.core.testi import ModelloTesto, Variabile, registra_modello
        from timone.gruppi_google.aggiornamento import senza_traccia
        from timone.pubblici.services import gestisce_pubblici

        from .iscritti import dimentica
        from .services import da_fare, stato_delle_app
        from .sincronizzazione import aggiorna_newsletter, pulisci
        from .statistiche import elimina_scaduti

        registra_modello(
            ModelloTesto(
                "newsletter",
                "Newsletter da controllare",
                "{titolo}",
                "Ciao {nome},\n\n{testo}",
                {
                    "titolo": Variabile("Che cosa è successo", "Newsletter «Capi» da controllare"),
                    "testo": Variabile(
                        "Spiegazione", "L'aggiornamento toglierebbe 120 iscritti su 400.", True
                    ),
                },
            )
        )
        registra_sezione(
            Sezione(
                "Newsletter",
                "newsletter:panoramica",
                gestisce_pubblici,
                50,
                (
                    Voce("Pubblici", "pubblici:elenco", gestisce_pubblici),
                    Voce("Segmenti", "newsletter:segmenti", gestisce_pubblici),
                    Voce("Statistiche", "newsletter:statistiche", gestisce_pubblici),
                    Voce("Statistiche per persona", "newsletter:persone", e_segreteria),
                ),
                icona="envelope-paper",
            )
        )
        registra_pannello(
            Pannello(
                "Newsletter",
                "App di OneSignal, chiavi e prova del collegamento.",
                "newsletter:elenco_app",
                e_amministratore,
                50,
                stato_delle_app,
                guida="manuale:amministratore#newsletter-app-e-chiavi",
            )
        )
        cose_da_fare.registra(da_fare)
        registra_regola(
            Regola("Statistiche della newsletter per persona", "24 mesi", elimina_scaduti)
        )
        ANONIMIZZA_ANCHE.append(dimentica)
        for lavoro in (pulisci, aggiorna_newsletter):
            LAVORI.append(senza_traccia(lavoro))
