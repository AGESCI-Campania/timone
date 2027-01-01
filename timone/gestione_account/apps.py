from django.apps import AppConfig


class GestioneAccountConfig(AppConfig):
    name = "timone.gestione_account"
    label = "gestione_account"
    verbose_name = "Account e piattaforme"

    def ready(self) -> None:
        from django.core.checks import register

        from timone.accounts.permessi import gestisce_account
        from timone.core.menu import Sezione, registra_sezione

        from . import sessione  # noqa: F401  (revoca del token all'uscita)
        from .configurazione import controlla

        register(controlla)
        registra_sezione(
            Sezione(
                "Account e piattaforme",
                "gestione_account:elenco",
                gestisce_account,
                ordine=810,
                icona="key",
            )
        )
