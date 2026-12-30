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
- Centri di costo ad albero, budget per anno scout con speso, impegnato e residuo, import da Excel.
- Note spese: compilazione dal telefono, rimborsi chilometrici, giustificativi, verifica,
  autorizzazione singola o doppia, pagamento, PDF con i giustificativi, chiusura dell'anno.
- Compose di produzione e di sviluppo, script di installazione, aggiornamento e backup, CI.

### Correzioni

### Variabili nuove in `.env.template`

Tutte: è la prima versione del file. `OPENROUTESERVICE_API_KEY` (facoltativa) serve ai chilometri
delle note spese.
