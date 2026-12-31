# syntax=docker/dockerfile:1
# Immagine di Timone (servizi web e scheduler). Modello: Tana.
FROM python:3.14.11-slim-trixie

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    DJANGO_SETTINGS_MODULE=config.settings.prod \
    UV_NO_SYNC=1

# Per i PDF: librerie di WeasyPrint (Pango, HarfBuzz) e i caratteri usati dai documenti
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-liberation fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

# uv con versione fissata (UV_NO_SYNC: `uv run` usa l'ambiente costruito qui)
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /uvx /bin/

# Utente non root con uid/gid del proprietario del repo sull'host (agesci), passati dagli
# script (scripts/_timone.sh): i file scritti nei bind mount (logs/) restano suoi.
ARG APP_UID=1000
ARG APP_GID=1000
RUN groupadd --non-unique --gid "$APP_GID" timone \
    && useradd --non-unique --uid "$APP_UID" --gid "$APP_GID" --home-dir /home/timone --create-home timone

WORKDIR /app

# Dipendenze (layer in cache finché pyproject/uv.lock non cambiano)
COPY pyproject.toml uv.lock ./
RUN uv sync --no-dev --frozen --no-build

COPY . .

# Statici serviti da WhiteNoise: file e manifest restano nell'immagine, sempre allineati al codice.
# collectstatic non legge il database; la SECRET_KEY fittizia serve solo a caricare le impostazioni.
RUN DJANGO_SECRET_KEY=build DATABASE_URL=postgres://build@localhost/build LOG_DIR=/tmp/logs-build \
    uv run --no-sync python manage.py collectstatic --noinput

COPY deploy/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh \
    && mkdir -p /app/logs /app/privati \
    && chown -R timone:timone /app/logs /app/privati

USER timone

EXPOSE 8000
ENTRYPOINT ["/entrypoint.sh"]
CMD ["uv", "run", "gunicorn", "config.wsgi:application", \
     "--bind", "0.0.0.0:8000", "--workers", "3", "--timeout", "120"]
