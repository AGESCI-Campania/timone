from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = "timone.accounts"
    label = "accounts"
    verbose_name = "Accessi"

    def ready(self) -> None:
        from timone.anagrafica.anonimizzazione import ANONIMIZZA_ANCHE, TRATTIENI
        from timone.anagrafica.incarichi import DOPO_INCARICO
        from timone.core import cose_da_fare
        from timone.core.conservazione import Regola, registra_regola
        from timone.core.management.commands.scheduler import LAVORI
        from timone.core.menu import Sezione, Voce, registra_sezione
        from timone.core.testi import registra_modello

        from .anonimizzazione import (
            anonimizza_account,
            anonimizza_account_scaduti,
            elimina_richieste_vecchie,
            ha_ruoli,
        )
        from .compiti import da_fare
        from .permessi import e_segreteria
        from .richieste import verifica_ricevute
        from .ruoli import sincronizza_ruoli_da_incarichi
        from .testi import MODELLI

        for modello in MODELLI:
            registra_modello(modello)
        LAVORI.extend([sincronizza_ruoli_da_incarichi, verifica_ricevute])
        DOPO_INCARICO.append(lambda capo: sincronizza_ruoli_da_incarichi())
        TRATTIENI.append(ha_ruoli)
        ANONIMIZZA_ANCHE.append(anonimizza_account)
        registra_regola(
            Regola(
                "Account non collegati a un capo",
                "24 mesi dall'ultimo accesso",
                anonimizza_account_scaduti,
            )
        )
        registra_regola(
            Regola(
                "Richieste di accesso già decise",
                "12 mesi dalla decisione",
                elimina_richieste_vecchie,
            )
        )
        cose_da_fare.registra(da_fare)
        registra_sezione(
            Sezione(
                "Accessi",
                "accounts:utenti",
                e_segreteria,
                ordine=800,
                voci=(
                    Voce("Richieste", "accounts:richieste", e_segreteria),
                    Voce("Assegna un ruolo", "accounts:cerca_capo", e_segreteria),
                ),
            )
        )
