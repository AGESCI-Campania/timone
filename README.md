# Timone

[![CI](https://github.com/AGESCI-Campania/timone/actions/workflows/ci.yml/badge.svg)](https://github.com/AGESCI-Campania/timone/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.14%2B-blue.svg?logo=python&logoColor=white)](https://www.python.org/)
[![Django](https://img.shields.io/badge/Django-6.1-092E20.svg?logo=django&logoColor=white)](https://www.djangoproject.com/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-18-4169E1.svg?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![uv](https://img.shields.io/badge/packaged%20with-uv-DE5FE9.svg?logo=uv&logoColor=white)](https://github.com/astral-sh/uv)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Linee guida](https://img.shields.io/badge/linee%20guida-v2.6-6F2C91.svg)](https://github.com/AGESCI-Campania/agesci-campania-linee-guida)
[![Stato](https://img.shields.io/badge/stato-in%20produzione-brightgreen.svg)](https://segreteria.agescicampania.net)

Piattaforma amministrativa di **AGESCI Regione Campania**: bilancio degli eventi, note spese, newsletter e
gruppi Google, sopra un'unica anagrafica con incarichi, ruoli e accessi.

La usano i capi della Campania, i capicampo, la segreteria regionale, gli incaricati regionali e la
redazione della newsletter. Si entra con l'account SSO AGESCI Campania.

> **Stato**: in produzione dal 1° gennaio 2027 su <https://segreteria.agescicampania.net>.

## Stack

Python 3.14, Django 6.1 con pagine generate dal server, PostgreSQL 18, tema
[django-agesci-campania-theme](https://django-agesci-campania-theme.readthedocs.io/it/latest/) 3.x, htmx,
Docker Compose.

## Sviluppo

Servono Python 3.14, [uv](https://docs.astral.sh/uv/) e Docker (o Podman). Con
[mise](https://mise.jdx.dev):

```bash
mise run install     # dipendenze e .env.dev
mise run up          # PostgreSQL e Mailpit, solo su 127.0.0.1
mise run migrate
mise run dev         # http://localhost:8000
mise run test
```

Senza mise i comandi equivalenti sono in [`mise.toml`](mise.toml).

## Documentazione

- [Manuale d'uso](https://segreteriacampania.readthedocs.io/it/stable/)
- [Specifica](docs/Timone_Progettazione.md)
- [Installazione e aggiornamento sul server](docs/installazione.md)
- [Guida per gli agenti](CLAUDE.md)
- [Novità](CHANGELOG.md)

## Licenza

[MIT](LICENSE), © Andrea Bruno.
