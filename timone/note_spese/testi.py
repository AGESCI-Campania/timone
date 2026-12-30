"""Email del modulo: i testi si cambiano dalle impostazioni di Timone."""

from timone.core.testi import ModelloTesto, Variabile

_NOMI = {
    "nota_da_integrare": "Nota spese: serve un nuovo giustificativo",
    "nota_da_confermare": "Nota spese: correzione da confermare",
    "nota_respinta": "Nota spese respinta",
    "nota_approvata": "Nota spese approvata",
    "nota_rimandata": "Nota spese rimandata alla segreteria",
    "nota_liquidata": "Nota spese pagata",
    "nota_iban": "Nota spese: IBAN modificato dalla segreteria",
    "nota_decaduta": "Nota spese: bozza decaduta",
}

MODELLI = [
    ModelloTesto(
        codice,
        nome,
        "{titolo}",
        "Ciao {nome},\n\n{testo}",
        {
            "titolo": Variabile("Che cosa è successo", "Nota 2027/0012: nota pagata"),
            "testo": Variabile(
                "Dettagli della nota", "Bonifico del 12/03/2027.\n\nEvento: Campo di prova"
            ),
        },
    )
    for codice, nome in _NOMI.items()
]
