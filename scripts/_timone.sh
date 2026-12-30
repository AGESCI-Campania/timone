# Funzioni specifiche di Timone condivise da installa.sh, aggiorna.sh e backup.sh — non eseguire
# direttamente. Modello: Tana.
# shellcheck shell=bash

# Servizi che devono risultare healthy dopo l'avvio (tutti hanno un healthcheck)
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
	local fine=$((SECONDS + timeout)) servizio id stato tutti_ok
	info "Attendo che i servizi siano healthy: $*"
	while (( SECONDS < fine )); do
		tutti_ok=1
		for servizio in "$@"; do
			id="$(docker compose ps -q "$servizio")"
			stato="$( [[ -n "$id" ]] && docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$id" || echo assente)"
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
	for v in SOCIAL_SESTANTE_CLIENT_ID SOCIAL_SESTANTE_CLIENT_SECRET SESTANTE_INVITI_TOKEN \
		EMAIL_HOST EMAIL_HOST_USER EMAIL_HOST_PASSWORD DEFAULT_FROM_EMAIL SERVER_EMAIL ADMIN_EMAILS; do
		[[ -n "$(leggi_var "$v")" ]] || printf '%s\n' "$v"
	done
}
