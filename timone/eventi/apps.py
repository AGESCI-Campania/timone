from django.apps import AppConfig


class EventiConfig(AppConfig):
    name = "timone.eventi"
    verbose_name = "Eventi"

    def ready(self) -> None:
        from timone.core.conservazione import Regola, registra_regola
        from timone.core.management.commands.dati_iniziali import CARICAMENTI
        from timone.core.management.commands.scheduler import LAVORI
        from timone.core.storico import DURANO_QUANTO_L_OGGETTO

        from .dati import carica_tipi
        from .importa import elimina_file_scaduti
        from .models import Evento
        from .services import chiudi_deleghe_scadute

        CARICAMENTI.append(carica_tipi)
        DURANO_QUANTO_L_OGGETTO.append(Evento)
        registra_regola(Regola("File degli import degli eventi", "30 giorni", elimina_file_scaduti))
        LAVORI.append(chiudi_deleghe_scadute)
