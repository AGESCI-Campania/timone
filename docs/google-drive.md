# Copie delle note spese su Google Drive

Dopo il pagamento Timone copia il PDF della nota e i giustificativi su un Drive condiviso. Questa guida è
per chi amministra Timone e Google Workspace.

Finché questi passaggi non sono fatti Timone funziona lo stesso: le note pagate restano in coda e le
copie partono da sole quando il collegamento c'è.

> Stato: il collegamento è provato solo con un Drive simulato. **Va provato dal vero (§ 4).** In
> particolare va confermato che cartelle e file si creino alla radice del Drive condiviso con gli
> identificativi chiesti prima a Google, e che la cancellazione definitiva riesca.

## Che cosa serve

- Un progetto Google Cloud, con il permesso di attivare le API e di creare account di servizio e chiavi.
- Un **Drive condiviso usato solo per queste copie**. Un account di servizio non ha spazio proprio: in una
  cartella normale, anche se condivisa, il caricamento non riesce.

I nomi dei menù della console di Google Cloud sono quelli in inglese.

**Un account di servizio solo per questo.** Non si riusa quello delle mailing list o delle email: una chiave rubata non
deve aprire anche il resto.

## 1. Google Cloud: account di servizio e chiave

1. Nella [libreria delle API](https://console.cloud.google.com/apis/library) attivare
   **Google Drive API**.
2. **IAM & Admin → [Service Accounts](https://console.cloud.google.com/iam-admin/serviceaccounts) →
   Create service account**, per esempio `timone-copie`, **senza assegnare ruoli**. Copiare l'indirizzo.
3. Aprire l'account, scheda **Keys**, **Add key → Create new key**, tipo **JSON**. Il file scaricato è
   l'unica copia: mai nel repository, per email o in una chat.

Non serve la delega a livello di dominio e non va data.

## 2. Il Drive condiviso

1. Creare un Drive condiviso, per esempio «Timone, note spese».
2. In **Gestisci membri** aggiungere l'indirizzo dell'account di servizio come **Gestore**. Con un ruolo
   più basso le copie riescono, ma alla scadenza Timone non può cancellarle.
3. Aggiungere le sole persone della segreteria che devono leggere le copie, come **Visualizzatore**.
   Nei PDF ci sono nomi, spostamenti e targhe.
4. Se l'aggiunta è rifiutata, il Drive condiviso o il dominio non accettano membri esterni: l'account di
   servizio risulta esterno e va consentito.
5. L'identificativo del Drive è l'ultima parte dell'indirizzo, dopo `/folders/`.

L'account vede solo i Drive condivisi di cui è membro: non aggiungerlo ad altri.

## 3. Configurazione in Timone

Da amministratore: **Impostazioni → Collegamenti → Copie delle note spese su Google Drive**.

| Campo | Valore |
| --- | --- |
| Identificativo del Drive condiviso | l'ultima parte del suo indirizzo (§ 2) |
| Chiave dell'account di servizio | il file `.json` del § 1 |

La chiave si conserva cifrata e non si può rileggere: la pagina mostra solo l'indirizzo dell'account. Timone
rifiuta un account già usato per le email o per le mailing list. Dopo averla caricata, cancellare il file dal
computer. La modifica vale subito, senza riavvii.

**Mai la chiave di produzione in sviluppo.**

## 4. Prima prova

1. Registrare il pagamento di una nota e aspettare qualche minuto.
2. In **Note spese → Copie su Drive** la nota deve risultare «Copiata».
3. Sul Drive controllare le cartelle e aprire il PDF e un giustificativo.
4. Controllare che non ci siano cartelle o file doppi dopo un secondo pagamento.

## Come funziona

- Le cartelle sono «anno scout / centro di costo / numero della nota». Nei nomi di cartelle e file non c'è
  mai il nome di una persona.
- Il pagamento non aspetta Drive. Le copie le fa il servizio `scheduler`, una nota alla volta.
- Dopo un errore riprova da solo, con attese crescenti fino a 12 ore. Dal terzo tentativo la segreteria lo
  vede fra le cose da fare; in **Copie su Drive** può premere **Riprova ora**.
- Se si registra la restituzione di un anticipo, il PDF già copiato viene aggiornato.
- Le copie non si modificano a mano: Timone non rilegge ciò che cambia su Drive. Un file cancellato a mano
  si ricrea solo se la nota torna in coda.
- La cancellazione alla scadenza è definitiva e non passa dal cestino.

## Dati personali

A Google arrivano il PDF della nota e i giustificativi. Prima di accendere le copie controllare che
l'informativa lo dica e che nella console di amministrazione siano accettati i termini di Google sul
trattamento dei dati. L'IBAN per intero non compare nel PDF.

## Se qualcosa non va

| Messaggio | Che cosa fare |
| --- | --- |
| Le copie sono spente | Manca la chiave o l'identificativo del Drive (§ 3). |
| Google non accetta le credenziali | Chiave sbagliata, revocata, o da inserire di nuovo perché è cambiata `TIMONE_CHIAVE_CIFRATURA`. |
| Va attivata «Google Drive API» | § 1. Può servire qualche minuto. |
| L'account di servizio non ha il permesso | Deve essere **Gestore** del Drive condiviso (§ 2). |
| Un file o una cartella non c'è più su Drive | Di solito si risolve da solo. Se resta, controllare l'identificativo del Drive (§ 3) e che l'account sia membro del Drive. |
| Il Drive condiviso è pieno | Liberare spazio o aumentare il limite. |
| Google non risponde | Nessuna azione: Timone riprova da solo. |
