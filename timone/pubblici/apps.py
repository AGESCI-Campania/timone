from django.apps import AppConfig


class PubbliciConfig(AppConfig):
    name = "timone.pubblici"
    verbose_name = "Pubblici"

    def ready(self) -> None:
        from timone.core.management.commands.scheduler import LAVORI

        from .services import scarta_anteprime_vecchie

        LAVORI.append(scarta_anteprime_vecchie)
