# Consegne per Sestante

Contenuti da portare nel repository `sestante`: Timone non lo modifica. Contratto:
[`INTEGRAZIONE-SSO.md`](https://raw.githubusercontent.com/AGESCI-Campania/sestante/main/docs/INTEGRAZIONE-SSO.md).

## 1. Provider, applicazione e account per gli inviti

1. Copiare [`provider-timone.yaml`](provider-timone.yaml) in `blueprints/provider-timone.yaml`.
2. In `scripts/_sestante.sh` aggiungere `local/provider-timone.yaml` all'elenco `BLUEPRINTS`, dopo
   `local/provider-tana.yaml`: servono già applicati `scope-avatar.yaml` e `inviti-piattaforme.yaml`.
3. Pubblicare e, sul server, aggiornare Sestante con il suo script.
4. Copiare in `/opt/timone/.env`:

   | Variabile | Dove si trova su Sestante |
   | --- | --- |
   | `SOCIAL_SESTANTE_CLIENT_ID`, `SOCIAL_SESTANTE_CLIENT_SECRET` | <https://auth.agescicampania.net/if/admin/#/core/providers> → Timone AGESCI Campania → modifica |

   Poi `docker compose up -d` in `/opt/timone`.
5. Il token degli inviti si copia da <https://auth.agescicampania.net/if/admin/#/core/tokens> →
   `svc-timone-inviti` e si inserisce in Timone, da amministratore: **Impostazioni → Collegamenti → Inviti
   su Sestante**.

Il blueprint è scritto sul modello di quello di Tana e **non è ancora stato applicato** a un
Authentik.

## 2. Riga del registro (§ 9 del contratto)

```
| Timone – Amministrazione regionale | `timone` | `https://segreteria.agescicampania.net/accounts/oidc/sestante/login/callback/` | `provider-timone.yaml` | in sviluppo; immagine del profilo (scope `avatar`); inviti (§ 10): con l'account `svc-timone` |
```

## Token degli inviti fuori da `.env`

Timone conserva il token cifrato nel proprio database (deroga approvata da Andrea Bruno il 31/12/2026). Il
contratto `docs/INTEGRAZIONE-SSO.md` dice ancora «token solo in `.env`»: se si vuole ammetterlo per tutte le
piattaforme, nel § 10 e nella checklist si può scrivere «in `.env`, oppure cifrato nel database della
piattaforma e mai mostrato di nuovo». Su Sestante non cambia nulla.
