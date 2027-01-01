from django.apps import AppConfig


class CentriConfig(AppConfig):
    name = "timone.centri"
    verbose_name = "Centri di costo"

    def ready(self) -> None:
        from timone.core.menu import Sezione, Voce, registra_sezione

        from .services import accede, gestisce

        registra_sezione(
            Sezione(
                "Centri di costo",
                "centri:panoramica",
                accede,
                40,
                (
                    Voce("Nuovo centro", "centri:nuovo", gestisce),
                    Voce("Importa da file", "centri:importa", gestisce),
                ),
                icona="diagram-3",
            )
        )
