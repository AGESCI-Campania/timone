from django.apps import AppConfig


class EventiConfig(AppConfig):
    name = "timone.eventi"
    verbose_name = "Eventi"

    def ready(self) -> None:
        from timone.core.management.commands.dati_iniziali import CARICAMENTI
        from timone.core.management.commands.scheduler import LAVORI

        from .dati import carica_tipi
        from .services import chiudi_deleghe_scadute

        CARICAMENTI.append(carica_tipi)
        LAVORI.append(chiudi_deleghe_scadute)
