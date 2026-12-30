from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = "timone.accounts"
    label = "accounts"
    verbose_name = "Accessi"

    def ready(self) -> None:
        from timone.core import cose_da_fare
        from timone.core.management.commands.scheduler import LAVORI
        from timone.core.menu import Sezione, Voce, registra_sezione
        from timone.core.testi import registra_modello

        from .compiti import da_fare
        from .permessi import e_segreteria
        from .richieste import verifica_ricevute
        from .ruoli import sincronizza_ruoli_da_incarichi
        from .testi import MODELLI

        for modello in MODELLI:
            registra_modello(modello)
        LAVORI.extend([sincronizza_ruoli_da_incarichi, verifica_ricevute])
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
