from django.apps import AppConfig


class GruppiGoogleConfig(AppConfig):
    name = "timone.gruppi_google"
    verbose_name = "Mailing list"

    def ready(self) -> None:
        from timone.accounts.permessi import e_segreteria
        from timone.core.management.commands.scheduler import LAVORI
        from timone.core.menu import Sezione, Voce, registra_sezione
        from timone.pubblici.services import SOLO_SEGRETERIA, gestisce_pubblici

        from .aggiornamento import aggiorna_liste, senza_traccia
        from .services import usa_il_pubblico, vede_liste
        from .temporanee import avvisa_scadenze, distruggi_scadute, scarta_file_vecchi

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
            )
        )
        SOLO_SEGRETERIA.append(usa_il_pubblico)
        for lavoro in (scarta_file_vecchi, avvisa_scadenze, distruggi_scadute, aggiorna_liste):
            LAVORI.append(senza_traccia(lavoro))
