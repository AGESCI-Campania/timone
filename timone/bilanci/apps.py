from django.apps import AppConfig


class BilanciConfig(AppConfig):
    name = "timone.bilanci"
    verbose_name = "Bilanci degli eventi"

    def ready(self) -> None:
        from timone.accounts.permessi import e_segreteria
        from timone.anagrafica.anonimizzazione import TRATTIENI
        from timone.core import cose_da_fare
        from timone.core.conservazione import Regola, registra_regola
        from timone.core.management.commands.scheduler import LAVORI
        from timone.core.menu import Sezione, Voce, registra_sezione
        from timone.core.storico import DURANO_QUANTO_L_OGGETTO
        from timone.eventi import services as eventi
        from timone.eventi.visibilita import vede_il_modulo

        from . import conservazione, services
        from .compiti import da_fare
        from .models import Bilancio, DocumentoGenerato
        from .promemoria import promemoria_scadenze
        from .transizioni import ricontrolla_compilatori

        services.collega()
        DURANO_QUANTO_L_OGGETTO.extend((Bilancio, DocumentoGenerato))
        eventi.SOGGETTI_CAMBIATI.append(ricontrolla_compilatori)
        eventi.CONTROLLI_MODIFICA.append(services.controlla_cambio_tipo)
        eventi.IMPEDIMENTI_UNIONE.append(services.impedimento_unione)
        TRATTIENI.append(services.capo_trattenuto)
        registra_regola(
            Regola(
                "Eventi, bilanci e loro documenti",
                "10 anni dalla fine dell'anno scout",
                conservazione.elimina_eventi_scaduti,
            )
        )
        cose_da_fare.registra(da_fare)
        LAVORI.append(promemoria_scadenze)
        registra_sezione(
            Sezione(
                "Eventi e bilanci",
                "bilanci:elenco",
                vede_il_modulo,
                30,
                (
                    Voce("Carica eventi", "eventi:carica", e_segreteria),
                    Voce("Eventi da convalidare", "eventi:da_convalidare", e_segreteria),
                    Voce("Deleghe da sistemare", "eventi:deleghe", e_segreteria),
                    Voce("Statistiche", "bilanci:statistiche", e_segreteria),
                    Voce("Tipi di evento", "eventi:tipi", e_segreteria),
                    Voce("Fondo gestione", "bilanci:fondi", e_segreteria),
                    Voce("Impostazioni", "eventi:impostazioni", e_segreteria),
                ),
                icona="calendar-event",
            )
        )
