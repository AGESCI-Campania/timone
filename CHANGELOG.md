# Changelog

Formato: una sezione `## vX.Y.Z — AAAA-MM-GG` per release (la legge `scripts/aggiorna.sh` per
mostrare le novità). Le variabili nuove di `.env.template` vanno indicate qui.

## Non rilasciato

### Novità

- Impianto della piattaforma: impostazioni, utente identificato dall'email, tema regionale, app
  installabile, pagine d'errore e di manutenzione, scheduler.
- Colore del sito: lo stesso viola dell'icona.
- Icona dell'app: ruota di timone con l'emblema di AGESCI Campania.
- Accesso di emergenza per un solo superutente, con secondo fattore obbligatorio.
- Compose di produzione e di sviluppo, script di installazione, aggiornamento e backup, CI.
- Pubblici: chi riceve una comunicazione, scelto per zona, gruppo, branca, anno e incarico.
- Rover e Scolte: import dal file «Ricerca Soci» di BuonaStrada, solo dai 16 anni e con il consenso.
- Mailing list su Google Gruppi, aggiornate da sole dopo ogni import e ogni notte.
- Liste temporanee per Esploratori e Guide legate a un evento, distrutte un mese dopo la chiusura.

### Correzioni

### Variabili nuove in `.env.template`

Tutte: è la prima versione del file. Per le mailing list: `GRUPPI_SERVICE_ACCOUNT_JSON` o
`GRUPPI_SERVICE_ACCOUNT_FILE`, `GRUPPI_DOMINIO`, `GRUPPI_PROPRIETARIO` (guida: `docs/google-gruppi.md`).
