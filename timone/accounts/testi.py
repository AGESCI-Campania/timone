"""Testi delle email degli accessi, modificabili dalla segreteria (D-75)."""

from timone.core.testi import ModelloTesto, Variabile

MODELLI = (
    ModelloTesto(
        "invito_accesso",
        "Invito a entrare in Timone",
        "Il tuo accesso a Timone",
        """Ciao {nome},

{richiesto_da} ti ha dato accesso a Timone, la piattaforma amministrativa di AGESCI Regione Campania. Per entrare ti serve un account SSO AGESCI Campania.

Crealo da qui, scegliendo una password e il secondo fattore di sicurezza:
{link_invito}

Il link vale fino al {scadenza} ed è personale: non inoltrarlo.

Hai già un account SSO AGESCI Campania con questa email? Non serve crearne un altro: entra da {pagina_accesso}""",
        {
            "richiesto_da": Variabile("Chi ha chiesto l'invito", "Marta Bianchi"),
            "link_invito": Variabile(
                "Link per creare l'account", "https://sso.example.org/invito", obbligatoria=True
            ),
            "scadenza": Variabile("Fine della validità del link", "15/10/2027 alle 18:00"),
            "pagina_accesso": Variabile(
                "Pagina di accesso", "https://timone.example.org/accounts/login/"
            ),
        },
    ),
    ModelloTesto(
        "invito_non_partito",
        "Avviso alla segreteria: invito non partito",
        "Un invito non è partito",
        """Ciao {nome},

l'invito per {persona} non è partito. Motivo: {motivo}

Timone non riprova da solo: dalla scheda della persona puoi rimandarlo.""",
        {
            "persona": Variabile("Chi doveva ricevere l'invito", "Luca Verdi"),
            "motivo": Variabile("Che cosa non ha funzionato", "Sestante non è raggiungibile."),
        },
    ),
    ModelloTesto(
        "richieste_da_controllare",
        "Avviso alla segreteria: richieste di accesso",
        "Richieste di accesso da controllare",
        """Ciao {nome},

c'è almeno una nuova richiesta di accesso a Timone da controllare.""",
    ),
    ModelloTesto(
        "richiesta_rifiutata",
        "Richiesta di accesso non approvata",
        "La tua richiesta di accesso a Timone",
        """Ciao {nome},

la richiesta di accesso a Timone fatta con il tuo codice socio non è stata approvata. Motivo: {motivo}

Se non l'hai fatta tu non devi fare niente.""",
        {"motivo": Variabile("Motivo scritto dalla segreteria", "L'email non è corretta.")},
    ),
    ModelloTesto(
        "ruolo_assegnato",
        "Nuovo ruolo",
        "Hai un nuovo ruolo su Timone",
        "Ciao {nome},\n\nsu Timone ora hai questo ruolo: {ruolo}.",
        {"ruolo": Variabile("Ruolo assegnato", "Redazione newsletter")},
    ),
    ModelloTesto(
        "delega_ricevuta",
        "Delega ricevuta",
        "{delegante} ti ha dato una delega",
        """Ciao {nome},

{delegante} ti ha delegato su Timone come: {ruolo}. La delega vale fino al {fine}.""",
        {
            "delegante": Variabile("Chi ha dato la delega", "Marta Bianchi"),
            "ruolo": Variabile("Ruolo delegato", "Incaricato di centro di costo – Formazione"),
            "fine": Variabile("Ultimo giorno della delega", "30/06/2027"),
        },
    ),
    ModelloTesto(
        "conferma_email_avvisi",
        "Conferma dell'email per gli avvisi",
        "Conferma l'email per gli avvisi di Timone",
        """Ciao {nome},

per ricevere qui gli avvisi di Timone conferma l'indirizzo entro {giorni} giorni:
{link}

Se non l'hai chiesto tu ignora questo messaggio.""",
        {
            "link": Variabile(
                "Link di conferma", "https://timone.example.org/conferma", obbligatoria=True
            ),
            "giorni": Variabile("Giorni di validità", "3"),
        },
    ),
)
