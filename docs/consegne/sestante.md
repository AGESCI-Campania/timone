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

## Lettura degli account (facoltativa)

Serve alla pagina «Account e piattaforme»: chi è in `gestione-utenti` legge gli account con i propri permessi.

1. Con una issue nel repository `sestante`, chiedere di aggiungere
   [`provider-timone-account.yaml`](provider-timone-account.yaml) in `blueprints/` e
   `local/provider-timone-account.yaml` all'elenco `BLUEPRINTS` di `scripts/_sestante.sh`, **dopo**
   `local/rbac-gestione-utenti.yaml`: serve già il gruppo `gestione-utenti`.
2. Aggiornare Sestante e copiare in `/opt/timone/.env` Client ID e Client Secret di «Timone AGESCI Campania -
   account» come `SESTANTE_ACCOUNT_CLIENT_ID` e `SESTANTE_ACCOUNT_CLIENT_SECRET`, poi `docker compose up -d`.

Lo scope `goauthentik.io/api` dà al token gli stessi poteri della persona, non solo la lettura: Timone
legge soltanto, ma per questo il provider è separato, senza refresh token e con una durata di 15 minuti.
