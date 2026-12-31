"""Email del modulo: i testi si cambiano dalle impostazioni di Timone."""

from timone.core.testi import ModelloTesto, Variabile

_NOMI = {
    "nota_da_compilare": "Nota spese preparata dalla segreteria, da compilare",
    "nota_da_integrare": "Nota spese: serve un nuovo giustificativo",
    "nota_da_confermare": "Nota spese: correzione da confermare",
    "nota_respinta": "Nota spese respinta",
    "nota_approvata": "Nota spese approvata",
    "nota_rimandata": "Nota spese rimandata alla segreteria",
    "nota_liquidata": "Nota spese pagata",
    "nota_iban": "Nota spese: IBAN modificato dalla segreteria",
    "nota_decaduta": "Nota spese: bozza decaduta",
    "anticipo_iban": "Anticipo: IBAN modificato dalla segreteria",
    "anticipo_respinto": "Anticipo respinto",
    "anticipo_approvato": "Anticipo approvato",
    "anticipo_rimandato": "Anticipo rimandato alla segreteria",
    "anticipo_erogato": "Anticipo versato",
    "anticipo_annullato": "Anticipo annullato dalla segreteria",
    "anticipo_chiuso": "Anticipo: restituzione registrata",
    "note_promemoria": "Promemoria di note spese e anticipi da completare",
    "note_riepilogo": "Riepilogo per la segreteria e per chi autorizza",
}

MODELLI = [
    ModelloTesto(
        codice,
        nome,
        "{titolo}",
        "Ciao {nome},\n\n{testo}",
        {
            "titolo": Variabile("Che cosa è successo", "Nota 2027/0012: nota pagata"),
            "testo": Variabile("Dettagli", "Bonifico del 12/03/2027.\n\nEvento: Campo di prova"),
        },
    )
    for codice, nome in _NOMI.items()
]

_EVENTO = Variabile("Evento", "Campo di prova")
_SCADENZA = Variabile("Fino a quando vale il link", "12 marzo 2027")

MODELLI += [
    ModelloTesto(
        "nota_link",
        "Nota spese: link per compilarla senza account",
        "Compila la tua nota spese",
        "Ciao {nome},\n\nla segreteria regionale ti chiede di compilare la nota spese per «{evento}». "
        "Usa il pulsante qui sotto: non serve registrarsi. Tieni pronti l'IBAN e le foto degli "
        "scontrini.\n\n{messaggio}\n\nIl link vale fino al {scadenza} ed è personale: non inoltrarlo.",
        {
            "evento": _EVENTO,
            "messaggio": Variabile("Messaggio della segreteria", "Grazie per la relazione!"),
            "scadenza": _SCADENZA,
        },
    ),
    ModelloTesto(
        "nota_link_copia",
        "Nota spese: copia del link per la segreteria",
        "Copia del link mandato a {persona}",
        "Il link per compilare la nota spese per «{evento}» è stato mandato a {persona}. Vale fino al "
        "{scadenza}.\n\nSe la persona compila con il tuo aiuto usa il pulsante qui sotto. Il codice di "
        "conferma arriverà solo a lei.",
        {
            "persona": Variabile("Chi deve compilare", "Rossi Anna"),
            "evento": _EVENTO,
            "scadenza": _SCADENZA,
            "messaggio": Variabile("Messaggio della segreteria", "Grazie per la relazione!"),
        },
    ),
    ModelloTesto(
        "nota_codice",
        "Nota spese: codice per confermare l'invio",
        "Conferma la tua nota spese",
        "Ciao {nome},\n\nabbiamo ricevuto la {nota} per «{evento}». Per confermare che l'hai inviata tu "
        "scrivi questo codice nella pagina della nota:\n\n{codice}\n\nVale 24 ore. Se non hai inviato "
        "tu la nota, non scriverlo e avvisa subito la segreteria.",
        {
            "evento": _EVENTO,
            "nota": Variabile("La nota", "Nota 2027/0012"),
            "codice": Variabile("Codice di conferma", "123456", obbligatoria=True),
        },
    ),
]
