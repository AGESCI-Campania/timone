#!/usr/bin/env bash
# Scrive in stato-piattaforme/stato.json le versioni delle piattaforme del server. Lo lancia
# ogni ora il timer systemd timone-stato.timer, come agesci; si può lanciare anche a mano.
# Il lavoro lo fa scripts/stato_piattaforme.py. Guida: docs/installazione.md.
#
# Uso:  scripts/stato-piattaforme.sh
#       scripts/stato-piattaforme.sh --mostra   # stampa il risultato senza scrivere il file
set -euo pipefail
cd "$(dirname "$0")/.."
exec python3 -I scripts/stato_piattaforme.py "$@"
