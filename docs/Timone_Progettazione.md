# Timone — Documento di progettazione

Piattaforma amministrativa modulare di **AGESCI Regione Campania**. Moduli: **bilancio eventi**,
**nota spese**, **newsletter**, **gruppi Google**, sopra un nucleo comune di anagrafica, incarichi,
accessi e ruoli.

| Voce | Valore |
|---|---|
| Stato | Specifica del 30/12/2026, sviluppo non iniziato |
| Nome | **Timone** |
| Repository | `AGESCI-Campania/timone`, sul server `/opt/timone` |
| Sottodominio | `segreteria.agescicampania.net` |
| Licenza | MIT, © Andrea Bruno |
| Archetipo | **A**: Django con interfaccia server-rendered e tema AGESCI |
| Linee guida | **v2.6** |
| Slug su Sestante | `timone` |
| Chi ha in carico il progetto | Andrea Bruno: approva ogni modifica a questo documento |

## Come si legge

- **D-xx**: decisioni architetturali e di prodotto. **A-xx**: decisioni operative.
- **P-xx**: proposte **non approvate**. Non si implementano senza una conferma di Andrea.
- **V-xx**: verifiche aperte, con il comportamento da tenere nel frattempo.
- I codici restano nel codice e nella documentazione, mai nell'interfaccia.
- Le versioni di software citate sono **da verificare** sulla fonte al momento dell'uso.
- «Segreteria» indica la segreteria regionale; «capo» un socio adulto; «R/S» Rover e Scolte.

**Documenti vincolanti**, che prevalgono su questo e non si derogano, salvo l'unica
eccezione approvata nel § 2 (token degli inviti):

- Frontend: <https://raw.githubusercontent.com/AGESCI-Campania/agesci-campania-web-frontend/main/docs/INTEGRAZIONE.md>
- SSO: <https://raw.githubusercontent.com/AGESCI-Campania/sestante/main/docs/INTEGRAZIONE-SSO.md>
- Tema: <https://django-agesci-campania-theme.readthedocs.io/it/latest/llms.txt> (indice; il testo
  completo è in <https://django-agesci-campania-theme.readthedocs.io/it/latest/llms-full.txt>)

Le linee guida valgono salvo le deroghe del § 2:
<https://raw.githubusercontent.com/AGESCI-Campania/agesci-campania-linee-guida/main/docs/LINEE-GUIDA.md>.

---

## 1. Scopo e perimetro

1. **Nucleo**: anagrafica dei capi da BuonaStrada, struttura (regione, zone, gruppi), incarichi
   regionali, accessi, ruoli, deleghe, impostazioni.
2. **Bilancio eventi**: i capicampo compilano preventivo e consuntivo secondo il modello nazionale
   e ottengono i PDF da caricare su BuonaCaccia.
3. **Nota spese**: sostituisce l'Allegato A cartaceo «Rimborsi Spese Campania dal 12 ottobre 2026»,
   con anticipi, centri di costo, budget, autorizzazione e registrazione del pagamento.
4. **Newsletter**: iscritti, segmenti e statistiche delle app OneSignal, in italiano.
5. **Gruppi Google**: creazione dei gruppi e allineamento dei membri dalle anagrafiche.

**Fuori perimetro**: contabilità generale e bilancio regionale; censimento (resta su BuonaStrada);
approvazione dei bilanci evento (resta su BuonaCaccia); disegno e invio delle newsletter (restano
su OneSignal); app negli store; uso offline; API pubbliche; gestione di password e secondo fattore
(li fa Sestante).

### 1.1 Utenti

| Utente | Cosa fa |
|---|---|
| Capo | compila e segue le proprie note spese e i propri anticipi |
| Capocampo e delegato | compilano i bilanci del proprio evento |
| Segreteria | verifica, approva, registra pagamenti, carica eventi, gestisce accessi, newsletter e gruppi |
| Incaricati regionali all'Organizzazione (IRO) | autorizzano note e anticipi, gestiscono centri di costo e budget |
| Responsabili regionali (RR) | autorizzano se entrambi i posti IRO sono vacanti |
| Incaricato con centro di costo | vede note e budget del proprio centro |
| Redazione newsletter | crea i pubblici e legge le statistiche aggregate |
| Amministratore | configura la piattaforma |

Nell'interfaccia i ruoli si scrivono per esteso, mai con le sigle.

### 1.2 Rapporto con gli altri progetti

Nessuno di questi repo va modificato: si leggono, e le modifiche si chiedono con una issue (A-07).

| Progetto | Rapporto |
|---|---|
| `agesci-campania-web-frontend` | proxy, TLS, rete `agesci-proxy`, `_comune.sh` |
| `sestante` | identità, ruoli globali, secondo fattore, inviti |
| `prenotazionebase` (Tana) | riferimento per impianto, script, scheduler, SSO e inviti (`tana/accounts/inviti.py`) |
| `segreteria-hirpinia` | fonte del codice della nota spese (D-03) e riferimento per i gruppi Google (D-57) |
| `django-agesci-campania-theme` | tema dell'interfaccia |

---

## 2. Deroghe alle linee guida

Approvate da Andrea Bruno il 30/12/2026. Vanno riportate nel `CLAUDE.md`. Nessun'altra è ammessa.

| Regola | Cosa si fa invece | Perché | Decisione |
|---|---|---|---|
| DOMINIO § 3: anno scout da settembre ad agosto | anno scout dal **1° ottobre al 30 settembre** | è la regola usata dal modulo nota spese e da `segreteria-hirpinia` | D-08 |
| DOMINIO § 1 e § 9: nessun vincolo rigido sul genere | negli incarichi in diarchia **un posto maschile e uno femminile**; uno può restare vacante | scelta di chi ha in carico il progetto | D-12 |
| § 8: import solo con flag `--apply` | nelle pagine web valgono **anteprima e conferma esplicita**; i comandi da terminale tengono `--apply` | gli import li fa la segreteria dal browser | D-10 |
| CSP (A-09) | regole più larghe **solo** nella pagina di Mailpit (`/impostazioni/email/mailpit/`; approvata il 01/01/2027) | è l'interfaccia completa di Mailpit, con stili inline, e mostra il contenuto delle email | D-78 |
| § 9: chi ha un ruolo solo da Sestante non si assegna da solo un ruolo locale | la segreteria può indicare **sé stessa come capocampo** di un evento (approvata il 02/01/2027) | il ruolo vale solo per quell'evento e di solito arriva dal file di BuonaCaccia | D-82 |

Non sono deroghe ma decisioni esplicite richieste dalle regole:

- **Nessun login locale** per gli utenti (§ 9 e contratto SSO § 1): D-05. La piattaforma è nuova,
  quindi non c'è una transizione da gestire.
- **Celery non si usa** (§ 5.4): A-02.

---

## 3. Decisioni: nucleo

### D-01 — Nome, dominio, licenza
Timone, `segreteria.agescicampania.net`, MIT. Nessun riferimento a `agescicampania.org` in codice,
configurazione, email o documentazione.

### D-02 — Piattaforma modulare
Un nucleo più moduli Django attivabili. Ogni modulo ha una sola voce di primo livello nel menù, con
le funzioni come sottovoci e una pagina di atterraggio. Il menù sta a sinistra, si comprime alle sole icone e
tiene aperto un gruppo alla volta; in fondo, dall'avatar, si aprono le pagine del proprio account (Andrea, 01/01/2027).

La pagina iniziale mostra «Da fare» e, sotto, «Tutte le funzioni», prese dalle stesse voci del menù. Sul
telefono «Da fare» parte chiuso, con accanto il numero di cose e le urgenze; dei moduli è aperto il primo e se ne
apre al più uno alla volta. Il piè di
pagina ha l'emblema, il manuale d'uso, l'informativa e i contatti; l'email della segreteria si scrive nelle
impostazioni. Un account senza capo collegato è normale se la persona ha un ruolo: nessun avviso. Le pagine
principali dei moduli aprono con i numeri che contano e con i pulsanti (Andrea, 01/01/2027).

### D-03 — Nota spese portata da `segreteria-hirpinia`
Il codice di `apps/note_spese` (riferimento: commit `bcd83fe`) si **copia e si adatta** in Timone.
Non si estrae ora un pacchetto condiviso e non si tocca `segreteria-hirpinia`. L'estrazione sarà un
progetto a parte, dopo Timone. Per renderla possibile:

- il modulo non importa direttamente le altre app: riceve beneficiari, permessi, regola di
  autorizzazione, notifiche, dati dell'ente e accesso ai file da interfacce definite nel modulo;
- gli importi passano da `Decimal` a **centesimi interi** (D-11).

Nel codice di origine il modulo dipende da `accounts`, `core`, `anagrafica` e `organizzazione` di
Hirpinia: quelle dipendenze vanno sostituite, non copiate.

### D-05 — Accesso solo con Sestante
**Tutti gli utenti entrano con «Accedi con SSO AGESCI Campania»**, capi, capicampo e delegati
compresi. Timone non ha registrazione, password né recupero password per gli utenti.

- `AUTH_USER_MODEL = "accounts.User"`, identificato dall'**email, unica e verificata**. L'email di
  accesso è quella di Sestante e non si modifica in Timone.
- L'account è legato al capo tramite il **codice socio**, non tramite l'email. Un capo ha al massimo
  un account.
- **Email condivise**: nell'export del 02/04/2026 15 indirizzi erano usati da 32 capi. Un'email
  corrisponde a un solo account: chi trova la propria già usata ne indica un'altra (D-65).
- Un utente di Sestante sconosciuto a Timone viene creato senza ruoli locali e vede solo la pagina
  per collegarsi al proprio codice socio (D-66).
- **Superutente di emergenza**: uno solo, locale, creato da `installa.sh`, con secondo fattore TOTP
  obbligatorio, per quando Sestante non risponde. Non ha un pulsante nella pagina di accesso.
- Il logout chiude solo la sessione di Timone.

### D-06 — Integrazione con Sestante
Come da contratto SSO, con Tana come riferimento:

- provider allauth `openid_connect` con id `sestante`, issuer
  `https://auth.agescicampania.net/application/o/timone/`;
- `SOCIAL_SESTANTE_CLIENT_ID` e `SOCIAL_SESTANTE_CLIENT_SECRET` in `.env`. Se sono vuote il pulsante
  è nascosto e l'app parte lo stesso;
- collegamento per email senza distinzione tra maiuscole e minuscole; login rifiutato con un
  messaggio chiaro se l'email manca o è duplicata;
- secondo fattore non richiesto a chi è entrato con Sestante **in quella sessione**, guardando il
  metodo della sessione e non l'esistenza di un account collegato. Vale per tutti, segreteria compresa: un
  obbligo in più si imposta su Sestante (nota da consegnare, A-07);
- foto del profilo da Sestante (scope `avatar`).

### D-07 — Ruoli
| Ruolo | Tipo | Come si ottiene |
|---|---|---|
| `ADMIN` | globale | gruppo Sestante `admin-multipiattaforma` |
| `SEGRETERIA` | globale | gruppo Sestante `segreteria` |
| `TECNICO` | globale | gruppo Sestante `tecnici` (D-81) |
| `IRO`, `RR` | locale | in automatico dall'incarico regionale attivo (D-12) |
| `INCARICATO_CDC` | locale | assegnato dalla segreteria su uno o più centri di costo |
| `REDAZIONE_NEWSLETTER` | locale | assegnato dalla segreteria |
| `CAPOCAMPO` | locale, per evento | dal file degli eventi o assegnato dalla segreteria |
| `DELEGATO` | locale, per evento | delega di un capocampo (D-42) |

- I ruoli globali si ricalcolano a ogni login SSO e si revocano se il gruppo sparisce. **Timone non
  li assegna mai.** I ruoli locali non sono mai toccati dal login. Quanto durano: D-82.
- Ruoli multipli per persona, con data di inizio e fine. Si chiudono, non si cancellano.
- `IRO`, `RR` e gli incaricati possono delegare a tempo, con revoca automatica alla fine del ruolo.
- Impersonificazione per assistenza: solo verso ruoli di rango uguale o inferiore, registrando
  l'utente reale e quello impersonato.
- Matrice dei permessi: § 8.

### D-08 — Anno scout
Dal 1° ottobre al 30 settembre, indicato con l'anno di chiusura (2026/27 = `2027`). Una sola
funzione di calcolo, nel nucleo. È una deroga (§ 2).

### D-09 — Beneficiari esterni
Relatori, formatori di altre regioni e persone non socie sono registrati dalla segreteria, senza
account. La nota la compila la segreteria per loro, oppure la persona stessa con un link (D-77).

### D-10 — Import dell'anagrafica
- Un solo formato: CSV «Ricerca Soci» di BuonaStrada (85 colonne, struttura letta su un file reale il
  30/12/2026). Niente lettore XLS.
- Si caricano solo gli adulti in comunità capi (`BRANCA` = `Adulti`). Le righe dei ragazzi sono **escluse e
  contate** nell'anteprima e non vengono mai salvate; in quel caso il file si elimina subito dopo la conferma
  o l'annullamento.
- `PRECENSITO`, `RINNOVO ADESIONE` e `NUOVA ADESIONE` valgono tutti come capo attivo; lo stato si vede nella
  scheda.
- Trappole del CSV: riga `sep=,`, BOM, valori `="…"`, virgola finale (DOMINIO § 5).
- Chiave `codice_socio`. Anteprima, anomalie, conferma; atomico e ripetibile senza effetti; nessuna
  riga scartata in silenzio. Lettura del file in funzioni pure.
- Identità della persona separata dal censimento annuale.
- Chi non compare più diventa non attivo: la cancellazione segue solo A-08.
- I valori sconosciuti diventano anomalie, mai corretti per somiglianza.

### D-11 — Denaro e distanze
Importi in **centesimi interi** ovunque: database, servizi, calcoli, export. Mai `float`. Le
distanze restano decimali con una cifra; l'importo chilometrico si arrotonda al centesimo, metà per
eccesso.

### D-12 — Incarichi regionali
Assegnati a mano dalla segreteria per anno scout, perché BuonaStrada non li contiene. Date di inizio e fine.

- **Posto maschile e posto femminile**, uno dei quali può essere vacante (deroga, § 2): Responsabili
  regionali, IRO, Incaricati al Metodo, alla Formazione Capi e alle Branche L/C, E/G e R/S.
- **Settori**, a discrezione del Comitato regionale: una persona sola oppure una diarchia, scelta settore per
  settore. Con una persona sola l'altro posto non risulta vacante. Oggi: Comunicazione; Giustizia, Pace e
  Nonviolenza. Altri si aggiungono dal sito.
- Senza vincolo: membri del Comitato e capi pattuglia.

Gli incarichi attivi di IRO e Responsabile regionale danno il ruolo in automatico.

### D-13 — Gruppi e alias
I gruppi si riconoscono dal numero **ordinale** dell'export, anche se cambiano nome; le zone dal nome, con
una tabella di alias gestita dalla segreteria. Gruppi e zone mai visti compaiono nell'anteprima e si creano
solo con la conferma. `COM REG CAMPANIA` è il Comitato regionale; `COM ZONA …` sono comitati
di zona, non comunità capi (caso reale: `COM ZONA BENEVENTO` nella zona Samnium).

### D-14 — Consensi
Importati e mostrati: 2A iscrizione e attività, 2B foto e video, 2C comunicazioni commerciali,
riviste. La newsletter è coperta dal **2A**: solo contenuti associativi, mai commerciali o di sponsor.

### D-15 — Interfaccia
Una sola applicazione Django, responsive, che sul telefono è l'app del capo. Installabile come PWA
dalla schermata Home, con service worker solo per installazione e notifiche push. **Solo online**:
nessun dato salvato nel dispositivo oltre alla sessione. htmx per le parti dinamiche. Nessun
framework JavaScript separato e nessuna API nella prima versione.

Tema **3.x** (Bootstrap 6 alpha), come Tana: i browser sotto i minimi vedono l'avviso del tema. È una
scelta consapevole, anche se esclude alcuni telefoni vecchi.

### D-16 — Notifiche
Email e Web Push standard (VAPID); su iPhone le push arrivano solo con l'app nella Home. Partono dopo
la conferma della transazione. Una notifica fallita non blocca mai un'operazione. Le notifiche di
servizio sono **separate da OneSignal**.

### D-65 — Richiesta di accesso di un capo
Sestante non ha registrazione libera. Un capo senza account:

1. dalla pagina pubblica di Timone inserisce codice socio ed email di BuonaStrada. Può indicare
   un'email diversa per l'accesso: il campo c'è sempre, con la spiegazione che serve a chi condivide
   l'email con un altro capo. La **risposta è sempre la stessa**, che i dati corrispondano o no;
2. se corrispondono a un capo attivo, la richiesta va in coda alla segreteria, che vede evidenziate
   le email diverse da BuonaStrada e quelle già usate da un altro account. Queste ultime vanno
   cambiate prima di approvare;
3. la **segreteria approva** o rifiuta. All'approvazione Timone pre-registra l'utente con
   quell'email, lo lega al codice socio, crea l'invito su Sestante e manda il link;
4. la persona crea l'account su Sestante, con secondo fattore, ed entra in Timone.

Regole dell'invito dal contratto SSO § 10: solo ruoli locali, scadenza 7 giorni, link riutilizzabile
fino alla scadenza, nessun nuovo tentativo automatico, revoca se la richiesta viene annullata,
Il token degli inviti (D-78) mai nei log. L'account creato vale **solo per Timone**. Senza token la
piattaforma funziona e avvisa la segreteria che l'invito non può partire.

Nessun invito di massa: entra solo chi ne ha necessità (circa cento persone il primo anno, poche decine poi).

Limiti sui tentativi con django-axes o equivalente, usando l'IP del client letto come da A-03.

### D-66 — Collegamento tra account Sestante e capo
Al primo accesso di un utente non pre-registrato:

- se la sua email è di **un solo** capo attivo senza account, il collegamento è automatico;
- altrimenti l'utente indica il codice socio e la **segreteria approva**.

Spostare un collegamento spetta solo alla segreteria e resta nello storico.

### D-67 — Email per gli avvisi
Nel profilo c'è un'email per gli avvisi, precompilata con quella dell'account e modificabile. La
nuova email vale solo dopo la conferma da un link. Non cambia l'email di accesso.

### D-68 — Soci con due codici
Capita a chi è stato ricensito con un codice nuovo, se il nazionale non riesce a riconciliare i due.
- Timone cerca i possibili doppioni: stesso **codice fiscale** (indizio forte), oppure stesso nome, cognome e
  data di nascita. **Decide sempre la segreteria**: collega i due codici o dice che sono persone diverse.
- Vale il codice con l'**anno di censimento più alto**; a parità di anno sceglie la segreteria. L'altro resta
  collegato, anche per le statistiche. Account, note e incarichi seguono la persona, non il codice.

### D-69 — Icona dell'app
Approvata il 30/12/2026: ruota di timone bianca su viola `#462D7B`, con l'emblema ufficiale di AGESCI
Campania al posto del mozzo. Sotto i 180 px l'emblema non si legge: resta la sola ruota con il mozzo
dorato `#FFCC1E`, come nell'icona di Plancia.

- Sorgenti e script in `docs/icona/`, immagini generate in `static/timone/img/pwa/`. Le icone si
  rigenerano con lo script, non si ridisegnano. **L'emblema non si modifica.**
- Manifest: `icona-192.png` e `icona-512.png` con `purpose: any`, le `icona-maskable-*` con `purpose:
  maskable`. iPhone: `apple-touch-icon.png`. Icone PWA e favicon tramite `{% static %}`, con hash.
- Dashboard di Sestante: `icona-sestante.png` all'URL **senza hash**, stabile tra le release.
- Notifiche push su Android: `badge-notifiche-96.png` come `badge`.
- Testata del sito: la sola ruota bianca con il mozzo dorato, `static/timone/img/logo-testata.svg`, generata dallo
  stesso script. L'emblema sta nel piè di pagina (Andrea, 01/01/2027).

### D-70 — Colore del sito
Approvata il 30/12/2026 (era la proposta P-01, che prevedeva il viola dei capi): lo stesso viola dell'icona,
`#462D7B`, con la variante del tema `AGESCI_THEME_BRANCA = "generico2"`. Lo usano anche le pagine d'errore e
di manutenzione e il `theme_color` del manifest.

### D-75 — Testi, informativa e aggiornamento dal web
Approvata il 30/12/2026 (P-02, P-13).
- Testi delle email modificabili dalla segreteria, con anteprima e ritorno al testo originale.
- Informativa modificabile dal sito, con le versioni. La prima bozza la scrive chi sviluppa; la approva la
  Regione prima della produzione. Approvata da Andrea il 01/01/2027 e pubblicata lo stesso giorno; la
  valutazione d'impatto la conserva lui.
- L'amministratore può avviare l'aggiornamento da una pagina, come in Plancia e Tana.

### D-26 — Titolari del trattamento
- Note spese, anticipi, IBAN, spostamenti, targhe, giustificativi, bilanci: **AGESCI Regione
  Campania**, C.F. 80094100635.
- Anagrafica e consensi: **AGESCI APS nazionale**; la Regione li tratta su delega. Andrea ha
  confermato la delega il 30/12/2026.

### D-79 — Accessi e ruoli sulle altre piattaforme
Approvata da Andrea il 01/01/2027. Contratto:
[`INTEGRAZIONE-RUOLI.md`](https://raw.githubusercontent.com/AGESCI-Campania/agesci-campania-linee-guida/main/docs/INTEGRAZIONE-RUOLI.md)
versione 1, di cui Timone è l'unico client.
- Chi è nel gruppo `gestione-utenti` di Sestante vede, **in sola lettura**, gli account di Sestante, le
  piattaforme in cui ogni persona può entrare e i ruoli che ha lì. Nessun altro ruolo di Timone, nemmeno
  l'amministratore, apre la pagina senza quel gruppo; non vale impersonando né per il superutente.
- Gli account si leggono con i permessi della persona collegata: provider separato `timone-account`,
  accesso di 15 minuti senza rinnovo, token cifrato nella sessione e revocato all'uscita.
- I ruoli locali si chiedono alle piattaforme solo dal server e solo all'apertura della scheda. **Non se ne
  salva copia**, nemmeno in cache o nei log.
- Le piattaforme sono un elenco in `.env`: codice, nome, indirizzo https e token. Aggiungerne una non
  richiede codice.
- Errore, manutenzione, risposta non valida o oltre 3 secondi: «non disponibile», mai «nessun ruolo». Con
  `non_trovata`: «nessun ruolo comunicato».
- Senza configurazione la pagina non compare. Le modifiche agli account richiedono una decisione a parte.

### D-80 — Pagine aperte dopo un aggiornamento e «Da sapere»
Approvata da Andrea il 01/01/2027. Timone ricarica da solo le pagine rimaste aperte dopo un aggiornamento,
tranne quelle con un modulo scritto a metà: lì compare un avviso con «Aggiorna». Il controllo si fa quando si
torna sulla pagina e ogni 15 minuti mentre è in vista; senza rete o in manutenzione non fa nulla.

Le novità che chiedono di fare qualcosa si mostrano una volta per persona nella pagina iniziale, a chi
riguardano, finché non preme «Ho capito». Testo e destinatari si decidono a ogni release. Chi entra per la prima
volta dopo non vede quelle vecchie, e nessuno può premere «Ho capito» al posto di un altro.

### D-81 — Stato delle piattaforme e ruolo tecnico
Approvata da Andrea il 02/01/2027, sviluppata con il suo ok dello stesso giorno. Serve alla futura pattuglia
informatica: un quadro di cosa va aggiornato, chi se ne occupa e cosa chiedere a chi sviluppa.

**Il quadro.** Una riga per frontend, Sestante, Plancia, Tana, Timone e tema AGESCI:
- versione installata e ultima pubblicata; per Sestante, che non usa release, l'ultimo commit di `main`;
- versione delle linee guida, dal registro, senza le deroghe;
- versione del tema usata da ogni piattaforma; la riga del tema ha solo ultima versione e linee guida. I numeri del
  pacchetto Python e di quello npm si scrivono in modo diverso e si confrontano come uguali;
- applicativi in uso (Caddy, Authentik, PostgreSQL, Redis, nginx, Python), ultima versione della stessa serie, serie
  più recente e fine del supporto. Contano solo le versioni stabili;
- data dell'ultimo backup.

Un dato che non si legge è «non disponibile», mai «aggiornato».

**Lavoro in più persone.** «Me ne occupo io», «Non importante» e «Copia la richiesta», un testo pronto per chi sviluppa;
Timone non apre issue da solo. «Non importante» vale per una sola versione, con motivo e data in cui riparlarne, entro
6 mesi; le correzioni della serie in uso si vedono comunque. Lo storico dice chi ha fatto cosa.

**Avvisi.** Email il **sabato mattina**, solo se c'è qualcosa di nuovo; subito, in qualunque giorno, se un backup manca da
più di 2 giorni. A tecnici e amministratori; ognuno può spegnerle. Gli avvisi di sicurezza di GitHub sono rimandati.

**Da dove arrivano i dati.** Uno script sul server, con l'utente `agesci`, scrive ogni ora un file che Timone legge
soltanto. Timone non ha accesso a Docker né alle cartelle delle altre piattaforme; l'elenco di queste sta sul server. Il
file contiene solo versioni e date, mai variabili o segreti. I cinque progetti stanno in `/opt` e `agesci` li
legge: confermato da Andrea in produzione il 02/01/2027.

Con «Controlla ora» (approvato da Andrea il 02/01/2027, timone#33) Timone rilegge le ultime versioni pubblicate, al massimo
ogni 10 minuti, e chiede al server una lettura immediata creando un file vuoto. Il server guarda solo se il file c'è: dal
web non arriva nessun comando.

**Il ruolo.** `TECNICO` arriva dal gruppo `tecnici` di Sestante, si somma agli altri e non apre soci, note spese, bilanci,
ruoli né impersonificazione. Timone non lo assegna. Vede il quadro e può avviare gli aggiornamenti; l'amministratore può
fare le stesse cose, la segreteria no.

**Aggiornamenti.** Timone non comanda le altre piattaforme: apre la loro pagina Aggiornamenti, dove si conferma
l'identità. Frontend e Sestante si aggiornano solo dal terminale, e si mostra il comando. Gli applicativi si
aggiornano nel repository di ogni piattaforma, mai con un pulsante.

**Rischio accettato.** Per un limite di Authentik, chi gestisce gli utenti di Sestante potrebbe assegnare il gruppo anche
senza averne il permesso nell'interfaccia. Gli amministratori di Sestante ricevono un avviso, il ruolo non apre dati
personali e dal web si installa solo l'ultima release pubblicata.

### D-82 — Durata dei ruoli globali
Decisa da Andrea il 02/01/2027 per tutte le piattaforme (linee guida v2.6, § 9 e § 10; timone#35). Riguarda `ADMIN`,
`SEGRETERIA` e `TECNICO`:

- valgono solo in una sessione aperta con Sestante e per al massimo **4 ore** dall'ultima lettura dei gruppi. Poi Timone
  propone di confermare l'accesso con Sestante; il resto della sessione continua, con i ruoli locali;
- per avviare o annullare un aggiornamento (D-75) la lettura deve avere meno di **5 minuti**;
- dopo **30 giorni** senza una nuova lettura il ruolo è **sospeso** anche fuori dalla sessione: niente email a
  segreteria, amministratori e tecnici. Torna al primo accesso con Sestante;
- **la sospensione toglie permessi, mai protezioni**: per decidere chi può entrare al posto di una persona o modificarne
  l'account contano anche i ruoli sospesi, scaduti nella sessione o di un account disattivato;
- **nessuno si dà da solo un ruolo locale**, che resterebbe anche dopo aver perso quello su Sestante: incaricato di un
  centro, redazione e gli incarichi che danno un ruolo (IRO e Responsabile regionale) li assegna o li prolunga
  un'altra persona. Vale anche entrando al posto di un altro;
- ruoli locali e superutente di emergenza non cambiano.

Entrando al posto di un altro conta la sessione di chi agisce davvero: le sue 4 ore non ripartono.

---

## 4. Decisioni: bilancio eventi

### D-39 — Scopo
Compilare preventivo e consuntivo secondo il «Modello unico di bilancio gestione eventi» nazionale,
versione 3.03, e produrre i PDF da caricare su BuonaCaccia. In Timone **non c'è approvazione**. Il
preventivo è informativo.

### D-40 — Varianti e voci
La variante si deduce dal tipo di evento, in una tabella modificabile dalla segreteria. Tipi iniziali: quelli
del modello 3.03. **Formazione Capi**: CFA, CFM L/C, E/G e R/S, Campo Capi Gruppo, Stage Capi Gruppo (1 e 2
giorni). **Area Metodo**: tutti gli altri, compreso il Campo PC per capi.

| Variante | Entrate |
|---|---|
| **Area Metodo** | A1 fondo gestione, A2 quote partecipanti, A3 quote staff, A4–A5 altre entrate |
| **Formazione Capi** | A1 fondo gestione, A2 quote allievi, A3 staff formativo, A4 staff logistico, A5–A6 altre entrate |

Uscite comuni, ciascuna in **cassa** o **banca**:

- **Prima**: B11 accantonamento, B12 viaggi staff, B13 viveri.
- **Campo**: B21 accantonamento, B22 spostamenti e trasporti, B23 viveri, B24 cancelleria e stampati,
  B25 viaggi staff, B26 materiale vario (da dettagliare), B27 relatori, B28 varie.
- **Dopo**: B31 accantonamento, B32 viaggi staff, B33 viveri.

Errore noto del modello 3.03, da **non** ereditare: nel foglio 8 la tabella del fondo gestione è
sfasata di una colonna (CFM E/G legge il valore di CFM L/C, CFM R/S quello di CFM E/G).

### D-41 — Eventi e capicampo
La segreteria carica un xlsx, con modello scaricabile da Timone:

| Colonna | Obbligatoria |
|---|---|
| Titolo evento | sì |
| Codice BuonaCaccia | no |
| Link all'evento su BuonaCaccia | no |
| Codice socio capocampo 1 | sì, presente in anagrafica |
| Email capocampo 1 | sì |
| Codice socio capocampo 2 | no |
| Email capocampo 2 | se c'è il codice socio 2 |
| Scadenza preventivo | sì |
| Scadenza consuntivo | sì, successiva alla prima |

- Anteprima con codice socio, nome ed email affiancati, anomalie, conferma; atomico.
- Un evento con un **codice BuonaCaccia già presente si aggiorna**. Senza codice nasce un evento
  nuovo e l'anteprima segnala i titoli già presenti.
- Codice e link si ricavano l'uno dall'altro (`https://buonacaccia.net/event.aspx?e=<codice>`, senza
  distinzione di maiuscole nel percorso). Se non coincidono è un'anomalia. URL base configurabile
  (V-23).
- La segreteria può creare e correggere eventi a mano. Tipo, date e luogo può completarli anche il
  capocampo che compila.
- L'evento è lo stesso oggetto a cui si imputano le note spese; i dati dei due moduli restano
  separati.

**Accesso dei capicampo.** Alla conferma, per chi non ha un account Timone pre-registra l'utente con
l'email del file, lo lega al codice socio e manda l'invito Sestante (D-65, senza altra approvazione:
la conferma è già della segreteria). Chi ha già un account riceve solo l'avviso con il link
all'evento; il suo account non cambia. Un'email del file già usata dall'account di un altro capo è
un'anomalia da correggere prima della conferma. L'email del file precompila quella per gli avvisi (D-67).

### D-42 — Compilatore unico e delega
- Per il **preventivo** e, separatamente, per il **consuntivo** c'è un solo compilatore. Uno dei due
  capicampo indica se stesso, l'altro capocampo o il delegato di uno dei due. La prima indicazione
  vince, con blocco della riga nel database.
- Senza compilatore il bilancio non si modifica. Solo il compilatore modifica; gli altri vedono.
- Solo il compilatore attuale cede il ruolo a un altro soggetto ammesso. La segreteria può sempre
  riassegnarlo. Ogni passaggio resta nello storico.
- Un capocampo può delegare un altro capo. Il delegato **non delega** a sua volta. La delega è
  revocabile. Se il delegato non ha un account, l'invito parte da solo verso l'email di BuonaStrada e la delega
  vale dal primo accesso; la segreteria lo vede e non approva. Un'email già usata da un altro account passa
  alla segreteria. La delega scade **90 giorni dopo la fine dell'evento**, o quando il capocampo che l'ha data viene
  tolto. Se cade la delega del compilatore, la fase resta senza compilatore.

### D-43 — Prima nota e calcolo
- Uscite riga per riga: descrizione, costo unitario, quantità, importo calcolato, causale, cassa o
  banca. Entrate nel bilancio: numero e quota per le quote, importo per le altre; per le quote si
  indica cassa o banca.
- Preventivo e consuntivo hanno righe separate. Il consuntivo mostra accanto il preventivo.
- A1 è proposto da una tabella per anno scout e tipo di evento (oggi 0 per la Campania) e si può
  modificare. Quote e iscritti di BuonaCaccia si inseriscono a mano.
- **Saldo = entrate − uscite.** Zero: nulla da dare né da ricevere. Positivo: somma da restituire
  alla Regione. Negativo: somma da inviare ai capi evento.
- **Nessun giustificativo** in questo modulo.
- La segreteria vede affiancati, senza sommarli, il totale delle note spese liquidate dell'evento e
  il bilancio.

### D-44 — Documenti
PDF fedeli all'impaginazione del modello 3.03, **sempre sotto 1 MB** (limite di BuonaCaccia), con un
test automatico su un evento grande. Nessun Excel in uscita.

1. Bilancio preventivo. 2. Bilancio consuntivo.
3. Dichiarazione sul saldo: con disavanzo i capicampo chiedono l'integrazione, con avanzo si impegnano
   a versarlo. IBAN e intestatario per l'integrazione si scrivono sempre a mano e sono cifrati. L'IBAN della
   Regione è nelle impostazioni, lo inserisce la segreteria con storico: finché è vuoto la dichiarazione con
   avanzo non si genera e c'è un avviso. Causale «Avanzo [evento] – data – luogo – capi evento».
4. Statistiche per la segreteria: partecipanti, staff, entrate e costi per voce, e i campi che compila
   la segreteria (anticipo dei ristorni BuonaCaccia, quote per annullamenti sotto i 3 giorni, diritti
   di segreteria, spese a carico regionale o nazionale).

Durante la compilazione si scarica un'anteprima con filigrana «BOZZA». Il definitivo nasce all'invio;
la dichiarazione all'invio del consuntivo.

### D-45 — Fasi e scadenze
```
PREVENTIVO_DA_COMPILARE → PREVENTIVO_INVIATO → CONSUNTIVO_DA_COMPILARE → CONSUNTIVO_INVIATO
```
- L'invio, fatto dal compilatore, chiude la fase e produce il PDF. Il consuntivo si apre solo dopo
  l'invio del preventivo.
- Le scadenze **segnalano e non bloccano**. Promemoria 7 giorni e 1 giorno prima, poi ogni settimana
  dopo la scadenza, al compilatore o ai capicampo se manca. In elenco l'evento risulta in ritardo.
- **Riapre una fase solo la segreteria**, con motivazione. Il preventivo solo se il consuntivo non ha
  righe.
- Visibilità: capicampo, delegati e segreteria; IRO e Responsabili regionali in sola lettura su tutti. Sull'
  evento la segreteria può indicare un centro di costo, facoltativo: i suoi incaricati leggono il bilancio.

---

## 5. Decisioni: nota spese

Le regole sono quelle del modulo Hirpinia, salvo quanto scritto qui.

### D-17 — Nota e righe
- Una nota raccoglie le spese di **una sola occasione**: un evento, un incarico, un centro di costo,
  un IBAN. Numero `AAAA/NNNN` assegnato all'invio.
- Categorie configurabili ad albero; ciascuna dice se servono giustificativo, tratta o descrizione.
  Iniziali dall'Allegato A: auto, treno/nave, aereo, bus/metro/taxi, parcheggio, alloggio, vitto,
  cancelleria, materiale, varie.
- Chiunque può creare un evento; la segreteria lo valida o lo unisce a un altro.
- La segreteria può compilare per un altro capo o per un beneficiario esterno.
- L'anno di spesa è quello della prima spesa; il budget si consuma nell'anno del pagamento.

### D-77 — Nota compilata con un link, senza account
Decisa da Andrea il 31/12/2026.
- La segreteria sceglie la persona dall'anagrafica o ne registra nome, cognome ed email; sceglie evento,
  incarico e centro di costo e manda il link. Chi ha un account riceve solo l'avviso ed entra da lì.
- Il link parte **solo via email**. La segreteria può mandarne una copia **solo** al proprio indirizzo
  istituzionale, scritto nelle impostazioni. Vale per una sola nota e 30 giorni dall'ultima email o
  dall'ultimo accesso; un link nuovo annulla i precedenti. Si può annullare.
- La persona legge l'informativa, scrive codice fiscale (obbligatorio per i non soci), IBAN, spese e
  giustificativi, e invia con la dichiarazione. Con lo stesso link segue lo stato, integra e conferma.
- Dal link non si vedono elenchi, eventi o persone: i passeggeri si scrivono a mano. IBAN e codice fiscale,
  una volta salvati, si vedono solo in parte e dopo l'invio da lì non si cambiano.
- All'invio parte un **codice di conferma** solo alla persona (6 cifre, 24 ore, 5 tentativi). Se non arriva
  la nota è **inviata lo stesso**, segnalata come «identità da confermare»: la segreteria rimanda il codice o
  verifica fuori da Timone e registra come. Finché manca la conferma la nota **non si approva**.
- La conferma serve per ogni nota aperta con il link quando era in bozza, anche se poi la invia la
  segreteria; se la invia il titolare dal proprio account basta l'accesso. Se il link va a un'altra email, la
  conferma avuta con il codice si ripete.
- Verifica, autorizzazione e pagamento sono uguali per tutte le note. Gli anticipi con il link non ci sono.

### D-78 — Impostazioni dalla piattaforma
Decisa da Andrea il 31/12/2026. Gli amministratori configurano in Timone l'invio delle email (Google
Workspace con un account di servizio dedicato, oppure un server SMTP), Google Gruppi, Drive,
OpenRouteService, il segreto degli avvisi OneSignal, il token degli inviti di Sestante e gli indirizzi che
ricevono gli errori. I segreti sono cifrati nel database e non si mostrano mai più; ogni modifica resta nello
storico senza il valore. Restano in `.env` database, chiavi interne, indirizzo del sito, backup e il
collegamento per l'accesso con Sestante: se fosse sbagliato non entrerebbe più nessuno.

«Impostazioni» è una voce di menù sola e una pagina sola, a sezioni richiudibili con il loro stato accanto al
titolo. Si compilano lì le sezioni brevi (Generale, riepilogo delle note spese) e si controllano gli
aggiornamenti; le altre hanno «Apri». Ogni sezione si salva da sola. I permessi non cambiano: ognuno vede solo le
sezioni che può usare. Le impostazioni di un modulo restano nel modulo (Andrea, 01/01/2027).

**Mailpit per le prove** (decisa da Andrea il 01/01/2027). È il terzo modo di invio e lo sceglie solo un
amministratore:
- finché è attivo **tutte** le email di Timone vanno a Mailpit e nessuna ai destinatari veri. Se non risponde
  si vede l'errore: mai ripiegare sull'invio vero;
- amministratori e segreteria vedono l'avviso nella pagina iniziale. Le email le leggono solo gli
  amministratori, mai durante un'impersonificazione, con l'interfaccia completa di Mailpit dentro Timone;
- deroga alla CSP (A-09) limitata a quella pagina;
- servizio sempre avviato, senza porte pubblicate né variabili da impostare; email conservate 7 giorni, al
  massimo 500;
- le configurazioni di Google e SMTP restano salvate; tornare all'invio vero richiede una conferma esplicita.

### D-18 — Stati
```
BOZZA → INVIATA → IN_VERIFICA → APPROVATA → AUTORIZZATA → LIQUIDATA
IN_VERIFICA ⇄ DA_INTEGRARE    (serve un nuovo allegato)
IN_VERIFICA ⇄ DA_CONFERMARE   (basta l'assenso del capo a una correzione)
IN_VERIFICA → RESPINTA        (motivazione obbligatoria)
APPROVATA → IN_VERIFICA         (chi autorizza la rimanda, motivazione obbligatoria)
BOZZA, INVIATA → ANNULLATA    BOZZA → DECADUTA (chiusura dell'anno scout)
```
L'anno lo **chiude la segreteria** con un pulsante, dopo aver visto quante bozze decadono: niente di automatico.
Transizioni solo dal servizio dedicato, con blocco della riga e storico. La correzione di un importo
conserva quello originale. Una nota liquidata non si annulla e non si elimina.

### D-19 — Autorizzazione
- Dopo l'approvazione della segreteria autorizzano gli **IRO**, con regola **singola** (basta uno) o
  **doppia** (entrambi), impostata da IRO o amministratore. All'avvio è singola.
- Chi autorizza può anche **rimandare in verifica** con motivazione; non può respingere.
- Regola doppia con **un solo IRO in carica: basta lui**.
- **Entrambi i posti IRO vacanti**: autorizzano i Responsabili regionali con la stessa regola.
- Chi autorizza può farlo anche sulle proprie note: viene segnalato, non bloccato.
- Lo stesso vale per gli anticipi.

### D-20 — Rimborsi chilometrici
| Fascia | Condizione | Dal 12/10/2026 |
|---|---|---|
| 3 o più occupanti | conducente incluso, qualsiasi distanza | 0,40 €/km |
| 1–2 occupanti, breve | fino a 200 km compresi | 0,30 €/km |
| 1–2 occupanti, lunga | oltre 200 km, su **tutti** i km | 0,25 €/km |

- Tariffe con date di validità: vale quella del giorno della spesa. Se manca, non si calcola e si
  segnala (V-08).
- **Andata e ritorno**: fascia sui km totali e sugli occupanti del tratto più lungo; a parità di
  distanza, il numero maggiore. Il ritorno si crea duplicando la riga invertita.
- **Altri spostamenti**: ogni tratta da sola, conta solo la soglia dei 200 km.
- Partenza e arrivo da un elenco dei comuni italiani; località estere cercate a parte. Distanza
  stradale da **OpenRouteService**, congelata sulla riga. Solo la segreteria la corregge. Se il
  servizio non risponde si segnala: mai un valore indovinato.
- Il capo indica la targa e i passeggeri, dall'anagrafica o a nome libero. Segnalazioni non bloccanti:
  passeggero che chiede il rimborso della stessa tratta per lo stesso evento; stessa targa in note
  diverse con periodi sovrapposti.

Errore noto del modulo cartaceo, da non ereditare: la cella `H25` dell'Allegato A vale 0 e azzera la
fascia oltre 200 km.

### D-21 — Giustificativi e firma
- Foto o PDF; un file può coprire più righe. Invio bloccato se ne manca uno obbligatorio.
- Limiti ripresi da Hirpinia: 10 MB per file, 10 file per riga; HEIC convertito in JPEG, immagini
  ridotte a 2000 px; i **PDF non si modificano mai**.
- Tracciamento degli originali cartacei attivo e disattivabile: se mancano c'è un avviso, senza blocco.
- Promemoria sull'intestazione delle fatture: AGESCI Regione Campania, C.F. 80094100635, Via Strettola
  S. Anna alle Paludi 140, 80142 Napoli.
- L'invio autenticato, con la dichiarazione «Le spese sostenute sono nell'esclusivo interesse
  dell'AGESCI», sostituisce la firma. Data, ora e account restano nello storico e sul PDF. Per le note
  compilate con il link vale l'invio confermato come in D-77.

### D-22 — IBAN e pagamento
- IBAN nel profilo, **cifrato** (`TIMONE_CHIAVE_CIFRATURA`), proposto e copiato sulla nota. In chiaro
  solo al titolare e alla segreteria; mascherato altrove. Mai in log, errori, elenchi o export non
  bancari. Avviso se l'intestatario è diverso dal beneficiario. Ogni modifica è registrata.
- Il bonifico si fa fuori da Timone. La segreteria registra data e riferimento (CRO/TRN) e la nota
  diventa liquidata.

### D-23 — Anticipi
```
RICHIESTO → IN_VERIFICA → APPROVATO → AUTORIZZATO → EROGATO → CHIUSO   (+ RESPINTO, ANNULLATO)
```
Si chiude con la nota dell'evento: totale = spese − anticipo. Se l'anticipo supera le spese, la nota
mostra il saldo da restituire e la segreteria registra la restituzione. Promemoria finché è aperto.
Un anticipo **erogato conta come impegnato** sul budget.

### D-24 — Centri di costo e budget
- Albero di centri con incaricati collegati e budget per anno scout, senza somme tra padre e figli.
- *Speso* = note liquidate. *Impegnato* = note approvate o autorizzate non pagate, più anticipi erogati
  non chiusi. *Residuo* = budget − speso; accanto un residuo indicativo che toglie anche l'impegnato.
- All'inizio non c'è nessun centro. Timone parte da zero: per ogni centro e anno la segreteria può indicare la
  somma già spesa prima di Timone.
- Lo sforamento si segnala e non blocca. Import xlsx con modello, anteprima e conferma.
- Il capo propone il centro; la segreteria può cambiarlo in verifica, con storico.

### D-25 — Documenti, copie e avvisi
- PDF della nota con i giustificativi in coda; export csv e xlsx per la segreteria.
- Copia di PDF e giustificativi su un **Drive condiviso** della Regione dopo la liquidazione, in
  cartelle «anno scout / centro di costo / numero della nota», senza nomi di persona. Le copie seguono gli stessi tempi di conservazione (A-08).
- Promemoria settimanali per note in bozza o da integrare e anticipi aperti; giornalieri negli ultimi
  15 giorni prima del 30 settembre. Riepilogo a segreteria e IRO con giorni e ora
  configurabili, all'avvio **lunedì e giovedì alle 8**, solo se c'è qualcosa in attesa.

---

## 6. Decisioni: newsletter

### D-46 — Ruolo del modulo
OneSignal (piano **Growth**) resta lo strumento per disegnare e inviare. Timone gestisce in italiano
iscritti, pubblici e statistiche. Non invia newsletter e non gestisce modelli.

### D-47 — App OneSignal
Due app: **capi** ed **eventi R/S**; altre in futuro. Per ciascuna: nome, app id, chiave API cifrata,
pubblico, stato. Le chiavi le configura l'amministratore e non si mostrano più dopo l'inserimento.
La chiave di organizzazione non si conserva.

### D-48 — Client
Adattatore proprio su `httpx`, non la libreria ufficiale: unico punto che conosce indirizzi e formati,
rispetta `Retry-After` e i limiti, non scrive mai email o chiavi nei log.

Limiti letti nella documentazione OneSignal il 21/11/2026, **da riverificare** (V-24): 10 etichette per
utente; 1000 scritture di utenti al secondo per app; 1 lettura al secondo per app di utenti e messaggi;
un solo export alla volta per account; nei filtri dei segmenti fino a 50 valori per elenco e 200 voci in
tutto; nome del segmento fino a 128 caratteri; 3 Event Stream e 10.000 eventi.

### D-49 — Iscritti
- **Capi**: sincronizzati dopo ogni import confermato.
- **R/S**: caricati dalla segreteria con lo stesso formato dell'export dei capi; la colonna della
  branca vale `Branca R/S` invece di `Adulti`. Altri valori sono anomalie. Hanno almeno 16 anni,
  quindi **ci sono minorenni**.
- A OneSignal vanno **solo** email, un identificativo casuale generato da Timone ed etichette. **Mai
  nome, cognome o codice socio.**
- Etichette: zona, gruppo, branca, anno di censimento; l'incarico regionale principale come
  desiderata. **L'unità R/S non si usa**: il dato di noviziato e clan non è affidabile.
- Chi non rinnova resta iscritto con l'ultimo anno e il filtro sull'anno lo esclude, fino alla
  scadenza dei dati (A-08), quando va tolto anche da OneSignal.
- Un'email usata da più capi è un solo iscritto. Se i loro dati differiscono è un'anomalia e la
  segreteria sceglie quale usare.

### D-51 — Pubblici e segmenti
- Un pubblico si definisce in italiano per zona, gruppo, branca, anno e incarico, con E/O. Mostra il
  numero previsto di destinatari. Si può collegare a un segmento OneSignal, a un gruppo Google o a
  entrambi.
- Diventa segmento solo quando si **pubblica**. Limite di **10 segmenti per app**: Timone mostra i
  posti occupati e permette di ritirare un segmento.
- Se un pubblico supera i limiti dei filtri lo spiega, senza troncarlo in silenzio.

### D-52 — Disiscrizioni
**Sempre rispettate**: chi si è disiscritto da un'app non vi viene mai reiscritto, anche se ricompare in un
import. Vale per quella app: se la persona compare in un import per l'altra, lì è un iscritto nuovo (deciso il
01/01/2027). Chi si è disiscritto mentre era nell'app sbagliata (D-53) resta fuori da tutte e due. Timone non scrive mai lo stato di iscrizione su OneSignal.

### D-53 — Allineamento iniziale
Oggi le app non rispettano la divisione prevista. Prima della prima sincronizzazione: export degli
utenti esistenti, disiscritti subito tra gli esclusi, etichette vecchie da cancellare, iscritti
nell'app sbagliata da spostare con conferma della segreteria.

### D-54 — Statistiche
- Per invio, per segmento e zona, nel tempo, e **per persona solo per i capi**, conservate 24 mesi e
  visibili solo a segreteria e amministratore.
- **Per gli R/S solo totali** per invio, zona e gruppo. Per calcolarli Timone legge il file di OneSignal
  in memoria e salva solo i totali: chi ha aperto o cliccato non viene mai salvato né mostrato.
- La pagina ricorda che le aperture sono approssimate dai sistemi di privacy della posta.

### D-55 — Redazione
Crea e pubblica i pubblici, vede iscritti in numero e statistiche aggregate. Non vede dati per
persona e non carica elenchi.

### D-76 — Regole aggiuntive
Approvate il 30/12/2026 (P-06, P-07, P-08, P-17).
- Disiscrizioni ricevute da OneSignal con un Event Stream protetto, più un controllo notturno.
- Statistiche per persona, solo dei capi, scaricate 7 giorni dopo l'invio.
- Tra gli esclusi, dopo la scadenza dell'anagrafica, resta solo un'impronta dell'email.
- Totali R/S nascosti sotto i 5 iscritti.

---

## 7. Decisioni: gruppi Google

Riferimento indicato da Andrea: le mailing list di `segreteria-hirpinia`
(`apps/pattuglie/mailing_list.py`, `google_gruppi.py`, `docs/mailing-list/google-workspace.md`,
decisione D-74 di quel repo). Si riprendono struttura, protezioni e guida di configurazione, con le
differenze indicate sotto.

### D-57 — Scopo
Gruppi su `@agescicampania.net` per comunicare con i capi. Membri presi dall'anagrafica tramite i
pubblici (D-51). Oltre ai capi sono ammessi gli **R/S dai 16 anni** (D-71) e, con liste temporanee, gli
**E/G** (D-72). **Mai L/C.** Nessun gruppo automatico per evento. Li gestiscono solo
segreteria e amministratore.

### D-58 — Collegamento a Google
- Service account dedicato con il solo ruolo **Groups Admin**, **senza delega a livello di dominio**.
  Chiave inserita dal sito e cifrata (D-78), diversa da quella di Drive e mai usata in
  sviluppo.
- Admin SDK Directory e Groups Settings API. Pulsante «Controlla il collegamento» in sola lettura, che
  dice cosa manca.
- Proprietario di ogni gruppo: una casella della segreteria sul dominio (V-31).

### D-59 — Profili
Si sceglie per ogni gruppo; quello iniziale è **avvisi**.

| | Avvisi | Discussione |
|---|---|---|
| Chi scrive | solo i gestori | i membri; gli esterni aspettano l'approvazione |
| Risposte | al mittente | a tutta la lista |

Per entrambi: membri esterni al dominio ammessi, ingresso solo da Timone o dai gestori, elenco dei
membri visibile solo ai gestori, **uscita spontanea permessa**.

### D-60 — Accensione, gruppi creati e gruppi adottati
- Prima di accendere si vede l'elenco letto da Google, senza scrivere. La conferma vale **solo per
  quell'elenco**: se cambia, si ricontrolla.
- **Creati** da Timone: prima il gruppo, poi le impostazioni, poi i membri, perché un gruppo nuovo può
  nascere aperto. Un segno casuale nella descrizione riconosce il gruppo se la risposta si perde.
- **Adottati**: la segreteria collega un gruppo esistente. Chi è in anagrafica e nel pubblico passa
  sotto la gestione di Timone; **chi è in anagrafica ma fuori dal pubblico esce**, dopo l'anteprima;
  **chi non è in anagrafica resta e non viene mai tolto**. Le impostazioni del gruppo cambiano solo
  con conferma esplicita.
- Spegnere ferma gli aggiornamenti e lascia il gruppo com'è. Timone non elimina mai un gruppo, con
  la sola eccezione delle liste temporanee E/G che ha creato (D-72).

### D-61 — Aggiornamento
- Dopo ogni import confermato e ogni notte. Le uscite sempre per ultime. Un solo aggiornamento alla
  volta.
- Non tocca membri aggiunti a mano, gestori e proprietari.
- **Chi esce da solo non viene rimesso**: finisce tra gli esclusi del gruppo. La segreteria può
  escludere e riammettere.
- Se un aggiornamento toglierebbe **più del 20%** dei membri gestiti, si ferma, avvisa la segreteria e
  aspetta la conferma.
- Google non restituisce subito l'id degli indirizzi esterni e considera uguali grafie diverse dello
  stesso Gmail: riprendere la gestione di Hirpinia.
- Un gruppo sparito da Google non si ricrea da solo.
- Indirizzi, token e risposte di Google mai in log, esiti ed errori: solo numeri.
- Limiti letti il 23/11/2026, **da riverificare**: 2.400 richieste al minuto per progetto, 30 rimozioni
  al secondo per dominio, 50.000 destinatari esterni al giorno per gruppo e 100.000 per tutti i gruppi.

### D-73 — Indirizzi, visibilità e separazione
Approvata il 30/12/2026 (P-09, P-10, P-12, P-20).
- Liste con R/S o E/G separate da quelle dei capi e solo con il profilo «avvisi» (D-59).
- Gruppi non visibili nella rubrica del dominio. Indirizzi in minuscolo, con trattini e prefisso per tipo
  (es. `zona-hirpinia@`).
- La redazione vede nomi delle liste e numero di membri, mai i membri, in sola lettura.

### D-71 — R/S nei gruppi Google
Decisa da Andrea il 30/12/2026; supera «mai R/S».
- Membri: gli R/S caricati dalla segreteria (D-49), censiti nell'anno e con **almeno 16 anni**, calcolati
  dalla data di nascita. Data mancante o non valida: fuori dal gruppo e anomalia.
- Il consenso 2A copre le comunicazioni associative ed è obbligatorio per il censimento: un 2A diverso da
  `SI` è un'anomalia e la persona resta fuori. I gruppi non si usano per comunicazioni commerciali (2C).
- La privacy del censimento e del 2A è gestita da AGESCI nazionale, che ne dà garanzia (conferma di Andrea,
  30/12/2026; chiude V-37).
- Chi non è più censito esce. Per il resto valgono D-60 e D-61.

### D-72 — Liste temporanee E/G
Decisa da Andrea il 30/12/2026.
- Gli indirizzi li raccoglie la **segreteria**: non vengono dall'export di BuonaStrada.
- Nella schermata dei gruppi si scarica un **modello** da compilare; lo stesso file, compilato, si carica
  in Timone con anteprima, anomalie e conferma.
- Colonne del modello, scelte da Andrea il 30/12/2026: email, codice socio, nome, cognome, sesso, reparto,
  gruppo e zona **obbligatorie**; squadriglia facoltativa. Servono a vedere in Timone chi c'è in ogni
  lista. A Google va **solo l'email**.
- Solo censiti (il consenso è il 2A) e di almeno **14 anni**: lo garantisce la **segreteria**, personale
  dipendente dell'associazione. Timone non lo controlla e non chiede la data di nascita (conferma di Andrea,
  30/12/2026; chiude V-38).
- Ogni lista è legata a un evento ed è **temporanea**. Alla creazione si indica la **data di chiusura**
  (obbligatoria). Alla scadenza Timone avvisa la segreteria che la lista è scaduta e sarà distrutta.
  La lista continua a funzionare e la segreteria può spostare la data in avanti. **Un mese dopo la scadenza**
  si distruggono in automatico il gruppo su Google, tutti i dati dei ragazzi
  e il file caricato. Resta solo un registro senza dati personali.

---

## 8. Permessi

Un solo modulo per i permessi e una sola funzione di visibilità per ogni oggetto sensibile.

| Ruolo | Nota spese | Bilancio eventi | Newsletter | Gruppi Google |
|---|---|---|---|---|
| Capo | proprie note, anticipi, IBAN | — | — | — |
| Capocampo | — | vede i propri eventi, indica il compilatore, delega, compila se compilatore | — | — |
| Delegato | — | vede; compila se compilatore; non delega | — | — |
| Incaricato con centro di costo | legge note e budget dei propri centri, senza IBAN | legge gli eventi del proprio centro | — | — |
| Segreteria | verifica, approva, paga, compila per altri, gestisce eventi, centri, esterni | carica e corregge eventi, riassegna il compilatore, riapre, compila le statistiche | tutto, tranne le chiavi | tutto |
| IRO | autorizza; centri di costo, budget, regola | legge | — | — |
| RR | autorizza solo con entrambi i posti IRO vacanti | legge | — | — |
| Redazione | — | — | pubblici, segmenti, statistiche aggregate | nomi delle liste e numeri |
| Amministratore | tutto | tutto | tutto, comprese le chiavi | tutto |

«Account e piattaforme» (D-79) fa eccezione: la apre solo chi è in `gestione-utenti` su Sestante.

Il ruolo tecnico (D-81) apre solo lo stato delle piattaforme e la pagina Aggiornamenti.

Ogni capo mantiene i permessi della riga «Capo» qualunque altro ruolo abbia. Un permesso nuovo non
specificato va solo all'amministratore. Accessi, inviti, ruoli locali e incarichi: segreteria e
amministratore.

---

## 9. Decisioni operative

### A-01 — Stack
| Componente | Scelta (versioni da verificare all'avvio) |
|---|---|
| Linguaggio e framework | Python ≥ 3.14, Django ≥ 6.1 |
| Database | PostgreSQL 18 |
| Accesso | django-allauth (`openid_connect`, `mfa` per il superutente), django-axes |
| Interfaccia | `django-agesci-campania-theme` 3.x, htmx |
| PDF, Excel, push | WeasyPrint, openpyxl (e xlrd per gli XLS), pywebpush |
| Servizi esterni | httpx, google-auth |
| Ambiente e qualità | uv, mise, `$COMPOSE` rilevato, ruff, mypy, pytest, pre-commit |

L'uso di librerie già presenti in Hirpinia (django-fsm-2, django-auditlog, django-hijack) si decide in
F1 dopo averne verificato la compatibilità con Django 6.1, e si riferisce.

### A-02 — Lavori in background
Un servizio `scheduler` nel compose, come Tana. Niente Celery né Redis.

### A-03 — Server
- `/opt/timone`, utente `agesci`. Servizi: `nginx`, `web`, `scheduler`, `db`. Solo `nginx` sulla rete
  `agesci-proxy`, alias **`timone-nginx`**, nessuna porta pubblicata, niente TLS.
- Header come da contratto (`X-Forwarded-Proto $http_x_forwarded_proto`). IP del client da
  `X-Forwarded-For` come in Tana (`tana/core/rete.py`).
- Healthcheck e `restart: unless-stopped` ovunque. Migrazioni solo dal container `web`.

### A-04 — Script e aggiornamenti
- `installa.sh`, `aggiorna.sh`, `backup.sh`, `_comune.sh` identico a quello del frontend,
  `_timone.sh` per le funzioni proprie.
- `installa.sh` genera `DJANGO_SECRET_KEY`, `POSTGRES_PASSWORD`, `TIMONE_CHIAVE_CIFRATURA` e le chiavi
  VAPID, carica i dati iniziali in modo ripetibile (tariffe, categorie, tipi di evento, causali), crea
  il superutente di emergenza ed elenca i passi manuali.
- `aggiorna.sh` passa al tag dell'ultima release, con manutenzione e backup prima delle migrazioni.

### A-05 — Backup
Ogni notte alle **04:00** (02:00, 02:30, 03:00 e 03:30 sono occupati), con `installa_timer_systemd`. Un
solo archivio con dump, `.env` e file caricati. L'archivio contiene quindi anche la chiave che cifra
gli IBAN: va protetto come un segreto. Ripristino descritto in `docs/installazione.md` e provato.

### A-06 — File privati
Giustificativi e PDF in uno storage separato, serviti solo dopo il controllo dei permessi con
`X-Accel-Redirect`. Mai link pubblici.

### A-07 — Richieste agli altri repo
Si chiedono con una issue nel repo interessato, con il testo già pronto, senza modificarlo (linee guida § 16).
Per la messa in produzione sono servite:

- `caddy/sites/timone.caddy` e riga del registro del frontend, con orario di backup;
- blueprint `provider-timone.yaml` con `policy_engine_mode: all`, binding
  `sestante-accesso-piattaforme`, icona `icona-sestante.png` a URL stabile senza hash (D-69), account `svc-timone` per gli
  inviti; riga del registro SSO. Callback verificata sulla libreria installata;
- riga per `REGISTRO.md` delle linee guida.

### A-08 — Conservazione
Approvata il 30/12/2026, completata il 01/01/2027. Alla scadenza lo scheduler **anonimizza o cancella in automatico**, con un
registro che non contiene dati personali.

| Dati | Tempo |
|---|---|
| Note, anticipi, giustificativi, bilanci evento e copie su Drive | 10 anni dalla fine dell'anno scout del documento (riferimento: art. 2220 c.c.) |
| Capi senza documenti contabili, IBAN nel profilo | 24 mesi dall'ultimo censimento |
| R/S | 12 mesi dall'ultimo import che li contiene |
| Liste E/G: gruppo, dati dei ragazzi e file caricato | un mese dopo la data di chiusura della lista (D-72) |
| Statistiche newsletter per persona (capi) | 24 mesi; i totali restano |
| File di import caricati | 30 giorni |
| Log di accesso | 12 mesi |
| Beneficiari non soci senza note né anticipi | 24 mesi dall'ultima modifica |
| Richieste di accesso già decise | 12 mesi dalla decisione |
| Account non collegati a un capo e senza ruoli | 24 mesi dall'ultimo accesso, poi anonimi |
| Storico delle operazioni | 10 anni dalla fine dell'anno scout; quello dei documenti dura quanto loro |
| Disiscrizioni | finché l'app OneSignal è attiva |

Un capo con documenti contabili resta identificabile solo per quei documenti, fino alla loro
scadenza. Le cancellazioni valgono anche su OneSignal e Google.

### A-09 — Sicurezza e dati personali
- Export, giustificativi, PDF e CSV reali mai nel repo, nei test o nelle fixture: solo dati sintetici.
- Segreti in `.env` o, per ciò che si configura dalla piattaforma (D-47, D-78), cifrati nel database.
- Storico su transizioni, importi, ruoli, collegamenti, IBAN e decisioni della segreteria, con chi le
  ha prese.
- I dati degli R/S e degli E/G li vedono solo segreteria e amministratore.
- CSP senza `eval` né `blob:`, uguale in sviluppo, test e produzione (V-32). Unica deroga: la pagina di
  Mailpit (D-78).

### A-10 — Interfaccia e documentazione
Colori e loghi solo dal tema e dai materiali ufficiali. Pagine d'errore e manutenzione statiche.
Manuale in `manuale/` **per ruolo**, con schermate da dati inventati, aggiornato insieme alle
funzioni. Email con i `MAILERS`, dopo la conferma della transazione.

---

## 10. Dati trattati

| Dati | Minorenni | Dove escono da Timone |
|---|---|---|
| Anagrafica e consensi dei capi | no | OneSignal (email, etichette), Google Gruppi (email) |
| Anagrafica R/S | **sì, dai 16 anni** | OneSignal (email, etichette), Google Gruppi (email) |
| Liste temporanee E/G | **sì, dai 14 anni** | Google Gruppi (email) |
| IBAN, spese, giustificativi | no | Drive condiviso della Regione |
| Targhe, tratte, passeggeri | no | OpenRouteService riceve coordinate e, per l'estero, il nome della località; mai targhe o persone |
| Bilanci evento | no: solo numeri dei partecipanti | PDF scaricati dai capicampo |
| Account di Sestante e ruoli sulle piattaforme (D-79) | ruoli dei minorenni mai comunicati | identificativo ed email della persona aperta, alle piattaforme che comunicano i ruoli. Niente si conserva |

Integrazioni, elenco completo: Sestante, Gmail API o SMTP, OpenRouteService, Google Drive, OneSignal, Google
Gruppi. BuonaStrada e BuonaCaccia solo tramite file e link.

---

## 11. Fasi

Tutti i moduli vanno in produzione **insieme**, con l'ultima fase.

| Fase | Contenuto |
|---|---|
| **F0** | Impianto: repo, modelli, impostazioni, `accounts.User`, tema, PWA di base con le icone (D-69), compose con scheduler, nginx, script, unit systemd, pagine d'errore, manutenzione, CI, `docs/installazione.md`, `CLAUDE.md` |
| **F1** | Nucleo: struttura, alias, anagrafica, import, doppioni, incarichi, anno scout |
| **F2** | Accessi: Sestante, ruoli, richieste, inviti, collegamento, deleghe, impersonificazione, email e push, email per gli avvisi |
| **F3** | Bilancio eventi |
| **F4** | Centri di costo e budget |
| **F5** | Nota spese: codice portato da Hirpinia, giustificativi, chilometri, autorizzazione, pagamento |
| **F6** | Anticipi |
| **F7** | Promemoria e report delle note, export, copie su Drive |
| **F8** | Newsletter: prova su un'app di test, allineamento iniziale, iscritti, pubblici, statistiche |
| **F9** | Gruppi Google: prova del collegamento, accensione, adozione, aggiornamento, R/S, modello e liste temporanee E/G |
| **F10** | Conservazione automatica, pagina dell'informativa, manuale completo |
| **F11** | Prova completa di installazione, aggiornamento, backup e ripristino; richieste A-07; release `v1.0.0`; produzione |

Da F1 a F10 si procede senza fermarsi (Andrea, 30/12/2026); F11 aspetta il suo via libera. I dubbi non
risolti dalla specifica si risolvono con la scelta più prudente e reversibile, annotata in
`docs/decisioni-in-corso.md`; ci si ferma per deroghe, scelte irreversibili e dubbi su soldi, permessi o dati
personali che cambiano una regola. Alla fine di ogni fase si aggiornano la tabella nel `CLAUDE.md` e il `CHANGELOG.md`.

---

## 12. Proposte non approvate

| N. | Proposta |
|---|---|
| P-11 | Avviso quando un gruppo supera 10.000 membri |

---

## 13. Verifiche aperte

| N. | Verifica | Serve per | Intanto |
|---|---|---|---|
| V-03 | Volumi di note, eventi e allegati; spazio per i backup | F11 | nessun numero ipotizzato |
| V-08 | Tariffe chilometriche prima del 12/10/2026 | F5 | solo dal 12/10/2026 |
| V-13 | Casella mittente e account di servizio per le email (modo scelto: Google Workspace, D-78) | F11 | email spente |
| V-15 | Provider Sestante di sviluppo o Authentik locale | F2 | senza SSO l'app parte lo stesso |
| V-23 | Forma del link su `buonacaccia.agesci.it` | F3 | accettati entrambi i domini |
| V-24 | Limiti del piano Growth: etichette per utente, eventi, stream | F8 | al massimo 5 etichette |
| V-27 | Creare via API un utente disiscritto lo riattiva? | F8 | prova su un'app di test |
| V-28 | Il file per persona contiene aperture e disiscrizioni? L'invio riporta il segmento? | F8 | statistiche limitate ai dati presenti |
| V-29 | OneSignal responsabile del trattamento (USA): contratto e trasferimento | F8 | solo email, identificativo ed etichette |
| V-30 | Il solo ruolo Groups Admin basta per creare, modificare membri e impostazioni? La guida di Hirpinia lo prevede | F9 | prova prima di accendere |
| V-31 | Casella della segreteria proprietaria dei gruppi | F9 | gruppi spenti |
| V-32 | htmx, ed eventuale editor di testo, con la CSP senza `eval` | F0 | verificare sulla versione installata |
| V-40 | Plancia e Tana rileggono i gruppi a ogni conferma dell'identità? Cosa vede lì chi ha solo il ruolo tecnico? | D-81 | ruolo non ancora aperto |

---

## 14. Test obbligatori

Permessi e visibilità per ogni ruolo; transizioni di note, anticipi e bilanci; calcolo dei chilometri
ai confini (200 km, 3 occupanti, cambio di tariffa); saldo dei bilanci; budget; autorizzazione con
due, uno o nessun IRO; compilatore unico con richieste contemporanee; import ripetuti; PDF sotto 1 MB;
IBAN assente da log ed export; risposta identica alla richiesta di accesso; revoca e durata dei ruoli globali (D-82);
disiscritti mai reiscritti; R/S sotto i 16 anni mai nei gruppi Google; R/S mai nelle statistiche per persona; liste E/G distrutte un mese dopo la data di chiusura; blocco al 20%;
anonimizzazione alla scadenza. I servizi esterni si simulano: mai chiamate reali nei test.

---

## 15. Origine

- Analisi dei requisiti del 23/10/2026, con il nome provvisorio «Faro», riveduta a novembre con la
  segreteria e confrontata con le linee guida v1.1 il 30/12/2026.
- Repo letti il 30/12/2026: linee guida `99f40a7`, frontend `28a24da`, Sestante `4fa46aa`, tema
  `1d6cc6c`, Tana `69879c2`, `segreteria-hirpinia` `bcd83fe`.
- Modelli vuoti dell'Allegato A e del Rendiconto eventi 3.03: li ha Andrea e li consegna all'agente fuori
  dal repo. Il Rendiconto contiene IBAN di comitati AGESCI: non va committato.
- La numerazione di questo documento **sostituisce** quella delle bozze precedenti, dove alcuni codici
  indicavano altro. Da qui in avanti è stabile: i codici mancanti non si riusano.
- Scelte superate: login locale dei capi, app in Vue, pacchetto condiviso subito, assegnazione dei
  ruoli globali da Timone, unione dei soci doppi, gruppi Google per i soli capi.
