# Newsletter con OneSignal

Le newsletter si scrivono e si inviano con OneSignal. Timone vi tiene aggiornati gli iscritti, pubblica i
segmenti e raccoglie le statistiche. Questa guida è per l'amministratore; per l'uso c'è il
[manuale per segreteria e redazione](../manuale/newsletter.md).

> Stato: il collegamento è provato solo con un OneSignal simulato. **Va provato dal vero su un'app di
> prova (§ 4) prima di collegare le app in uso.** La documentazione di OneSignal non dice tutto: la prova
> più importante è che un disiscritto non venga reiscritto.

## Che cosa serve

- Un account OneSignal con piano **Growth**, e un'app per ogni pubblico: una per i capi, una per gli
  eventi di Rover e Scolte. Mai insieme nella stessa app.
- Un'app **di prova**, con soli indirizzi propri.
- Il ruolo di amministratore in Timone.

## 1. La chiave dell'app

Su OneSignal, dentro l'app: **Settings → Keys & IDs**.

1. Copiare l'**App ID**.
2. Creare una chiave nuova (**Add key**), con un nome come `timone`. Si vede **una volta sola**.
3. Se possibile limitarla all'indirizzo IP del server.

Serve la chiave **dell'app**, che comincia con `os_v2_app_`. Quella dell'organizzazione non va usata e
Timone la rifiuta.

## 2. Collegare l'app a Timone

1. **Impostazioni → Newsletter → Aggiungi un'app**: nome, App ID, destinatari e chiave.
2. **Prova il collegamento**: legge soltanto.

La chiave è cifrata nel database con `TIMONE_CHIAVE_CIFRATURA` e non si può rileggere: per cambiarla se ne
scrive una nuova. Dopo il primo uso App ID e destinatari non si cambiano più.

`TIMONE_CHIAVE_CIFRATURA` serve anche a riconoscere i disiscritti: **se cambia, chi si era disiscritto e
non è più in anagrafica potrebbe essere aggiunto di nuovo**.

Finché la segreteria non conferma l'allineamento iniziale, su OneSignal non cambia nulla.

## 3. Avvisi di disiscrizione

Senza, le disiscrizioni si leggono comunque ogni notte. Con gli avvisi arrivano subito.

1. In Timone: **Impostazioni → Collegamenti → Avvisi di disiscrizione dalla newsletter**.
2. Premere **Genera un segreto nuovo** e copiarlo: si vede **una volta sola** e vale da subito. Chi ne ha già
   uno può scriverlo a mano: servono almeno 32 caratteri.
3. Su OneSignal, in ogni app: **Data → Event Streams → New Event Stream**.
   - Evento: solo `message.email.unsubscribed`.
   - Metodo `POST`; indirizzo: quello mostrato in **Impostazioni → Newsletter** sotto l'app.
   - Intestazione: nome `Authorization`, valore `Bearer ` seguito dal segreto.
   - Corpo:

```json
{
  "event.kind": "{{ event.kind }}",
  "event.id": "{{ event.id }}",
  "event.timestamp": "{{ event.timestamp }}",
  "event.external_id": "{{ event.external_id }}"
}
```

4. Premere **Send Test**: Timone risponde `204`. Con `403` il segreto non coincide.

Il corpo non contiene l'indirizzo email: non aggiungerlo. Se OneSignal disattiva lo stream dopo troppi
errori avvisa gli amministratori dell'account; intanto resta il controllo della notte.

## 4. Prova su un'app di test

Con due o tre indirizzi propri, in un Timone di prova, mai con i dati veri. Segnare l'esito di ogni punto.

**Il disiscritto non torna** (la più importante)

1. Aggiungere un indirizzo da Timone, inviarsi una newsletter, disiscriversi dal link.
2. Premere **Aggiorna adesso**: su OneSignal resta **Unsubscribed**, in Timone è fra i disiscritti.
3. Cancellare l'utente da OneSignal e aggiornare ancora: non deve ricomparire.
4. Creare a mano su OneSignal un indirizzo disiscritto che è in anagrafica ma non in Timone, poi aggiornare:
   resta disiscritto.

**Gli iscritti**

5. Un indirizzo iscritto e già presente su OneSignal con un altro `external_id`: dopo l'aggiornamento
   ha l'identificativo di Timone e **non** è doppio.
6. Le etichette vecchie spariscono, quelle di Timone compaiono.
7. Il file degli iscritti si legge: se Timone dice che mancano colonne o non si capisce chi è
   disiscritto, il formato è diverso da quello previsto.

**I segmenti**

8. Pubblicare un pubblico con due alternative: le persone nel segmento sono quelle attese.
9. Controllare quanti posti contano i segmenti predefiniti di OneSignal.
10. Ritirare il segmento: sparisce.

**Gli avvisi e le statistiche**

11. Disiscriversi dal link, dal pulsante del programma di posta e dal pannello: vedere quali mandano
    l'avviso.
12. Dopo 7 giorni dall'invio la pagina dell'invio mostra i dati per persona. Se dice «Il file di OneSignal
    non si legge», scaricare il file dal pannello e annotare **solo i nomi delle colonne**.
13. Nella pagina delle statistiche l'invio riporta il segmento giusto.

## 5. Dati personali

- A OneSignal vanno solo **email, un identificativo casuale e cinque etichette**: zona, gruppo, branca,
  anno, incarico regionale principale. Mai nome, cognome o codice socio.
- Fra Rover e Scolte ci sono **minorenni**. Per loro si salvano solo i totali, mai sotto i 5 iscritti.
- Quando i dati di una persona scadono, Timone la toglie anche da OneSignal. Se l'app è sospesa la
  richiesta aspetta: **prima di abbandonare un'app cancellare gli utenti dal pannello**.
- Di chi si è disiscritto, dopo la scadenza, resta solo un'impronta dell'indirizzo.
- Prima dell'uso vero servono il contratto sul trattamento dei dati con OneSignal e l'informativa.

Nei log ci sono solo il numero dell'app e il tipo di errore.

## Come funziona

- Le pagine non scrivono mai su OneSignal, lo fa il servizio `scheduler`: dopo ogni import confermato,
  quando cambia un pubblico pubblicato, con **Aggiorna adesso** e ogni notte dopo le 3.
- Prima di aggiungere qualcuno Timone rilegge tutto l'elenco. Un indirizzo già presente non viene mai
  ricreato: gli si assegnano solo identificativo ed etichette. Timone non scrive mai lo stato di iscrizione.
- Se una risposta si perde, non si ripete la richiesta: si rilegge l'elenco, almeno un'ora dopo.
- Se sparirebbero più di 5 iscritti e più del 20%, l'aggiornamento si ferma e avvisa la segreteria.
- OneSignal prepara un solo file per volta in tutto l'account: se intanto ne chiedi uno dal pannello,
  Timone riprova dopo mezz'ora.

## Se qualcosa non va

| Messaggio | Che cosa fare |
| --- | --- |
| OneSignal non accetta la chiave | Chiave sbagliata o revocata: crearne una nuova (§ 1). |
| OneSignal non permette questa operazione | Chiave di un'altra app, IP non ammesso o funzione non compresa nel piano. |
| La chiave dell'app va inserita di nuovo | È cambiata `TIMONE_CHIAVE_CIFRATURA`: rimettere quella di prima. |
| Mancano delle colonne, o non si capisce chi è disiscritto | OneSignal ha cambiato il formato del file: Timone resta fermo finché non viene adattato. |
| OneSignal ha rifiutato il segmento | Posti finiti, nome già usato, o segmento usato in un percorso automatico (Journey). |
| OneSignal non risponde | Nessuna azione: Timone riprova da solo. |
