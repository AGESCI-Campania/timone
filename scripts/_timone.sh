# Funzioni specifiche di Timone condivise da installa.sh, aggiorna.sh e backup.sh — non eseguire
# direttamente. Modello: Tana.
# shellcheck shell=bash

# Servizi che devono risultare healthy dopo l'avvio (tutti hanno un healthcheck).
# Manca apposta mailpit: un guasto dello strumento di prova non deve annullare un aggiornamento
# shellcheck disable=SC2034  # usata dagli script che includono questo file
SERVIZI_SALUTE=(db web scheduler nginx)

# uid/gid dell'utente che lancia gli script (il proprietario del repo, agesci): l'immagine
# crea l'utente del container con gli stessi, vedi Dockerfile e build.args nel compose.
APP_UID="$(id -u)"
APP_GID="$(id -g)"
export APP_UID APP_GID

# Esegue un comando Django nel container web in esecuzione
manage() {
	docker compose exec -T web uv run python manage.py "$@"
}

# base64 URL-safe (con il padding) di quello che arriva sullo standard input
base64_url() {
	openssl base64 -A | tr '+/' '-_'
}

# Chiave Fernet: 32 byte casuali in base64 URL-safe, con il "=" finale
genera_chiave_cifratura() {
	openssl rand 32 | base64_url
}

# Coppia di chiavi VAPID (P-256), base64 URL-safe senza "=": privata di 32 byte grezzi,
# pubblica di 65 byte non compressi (iniziano con 0x04). La chiave resta solo in memoria.
# Imposta VAPID_PRIVATA_NUOVA e VAPID_PUBBLICA_NUOVA.
genera_coppia_vapid() {
	local pem
	pem="$(openssl ecparam -name prime256v1 -genkey -noout)" || return 1
	# DER SEC1: i 32 byte della chiave privata iniziano dall'ottavo
	VAPID_PRIVATA_NUOVA="$(printf '%s\n' "$pem" | openssl ec -outform DER 2>/dev/null \
		| tail -c +8 | head -c 32 | base64_url | tr -d '=')"
	# DER della chiave pubblica: il punto non compresso sono gli ultimi 65 byte
	VAPID_PUBBLICA_NUOVA="$(printf '%s\n' "$pem" | openssl ec -pubout -outform DER 2>/dev/null \
		| tail -c 65 | base64_url | tr -d '=')"
	# 32 byte = 43 caratteri, 65 byte = 87 caratteri; 0x04 in testa = "B"
	[[ ${#VAPID_PRIVATA_NUOVA} -eq 43 && ${#VAPID_PUBBLICA_NUOVA} -eq 87 \
		&& "$VAPID_PUBBLICA_NUOVA" == B* ]]
}

# Installa (o aggiorna) il backup notturno con la funzione comune del frontend. Orario annotato nel
# registro del contratto (INTEGRAZIONE.md § 6): diverso da quello degli altri progetti.
installa_backup_systemd() {
	installa_timer_systemd timone-backup "backup di Timone" "*-*-* 04:00" \
		scripts/backup.sh timone.service
}

# Versioni delle piattaforme in stato-piattaforme/stato.json, ogni ora (scripts/piattaforme.conf).
installa_stato_systemd() {
	installa_timer_systemd timone-stato "stato delle piattaforme" "hourly" \
		scripts/stato-piattaforme.sh timone.service
	installa_lettura_subito_systemd
}
# «Controlla ora» nella pagina di Timone: quando compare il file vuoto aggiornamenti/leggi-stato,
# timone-stato.path avvia la stessa unit del timer. Il file aggiornamenti/lettura-installata dice a
# Timone che la può chiedere. Senza sudo stampa il comando per l'amministratore.
unita_lettura_subito() {
	local dir
	dir="$(pwd -P)"
	cat <<UNIT
# Generato da scripts/_timone.sh di ${dir} — non modificare a mano.
[Unit]
Description=AGESCI Campania - lettura delle piattaforme chiesta da Timone

[Path]
PathExists=${dir}/aggiornamenti/leggi-stato
Unit=timone-stato.service

[Install]
WantedBy=paths.target
UNIT
}
installa_lettura_subito_systemd() {
	local unit="/etc/systemd/system/timone-stato.path" tmp utente
	[[ -d /run/systemd/system ]] || return 0
	tmp="$(mktemp)"
	unita_lettura_subito > "$tmp"
	if cmp -s "$tmp" "$unit" && systemctl is-enabled --quiet timone-stato.path 2>/dev/null \
		&& [[ -e aggiornamenti/lettura-installata ]]; then
		rm -f "$tmp"
		return 0
	fi
	if (( EUID != 0 )) && ! sudo -n true 2>/dev/null; then
		rm -f "$tmp"
		avviso "«Controlla ora» in Piattaforme va attivato da un amministratore con"
		avviso "  sudo bash -c 'cd $(pwd -P) && source scripts/_comune.sh && source scripts/_timone.sh && installa_stato_systemd'"
		return 0
	fi
	utente="$(stat -c %U .)"
	come_root install -m 644 "$tmp" "$unit"
	rm -f "$tmp"
	come_root systemctl daemon-reload
	come_root systemctl enable --now --quiet timone-stato.path
	# Come proprietario del repo: nella cartella scrive anche il container
	come_root runuser -u "$utente" -- touch aggiornamenti/lettura-installata
	info "«Controlla ora» attivato."
}
# Una lettura subito, senza aspettare il timer: se non riesce non ferma installazione o aggiornamento
leggi_stato_piattaforme() {
	scripts/stato-piattaforme.sh \
		|| avviso "Stato delle piattaforme non letto: riprovare con scripts/stato-piattaforme.sh"
}

# Aggiornamento dal web, FACOLTATIVO: Django scrive aggiornamenti/richiesta.json (bind mount),
# timone-aggiorna.path lo vede e avvia timone-aggiorna.service, che lancia
# scripts/esegui-aggiornamento.sh come proprietario del repo. Il container non ha mai accesso a
# Docker. Lo installa solo l'amministratore del server (docs/installazione.md § 10); il file
# aggiornamenti/installato accende la pagina di Timone.
unita_aggiornamenti() { # $1 = cartella in cui scrivere le unit
	local dir utente docker_bin
	dir="$(pwd -P)"
	utente="$(stat -c %U "$dir")"
	docker_bin="$(command -v docker)"
	cat > "$1/timone-aggiorna.service" <<UNIT
# Generato da scripts/_timone.sh di ${dir} — non modificare a mano.
[Unit]
Description=AGESCI Campania - aggiornamento di Timone richiesto dal web
Wants=docker.service
After=docker.service timone.service

[Service]
Type=oneshot
User=${utente}
WorkingDirectory=${dir}
Environment=PATH=$(dirname "$docker_bin"):/usr/local/bin:/usr/bin:/bin
ExecStart=${dir}/scripts/esegui-aggiornamento.sh
TimeoutStartSec=45min
UNIT
	cat > "$1/timone-aggiorna.path" <<UNIT
# Generato da scripts/_timone.sh di ${dir} — non modificare a mano.
[Unit]
Description=AGESCI Campania - richieste di aggiornamento di Timone dal web

[Path]
PathExists=${dir}/aggiornamenti/richiesta.json
Unit=timone-aggiorna.service

[Install]
WantedBy=paths.target
UNIT
}
# Da amministratore, con sudo. Ripetibile.
installa_aggiornamenti_systemd() {
	local cartella="/etc/systemd/system" tmp nome utente
	(( EUID == 0 )) || errore "Va eseguito da un amministratore, con sudo."
	[[ -d /run/systemd/system ]] || errore "systemd non disponibile."
	utente="$(stat -c %U .)"
	[[ "$utente" != "root" ]] || errore "La cartella del repo deve essere di agesci, non di root."
	tmp="$(mktemp -d)"
	unita_aggiornamenti "$tmp"
	for nome in timone-aggiorna.service timone-aggiorna.path; do
		install -m 644 "$tmp/$nome" "$cartella/$nome"
	done
	rm -rf "$tmp"
	systemctl daemon-reload
	systemctl enable --now --quiet timone-aggiorna.path
	runuser -u "$utente" -- mkdir -p aggiornamenti
	runuser -u "$utente" -- touch aggiornamenti/installato
	info "Aggiornamento dal web installato."
}
rimuovi_aggiornamenti_systemd() {
	(( EUID == 0 )) || errore "Va eseguito da un amministratore, con sudo."
	systemctl disable --now --quiet timone-aggiorna.path || true
	rm -f /etc/systemd/system/timone-aggiorna.{path,service} aggiornamenti/installato
	systemctl daemon-reload
	info "Aggiornamento dal web rimosso."
}
# Da aggiorna.sh: se è installato e una release ha cambiato le unit, dice come aggiornarle.
allinea_aggiornamenti_systemd() {
	local cartella="/etc/systemd/system" tmp
	# Primo aggiornamento dalla v1.3.3: a guidarlo è il vecchio aggiorna.sh, che non conosce lo
	# stato delle piattaforme ma chiama questa funzione dopo aver caricato il file nuovo.
	# Si può togliere quando nessun server è più alla v1.3.3 o precedente.
	if [[ -z "${STATO_PIATTAFORME_GESTITO:-}" ]]; then
		installa_stato_systemd || avviso "Timer dello stato delle piattaforme non installato."
		leggi_stato_piattaforme
	fi
	[[ -f "$cartella/timone-aggiorna.path" ]] || return 0
	tmp="$(mktemp -d)"
	unita_aggiornamenti "$tmp"
	if ! cmp -s "$tmp/timone-aggiorna.service" "$cartella/timone-aggiorna.service" \
		|| ! cmp -s "$tmp/timone-aggiorna.path" "$cartella/timone-aggiorna.path"; then
		avviso "Le unit dell'aggiornamento dal web sono cambiate: le aggiorna un amministratore con"
		avviso "  sudo bash -c 'cd $(pwd -P) && source scripts/_comune.sh && source scripts/_timone.sh && installa_aggiornamenti_systemd'"
	fi
	rm -rf "$tmp"
}

# Costruisce le immagini una alla volta (Django, poi nginx): in parallelo il picco di memoria
# può far terminare la build per memoria esaurita su un server piccolo.
costruisci_immagini() {
	local servizio
	for servizio in web nginx; do
		docker compose build "$@" "$servizio" || return 1
	done
}

# Immagini costruite in locale (docker-compose.yml): prima di costruire la versione nuova si
# tengono quelle in uso con il tag "precedente", così il ritorno indietro non deve ricostruire.
IMMAGINI_LOCALI=(timone timone-nginx)
conserva_immagini() {
	local img
	for img in "${IMMAGINI_LOCALI[@]}"; do
		if docker image inspect "$img:locale" >/dev/null 2>&1; then
			docker image tag "$img:locale" "$img:precedente"
		fi
	done
}
ripristina_immagini() {
	local img
	for img in "${IMMAGINI_LOCALI[@]}"; do
		docker image inspect "$img:precedente" >/dev/null 2>&1 || return 1
	done
	for img in "${IMMAGINI_LOCALI[@]}"; do
		docker image tag "$img:precedente" "$img:locale"
	done
}

# Come attendi_salute di _comune.sh, ma restituisce 1 invece di uscire (serve al rollback)
servizi_sani() {
	local timeout="$1"; shift
	local fine=$((SECONDS + timeout)) servizio id stato tutti_ok riavvii
	local -A riavvii_iniziali=()
	info "Attendo che i servizi siano healthy: $*"
	while (( SECONDS < fine )); do
		tutti_ok=1
		for servizio in "$@"; do
			id="$(docker compose ps -q "$servizio")"
			stato="$( [[ -n "$id" ]] && docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$id" || echo assente)"
			# Un processo che muore all'avvio riparte di continuo e torna ogni volta "starting":
			# non diventa mai "unhealthy". Si contano i riavvii dall'inizio dell'attesa.
			riavvii=0
			if [[ -n "$id" ]]; then
				riavvii="$(docker inspect -f '{{.RestartCount}}' "$id")"
				[[ -n "${riavvii_iniziali[$id]:-}" ]] || riavvii_iniziali[$id]="$riavvii"
				riavvii=$((riavvii - riavvii_iniziali[$id]))
			fi
			if (( riavvii >= 5 )); then
				avviso "Il servizio $servizio continua a riavviarsi."
				docker compose ps >&2
				return 1
			fi
			if [[ "$stato" == "unhealthy" ]]; then
				# Docker lo dichiara solo dopo start_period e i tentativi del healthcheck: inutile aspettare
				avviso "Il servizio $servizio è unhealthy."
				docker compose ps >&2
				return 1
			fi
			[[ "$stato" == "healthy" ]] || tutti_ok=0
		done
		(( tutti_ok )) && { info "Tutti i servizi sono healthy."; return 0; }
		sleep 5
	done
	docker compose ps >&2
	return 1
}

# Elenca le credenziali esterne ancora vuote in .env (passi manuali residui)
credenziali_mancanti() {
	local v
	for v in SOCIAL_SESTANTE_CLIENT_ID SOCIAL_SESTANTE_CLIENT_SECRET; do
		[[ -n "$(leggi_var "$v")" ]] || printf '%s\n' "$v"
	done
}
