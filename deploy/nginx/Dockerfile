# nginx interno di Timone: configurazione dentro l'immagine, così una release che la cambia
# ricostruisce e ricrea il container con scripts/aggiorna.sh. Modello: Tana.
FROM nginx:1.30.9-alpine
COPY default.conf.template proxy-django.inc /etc/nginx/templates/
COPY manutenzione.html riprova.js /usr/share/nginx/timone/
