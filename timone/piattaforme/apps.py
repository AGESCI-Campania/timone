from django.apps import AppConfig


class PiattaformeConfig(AppConfig):
    name = "timone.piattaforme"
    label = "piattaforme"
    verbose_name = "Stato delle piattaforme"

    def ready(self) -> None:
        from timone.accounts.permessi import e_amministratore, e_tecnico
        from timone.core.management.commands.scheduler import LAVORI
        from timone.core.menu import Sezione, Voce, registra_sezione
        from timone.core.testi import registra_modello

        from . import avvisi, fonti

        for modello in avvisi.MODELLI:
            registra_modello(modello)
        LAVORI.extend([fonti.controllo_periodico, avvisi.giro])
        registra_sezione(
            Sezione(
                "Piattaforme",
                "piattaforme:quadro",
                e_tecnico,
                ordine=820,
                icona="clipboard-check",
                voci=(
                    # Gli amministratori la trovano in «Impostazioni», chiusa a chi è solo tecnico
                    Voce(
                        "Aggiornamenti di Timone",
                        "core:aggiornamenti",
                        lambda utente: e_tecnico(utente) and not e_amministratore(utente),
                    ),
                ),
            )
        )
