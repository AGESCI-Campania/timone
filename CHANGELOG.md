# Changelog

Formato: una sezione `## vX.Y.Z — AAAA-MM-GG` per release (la legge `scripts/aggiorna.sh` per
mostrare le novità). Le variabili nuove di `.env.template` vanno indicate qui.

## Non rilasciato

## v1.6.0 — 2027-01-02

Nessuna variabile nuova in `.env` e nessun passo a mano. Chi ha un ruolo di Sestante può dover confermare l'accesso
subito dopo l'aggiornamento.

### Cambiato

- Amministratori, segreteria e tecnici: i permessi che arrivano da Sestante valgono 4 ore, poi Timone chiede di
  confermare l'accesso. Dopo 30 giorni senza entrare si fermano anche le email di gestione.
- Ruoli e incarichi che danno un ruolo: quelli per sé li assegna un'altra persona della segreteria o un amministratore.
- Aggiornamenti: anche per annullare una richiesta bisogna essere entrati da meno di 5 minuti.

### Manutenzione

- Script: tolto il passaggio provvisorio per l'aggiornamento dalla v1.3.3. Chi parte da quella versione o da una
  precedente attivi la lettura delle piattaforme con il comando di `docs/installazione.md` § 13.

## v1.5.0 — 2027-01-02

Nessuna variabile nuova in `.env`. **Un passo a mano**, per un utente sudoer: attivare «Controlla ora» con il comando
stampato da `aggiorna.sh` (se si aggiorna dal web è nel registro; vedi `docs/installazione.md` § 13).

### Novità

- «Piattaforme»: il pulsante «Controlla ora» rilegge subito il server e le ultime versioni pubblicate.

## v1.4.1 — 2027-01-02

Nessuna variabile nuova in `.env`. Chi non ha ancora installato la v1.4.0 segua anche il suo passo a mano.

### Correzioni

- Aggiornamenti: il nome di chi ha chiesto un aggiornamento lo vedono solo gli amministratori, non il ruolo tecnico.
- Piattaforme: nello storico c'è il nome della persona e non la sua email.

## v1.4.0 — 2027-01-02

Nessuna variabile nuova in `.env`. **Un passo a mano**, per un utente sudoer: attivare la lettura delle piattaforme
con il comando stampato da `aggiorna.sh` (se si aggiorna dal web è nel registro; vedi `docs/installazione.md` § 13).

### Novità

- «Piattaforme»: versioni, linee guida, tema, applicativi e ultimo backup di tutte le piattaforme regionali, con «Me ne
  occupo io», «Non importante» e la richiesta da copiare per chi sviluppa.
- Ruolo «Amministratore tecnico», dal gruppo `tecnici` di Sestante: apre solo «Piattaforme» e gli Aggiornamenti.
- Email il sabato mattina se c'è qualcosa di nuovo da aggiornare, e subito se manca un backup da più di 2 giorni. Ognuno
  può spegnerle.

## v1.3.3 — 2027-01-02

Nessuna variabile nuova in `.env` e nessun passo a mano.

### Novità

- Piè di pagina: le versioni «App» (la pagina aperta) e «Server» (quella installata), per chi ha fatto l'accesso.

## v1.3.2 — 2027-01-01

Nessuna variabile nuova in `.env` e nessun passo a mano.

### Novità

- Menù: il nome di un modulo apre la sua pagina principale, la freccetta mostra le sottovoci. «Panoramica» non c'è
  più nei sottomenù; con il menù compresso l'icona porta alla pagina del modulo.
- Pagina di manutenzione e pagina senza rete: pulsante «Riprova ora», utile nell'app installata. La prima riprova
  anche da sola ogni 10 secondi e quando si torna su Timone.

## v1.3.1 — 2027-01-01

Nessuna variabile nuova in `.env` e nessun passo a mano.

### Corretto

- Il percorso in cima alle pagine è una fascia a tutta larghezza sotto la testata, sopra il menù. Resta visibile
  mentre si scorre e sta sempre su una riga; sul telefono mostra la barchetta, la pagina superiore e quella attuale.

## v1.3.0 — 2027-01-01

Nessuna variabile nuova in `.env` e nessun passo a mano.

### Novità

- La pagina iniziale suggerisce di installare Timone come app: i passaggi su iPhone e iPad, un pulsante su Android
  e computer. Chi lo chiude non lo vede più; resta nel profilo, sotto «Notifiche push».

- Dopo un aggiornamento le pagine rimaste aperte si ricaricano da sole. Se c'è un modulo scritto a metà compare
  solo un avviso con «Aggiorna». Le pagine aperte prima di questa versione vanno ricaricate a mano, l'ultima volta.
- «Da sapere»: le novità che chiedono di fare qualcosa compaiono una volta nella pagina iniziale, a chi riguardano,
  con «Ho capito». La prima ricorda ad amministratori e segreteria di controllare l'email della segreteria.
- Impostazioni: ogni sezione e ogni collegamento ha il link al punto giusto della guida.
- In cima a tutte le pagine interne il percorso, per esempio «Pagina iniziale › Anagrafica › Capi», al posto dei
  link «Torna a…».
- Una barchetta al posto della casetta per la pagina iniziale, e icone nel piè di pagina.

### Corretto

- Pagina iniziale: spazio fra i messaggi, per esempio quello dopo l'accesso, e «Da fare».

## v1.2.0 — 2027-01-01

Nessuna variabile nuova in `.env`. Nel compose c'è un servizio in più, `mailpit`: lo scarica e lo avvia
`scripts/aggiorna.sh`.

### Novità

- Impostazioni → Email: nuovo modo «Mailpit (prova)». Tutte le email si fermano sul server e le leggono solo
  gli amministratori. Un avviso nella pagina iniziale lo ricorda ad amministratori e segreteria; per tornare
  all'invio vero serve una conferma.
- Pagina iniziale: «Da fare» con numeri e urgenze e «Tutte le funzioni», divise per argomento. Sul telefono
  «Da fare» parte chiuso e si apre un argomento alla volta.
- Le pagine principali dei moduli aprono con i numeri che contano, pulsanti con icona e messaggi più chiari
  quando un elenco è vuoto.
- Account e piattaforme: un riquadro per ogni piattaforma, con icona, accesso e ruoli.

### Cambiato

- Impostazioni: una pagina sola a sezioni, con lo stato accanto al titolo. Ogni sezione si salva da sola.
- Testata con la ruota di Timone; emblema, manuale, privacy e contatti nel piè di pagina, che ora sta sempre in
  fondo. L'email della segreteria compare se è scritta in Impostazioni.
- Il manuale si apre anche dal proprio account, in fondo al menù.
- Chi ha un ruolo ma non è collegato a un capo non vede più un avviso.
- Tema regionale 3.0.0a11.

### Corretto

- Cognome ripetuto nel nome di chi entra con Sestante; i nomi già salvati si correggono con l'aggiornamento.

## v1.1.1 — 2027-01-01

### Corretto

- Manuale: la pagina «Account e piattaforme» mancava dall'indice e il manuale nuovo non si pubblicava.

## v1.1.0 — 2027-01-01

### Novità

- Account e piattaforme: chi gestisce gli account di Sestante vede chi può entrare dove e con quali ruoli, in
  sola lettura. Spenta finché non si configura (variabili facoltative `SESTANTE_ACCOUNT_*` e `RUOLI_*`).

### Cambiato

- Menù a sinistra, con un gruppo aperto alla volta; sul computer si può comprimere alle sole icone.
- In fondo al menù c'è il proprio account: profilo, avvisi, IBAN, deleghe e uscita.
- Caratteri e librerie arrivano da Timone: le pagine non contattano più Google Fonts né jsDelivr, e
  l'informativa di partenza non li cita più. Chi ne ha già pubblicata una la aggiorna dal sito.

## v1.0.0 — 2027-01-01

Prima versione.

### Novità

- Impianto della piattaforma: impostazioni, utente identificato dall'email, tema regionale, app
  installabile, pagine d'errore e di manutenzione, scheduler.
- Colore del sito: lo stesso viola dell'icona.
- Icona dell'app: ruota di timone con l'emblema di AGESCI Campania.
- Anagrafica dei capi con import da BuonaStrada, possibili doppioni, zone, gruppi, incarichi regionali e
  beneficiari esterni.
- Accesso di emergenza per un solo superutente, con secondo fattore obbligatorio.
- Accesso con Sestante, con foto del profilo; ruoli globali dai gruppi di Sestante, ruoli dagli
  incarichi regionali, ruoli assegnati dalla segreteria e deleghe a tempo.
- Richiesta di accesso dei capi, inviti su Sestante, collegamento al codice socio.
- Profilo con email per gli avvisi e notifiche push; impersonificazione per assistenza.
- Testi delle email modificabili, informativa con versioni (testo approvato già caricato), impostazioni, cose da fare
  nella pagina iniziale.
- Aggiornamento dal web per gli amministratori, spento finché non si installa sul server.
- Centri di costo ad albero, budget per anno scout con speso, impegnato e residuo, import da Excel.
- Note spese: compilazione dal telefono, rimborsi chilometrici, giustificativi, verifica,
  autorizzazione singola o doppia, pagamento, PDF con i giustificativi, chiusura dell'anno.
- Note spese compilate senza account, con un link via email e un codice di conferma.
- Email e servizi collegati configurabili dal sito: Google Workspace o SMTP, con email di prova; mailing
  list, Drive, distanze, newsletter, inviti e avvisi degli errori. Chiavi e password sono cifrate.
- Eventi: creazione, import da Excel con anteprima, capicampo, deleghe, convalida e unione.
- Bilanci degli eventi: preventivo e consuntivo, PDF come il modello nazionale, dichiarazione sul saldo,
  promemoria delle scadenze, statistiche.
- Anticipi: richiesta, verifica, autorizzazione, versamento; si scalano da soli dalla nota spese
  dell'evento e ciò che avanza si restituisce.
- Promemoria ai capi per note e anticipi aperti; riepilogo alla segreteria e a chi autorizza.
- Report delle note spese ed esportazione in Excel e CSV.
- Copia delle note pagate e dei giustificativi su un Drive condiviso, spenta finché non si configura.
- Conservazione automatica: i dati scaduti si eliminano da soli, con un registro senza nomi.
- Manuale d'uso per ruolo, con schermate.
- Compose di produzione e di sviluppo, script di installazione, aggiornamento e backup, CI.
- Pubblici: chi riceve una comunicazione, scelto per zona, gruppo, branca, anno e incarico.
- Rover e Scolte: import dal file «Ricerca Soci» di BuonaStrada, solo dai 16 anni e con il consenso.
- Mailing list su Google Gruppi, aggiornate da sole dopo ogni import e ogni notte.
- Liste temporanee per Esploratori e Guide legate a un evento, distrutte un mese dopo la chiusura.
- Newsletter: iscritti di OneSignal aggiornati dall'anagrafica, allineamento iniziale, pubblici pubblicati
  come segmenti, statistiche. Chi si disiscrive non viene mai reiscritto nella stessa app.

### Correzioni

- Tabelle e riquadri più chiari per chi usa un lettore di schermo.

### Variabili nuove in `.env.template`

Tutte: è la prima versione del file. Email e servizi collegati non stanno in `.env`: si configurano da
Impostazioni (guida per le email: `docs/email.md`).
