# Collegamento con Sestante

Provider, applicazione e account per gli inviti di Timone stanno nel repository `sestante`, in
[`blueprints/provider-timone.yaml`](https://github.com/AGESCI-Campania/sestante/blob/main/blueprints/provider-timone.yaml).
Per cambiarli si apre una issue in quel repository. Contratto:
[`INTEGRAZIONE-SSO.md`](https://github.com/AGESCI-Campania/sestante/blob/main/docs/INTEGRAZIONE-SSO.md).

## Accesso

Copiare in `/opt/timone/.env`:

| Variabile | Dove si trova su Sestante |
| --- | --- |
| `SOCIAL_SESTANTE_CLIENT_ID`, `SOCIAL_SESTANTE_CLIENT_SECRET` | <https://auth.agescicampania.net/if/admin/#/core/providers> → Timone AGESCI Campania → modifica |

Poi `docker compose up -d` in `/opt/timone`.

## Inviti

Il token si copia da <https://auth.agescicampania.net/if/admin/#/core/tokens> → `svc-timone-inviti` e si
inserisce in Timone, da amministratore: **Impostazioni → Collegamenti → Inviti su Sestante**. Si conserva
cifrato nel database e non si può rileggere; la chiave di cifratura sta in `.env`.
