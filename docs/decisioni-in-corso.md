# Decisioni prese durante lo sviluppo

Scelte fatte da F1 a F10 dove la specifica non dava una risposta. Andrea le rivede alla fine di F10.

| Fase | Dubbio | Scelta fatta | Come si cambia |
|---|---|---|---|
| F1 | Righe illeggibili o senza codice socio nell'export | In quell'import nessuno viene disattivato; delle righe che potrebbero essere di ragazzi si mostra solo il numero | `anagrafica/lettore.py` |
| F1 | Capi assenti dall'export | Diventano non attivi solo nelle zone presenti nel file, con i nomi in anteprima; un anno passato non modifica i dati attuali | `_assenti` in `anagrafica/importazione.py` |
| F1 | Email, data o codice fiscale non validi | Restano vuoti con un'anomalia, anche se prima c'era un valore. Con più email vale la prima | `anagrafica/lettore.py` |
| F1 | Consenso vuoto o sconosciuto | Vale NO, con anomalia | `anagrafica/lettore.py` |
| F1 | Righe di un'altra regione, file con più anni scout | Riga non importata; file rifiutato | `anagrafica/lettore.py` |
| F1 | Anteprima mai confermata | Annullata dopo 30 giorni; dopo 24 ore se il file contiene ragazzi | `anagrafica/importazione.py` |
| F1 | Collegamento di due codici socio | Si può annullare; se hanno entrambi un account si blocca | `anagrafica/doppioni.py` |
| F1 | Capo non più attivo con un incarico in corso | L'incarico non si chiude da solo, ma si segnala | `anagrafica/incarichi.py` |
| F1 | Fine di un incarico | Proposta al 30 settembre: se nessuno rinnova, dal 1° ottobre il posto risulta vacante | `FormIncarico` |
| F1 | Il capo vede la propria scheda? | No: la vedono solo segreteria e amministratore | `visibili` in `anagrafica/models.py` |
| F1 | Unione di due zone create per errore | Aggiunta, solo per la segreteria; non si può annullare e la pagina lo dice | `organizzazione/services.py` |
| Base | Librerie da verificare in F1 (A-01) | django-fsm-2 e django-hijack compatibili con Django 6.1 e usate; al posto di django-auditlog uno storico proprio, che non registra mai i valori riservati | `core/storico.py` |
| F2 | Chi può usare Timone al posto di un altro | Segreteria e amministratori; la segreteria non può farlo con Incaricati all'Organizzazione, Responsabili regionali e amministratori, perché verificherebbe e autorizzerebbe da sola le note | `rango` in `accounts/permessi.py` |
| F2 | Chi gestisce gli account | La segreteria tutti, tranne gli amministratori e sé stessa. **Da valutare**: può anche correggere email e collegamento di un Incaricato all'Organizzazione; resta nello storico | `puo_gestire` in `accounts/permessi.py` |
| F2 | Richieste di accesso pubbliche | Risposta sempre uguale; la verifica avviene dopo ed elimina quelle sbagliate. 5 l'ora per indirizzo, 300 in tutto | `accounts/richieste.py`, `views_profilo.py` |
| F2 | Conservazione delle richieste di accesso decise | Non prevista dalla specifica: per ora restano fino all'anonimizzazione del capo. **Da decidere** | `accounts/anonimizzazione.py` |
| F2 | Ruolo tolto su Sestante | Vale dal prossimo accesso; per bloccare subito si disattiva l'account | `accounts/adapters.py` |
| F2 | Email cambiata su Sestante | Si aggiorna anche su Timone, se è libera | `accounts/adapters.py` |
| F2 | Informativa sulla privacy | La segreteria prepara la bozza, la pubblica solo l'amministratore e solo senza parti da completare | `core/informativa.py` |
| F2 | Scelta di un delegato | Codice socio e cognome insieme, per non rivelare di chi è un codice | `DelegaForm` |
| F2 | Ruolo tolto prima dell'iscrizione | Si revoca anche l'invito, se era nato per quel ruolo | `accounts/inviti.py` |
| F2 | Immagini Gravatar | Ignorate: servirebbe aprire la pagina a un altro sito | `accounts/foto.py` |
| F2 | Account di un capo diventato anonimo | Disattivato e senza dati personali; chi ha ancora un ruolo non diventa anonimo | `accounts/anonimizzazione.py` |
