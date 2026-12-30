#!/usr/bin/env bash
# Backup completo di Timone in un unico archivio: database.sql (dump), env (copia di .env),
# versione (versione di Timone) e privati.tar (file privati). Eseguito ogni notte dal timer
# systemd timone-backup.timer; si può lanciare anche a mano. Regole: § 3 del contratto del
# frontend. Modello: Tana.
#
# ATTENZIONE: l'archivio contiene .env, quindi anche TIMONE_CHIAVE_CIFRATURA (la chiave che
# cifra gli IBAN) e gli altri segreti: va protetto come un segreto, anche quando lo si copia
# fuori dal server.
#
# Ripristino: docs/installazione.md, «Backup e ripristino».
#
# Uso:  scripts/backup.sh
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/_comune.sh

richiedi_comandi docker tar gzip
[[ -f .env ]] || errore ".env mancante: Timone non è installato in $(pwd -P)."

dest="$(leggi_var BACKUP_DIR)"; dest="${dest:-backups}"
giorni="$(leggi_var BACKUP_GIORNI)"; giorni="${giorni:-14}"
[[ "$giorni" =~ ^[0-9]+$ ]] || errore "BACKUP_GIORNI non valido: $giorni"

# Archivi leggibili dal gruppo della cartella (es. l'utente del NAS che li scarica), non da altri
umask 027
mkdir -p "$dest"

nome="timone-$(date +%Y%m%d-%H%M%S).tar.gz"
lavoro="$(mktemp -d)"
trap 'rm -rf "$lavoro"' EXIT

info "Dump del database."
# shellcheck disable=SC2016  # variabili espanse nel container db
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' > "$lavoro/database.sql"
[[ -s "$lavoro/database.sql" ]] || errore "Dump del database vuoto."
cp .env "$lavoro/env"
# Versione di Timone che ha prodotto il dump: al ripristino serve la stessa, o una successiva
sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml | head -n 1 > "$lavoro/versione"

info "Archivio i file privati."
# Container temporaneo: funziona anche con web fermo (es. dopo un aggiornamento non riuscito)
docker compose run --rm --no-deps -T --entrypoint tar web -C /app -cf - privati > "$lavoro/privati.tar"

info "Creo l'archivio $dest/$nome"
# Scritto con un nome nascosto e rinominato alla fine: chi sincronizza la cartella non vede
# mai un archivio a metà (escludere i file che iniziano con "." dalla sincronizzazione)
tar -czf "$dest/.$nome.parziale" -C "$lavoro" database.sql env versione privati.tar
mv "$dest/.$nome.parziale" "$dest/$nome"

# Rotazione: solo gli archivi di questo script, non quelli di aggiorna.sh (timone-db-*.sql.gz)
find "$dest" -maxdepth 1 -name 'timone-2*.tar.gz' -mtime "+$giorni" -delete
find "$dest" -maxdepth 1 -name '.timone-*.parziale' -mmin +120 -delete

info "Backup completato: $dest/$nome ($(du -h "$dest/$nome" | cut -f1))."
