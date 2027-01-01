from django.apps import AppConfig


class GruppiGoogleConfig(AppConfig):
    name = "timone.gruppi_google"
    verbose_name = "Mailing list"

    def ready(self) -> None:
        from timone.accounts.permessi import e_segreteria
        from timone.anagrafica.anonimizzazione import ANONIMIZZA_ANCHE
        from timone.core.conservazione import Regola, registra_regola
        from timone.core.management.commands.scheduler import LAVORI
        from timone.core.menu import Sezione, Voce, registra_sezione
        from timone.core.testi import ModelloTesto, Variabile, registra_modello
        from timone.eventi.services import UNIONE
        from timone.pubblici.services import SOLO_SEGRETERIA, gestisce_pubblici

        from .aggiornamento import aggiorna_liste, senza_traccia
        from .membri import dimentica_capo
        from .services import usa_il_pubblico, vede_liste
        from .temporanee import (
            avvisa_scadenze,
            distruggi_scadute,
            scarta_file_vecchi,
            sposta_evento,
        )

        registra_modello(
            ModelloTesto(
                "mailing_list",
                "Mailing list da controllare",
                "{titolo}",
                "Ciao {nome},\n\n{testo}",
                {
                    "titolo": Variabile(
                        "Che cosa è successo", "Mailing list «Zona» da controllare"
                    ),
                    "testo": Variabile(
                        "Spiegazione", "L'aggiornamento toglierebbe 12 membri su 40.", True
                    ),
                },
            )
        )
        registra_sezione(
            Sezione(
                "Mailing list",
                "gruppi_google:elenco",
                vede_liste,
                60,
                (
                    Voce("Pubblici", "pubblici:elenco", gestisce_pubblici),
                    Voce("Rover e Scolte", "pubblici:giovani", e_segreteria),
                ),
                icona="at",
            )
        )
        UNIONE.append(sposta_evento)
        # Le distrugge `distruggi_scadute`, che avvisa anche la segreteria: qui solo per la pagina
        registra_regola(
            Regola(
                "Liste temporanee: gruppo, ragazzi e file caricati",
                "un mese dopo la data di chiusura",
                lambda: 0,
            )
        )
        ANONIMIZZA_ANCHE.append(dimentica_capo)
        SOLO_SEGRETERIA.append(usa_il_pubblico)
        for lavoro in (scarta_file_vecchi, avvisa_scadenze, distruggi_scadute, aggiorna_liste):
            LAVORI.append(senza_traccia(lavoro))
