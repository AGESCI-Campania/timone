#!/bin/sh
# Entrypoint comune a web e scheduler. Solo il web (ESEGUI_MIGRAZIONI=1 nel compose) applica
# le migrazioni, così i container non le eseguono in parallelo.
set -e

if [ "${ESEGUI_MIGRAZIONI:-0}" = "1" ]; then
	echo ">>> migrate"
	uv run --no-sync python manage.py migrate --noinput
	# Tabella della cache (limiti sui tentativi): non fa nulla se esiste già
	uv run --no-sync python manage.py createcachetable
fi

exec "$@"
