# Manuale dell'amministratore

L'amministratore può fare tutto quello che fa la segreteria. Qui c'è solo quello che fa in più. Il ruolo si
dà su Sestante, come quello di segreteria.

## Aggiornare Timone dal sito

Apri «Impostazioni» → «Aggiornamenti». Vedi la «Versione installata» e l'ultima pubblicata, con le
«Novità».

1. Premi «Controlla ora».
2. Se c'è una versione nuova premi «Aggiorna a…». Devi essere entrato da meno di 5 minuti: altrimenti premi
   «conferma con SSO AGESCI Campania» e torni qui.
3. Lascia la pagina aperta. Timone resta fermo per qualche minuto e la pagina riprende da sola.
4. Controlla l'esito. Il dettaglio è in «Registro».

- Prima di aggiornare, il server salva il database. Se qualcosa non va, torna alla versione di prima. Se non
  riesce a farlo in sicurezza, il sito resta in manutenzione: serve chi amministra il server.
- «Annulla la richiesta» funziona solo finché il server non ha iniziato. Anche qui devi essere entrato da meno
  di 5 minuti.
- Se leggi che l'aggiornamento dalla pagina non è attivo, lo deve installare chi amministra il server.
- Non si può aggiornare mentre usi Timone al posto di un'altra persona.

## Stato delle piattaforme

La voce «Piattaforme» dice cosa va aggiornato in tutte le piattaforme regionali: vedi
[Stato delle piattaforme](stato-piattaforme.md). La vede anche chi ha il ruolo «Amministratore tecnico».

## Manutenzione

Durante un aggiornamento, o quando la attiva chi amministra il server, il sito mostra «Manutenzione in
corso». La pagina riprova da sola ogni pochi secondi e quando torni su Timone; c'è anche «Riprova ora».
Non c'è un pulsante nel sito per attivarla.

## Accesso di emergenza

Serve solo quando Sestante non risponde. Lo gestisce chi amministra il server, con un secondo fattore
obbligatorio.

## Email

Apri «Impostazioni» → «Email». Finché non è configurata **nessuna email parte**: lo vedi anche in «Da
fare», nella pagina iniziale.

1. Scegli un modo e compila i suoi campi:
   - «Google Workspace (consigliato)»: «Casella mittente», «Nome del mittente» e il file della chiave.
   - «Server SMTP»: server, porta, sicurezza, utente, password e mittente.
2. Premi «Salva e usa…». Vale l'ultimo modo salvato.
3. Premi «Invia un'email di prova». Arriva all'indirizzo dei tuoi avvisi. Se non parte leggi il motivo.

- Come preparare la chiave di Google o i dati del server: [guida all'invio delle email](https://github.com/AGESCI-Campania/timone/blob/main/docs/email.md).
- Se cambi server o utente devi riscrivere la password.
- «Nessuna» sicurezza vuol dire che messaggi e password viaggiano in chiaro: evitala.
- «Spegni l'invio» ferma tutte le email. I dati restano salvati.
- Puoi fare al massimo 5 prove all'ora.

### Provare senza mandare email vere

Premi «Usa Mailpit». Da quel momento nessuna email arriva ai destinatari: si fermano tutte in Mailpit, una
casella di prova sul server. Tu e la segreteria vedete l'avviso nella pagina iniziale.

- Per leggerle premi «Leggi le email». Le vedono solo gli amministratori, e non mentre usi Timone al posto di
  un'altra persona. Per vedere quelle nuove ricarica la pagina.
- Restano 7 giorni, al massimo 500.
- Notifiche, newsletter, mailing list e inviti di Sestante restano veri.
- Per tornare all'invio vero salva «Google Workspace» o «Server SMTP», con i dati già inseriti, e spunta
  «Confermo: da adesso le email arrivano davvero ai destinatari». Le email finite in Mailpit non ripartono:
  prima di cambiare guarda quali inviti vanno rimandati.

## Collegamenti

Apri «Impostazioni» → «Collegamenti». Per ogni servizio vedi se è «configurato».

| Collegamento | Che cosa inserire |
| --- | --- |
| Mailing list su Google Gruppi | dominio, casella proprietaria e [chiave](https://github.com/AGESCI-Campania/timone/blob/main/docs/google-gruppi.md) |
| Copie delle note spese su Google Drive | identificativo del Drive e [chiave](https://github.com/AGESCI-Campania/timone/blob/main/docs/google-drive.md) |
| Distanze stradali | la chiave di OpenRouteService |
| Avvisi di disiscrizione dalla newsletter | il segreto: «Genera un segreto nuovo», poi [copialo su OneSignal](https://github.com/AGESCI-Campania/timone/blob/main/docs/newsletter.md) |
| Inviti su Sestante | il token degli inviti |
| Avvisi degli errori | gli indirizzi di chi deve sapere che una pagina si è interrotta, uno per riga |

- Chiavi, password e segreti **non si rileggono**. Un campo vuoto lascia quello di prima. Per cancellarlo usa
  «Togli».
- Ogni collegamento con Google vuole un account di servizio diverso.
- Le modifiche valgono subito e restano nello storico, senza i valori.
- Non si può modificare mentre usi Timone al posto di un'altra persona.

## Newsletter: app e chiavi

Apri «Newsletter» → «App e chiavi», oppure «Impostazioni» → «Newsletter».

1. Premi «Aggiungi un'app».
2. Scrivi nome, identificativo dell'app, destinatari (capi oppure Rover e Scolte) e «Chiave dell'app». Serve
   la chiave della singola app, non quella dell'organizzazione.
3. Premi «Salva», poi «Prova il collegamento».
4. Su OneSignal usa l'«Indirizzo per gli avvisi di disiscrizione» mostrato nella pagina.

La chiave non si rilegge: scrivila solo per cambiarla. «Sospendi» ferma un'app, «Riattiva» la riprende. Poi
la segreteria fa l'[allineamento](newsletter.md).

## Note spese

- **Riepilogo per email**: «Impostazioni» → «Note spese». Scegli i «Giorni» e «Dalle ore».
  Senza giorni il riepilogo non parte.
- **Categorie e tariffe**: «Note spese» → «Impostazioni». Vedi la [guida](verifica-note.md).

## Altre cose da amministratore

- Pubblicare l'[informativa](impostazioni.md).
- Autorizzare una nota o un anticipo al posto di chi manca. Resta scritto che l'hai fatto tu.
