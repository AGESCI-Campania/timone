# Stato delle piattaforme

Guida per chi ha il ruolo «Amministratore tecnico» e per gli amministratori. Il ruolo si dà su Sestante: se te
l'hanno appena dato, esci da Timone e rientra. Apre solo «Piattaforme» e gli aggiornamenti: non mostra soci, note
spese né bilanci.

## Leggere il quadro

Apri «Piattaforme». Ogni riga è una piattaforma; in cima ci sono quelle che chiedono qualcosa.

| Scritta | Che cosa vuol dire |
| --- | --- |
| A posto | tutto è all'ultima versione |
| Da aggiornare | c'è una versione più recente |
| Rimandato | qualcuno ha scelto di parlarne più avanti |
| Non disponibile | il dato non si legge: **non** vuol dire che è aggiornato |
| Backup da controllare | l'ultimo backup ha più di 2 giorni |

Il server si legge da solo ogni ora, le ultime versioni una volta al giorno. Dopo un aggiornamento premi **«Controlla
ora»**: in pochi secondi la pagina mostra i dati nuovi. Le ultime versioni si ricontrollano al massimo ogni 10 minuti. Sul
telefono si vede solo ciò che chiede attenzione: il resto è nella pagina della piattaforma.

## Occuparsi di una voce

Premi il nome della piattaforma. Per ogni voce da aggiornare puoi:

- **«Me ne occupo io»**: gli altri vedono il tuo nome. «Non me ne occupo più» la libera; lo può fare chiunque nel gruppo.
- **«Copia la richiesta»**: un testo pronto per chi sviluppa la piattaforma. Timone non lo manda da solo.
- **«Non importante»**: scrivi il motivo e quando riparlarne, al massimo fra sei mesi. Vale solo per quella versione: se ne
  esce un'altra la voce torna. «Torna a mostrarla» annulla.

Le date di fine supporto arrivano da [endoflife.date](https://endoflife.date): prima di agire controllale sul sito
ufficiale. In fondo alla pagina lo storico dice chi ha fatto cosa.

## Aggiornare

- **Timone, Plancia e Tana**: premi «Apri Aggiornamenti» e prosegui lì. Per Timone vedi
  [Aggiornare Timone dal sito](amministratore.md#aggiornare-timone-dal-sito).
- **Sestante e frontend**: solo dal terminale del server, con il comando da copiare.
- **Applicativi** (PostgreSQL, Redis, nginx…): non c'è un pulsante. Li aggiorna chi sviluppa la piattaforma: usa «Copia la
  richiesta».

## Avvisi

Ricevi un'email il sabato mattina, solo se c'è qualcosa di nuovo, e una subito se manca un backup da più di 2 giorni. Per
non riceverle premi «Spegni gli avvisi» in fondo al quadro.
