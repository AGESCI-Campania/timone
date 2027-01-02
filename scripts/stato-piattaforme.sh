#!/usr/bin/env bash
# Scrive in stato-piattaforme/stato.json le versioni delle piattaforme del server. Lo lancia
# ogni ora il timer systemd timone-stato.timer, come agesci; si può lanciare anche a mano.
# Con «Controlla ora» Timone crea aggiornamenti/leggi-stato e timone-stato.path avvia la stessa unit.
# Il lavoro lo fa scripts/stato_piattaforme.py. Guida: docs/installazione.md.
#
# Uso:  scripts/stato-piattaforme.sh
#       scripts/stato-piattaforme.sh --mostra   # stampa il risultato senza scrivere il file
set -euo pipefail
cd "$(dirname "$0")/.."
# Tolta prima di leggere, altrimenti la unit ripartirebbe senza fine. Conta solo che ci sia: il
# contenuto lo può scrivere il container e non si legge mai.
if (( $# == 0 )); then
	rm -rf -- aggiornamenti/leggi-stato
fi
exec python3 -I scripts/stato_piattaforme.py "$@"
