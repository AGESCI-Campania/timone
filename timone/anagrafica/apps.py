from django.apps import AppConfig


class AnagraficaConfig(AppConfig):
    name = "timone.anagrafica"
    verbose_name = "Anagrafica"

    def ready(self) -> None:
        from timone.accounts.permessi import e_segreteria
        from timone.core.conservazione import Regola, registra_regola
        from timone.core.management.commands.dati_iniziali import CARICAMENTI
        from timone.core.management.commands.scheduler import LAVORI
        from timone.core.menu import Sezione, Voce, registra_sezione
        from timone.core.storico import DURANO_QUANTO_L_OGGETTO

        from .anonimizzazione import anonimizza_scaduti, elimina_esterni_scaduti
        from .importazione import elimina_file_scaduti
        from .incarichi import carica_tipi_iniziali
        from .models import BeneficiarioEsterno

        CARICAMENTI.append(carica_tipi_iniziali)
        DURANO_QUANTO_L_OGGETTO.append(BeneficiarioEsterno)  # la scadenza si legge da lì
        LAVORI.append(elimina_file_scaduti)
        registra_regola(
            Regola(
                "Capi non più censiti, senza documenti contabili",
                "24 mesi dalla fine dell'ultimo anno di censimento",
                anonimizza_scaduti,
            )
        )
        registra_regola(
            Regola(
                "Beneficiari non soci senza note né anticipi",
                "24 mesi dall'ultima modifica",
                elimina_esterni_scaduti,
            )
        )
        registra_regola(Regola("File degli import dei capi", "30 giorni", elimina_file_scaduti))
        voci = (
            ("Capi", "anagrafica:capi"),
            ("Incarichi regionali", "anagrafica:incarichi"),
            ("Zone", "organizzazione:zone"),
            ("Gruppi", "organizzazione:gruppi"),
            ("Beneficiari esterni", "anagrafica:esterni"),
            ("Possibili doppioni", "anagrafica:doppioni"),
            ("Import da BuonaStrada", "anagrafica:import_elenco"),
        )
        registra_sezione(
            Sezione(
                "Anagrafica",
                "anagrafica:panoramica",
                e_segreteria,
                10,
                tuple(Voce(etichetta, url, e_segreteria) for etichetta, url in voci),
                icona="people",
            )
        )
