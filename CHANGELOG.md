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
- Eventi: creazione, import da Excel con anteprima, capicampo, deleghe, convalida e unione.
- Bilanci degli eventi: preventivo e consuntivo, PDF come il modello nazionale, dichiarazione sul saldo,
  promemoria delle scadenze, statistiche.
- Compose di produzione e di sviluppo, script di installazione, aggiornamento e backup, CI.

### Correzioni

### Variabili nuove in `.env.template`

Tutte: è la prima versione del file.
