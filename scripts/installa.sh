#!/usr/bin/env bash
# Prima installazione di Timone sul server (modello: Tana).
# Prerequisito: agesci-campania-web-frontend già installato (rete agesci-proxy esistente).
# Guida completa: docs/installazione.md.
#
# Uso:  scripts/installa.sh
#       TIMONE_ADMIN_EMAIL=x@y scripts/installa.sh   (senza domande)
set -euo pipefail
cd "$(dirname "$0")/.."
source scripts/_comune.sh
source scripts/_timone.sh

richiedi_comandi docker git openssl
docker network inspect "$RETE_PROXY" >/dev/null 2>&1 \
	|| errore "Rete $RETE_PROXY mancante: installare prima agesci-campania-web-frontend."
(( EUID != 0 )) || errore "Non eseguire come root: entrare come agesci (sudo -iu agesci)."

# --- .env ---
# Si può preparare .env prima (cp .env.template .env): i segreti vuoti li genera lo script;
# quelli già presenti non si toccano mai.
if [[ -f .env ]]; then
	info ".env già presente: completo solo i segreti vuoti."
	# Le chiavi VAPID sono una coppia: se ce n'è una sola si ferma prima di modificare .env
	if [[ -n "$(leggi_var VAPID_PUBLIC_KEY)" && -z "$(leggi_var VAPID_PRIVATE_KEY)" ]] \
		|| [[ -z "$(leggi_var VAPID_PUBLIC_KEY)" && -n "$(leggi_var VAPID_PRIVATE_KEY)" ]]; then
		errore "In .env c'è una sola delle chiavi VAPID_PUBLIC_KEY e VAPID_PRIVATE_KEY: rimettere quella mancante, o svuotarle entrambe per generare una coppia nuova. Non ho modificato nulla."
	fi
else
	info "Creo .env da .env.template."
	(umask 077; cp .env.template .env)
fi
chmod 600 .env
if [[ -z "$(leggi_var DJANGO_SECRET_KEY)" ]]; then
	imposta_var DJANGO_SECRET_KEY "$(openssl rand -base64 60 | tr -d '\n')"
	info "Generata DJANGO_SECRET_KEY."
fi
if [[ -z "$(leggi_var POSTGRES_PASSWORD)" ]]; then
	# Finisce dentro DATABASE_URL: niente / + = che andrebbero codificati
	imposta_var POSTGRES_PASSWORD "$(openssl rand -base64 36 | tr -d '\n/+=')"
	info "Generata POSTGRES_PASSWORD."
fi
if [[ -z "$(leggi_var TIMONE_CHIAVE_CIFRATURA)" ]]; then
	chiave="$(genera_chiave_cifratura)"
	[[ ${#chiave} -eq 44 ]] || errore "Generazione di TIMONE_CHIAVE_CIFRATURA non riuscita."
	imposta_var TIMONE_CHIAVE_CIFRATURA "$chiave"
	unset chiave
	info "Generata TIMONE_CHIAVE_CIFRATURA (cifra IBAN e chiavi dei servizi: conservarne una copia con i backup)."
fi
if [[ -z "$(leggi_var VAPID_PUBLIC_KEY)" && -z "$(leggi_var VAPID_PRIVATE_KEY)" ]]; then
	genera_coppia_vapid || errore "Generazione delle chiavi VAPID non riuscita."
	imposta_var VAPID_PUBLIC_KEY "$VAPID_PUBBLICA_NUOVA"
	imposta_var VAPID_PRIVATE_KEY "$VAPID_PRIVATA_NUOVA"
	unset VAPID_PUBBLICA_NUOVA VAPID_PRIVATA_NUOVA
	info "Generate le chiavi VAPID."
fi
for v in DJANGO_SECRET_KEY POSTGRES_PASSWORD TIMONE_CHIAVE_CIFRATURA ALLOWED_HOSTS CSRF_TRUSTED_ORIGINS BASE_URL; do
	[[ -n "$(leggi_var "$v")" ]] || errore "$v vuota in .env."
done
controlla_var_nuove

# --- Versione: si installa una release (tag vX.Y.Z), poi si aggiorna con scripts/aggiorna.sh ---
git fetch --tags --quiet || avviso "Non riesco a scaricare i tag da GitHub."
if ! git describe --tags --exact-match --match 'v[0-9]*' >/dev/null 2>&1; then
	ultima="$(git tag -l 'v[0-9]*' --sort=-v:refname | head -1)"
	avviso "Il repo non è su una release (tag vX.Y.Z)."
	[[ -z "$ultima" ]] || avviso "Ultima release: $ultima (git checkout $ultima e rilanciare)."
fi

# --- Cartelle (create dall'utente del repo: i container girano con lo stesso uid) ---
mkdir -p logs backups aggiornamenti stato-piattaforme

# --- Avvio (le migrazioni le applica l'entrypoint del container web) ---
info "Costruisco le immagini di Timone e scarico le altre."
costruisci_immagini --pull
docker compose pull --ignore-buildable
docker compose up -d
attendi_salute 600 "${SERVIZI_SALUTE[@]}"

manage dati_iniziali

# --- Superutente di emergenza: solo se non ne esiste nessuno ---
password_admin=""
email_admin=""
esiste="$(manage shell -c 'from timone.accounts.models import User; print(User.objects.filter(is_superuser=True).exists())' | tail -n 1)"
if [[ "$esiste" == "False" ]]; then
	email_admin="${TIMONE_ADMIN_EMAIL:-}"
	[[ -n "$email_admin" ]] || read -rp "Email del superutente di emergenza di Timone: " email_admin
	[[ -n "$email_admin" ]] || errore "Email del superutente obbligatoria."
	password_admin="$(openssl rand -base64 18 | tr -d '\n')"
	# -e senza valore: la password passa dall'ambiente, non dalla riga di comando
	DJANGO_SUPERUSER_PASSWORD="$password_admin" docker compose exec -T -e DJANGO_SUPERUSER_PASSWORD web \
		uv run python manage.py createsuperuser --noinput --email "$email_admin"
	info "Creato il superutente di emergenza $email_admin."
elif [[ "$esiste" == "True" ]]; then
	info "Esiste già un superutente, non ne creo altri."
else
	errore "Non riesco a controllare se esiste un superutente: $esiste"
fi

# La password si mostra subito: se un passo successivo si interrompe non va persa
if [[ -n "$password_admin" ]]; then
	cat <<FINE

  Superutente di emergenza:  $email_admin  /  $password_admin
  (mostrata solo ora: annotarla in un luogo sicuro)

FINE
fi

# --- Avvio automatico al boot (dopo il reverse proxy), backup notturno e stato delle piattaforme ---
# Sestante non è una dipendenza d'avvio: serve solo al login.
installa_servizio_systemd timone "$UNIT_PROXY"
installa_backup_systemd
installa_stato_systemd
leggi_stato_piattaforme

dominio="$(leggi_var ALLOWED_HOSTS | cut -d, -f1)"
cat <<FINE

Timone è attivo (rete $RETE_PROXY, alias timone-nginx:80).
FINE
if [[ -n "$password_admin" ]]; then
	info "Annotare la password del superutente di emergenza mostrata sopra."
fi
mancanti="$(credenziali_mancanti | tr '\n' ' ')"
if [[ -n "$mancanti" ]]; then
	avviso "Variabili ancora vuote in .env: $mancanti"
fi
cat <<FINE

Passi successivi (dettagli in docs/installazione.md):
  0. Avvio al boot e backup: systemctl status timone timone-backup.timer timone-stato.timer
     (se sopra sono indicati comandi per l'amministratore, vanno eseguiti da un utente sudoer)
  1. DNS: ${dominio} → IP di questo server
  2. In agesci-campania-web-frontend aggiungere caddy/sites/timone.caddy:

       # Timone — piattaforma amministrativa di AGESCI Regione Campania
       # Repo: https://github.com/AGESCI-Campania/timone
       ${dominio} {
       	import comune
       	reverse_proxy timone-nginx:80
       }

     più la riga del registro progetti in docs/INTEGRAZIONE.md, commit, push, poi
     /opt/agesci-campania-web-frontend/scripts/aggiorna.sh
  3. SSO Sestante: client ID e secret del provider di Timone in .env
     (SOCIAL_SESTANTE_CLIENT_ID, SOCIAL_SESTANTE_CLIENT_SECRET), poi docker compose up -d
  4. https://${dominio}/accesso-emergenza/ — accesso del superutente di emergenza; al primo
     accesso va configurato il TOTP
  5. Dal sito, da amministratore: Impostazioni → Email (finché non è configurato nessuna email
     parte) e Impostazioni → Collegamenti (inviti su Sestante, avvisi degli errori e altri servizi)
  6. Facoltativo: aggiornamento dal web (docs/installazione.md § 10)
FINE
