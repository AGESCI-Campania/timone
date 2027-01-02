# Installazione di Timone sul server

Guida per l'amministratore del server, pensata per chi **non conosce il progetto**. Va seguita
dall'inizio alla fine alla prima installazione; i capitoli 10 e 11 servono anche dopo.

> Stato: installazione, aggiornamento, backup e ripristino sono provati solo in locale, senza le unit
> systemd e senza Caddy. **Vanno provati su un server prima della produzione.** Ogni modifica a script, variabili, servizi o passi manuali
> aggiorna questa guida nello stesso commit.

Regole del server: [`INTEGRAZIONE.md` del frontend](https://raw.githubusercontent.com/AGESCI-Campania/agesci-campania-web-frontend/main/docs/INTEGRAZIONE.md)
e [`INTEGRAZIONE-SSO.md` di Sestante](https://raw.githubusercontent.com/AGESCI-Campania/sestante/main/docs/INTEGRAZIONE-SSO.md).

## In breve

| | |
| --- | --- |
| Repo sul server | `/opt/timone`, proprietario `agesci` (gruppo `docker`, senza sudo) |
| Indirizzo | `https://segreteria.agescicampania.net` |
| Ingresso | servizio `nginx` sulla rete `agesci-proxy`, alias `timone-nginx:80`; nessuna porta pubblicata |
| Servizi | `web` (Django + gunicorn), `scheduler` (lavori in background), `nginx`, `db` (PostgreSQL 18), `mailpit` (email di prova, mai pubblicato) |
| Variabili | `/opt/timone/.env` (da `.env.template`, `chmod 600`) |
| Avvio al boot | unit `timone.service` dopo `agesci-campania-web-frontend.service` |
| Backup | ogni notte alle 04:00 (`timone-backup.timer`) in `/opt/timone/backups` |
| Versione | una release (tag `vX.Y.Z`), aggiornata solo con `scripts/aggiorna.sh` |

## 1. Prerequisiti

- Server Linux con systemd, Docker e Docker Compose v2 (`docker compose version`), `git`,
  `openssl`.
- `agesci-campania-web-frontend` già installato in `/opt/agesci-campania-web-frontend`: esistono la
  rete `agesci-proxy` (`docker network inspect agesci-proxy`) e la unit
  `agesci-campania-web-frontend.service`.
- Utente `agesci` nel gruppo `docker`, senza sudo; un utente amministratore con sudo.
- Accesso al DNS di `agescicampania.net`.

## 2. DNS

Creare il record di `segreteria.agescicampania.net` verso l'IP del server (A/AAAA, oppure CNAME verso
il nome del server). Dal 01/01/2027 il record esiste già e punta al server di Plancia e Sestante.
Verifica, da un computer qualsiasi:

```bash
dig +short segreteria.agescicampania.net
```

Finché il DNS non punta al server Caddy non può ottenere il certificato.

## 3. Cartella e codice

Come **amministratore**:

```bash
sudo install -d -o agesci -g agesci /opt/timone
```

Come **`agesci`** (mai con sudo o da root dentro `/opt/timone`):

```bash
sudo -iu agesci
git clone https://github.com/AGESCI-Campania/timone.git /opt/timone
cd /opt/timone
git checkout "$(git tag -l 'v[0-9]*' --sort=-v:refname | head -1)"   # ultima release
```

Se non esiste ancora nessuna release il comando `git checkout` non va eseguito: si resta su `main`,
lo script avvisa e prosegue.

## 4. Installazione

```bash
cd /opt/timone
TIMONE_ADMIN_EMAIL=<email-del-superutente> scripts/installa.sh
```

Senza `TIMONE_ADMIN_EMAIL` lo script la chiede. Per un indirizzo diverso da
`segreteria.agescicampania.net`, prima preparare `.env` (`cp .env.template .env && chmod 600 .env`) e
correggere `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS` e `BASE_URL`.

Lo script:

1. controlla i prerequisiti e la rete `agesci-proxy` (e che non lo si stia eseguendo da root);
2. crea `.env` da `.env.template` se manca e **genera i segreti vuoti**: `DJANGO_SECRET_KEY`,
   `POSTGRES_PASSWORD`, `TIMONE_CHIAVE_CIFRATURA`, `VAPID_PUBLIC_KEY` e `VAPID_PRIVATE_KEY`
   (`chmod 600`). I valori già presenti non li tocca mai; se delle due chiavi VAPID ce n'è una sola
   si ferma senza modificare nulla;
3. avvisa se il repo non è su una release;
4. costruisce le immagini `timone:locale` e `timone-nginx:locale` (una alla volta), avvia lo stack e
   attende che tutti i servizi siano `healthy` (il primo avvio applica le migrazioni: qualche minuto);
5. carica i dati iniziali (`manage.py dati_iniziali`, ripetibile);
6. crea il **superutente di emergenza** (solo se non ne esiste uno) e ne mostra la password
   **una sola volta**: annotarla subito in un luogo sicuro;
7. installa le unit systemd (vedi § 5);
8. stampa i passi manuali residui e le variabili ancora vuote.

Lo script si può rilanciare: non rigenera segreti né superutenti già esistenti.

> `TIMONE_CHIAVE_CIFRATURA` cifra gli IBAN, le chiavi e le password dei servizi: **se si perde, i dati
> cifrati non si leggono più** e chiavi e password vanno inserite di nuovo. È in `.env` e quindi negli archivi
> di backup: tenerne al sicuro una copia fuori dal server.

## 5. Avvio al boot e backup (amministratore)

`agesci` non è sudoer: lo script non può installare le unit e stampa i comandi da far eseguire a un
amministratore, del tipo:

```bash
sudo bash -c 'cd /opt/timone && source scripts/_comune.sh && installa_servizio_systemd timone agesci-campania-web-frontend.service'
sudo bash -c 'cd /opt/timone && source scripts/_comune.sh && source scripts/_timone.sh && installa_backup_systemd'
sudo bash -c 'cd /opt/timone && source scripts/_comune.sh && source scripts/_timone.sh && installa_stato_systemd'
```

Usare di preferenza i comandi **stampati dallo script**. Verifica:

```bash
systemctl status timone timone-backup.timer timone-stato.timer
systemctl list-dependencies --after timone
```

## 6. Caddy (repo del frontend)

Nel repo `agesci-campania-web-frontend` aggiungere `caddy/sites/timone.caddy`:

```caddy
# Timone — piattaforma amministrativa di AGESCI Regione Campania
# Repo: https://github.com/AGESCI-Campania/timone
segreteria.agescicampania.net {
	import comune
	reverse_proxy timone-nginx:80
}
```

e la riga del registro progetti in `docs/INTEGRAZIONE.md`:

```
| Timone | `segreteria.agescicampania.net` | `timone-nginx:80` | — | 04:00 |
```

Poi commit, push e, sul server, `/opt/agesci-campania-web-frontend/scripts/aggiorna.sh`. Verifica:

```bash
curl -I https://segreteria.agescicampania.net/healthz/   # 200
curl -I http://segreteria.agescicampania.net/            # redirect a https
```

## 7. SSO Sestante, email e altri servizi

Si possono configurare anche dopo: senza, Timone parte lo stesso.

### In `.env`

- **SSO**: Sestante ha già il provider di Timone. Copiare in `.env` `SOCIAL_SESTANTE_CLIENT_ID` e
  `SOCIAL_SESTANTE_CLIENT_SECRET` come spiegato in [`consegne/sestante.md`](consegne/sestante.md);
  finché sono vuoti il pulsante «Accedi con SSO AGESCI Campania» è nascosto.
- **Account e piattaforme** (facoltativo): serve un secondo provider su Sestante, già pronto in
  [`docs/consegne/sestante.md`](consegne/sestante.md). Togliere il commento a `SESTANTE_ACCOUNT_CLIENT_ID` e
  `SESTANTE_ACCOUNT_CLIENT_SECRET` e, per i ruoli, a `RUOLI_PIATTAFORME` e alle tre variabili di ogni
  piattaforma che aderisce al contratto
  [`INTEGRAZIONE-RUOLI.md`](https://raw.githubusercontent.com/AGESCI-Campania/agesci-campania-linee-guida/main/docs/INTEGRAZIONE-RUOLI.md).
  Se manca qualcosa Timone parte lo stesso e lo scrive nei log all'avvio; quella piattaforma risulta
  «Non disponibile».
- **Notifiche push**: le chiavi VAPID le genera `installa.sh`, non c'è altro da fare. Il server deve
  poter chiamare in uscita i servizi push di Google, Mozilla, Apple e Microsoft.

Dopo ogni modifica a `.env`: `docker compose up -d`. Un valore che contiene `$` va scritto tra apici
singoli, altrimenti arriva troncato.

### Dal sito, dopo il primo accesso (§ 8)

Email e servizi collegati li configura un **amministratore di Timone** dal sito. Le modifiche valgono
subito, senza riavvii. Chiavi e password si conservano cifrate con `TIMONE_CHIAVE_CIFRATURA` e non si
possono rileggere.

| Pagina | Che cosa | Finché manca |
| --- | --- | --- |
| Impostazioni → Email | invio con Google Workspace o con un server SMTP, oppure Mailpit per le prove: [`email.md`](email.md) | **nessuna email parte**, inviti e avvisi compresi |
| Collegamenti → Inviti su Sestante | il token `svc-timone-inviti` ([`consegne/sestante.md`](consegne/sestante.md)) | gli account si preparano, ma l'invito non parte e la segreteria viene avvisata |
| Collegamenti → Mailing list su Google Gruppi | chiave, dominio e casella proprietaria: [`google-gruppi.md`](google-gruppi.md) | nessuna lista si accende |
| Collegamenti → Copie delle note spese su Google Drive | chiave e Drive condiviso: [`google-drive.md`](google-drive.md) | le note pagate restano in coda |
| Collegamenti → Avvisi di disiscrizione dalla newsletter | il segreto di OneSignal: [`newsletter.md`](newsletter.md) | le disiscrizioni si leggono ogni notte |
| Collegamenti → Distanze stradali | chiave gratuita da <https://openrouteservice.org/dev/#/home> → Tokens | i chilometri li scrive la segreteria |
| Collegamenti → Avvisi degli errori | gli indirizzi che ricevono un'email a ogni errore 500 | gli errori restano solo in `logs/` |

- L'email degli errori dice in quale punto del programma si è fermata la pagina, mai i dati inviati. Con il
  **database spento non può partire**, perché destinatari e server stanno lì: resta il log.
- **Mailpit** è sempre acceso, senza variabili né porte pubblicate, e riceve email solo se lo si sceglie in
  *Impostazioni → Email*. Conserva al massimo 500 email per 7 giorni, senza volume: non entrano nel backup.
  Se non parte, un aggiornamento prosegue lo stesso.
- A OpenRouteService arrivano solo coordinate di comuni e nomi di località estere.
- I container `web` e `scheduler` devono poter uscire verso `oauth2.googleapis.com`,
  `gmail.googleapis.com`, `admin.googleapis.com`, `www.googleapis.com`, `api.openrouteservice.org`,
  `api.onesignal.com`, `auth.agescicampania.net` o il server SMTP, secondo i servizi usati.
  Sempre, una volta al giorno, verso `api.github.com` (controllo dell'ultima release).

## 8. Primo accesso

`https://segreteria.agescicampania.net/accesso-emergenza/` con il superutente di emergenza. La pagina
non è collegata da nessuna parte; al primo accesso va configurato il TOTP, obbligatorio. Serve
quando Sestante non risponde: tutti gli altri utenti entrano con Sestante.

Chi è nel gruppo `admin-multipiattaforma` di Sestante è amministratore di Timone, chi è in
`segreteria` è segreteria: basta che entrino, e ogni 4 ore confermino l'accesso. Poi, in **Impostazioni**, indicare l'email della
segreteria, configurare email e collegamenti (§ 7) e controllare che risultino configurati.

In **Informativa** il testo approvato è già caricato come bozza: rileggerlo e premere **Pubblica la bozza**.

## 9. Verifiche finali

- [ ] `https://segreteria.agescicampania.net` risponde con certificato valido; HTTP reindirizza a HTTPS
- [ ] `docker compose ps`: tutti i servizi `healthy`
- [ ] accesso di emergenza con TOTP
- [ ] `https://segreteria.agescicampania.net/informativa/` non mostra più la scritta «Bozza»
- [ ] accesso con Sestante di una persona della segreteria, che vede il menù **Accessi**
- [ ] **Impostazioni → Email → Invia un'email di prova**: il messaggio arriva, e nella pagina iniziale non c'è
      l'avviso «Le email non escono: vanno a Mailpit»
- [ ] un invito di prova arriva e il link apre la pagina di Sestante
- [ ] la segreteria ha inserito IBAN e intestatario della Regione in *Eventi e bilanci → Impostazioni*
      (senza, non si creano le dichiarazioni degli eventi in avanzo)
- [ ] `systemctl list-timers timone-backup.timer` mostra la prossima esecuzione
- [ ] un backup fatto a mano (`scripts/backup.sh`) e **un ripristino provato** (§ 11)

## 10. Aggiornare a una nuova release

```bash
sudo -iu agesci
cd /opt/timone && scripts/aggiorna.sh            # ultima release
cd /opt/timone && scripts/aggiorna.sh v0.2.0     # una release precisa
```

Rifiuta di partire con modifiche locali, mostra le novità del `CHANGELOG.md`, si ferma se la release
chiede variabili nuove in `.env` (aggiungerle seguendo i commenti della versione nuova:
`git show vX.Y.Z:.env.template`), mette Timone
in manutenzione, fa il backup del database in `backups/timone-db-*.sql.gz` (ultimi 10), costruisce le
immagini tenendo quelle in uso come "precedenti", riavvia e attende `healthy`, poi lancia
`manage.py dati_iniziali` e toglie la manutenzione. Con `--si` non chiede conferme, e passa solo a
versioni successive.

- Di norma Timone resta in manutenzione uno o due minuti.
- Se la versione nuova non risponde **torna da sola** alla precedente. Può richiedere più di dieci
  minuti: non interrompere lo script.
- Se nel frattempo il database era già stato migrato **resta in manutenzione** e indica il backup da
  ripristinare (vedi sotto).

Tornare a mano a una versione precedente non annulla le migrazioni già applicate: se la versione
nuova ha cambiato il database va ripristinato anche il backup fatto prima dell'aggiornamento.

### Aggiornamento dal web (facoltativo)

Un amministratore può avviare l'aggiornamento da **Impostazioni › Aggiornamenti**. È **spento** finché
un amministratore del server non lo installa:

```bash
sudo bash -c 'cd /opt/timone && source scripts/_comune.sh && source scripts/_timone.sh && installa_aggiornamenti_systemd'
systemctl status timone-aggiorna.path
```

Per toglierlo: lo stesso comando con `rimuovi_aggiornamenti_systemd` alla fine.

Come funziona: Timone scrive solo `aggiornamenti/richiesta.json`; `timone-aggiorna.path` la vede e
lancia `scripts/esegui-aggiornamento.sh`, che accetta solo una versione `vX.Y.Z` successiva
all'installata ed esegue `scripts/aggiorna.sh --si`. I container non hanno mai accesso a Docker.

| File in `/opt/timone` | Contenuto |
| --- | --- |
| `aggiornamenti/installato` | creato dall'installazione: accende la pagina |
| `aggiornamenti/richiesta.json` | richiesta appena fatta dal sito |
| `aggiornamenti/in-corso.json` | richiesta presa in carico |
| `aggiornamenti/stato.json` | avanzamento ed esito mostrati nella pagina |
| `backups/log-aggiornamenti/` | log completi, gli ultimi 20 |

Se un aggiornamento si interrompe (per esempio per un riavvio del server) resta `in-corso.json`:
controllare lo stato con `docker compose ps`, poi cancellare quel file. Diagnosi:
`journalctl -u timone-aggiorna`.

### Aggiornamento non riuscito con il database cambiato

`aggiorna.sh` ha già rimesso il codice e le immagini della versione precedente, fermato `web` e
`scheduler` e lasciato acceso `nginx`, che mostra la pagina di manutenzione. Si ripristina il backup
del database indicato nel messaggio e si riparte:

```bash
sudo -iu agesci
cd /opt/timone
docker compose exec -T db sh -c 'dropdb -U "$POSTGRES_USER" "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
gunzip -c backups/<file indicato> | docker compose exec -T db sh -c 'psql -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" "$POSTGRES_DB"'
docker compose up -d --wait
docker compose exec web uv run python manage.py manutenzione disattiva
```

Poi segnalare il problema della release a chi la sviluppa, con l'output dell'aggiornamento.

## 11. Backup e ripristino

Ogni notte alle 04:00 (con un ritardo casuale fino a 5 minuti) viene creato
`backups/timone-AAAAMMGG-HHMMSS.tar.gz` con:

| File | Contenuto |
| --- | --- |
| `database.sql` | dump del database |
| `env` | copia di `.env` |
| `versione` | versione di Timone che ha fatto il backup |
| `privati.tar` | file privati |

A mano: `scripts/backup.sh` (deve essere acceso il servizio `db`; `web` può essere fermo). Cartella e giorni di
conservazione si cambiano in `.env` con `BACKUP_DIR` e `BACKUP_GIORNI` (senza: `backups/` e 14
giorni).

> **L'archivio va protetto come un segreto**: contiene dati personali, le chiavi dei servizi e la
> chiave che le decifra, insieme agli IBAN. Lo leggono solo `agesci` e il suo gruppo
> (`-rw-r-----`). La copia fuori dal server è a cura dell'amministratore: solo verso destinazioni protette.

### Ripristino sullo stesso server

```bash
sudo -iu agesci
cd /opt/timone
R="$(mktemp -d)"                                  # contiene segreti: va cancellata alla fine
tar -xzf backups/<archivio> -C "$R"
cat "$R/versione"                                 # serve la stessa versione, o una successiva
docker compose stop web scheduler nginx
docker compose exec -T db sh -c 'dropdb -U "$POSTGRES_USER" "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
docker compose exec -T db sh -c 'psql -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" "$POSTGRES_DB"' < "$R/database.sql"
docker compose up -d --wait web
docker compose exec -T web tar -C /app -xf - < "$R/privati.tar"
docker compose up -d --wait
rm -rf "$R"
```

I file privati aggiunti dopo il backup restano nel volume: il ripristino non li cancella.

`.env` resta quello del server. Se è andato perso o è cambiato, rimettere quello del backup
(`cp "$R/env" .env && chmod 600 .env`, prima di `docker compose up`): senza la stessa
`TIMONE_CHIAVE_CIFRATURA` gli IBAN e le chiavi dei servizi non si leggono.

### Ripristino su un server nuovo

1. Prerequisiti, DNS e codice (§ 1–3), con la versione indicata in `versione` o una successiva.
2. **Prima di installare**, copiare l'archivio in `/opt/timone/backups/` e da lì prendere `.env`: così il
   database nasce con la stessa password e la chiave di cifratura è quella dei dati.

   ```bash
   cd /opt/timone
   mkdir -p backups
   cp /percorso/<archivio> backups/
   (umask 077; tar -xzOf backups/<archivio> env > .env)
   ```
3. `scripts/installa.sh`. Se chiede l'email del superutente, indicarne una qualsiasi: il ripristino
   del database sostituisce gli utenti con quelli del backup, e con loro la password appena mostrata.
4. Ripristino come sopra.

Il backup del database fatto da `aggiorna.sh` (`backups/timone-db-*.sql.gz`) contiene solo il
database: si usa come nella sezione «Aggiornamento non riuscito con il database cambiato».

## 12. Manutenzione manuale e diagnostica

```bash
cd /opt/timone
docker compose exec web uv run python manage.py manutenzione attiva --messaggio "Lavori in corso"
docker compose exec web uv run python manage.py manutenzione disattiva
docker compose stop                             # ferma tutto; al boot successivo la unit lo riavvia
docker compose ps                               # stato e salute dei servizi
docker compose logs --tail 100 web scheduler    # gunicorn e lavori in background
ls logs/                                        # log Django
systemctl status timone timone-backup.timer
```

I log di ogni container occupano al massimo 50 MB: oltre, si cancellano i più vecchi. Si azzerano anche quando il
container viene ricreato, per esempio con un aggiornamento.

## 13. Stato delle piattaforme

Ogni ora il server scrive in `stato-piattaforme/stato.json` le versioni delle piattaforme. Timone legge il
file e basta: la cartella è montata in sola lettura, e i container non hanno accesso a Docker né alle cartelle
delle altre piattaforme. Lo script è `scripts/stato-piattaforme.sh`, gira come `agesci` (nel gruppo `docker`,
senza sudo) e usa il `python3` del server (dalla 3.10). Non modifica niente: non fa `git fetch` né `pull`.

Il timer lo installa un amministratore (§ 5); `installa.sh` e `aggiorna.sh` stampano il comando:

```bash
sudo bash -c 'cd /opt/timone && source scripts/_comune.sh && source scripts/_timone.sh && installa_stato_systemd'
systemctl status timone-stato.timer timone-stato.path
```

Lo stesso comando installa `timone-stato.path`, per il pulsante «Controlla ora» della pagina «Piattaforme»: Timone
crea il file vuoto `aggiornamenti/leggi-stato` e il server avvia lo stesso script, che lo toglie. Il contenuto non
si legge mai. `aggiornamenti/lettura-installata` dice a Timone che il pulsante è attivo.

Per provarlo, come `agesci`:

```bash
cd /opt/timone && scripts/stato-piattaforme.sh --mostra   # stampa il risultato senza scrivere il file
cd /opt/timone && scripts/stato-piattaforme.sh            # scrive il file
journalctl -u timone-stato                                # esecuzioni del timer
```

Per ogni piattaforma il file contiene:

| Voce | Da dove viene |
| --- | --- |
| `versione`, `commit`, `commit_del` | repo git; `versione` solo se c'è un tag `vX.Y.Z` proprio su quel commit |
| `tema` | `uv.lock`, `package-lock.json` o `package.json` |
| `applicativi` | versioni di Caddy, Authentik, PostgreSQL, Redis, nginx e Python nei container accesi |
| `backup` | data e dimensione dell'archivio `…-AAAAMMGG-HHMMSS.tar.gz` più recente in `BACKUP_DIR` |
| `errori` | cosa non si è potuto leggere |

Un dato che non si legge vale `null`. Nel file non finiscono variabili né segreti: a Docker si chiedono solo
le variabili con il numero di versione, e di `.env` si usa solo `BACKUP_DIR`.

**Aggiungere una piattaforma**: una riga `codice|cartella` in `scripts/piattaforme.conf`. Il file è nel repo,
quindi si cambia con un commit e arriva sul server con `aggiorna.sh` (le modifiche fatte a mano sul server
bloccano l'aggiornamento). La cartella deve essere leggibile da `agesci`.
