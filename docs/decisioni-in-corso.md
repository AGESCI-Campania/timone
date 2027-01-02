# Decisioni prese durante lo sviluppo

Scelte fatte da F1 a F10 dove la specifica non dava una risposta. Quelle in sospeso le ha decise Andrea il
1° gennaio 2027.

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
| F2 | Conservazione delle richieste di accesso decise | 12 mesi dalla decisione, con le loro voci dello storico; chi aspetta una risposta resta in coda | `elimina_richieste_vecchie` in `accounts/anonimizzazione.py` |
| F11 | Account non collegati a un capo | Anonimi 24 mesi dopo l'ultimo accesso, se non hanno ruoli. I ruoli dati da Sestante non contano e si chiudono: Timone li ricalcola solo a un accesso, quindi a chi lascia la segreteria resterebbero per sempre | `account_scaduti` in `accounts/anonimizzazione.py` |
| F11 | Log dei container | Al massimo 50 MB per container, poi si cancellano i più vecchi: la durata in giorni dipende dal traffico | `x-log` in `docker-compose.yml` |
| F11 | Durata dello storico | 10 anni scout interi. Le voci di note, anticipi, bilanci, eventi e beneficiari non soci restano finché esiste l'oggetto | `elimina_scaduto` in `core/storico.py` |
| F2 | Ruolo tolto su Sestante | Vale dal prossimo accesso; per bloccare subito si disattiva l'account | `accounts/adapters.py` |
| F2 | Email cambiata su Sestante | Si aggiorna anche su Timone, se è libera | `accounts/adapters.py` |
| F2 | Informativa sulla privacy | La segreteria prepara la bozza, la pubblica solo l'amministratore e solo senza parti da completare | `core/informativa.py` |
| F2 | Scelta di un delegato | Codice socio e cognome insieme, per non rivelare di chi è un codice | `DelegaForm` |
| F2 | Ruolo tolto prima dell'iscrizione | Si revoca anche l'invito, se era nato per quel ruolo | `accounts/inviti.py` |
| F2 | Immagini Gravatar | Ignorate: servirebbe aprire la pagina a un altro sito | `accounts/foto.py` |
| F2 | Account di un capo diventato anonimo | Disattivato e senza dati personali; chi ha ancora un ruolo non diventa anonimo | `accounts/anonimizzazione.py` |
| F9 | Numeri piccoli di minorenni | La redazione vede «meno di 5» quando un pubblico o una lista di Rover e Scolte ha meno di 5 persone | `numero_visibile` in `pubblici/services.py` |
| F9 | Pubblico usato da una mailing list | Lo cambiano solo segreteria e amministratore, non la redazione | `SOLO_SEGRETERIA` in `pubblici/services.py` |
| F9 | Rover e Scolte assenti dall'ultimo file | Diventano non attivi: **il file deve essere regionale**; l'anteprima avvisa se escono in molti | `_usciranno` in `pubblici/services.py` |
| F9 | Mailing list di Rover e Scolte | Solo i censiti dell'anno in corso, anche se il pubblico non lo chiede | `_persone` in `gruppi_google/membri.py` |
| F9 | Chi è escluso o esce da solo | Resta un'impronta dell'indirizzo e il legame con la persona, non l'indirizzo | `Escluso` in `gruppi_google/models.py` |
| F9 | Soglia del 20% di uscite | Vale sempre, anche per liste minuscole; ci si ferma anche se da Google spariscono insieme più di 5 membri e più del 20% | `gruppi_google/membri.py` |
| F9 | File di Esploratori e Guide | Conservato, senza il nome originale, fino alla distruzione della lista | `gruppi_google/temporanee.py` |
| F9 | «Un mese dopo la chiusura» | Lo stesso giorno del mese dopo, o l'ultimo se il mese è più corto. Se Google non risponde si riprova e la lista risulta «In distruzione» | `gruppi_google/temporanee.py` |
| F9 | Gruppo Google già esistente | Chi è in anagrafica ma non nel pubblico esce; gli sconosciuti restano. Per i minorenni serve confermare anche le impostazioni | `gruppi_google/services.py` |
| F9 | Lista spenta e rimossa | Il gruppo resta su Google | `gruppi_google/services.py` |
| F4 | Note approvate non ancora pagate | Impegnano il budget dell'anno della prima spesa; dopo il pagamento contano nell'anno del pagamento | `impegnato` in `note_spese/conti.py` |
| F4 | Celle di importo vuote nell'import dei centri | L'importo che c'è non cambia | `centri/importazione.py` |
| F5 | Tutti i posti di chi autorizza vacanti | Autorizza l'amministratore; resta scritto sulla nota e sul PDF | `autorizza` in `note_spese/transizioni.py` |
| F5 | Regola doppia | Firmano tutti quelli in carica. Se un posto si libera dopo la prima firma, chi ha firmato ripreme «Autorizza» | `_firme_sufficienti` in `note_spese/transizioni.py` |
| F5 | Che cosa leggono i Responsabili regionali | Tutte le note inviate, ma solo quando autorizzano loro | `note_spese/visibilita.py` |
| F5 | Distanza o tariffa mancante | La nota si invia; non si approva finché la segreteria non completa l'importo | `approva` in `note_spese/transizioni.py` |
| F5 | Spese in auto prima del 12/10/2026 | Nessuna tariffa, quindi nessun calcolo automatico (V-08 aperta) | Tariffe, dal sito |
| F5 | Andata e ritorno | Al massimo 2 righe per nota; gli altri viaggi sono «altri spostamenti» | `MAX_ANDATA_RITORNO` in `note_spese/chilometri.py` |
| F5 | Categorie e tariffe | Le cambia solo l'amministratore | `note_spese/views.py` |
| F5 | Anno chiuso | Non si riapre | `chiudi_anno` in `note_spese/transizioni.py` |
| F5 | Eventi creati dai capi | Si uniscono solo quelli non ancora convalidati | `note_spese/piattaforma_timone.py` |
| F5 | Avvisi sulle note | Motivi e dettagli solo nell'email; la notifica sul telefono dice solo che cosa è successo | `avvisa` in `note_spese/piattaforma_timone.py` |
| F3 | Dichiarazione in perdita, con l'IBAN dei capicampo | La scaricano solo capicampo, delegati e segreteria; Incaricati all'Organizzazione e Responsabili regionali vedono che c'è ma non la aprono | `puo_scaricare` in `bilanci/documenti.py` |
| F3 | Avanzo con l'IBAN della Regione non ancora inserito | Il consuntivo si invia lo stesso; la dichiarazione si crea dopo con un pulsante | `genera_dichiarazione` in `bilanci/documenti.py` |
| F3 | Statistiche | Non ripetono due errori del foglio 10 del modello (quote di BuonaCaccia contate due volte, colonna della banca ignorata): i totali possono essere diversi dall'Excel. Ci sono tutti e sei i campi della segreteria del modello | `contesto_statistiche` in `bilanci/documenti.py` |
| F3 | Quote a consuntivo | Tutte in cassa o in banca, anche dove il modello annerisce la banca; a preventivo solo cassa | `bilanci/voci.py` |
| F3 | Delega per un evento | Una alla volta per capocampo, a un capo indicato con codice socio e cognome; senza data di fine dell'evento non scade | `eventi/services.py` |
| F3 | «Consuntivo da compilare» | Comincia quando si indica il primo compilatore del consuntivo | `stato` in `bilanci/transizioni.py` |
| F3 | Dati necessari per l'invio | Tipo, date e località; la versione del bilancio si fissa lì | `invia` in `bilanci/transizioni.py` |
| F3 | Riapertura del preventivo | Bloccata se il consuntivo è inviato o ha già righe o entrate | `motivo_blocco_riapertura` in `bilanci/transizioni.py` |
| F3 | Import degli eventi | Una sola anomalia blocca tutto; il capocampo 2 vuoto non toglie quello presente | `eventi/importa.py` |
| F3 | Eventi creati dai capi | Nell'elenco degli eventi li vede solo la segreteria fino alla convalida; si uniscono solo se non hanno capicampo né bilancio | `eventi/visibilita.py`, `eventi/services.py` |
| F3 | Promemoria dei bilanci | Dalle 8; a chi ha appena ricevuto l'evento niente promemoria arretrati | `bilanci/promemoria.py` |
| F3 | Righe di prima nota | Al massimo 500 per fase (il modello ne ha 147) | `RIGHE_MASSIME` in `bilanci/services.py` |
| F3 | Capicampo, delegati e compilatori di bilanci inviati | Restano identificabili per 10 anni, come chi ha note spese | `capo_trattenuto` in `bilanci/services.py` |
| F10 | Da quando si contano i 24 mesi dei capi | Dalla fine (30 settembre) dell'ultimo anno scout di censimento, e solo per chi non è più attivo dopo un import: senza import nessuno scade | `scaduti` in `anagrafica/anonimizzazione.py` |
| F10 | Registro della conservazione | Data, tipo di dato e quantità; lo vede la segreteria nelle impostazioni | `core/conservazione.py` |
| F10 | Log degli accessi | Accessi riusciti nel database e file di log già ruotati, dopo 12 mesi; lo storico delle azioni ha una durata propria | `togli_accessi_vecchi` in `core/conservazione.py` |
| F8 | Disiscritto da un'app, presente in un import per l'altra | La disiscrizione vale solo per quella app: nell'altra entra come iscritto nuovo. Chi si era disiscritto mentre stava nell'app sbagliata resta fuori da tutte e due, perché aveva rifiutato la newsletter dell'altra | `Fuori` in `newsletter/iscritti.py` |
| F8 | Si disiscrive un indirizzo usato da più persone | Restano fuori tutte, anche se cambiano email | `escludi` in `newsletter/iscritti.py` |
| F8 | Persone su OneSignal che non sono in anagrafica | Restano, ma senza le etichette di Timone: non entrano nei segmenti | `_pulisci` in `newsletter/sincronizzazione.py` |
| F8 | Chi non è più censito | Resta iscritto ma perde l'etichetta della branca, che ogni segmento richiede | `newsletter/etichette.py` |
| F8 | Persona con più incarichi | Su OneSignal va solo il principale, il primo nell'ordine dei tipi di incarico | `_capi` in `newsletter/iscritti.py` |
| F8 | Capo senza consenso all'iscrizione (2A) | Non si iscrive; se c'era, si toglie | `_capi` in `newsletter/iscritti.py` |
| F8 | Indirizzo di più persone con dati diversi | Se è nuovo aspetta la scelta della segreteria, se c'è già resta com'è | `prepara` in `newsletter/iscritti.py` |
| F8 | Persona tolta a mano da OneSignal | Non si rimette | `confronta` in `newsletter/sincronizzazione.py` |
| F8 | Uscite numerose | Oltre 5 iscritti e oltre il 20% ci si ferma e conferma la segreteria | `troppi` in `newsletter/sincronizzazione.py` |
| F8 | Zone e gruppi sotto i 5 | Si nasconde anche il più piccolo rimasto, se il dato si ricaverebbe per differenza | `newsletter/statistiche.py` |
| F8 | App sospesa | Le cancellazioni restano in coda finché non si riattiva | `newsletter/sincronizzazione.py` |
| F8, F9 | Impronte di disiscritti ed esclusi | Dipendono da `TIMONE_CHIAVE_CIFRATURA`: non va mai cambiata | `impronta` in `core/cifratura.py` |
| F6 | Più note per lo stesso evento (**deciso da Andrea, 01/01/2027**) | La prima approvata scala tutto l'anticipo; ciò che avanza si restituisce, non passa alla nota successiva | `aggancia` in `note_spese/anticipi.py` |
| F6 | Anno del budget di un anticipo (**deciso da Andrea, 01/01/2027**) | L'anno scout in cui è uscito il denaro, nel centro dell'anticipo; la parte coperta dalla nota la conta la nota | `impegnato_anticipi` in `note_spese/conti.py` |
| F6 | Anticipo che copre tutte le spese (**deciso da Andrea, 01/01/2027**) | La nota si chiude come «Liquidata» con la sola data, senza riferimento del bonifico | `liquida` in `note_spese/transizioni.py` |
| F6 | Anticipo autorizzato che non serve più (**deciso da Andrea, 01/01/2027**) | Finché non è versato lo annulla la segreteria, con un motivo | `annulla` in `note_spese/anticipi.py` |
| F6 | Nota già approvata e anticipo non ancora versato (**deciso da Andrea, 01/01/2027**) | Il versamento è bloccato: si paga la nota e si annulla l'anticipo | `eroga` in `note_spese/anticipi.py` |
| F6 | Restituzione (**deciso da Andrea, 01/01/2027**) | Solo per intero: niente rate | `registra_restituzione` in `note_spese/anticipi.py` |
| F6 | Anticipi di persone non socie | Non ricevono avvisi: finito l'evento compaiono fra le cose da fare della segreteria | `note_spese/compiti.py` |
| F7 | Giorni e ora del riepilogo | Li cambia solo l'amministratore; all'inizio lunedì e giovedì dalle 8 | `cambia_riepilogo` in `note_spese/promemoria.py` |
| F7 | Report ed esportazioni | Solo segreteria e amministratore; mai IBAN, targhe e passeggeri | `note_spese/views_segreteria.py` |
| F7 | Nessuno in carica per autorizzare | Il riepilogo va agli amministratori | `utenti_che_autorizzano` in `note_spese/piattaforma_timone.py` |
| F7 | Promemoria ai capi | Anche per le note da confermare e per gli anticipi prima dell'evento; «ultimi 15 giorni» dell'anno = dal 16 al 30 settembre; un avviso può perdersi, mai arrivare due volte | `note_spese/promemoria.py` |
| F10 | Che cosa si elimina dopo 10 anni | Note con anticipi, giustificativi e copie su Drive; eventi con bilanci, documenti e capicampo; anche le voci dello storico di quei documenti, che contengono nomi | `note_spese/conservazione.py`, `bilanci/conservazione.py` |
| F10 | Da quando si contano i 10 anni | Nota: l'anno più tardo fra spesa e pagamento. Anticipo: l'ultimo fatto. Nota e anticipi collegati scadono insieme. Evento: il più tardo fra la fine e l'invio dei bilanci; resta finché ha note, anticipi o liste | gli stessi file |
| F10 | Documenti mai conclusi | Una nota non pagata si elimina lo stesso dopo 10 anni; un anticipo versato e non chiuso si conserva sempre | `note_scadute` in `note_spese/conservazione.py` |
| F10 | Note mai inviate | Si eliminano quando il capo diventa anonimo, o comunque dopo 10 anni | `dimentica_capo` in `note_spese/conservazione.py` |
| F10 | IBAN del profilo | 24 mesi dopo l'ultimo censimento anche se un documento tiene il capo identificabile; per i non soci 24 mesi dall'ultima richiesta | `elimina_iban_scaduti` in `note_spese/conservazione.py` |
| F10 | Beneficiari non soci | Si eliminano se non hanno più documenti e nessuno li modifica da 24 mesi: la specifica non dà un tempo | `elimina_esterni_scaduti` in `anagrafica/anonimizzazione.py` |
| F10 | Log di nginx | Senza i parametri degli indirizzi, che contengono i nomi cercati; il log degli errori riporta solo quelli gravi | `deploy/nginx/default.conf.template` |
| Sicurezza | Firme durante l'impersonificazione | Chi agisce al posto di un altro non autorizza né rimanda note e anticipi, tranne l'amministratore: altrimenti darebbe da solo le due firme | `_decide_di_persona` in `note_spese/passaggi.py` |
| D-77 | Quando serve la conferma dell'identità (confermata da Andrea il 31/12/2026) | Per ogni nota aperta con il link quando era in bozza, anche se poi la invia la segreteria: l'IBAN può averlo scritto chiunque avesse il link. Se invia il titolare dal proprio account vale l'accesso | `da_verificare` in `note_spese/models.py`, `note_spese/inviti.py` |
| D-77 | Email cambiata (confermata da Andrea il 31/12/2026) | Un link mandato a un'altra casella annulla la conferma avuta con il codice | `_prepara` in `note_spese/inviti.py` |
| D-77 | Codice fiscale di chi non è socio | Si controlla forma e carattere finale; se manca l'invio con il link si ferma, se compila la segreteria c'è solo una segnalazione | `note_spese/codice_fiscale.py` |
| D-77 | Codice fiscale sul PDF | In chiaro solo per il titolare con account, la segreteria e la copia su Drive | `genera` in `note_spese/pdf.py` |
| D-78 | Errori a database spento | L'email d'errore non parte, perché destinatari e server stanno nel database: resta il log | `AvvisoErrori` in `core/log.py` |
| D-78 | Contenuto dell'email d'errore | La forma generale dell'indirizzo, non quello vero: in alcuni c'è un codice personale | `core/log.py` |
| D-78 | Account di servizio | Email, liste e Drive devono averne tre diversi; della chiave si conservano solo i campi necessari | `core/forms_configurazione.py`, `core/google.py` |
| D-78 | Email non partita | Nessun nuovo tentativo da sola, per non spedire doppioni | `core/gmail.py` |
| D-78 | Password SMTP | Va riscritta se cambia server o utente: quella vecchia non va mai a un altro server | `SmtpForm` in `core/forms_configurazione.py` |
| Sicurezza | Chi assegna gli incarichi che permettono di autorizzare (**deciso da Andrea, 01/01/2027**) | Segreteria e amministratore: per la segreteria, composta da dipendenti, fa parte del mansionario. Nello storico resta chi ha agito | `anagrafica/incarichi.py` |
| Sicurezza | Azioni sui soldi durante l'impersonificazione (**deciso da Andrea, 01/01/2027**) | Chi impersona, segreteria compresa, può inviare note e bilanci e cambiare l'IBAN; nello storico resta chi ha agito | `accounts/permessi.py` |
| Sicurezza | Limiti sui file e sulle ricerche | Import dei centri 5 MB (50 una volta aperto), foto 64 megapixel, 30 ricerche di località estere all'ora per persona | `centri/importazione.py`, `note_spese/giustificativi.py`, `note_spese/views.py` |
| F11 | Aperture e clic della newsletter (**deciso da Andrea, 01/01/2027**) | Restano come previsto: per persona solo per i capi, totali per Rover e Scolte. Consenso 2A di BuonaStrada ed email di benvenuto con la possibilità di togliersi | `newsletter/statistiche.py` |
| Aspetto | Numeri nelle pagine principali dei moduli | Da due a quattro per pagina, presi dai dati già presenti e solo se chi guarda può vederli | `templates/<app>/`, viste della pagina principale |
| Aspetto | Nome della sezione del riepilogo in «Impostazioni» | «Note spese»: accanto al titolo i giorni e l'ora, senza aprirla | `note_spese/apps.py`, `note_spese/riepilogo.py` |
| Aspetto | La segreteria apriva da «Impostazioni» l'elenco dei servizi configurati | Lo vede ancora, nella sezione «Collegamenti», senza «Apri»: la configurazione resta agli amministratori | `core/sezioni.py` |
| D-79 | Piattaforma senza icona in Timone | Le iniziali del nome in un tondo; l'icona si aggiunge in `static/timone/img/piattaforme/<codice>.png` | `gestione_account/icone.py` |
| Aspetto | Numeri dei moduli sul telefono | Due per riga e senza icona, per non allungare la pagina | `static/timone/css/componenti.css` |
| Aspetto | Numeri della newsletter | Capi separati da Rover e Scolte, e mai il singolare accanto a «meno di 5»: un totale unico o un'etichetta al singolare farebbero ricavare quanti sono i minorenni | `_numeri` in `newsletter/views.py` |
| D-78 | Funzioni di Mailpit chiuse | Inoltro a destinatari veri, invio, «Link Check» e recupero di stili da altri siti: farebbero uscire email o richieste dal server | `_ROTTE` in `core/views_mailpit.py` |
| D-78 | Quando si leggono le email di Mailpit | Solo finché è il modo in uso; per vedere quelle nuove si ricarica la pagina | `core/views_mailpit.py` |
| D-78 | Mittente con Mailpit attivo | La casella già configurata; se manca, un indirizzo di prova che non può esistere | `MITTENTE_DI_PROVA` in `core/configurazione.py` |
| D-78 | Mailpit guasto durante un aggiornamento | Non annulla l'aggiornamento: è solo uno strumento di prova | `SERVIZI_SALUTE` in `scripts/_timone.sh` |
| D-15 | Suggerimento di installare l'app chiuso | Lo ricorda l'account e non il browser, perché sul dispositivo non si salva niente: chi lo chiude non lo vede più su nessun dispositivo, ma lo ritrova nel profilo | `suggerimento_app_nascosto` in `accounts/models.py` |
| D-80 | Pagina aperta che è la risposta a un invio | Non si ricarica da sola, perché ripeterebbe l'invio: compare l'avviso, e «Aggiorna» riapre la pagina da capo | `static/timone/js/versione.js` |
| D-80 | «Da sapere» e suggerimento di installare l'app insieme | Prima «Da sapere»: il suggerimento compare dopo «Ho capito», così sul telefono la pagina resta corta | `templates/core/home.html` |
| Aspetto | Pagine principali dei moduli | Senza breadcrumb: sopra c'è solo la pagina iniziale, e il menù basta | `percorso` in `core/templatetags/timone.py` |
| Aspetto | Breadcrumb sul telefono | Sempre su una riga: barchetta, pagina superiore e pagina attuale; i nomi lunghi finiscono con «…» | `static/timone/css/componenti.css` |
| D-81 | Versione del frontend | L'ultimo tag, non l'ultima release di GitHub, che è ferma alla v1.0.0. Se il server ha modifiche successive al tag risulta aggiornato | `_ultimo_tag` in `piattaforme/fonti.py` |
| D-81 | Quando proporre una serie nuova | Sempre per Authentik e Caddy; per gli altri solo se la serie in uso finisce entro 90 giorni. Prima si nomina soltanto | `SERIE_NUOVA_SUBITO` in `piattaforme/quadro.py` |
| D-81 | Serie di nginx | Solo quelle pari: le dispari sono il ramo di sviluppo | `_serie` in `piattaforme/fonti.py` |
| D-81 | Dati vecchi | Lettura del server oltre 24 ore o ultime versioni oltre 7 giorni: «non disponibile» | `piattaforme/server.py`, `piattaforme/fonti.py` |
| D-81 | Backup mai letto | Non parte l'avviso immediato, perché non si sa da quanto manca: lo dice l'email del sabato, come quando il server non manda più i dati | `piattaforme/avvisi.py` |
| D-81 | Presa in carico | La può togliere chiunque abbia accesso alla pagina, perché chi se ne occupava può non essere disponibile | `lascia` in `piattaforme/servizi.py` |
| D-81 | Impersonificazione | La segreteria non può entrare al posto di un tecnico; entrando al posto di un altro «Piattaforme» è chiusa | `rango` ed `e_tecnico` in `accounts/permessi.py` |
| D-81 | «Controlla ora»: ultime versioni pubblicate | Si ricontrollano al massimo ogni 10 minuti, per i limiti di GitHub; il server si rilegge ogni volta | `controlla_a_richiesta` in `piattaforme/fonti.py` |
| D-81 | «Controlla ora»: attesa del server | Al massimo 2 minuti, poi la pagina lo dice | `_lettura_chiesta` in `piattaforme/views.py` |
| D-81 | «Controlla ora»: richiesta al server | Un file vuoto: Timone può solo chiedere la lettura, non scegliere che cosa eseguire | `chiedi_lettura` in `piattaforme/server.py` |
| D-82 | Entrare al posto di un altro | (**deciso da Andrea, 02/01/2027**) Contano la sessione e le 4 ore di chi agisce davvero; alla scadenza si esce. I ruoli globali dell'altra persona valgono se non sono sospesi | `_globali_in_sessione` in `accounts/permessi.py` |
| D-82 | Riepilogo delle note mandato dallo scheduler | Non c'è una sessione: conta solo la sospensione dopo 30 giorni | `fuori_sessione` in `accounts/permessi.py` |
| D-82 | Chi era già registrato prima della regola | L'ultima lettura dei gruppi è la data dell'ultimo accesso | migrazione `accounts/0007` |
| D-82 | Capicampo (**deciso da Andrea, 02/01/2027**) | La segreteria può indicare sé stessa: vale per un solo evento e di solito arriva dal file di BuonaCaccia | `imposta_capicampo` in `eventi/services.py` |
| D-82 | Elenchi e schede delle persone | I ruoli sospesi si vedono, con scritto «sospeso» | `templates/accounts/` |
