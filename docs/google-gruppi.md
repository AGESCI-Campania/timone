# Mailing list su Google Gruppi

Timone crea e tiene aggiornati i gruppi Google usati come mailing list. Questa guida è per chi
amministra il server e il dominio Google Workspace. Per usare le liste c'è il
[manuale per la segreteria](../manuale/mailing-list.md).

Finché questi passaggi non sono fatti la pagina **Mailing list** si apre, ma nessuna lista si accende.

> Stato: il collegamento è provato solo con un Google simulato. **Va provato dal vero (§ 5) prima di
> accendere le liste.** In particolare va confermato che il solo ruolo Groups Admin basti per creare i
> gruppi e cambiarne membri e impostazioni.

## Che cosa serve

- Un progetto Google Cloud, con il permesso di attivare le API e di creare account di servizio e chiavi.
- Un **superamministratore** del dominio Google Workspace (§ 2).
- Una **casella della segreteria sullo stesso dominio**, non un gruppo: sarà proprietaria di ogni
  lista. È ancora da decidere.

I nomi dei menù sono quelli della console in inglese: in italiano possono cambiare un po'.

**Un account di servizio solo per questo.** È un utente tecnico, senza casella né password, che si
identifica con una chiave. Questo può gestire tutti i gruppi del dominio: non si riusa quello di Drive,
così una chiave rubata non apre anche il resto e si può revocare da sola.

## 1. Google Cloud: account di servizio e chiave

### 1.1 Attivare le API

1. Aprire la [libreria delle API](https://console.cloud.google.com/apis/library) e controllare in alto
   che il progetto sia quello giusto.
2. Cercare **Admin SDK API** e premere **Enable**.
3. Fare lo stesso con **Groups Settings API**. Servono tutte e due.

### 1.2 Creare l'account di servizio

1. **IAM & Admin → [Service Accounts](https://console.cloud.google.com/iam-admin/serviceaccounts) →
   Create service account**.
2. Nome: per esempio `timone-mailing-list`.
3. **Create and continue**, poi saltare i passaggi facoltativi **senza assegnare ruoli**: quelli di
   Google Cloud non danno accesso ai gruppi di Workspace.
4. **Done**, e copiare l'indirizzo dell'account, che finisce con `.iam.gserviceaccount.com`.

### 1.3 Creare la chiave

1. Aprire l'account, scheda **Keys**, **Add key → Create new key**, tipo **JSON**.
2. Si scarica un file: è **l'unica copia**.

Chi ha quel file può agire su tutti i gruppi del dominio: mai nel repository, per email o in una chat. Se
si perde, dalla stessa scheda si elimina la chiave e se ne crea un'altra.

Se la creazione è bloccata, è una regola dell'organizzazione
(`iam.disableServiceAccountKeyCreation`): chi amministra i criteri può esentare il progetto
([istruzioni di Google](https://cloud.google.com/iam/docs/keys-create-delete)).

## 2. Google Workspace: il permesso sui gruppi

Da [admin.google.com](https://admin.google.com), con un superamministratore:

1. **Account → Admin roles**.
2. Sulla riga **Groups Admin** premere **Assign admin**.
3. **Assign service accounts**, incollare l'indirizzo del § 1.2, **Add**, **Assign role**.

Di solito vale quasi subito, ma può impiegare fino a 24 ore.

**Non serve la delega a livello di dominio** e non va data: l'account agisce con il proprio ruolo, non a
nome di una persona.

## 3. Configurazione sul server

In `/opt/timone/.env`, come utente `agesci`:

| Variabile | Valore |
| --- | --- |
| `GRUPPI_SERVICE_ACCOUNT_JSON` | la chiave su **una sola riga**, senza apici |
| `GRUPPI_SERVICE_ACCOUNT_FILE` | in alternativa, il percorso assoluto del file sul server |
| `GRUPPI_DOMINIO` | `agescicampania.net` |
| `GRUPPI_PROPRIETARIO` | la casella della segreteria, sullo stesso dominio |

Basta una delle prime due; se ci sono entrambe vale la prima.

**Con il file** (il modo più semplice): copiarlo sul server in una cartella fuori da `/opt/timone`,
leggibile solo da `agesci` (`chmod 600`), e scriverne il percorso. Docker lo mostra ai container in sola
lettura. Se il percorso è sbagliato Docker crea al suo posto una cartella vuota e Timone dice che le
credenziali non sono valide. Il file non entra nel backup notturno.

**Su una riga**: il file scaricato ne ha molte. Per averne una sola:

```bash
python3 -c 'import json,sys; print(json.dumps(json.load(sys.stdin),separators=(",",":")))' < NOME-DEL-FILE.json
```

Così la chiave entra anche negli archivi di backup, che contengono `.env`.

Poi:

```bash
cd /opt/timone && docker compose up -d
```

**Mai la chiave di produzione in sviluppo**: agirebbe sui gruppi veri.

## 4. Verifica

In **Mailing list** premere **Controlla il collegamento**. Legge soltanto e dice che cosa manca.

## 5. Prima prova

Partire da una lista piccola, con persone avvisate, e controllare:

1. **Accensione**: il gruppo nasce con l'indirizzo giusto e i membri attesi.
2. **Impostazioni** su [groups.google.com](https://groups.google.com): i membri possono uscire da soli,
   l'elenco lo vedono solo i gestori, il gruppo non compare nella rubrica del dominio.
3. **Profilo avvisi**: un membro non può scrivere alla lista; la risposta a un messaggio va al mittente.
4. **Profilo discussione**: un membro scrive a tutti; il messaggio di un estraneo aspetta l'approvazione.
5. **La casella proprietaria** non riceve copia dei messaggi.
6. **Uscita spontanea**: una persona lascia il gruppo; dopo **Aggiorna adesso** compare fra gli esclusi e
   non viene rimessa.
7. **Persona aggiunta a mano** su Google: dopo **Aggiorna adesso** resta nel gruppo.
8. **Lista temporanea** di prova: i membri arrivano; il gruppo si elimina a mano al termine della prova.

Solo dopo accendere le altre, una alla volta.

## 6. Dati personali

A Google arrivano solo gli indirizzi email dei membri, come iscritti ai gruppi. Prima di accendere le
liste controllare che l'informativa lo dica e che nella console di amministrazione siano accettati i
termini di Google sul trattamento dei dati.

Nei log compaiono solo il numero della lista e il tipo di errore: mai indirizzi, chiavi o risposte di
Google.

## Come funziona

- Le pagine non scrivono mai su Google. Lo fa il servizio `scheduler`: dopo ogni import confermato, quando
  cambia il pubblico di una lista, quando la segreteria preme **Aggiorna adesso** e ogni notte dopo le 3,
  impostazioni comprese. Un aggiornamento alla volta, con le uscite per ultime.
- Se verrebbe tolto più del 20% dei membri l'aggiornamento si ferma e avvisa la segreteria. Si ferma
  anche se da Google sono spariti insieme più di 5 membri e più del 20%: può essere un guasto.
- Dopo un errore si riprova da soli, dopo almeno 30 minuti.
- Un gruppo che sparisce da Google non viene ricreato da solo.
- Timone elimina un gruppo solo quando distrugge una lista temporanea che ha creato lui.
- Nella descrizione dei gruppi creati c'è un codice con cui Timone li riconosce: non va cancellato.

## Se qualcosa non va

| Messaggio | Che cosa fare |
| --- | --- |
| Timone non è collegato a Google | Manca la chiave (§ 3). |
| Manca la casella proprietaria, o non è del dominio | `GRUPPI_PROPRIETARIO` (§ 3). |
| Nel progetto Google Cloud va attivata «…» | Attivare quell'API (§ 1.1). Può servire qualche minuto. |
| Serve il ruolo «Groups Admin» | § 2, poi aspettare fino a 24 ore. |
| Google non accetta le credenziali | Chiave sbagliata, revocata o copiata a metà, o percorso del file errato (§ 1.3 e § 3). |
| Google non accetta la casella proprietaria | Controllare che esista e sia scritta bene. |
| Google non risponde | Nessuna azione: Timone riprova da solo. |
| Il gruppo non c'è più su Google | Se serve ancora, dalla pagina della lista premere **Spegni** e poi **Controlla e accendi**: ne nasce uno nuovo. |
| Una lista temporanea non è ancora distrutta | Risolvere il problema indicato; Timone riprova da solo. Fino ad allora i dati ci sono ancora. |
