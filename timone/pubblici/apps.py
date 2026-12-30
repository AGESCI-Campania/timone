from django.apps import AppConfig


class PubbliciConfig(AppConfig):
    name = "timone.pubblici"
    verbose_name = "Pubblici"

    def ready(self) -> None:
        from timone.core.conservazione import Regola, registra_regola
        from timone.core.management.commands.scheduler import LAVORI

        from .services import elimina_giovani_scaduti, scarta_anteprime_vecchie

        registra_regola(
            Regola("Rover e Scolte", "12 mesi dall'ultimo import", elimina_giovani_scaduti)
        )
        LAVORI.append(scarta_anteprime_vecchie)
