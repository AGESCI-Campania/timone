# Changelog

Formato: una sezione `## vX.Y.Z — AAAA-MM-GG` per release (la legge `scripts/aggiorna.sh` per
mostrare le novità). Le variabili nuove di `.env.template` vanno indicate qui.

## Non rilasciato

### Novità

- Impianto della piattaforma: impostazioni, utente identificato dall'email, tema regionale, app
  installabile, pagine d'errore e di manutenzione, scheduler.
- Colore del sito: lo stesso viola dell'icona.
- Icona dell'app: ruota di timone con l'emblema di AGESCI Campania.
- Anagrafica dei capi con import da BuonaStrada, possibili doppioni, zone, gruppi, incarichi regionali e
  beneficiari esterni.
- Accesso di emergenza per un solo superutente, con secondo fattore obbligatorio.
- Accesso con Sestante, con foto del profilo; ruoli globali dai gruppi di Sestante, ruoli dagli
  incarichi regionali, ruoli assegnati dalla segreteria e deleghe a tempo.
- Richiesta di accesso dei capi, inviti su Sestante, collegamento al codice socio.
- Profilo con email per gli avvisi e notifiche push; impersonificazione per assistenza.
- Testi delle email modificabili, informativa con versioni (prima bozza), impostazioni, cose da fare
  nella pagina iniziale.
- Aggiornamento dal web per gli amministratori, spento finché non si installa sul server.
- Compose di produzione e di sviluppo, script di installazione, aggiornamento e backup, CI.

### Correzioni

### Variabili nuove in `.env.template`

Tutte: è la prima versione del file.
