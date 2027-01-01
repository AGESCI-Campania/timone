# Invio delle email

Timone manda inviti, avvisi e promemoria. Da dove partono lo decide un amministratore in **Impostazioni →
Email**. Finché non è configurato **nessuna email parte**.

Ci sono due modi per spedire: **Google Workspace**, consigliato, oppure un **server SMTP** qualsiasi. Un
terzo, **Mailpit**, serve solo per le prove: le email non escono (§ 3).

> Stato: i due modi per spedire sono provati solo con servizi simulati. **Vanno provati dal vero** con il pulsante
> «Invia un'email di prova» prima della produzione.

## 1. Google Workspace

Un **account di servizio** (un utente tecnico, senza casella né password) spedisce a nome di una casella
del dominio, per esempio quella della segreteria. Non c'è nessuna password di persona da conservare e un
cambio di password della casella non ferma l'invio.

Servono un progetto Google Cloud e un **superamministratore** di Google Workspace. I nomi dei menù sono
quelli in inglese.

**Un account di servizio solo per questo.** Può spedire a nome di **qualsiasi** casella del dominio: per
questo non si riusa quello delle mailing list o di Drive. Timone rifiuta un account già usato altrove.

### 1.1 Google Cloud: API, account e chiave

1. Nella [libreria delle API](https://console.cloud.google.com/apis/library), controllato in alto il
   progetto, attivare **Gmail API**.
2. **IAM & Admin → [Service Accounts](https://console.cloud.google.com/iam-admin/serviceaccounts) → Create
   service account**, per esempio `timone-email`, **senza assegnare ruoli**.
3. Aprire l'account e copiare il **Client ID** numerico (**Unique ID**): serve al § 1.2. Non è l'indirizzo.
4. Scheda **Keys → Add key → Create new key**, tipo **JSON**. Il file scaricato è **l'unica copia**: mai nel
   repository, per email o in una chat.

### 1.2 Google Workspace: la delega

Da [admin.google.com](https://admin.google.com), con un superamministratore:

1. **Security → Access and data control → API controls**.
2. Nel riquadro **Domain wide delegation**, **Manage Domain Wide Delegation → Add new**.
3. **Client ID**: il numero del § 1.1.
4. **OAuth scopes**: **solo** questo.

   ```
   https://www.googleapis.com/auth/gmail.send
   ```

5. **Authorize**.

Con questo solo ambito l'account può spedire, non leggere la posta. Di solito vale dopo qualche minuto, ma
può servire fino a 24 ore.

### 1.3 In Timone

**Impostazioni → Email → Google Workspace**:

| Campo | Valore |
| --- | --- |
| Casella mittente | una casella vera del dominio, con Gmail attivo; non un gruppo |
| Nome del mittente | per esempio `Timone` |
| Chiave dell'account di servizio | il file `.json` |

**Salva e usa Google Workspace**, poi **Invia un'email di prova**. Alla fine cancellare il file dal computer.

I messaggi spediti si trovano nella posta inviata della casella. Valgono i
[limiti di invio di Gmail](https://support.google.com/a/answer/166852) per quella casella.

### 1.4 Cambiare la chiave

1. Google Cloud, scheda **Keys**: creare una chiave nuova senza eliminare la vecchia.
2. Caricarla in Timone e mandare un'email di prova.
3. Solo dopo eliminare la vecchia.

Se una chiave può essere finita in mani sbagliate: eliminarla **subito** da Google Cloud, poi crearne
un'altra.

## 2. Server SMTP

**Impostazioni → Email → Server SMTP**, con i dati di chi fornisce la posta:

| Campo | Valore |
| --- | --- |
| Server | solo il nome, per esempio `smtp.example.org` |
| Porta e sicurezza | di solito **587 con STARTTLS** oppure **465 con SSL/TLS** |
| Utente e password | quelli della casella o del servizio; vuoti se il server non chiede l'accesso |
| Nome con cui Timone si presenta | di solito vuoto. Alcuni server (relay) vogliono un nome di dominio completo: `segreteria.agescicampania.net` |
| Indirizzo del mittente | un indirizzo che il server permette di usare |

- **Sicurezza «Nessuna»**: messaggi e password viaggiano in chiaro. Solo per un server sulla stessa macchina
  o rete protetta.
- Se cambiano server o utente la password va riscritta: quella vecchia non viene mai mandata a un altro
  server.

Perché i messaggi non finiscano nella posta indesiderata, il dominio del mittente deve autorizzare quel
server (SPF e DKIM): lo configura chi gestisce il DNS, seguendo le istruzioni del fornitore.

## 3. Mailpit, per le prove

**Impostazioni → Email → Usa Mailpit**. Da quel momento **tutte** le email di Timone si fermano in Mailpit,
sul server, e nessun destinatario le riceve: avvisi, promemoria, inviti, conferme, email di prova e avvisi
degli errori. Il servizio è sempre acceso con Timone: sul server non c'è niente da impostare.

- **Chi lo vede**: amministratori e segreteria leggono nella pagina iniziale «Le email non escono: vanno a
  Mailpit». Le email le leggono solo gli amministratori, mai mentre usano Timone al posto di un'altra persona:
  contengono inviti e link di conferma.
- **Quanto restano**: 7 giorni, al massimo 500. Si perdono quando il container viene ricreato, per esempio con
  un aggiornamento che cambia la versione di Mailpit.
- **Resta vero tutto il resto**: notifiche push, newsletter, mailing list di Google e inviti creati su
  Sestante.
- **Se Mailpit non risponde** l'email non parte e si vede l'errore. Timone non ripiega mai sull'invio vero.
- **Tornare all'invio vero**: salvare Google Workspace o il server SMTP, i cui dati sono rimasti, spuntando la
  conferma. Le email finite in Mailpit **non ripartono**: gli inviti vanno rimandati. La pagina di Mailpit si
  apre solo finché è il modo in uso: annotare prima che cosa va rimandato.

Nella pagina di Mailpit, in inglese:

- le email nuove non compaiono da sole: **ricaricare la pagina**. L'aggiornamento in diretta (WebSocket) non
  passa da Timone;
- **Link Check** dà un errore apposta: farebbe aprire dal server gli indirizzi scritti nelle email. Sono
  chiusi anche l'inoltro a un destinatario vero e l'invio;
- immagini e caratteri presi da altri siti non si vedono, e gli allegati che non sono immagini si scaricano;
- per tornare a Timone si usa il tasto «Indietro» del browser.

## 4. Come funziona

- La configurazione si rilegge a ogni invio: una modifica vale subito, anche per i lavori in background.
- Chiave e password sono cifrate nel database con `TIMONE_CHIAVE_CIFRATURA` e non si possono rileggere. Se
  quella variabile cambia vanno inserite di nuovo.
- Il mittente è sempre quello configurato.
- Un'email che non parte non blocca l'operazione e non si ripete da sola: nel log resta il tipo di errore,
  mai l'indirizzo o il testo. Un invito non partito si vede nella pagina dell'utente e si può rimandare.
- In sviluppo le email vanno sempre in console o al Mailpit di `docker-compose.dev.yml`, qualunque cosa sia
  configurata; la pagina di Mailpit dentro Timone lì non risponde.

Dal server si può provare anche così:

```bash
docker compose exec web uv run python manage.py sendtestemail <indirizzo>
```

## 5. Se qualcosa non va

| Messaggio | Che cosa fare |
| --- | --- |
| L'account di servizio non può spedire per questo dominio | Delega mancante, con l'ambito sbagliato o con l'indirizzo al posto del Client ID (§ 1.2). Aspettare fino a 24 ore. |
| Google non accetta la casella mittente o la chiave | La casella non esiste, o la chiave è stata eliminata. Può dipendere anche dall'orologio del server. |
| Google non accetta la chiave | Chiave di un account disattivato o eliminato: crearne una nuova (§ 1.4). |
| Nel progetto Google Cloud va attivata «Gmail API» | § 1.1. Può servire qualche minuto. |
| Google ha rifiutato il messaggio | La casella non ha Gmail attivo, o il messaggio non è valido. |
| Google non risponde | Riprovare dopo qualche minuto; se continua, controllare che il server possa uscire verso `oauth2.googleapis.com` e `gmail.googleapis.com`. |
| Il server non accetta utente e password | Alcuni servizi vogliono una password creata apposta per le applicazioni. |
| Il collegamento sicuro non riesce, o il server chiude il collegamento | Porta e sicurezza non corrispondono: 587 con STARTTLS, 465 con SSL/TLS. |
| Il certificato del server non è valido | Usare il nome del server indicato dal fornitore, non un altro nome o l'indirizzo IP. |
| Mailpit non risponde | Sul server: `docker compose ps mailpit` e `docker compose logs mailpit`; `docker compose up -d` lo riaccende. |
| Il server non risponde o non si trova | Nome sbagliato, o il server di Timone non può uscire su quella porta. |

## Riferimenti

Letti il 31/12/2026: [invio con Gmail API](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/send),
[errori di Gmail API](https://developers.google.com/workspace/gmail/api/guides/handle-errors),
[delega a livello di dominio](https://developers.google.com/identity/protocols/oauth2/service-account).
