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
| Timone – Amministrazione regionale | `timone` | `https://timone.agescicampania.net/accounts/oidc/sestante/login/callback/` | `provider-timone.yaml` | in sviluppo; immagine del profilo (scope `avatar`); inviti (§ 10): con l'account `svc-timone` |
```

## 3. Secondo fattore obbligatorio per segreteria e amministratori

**Il problema.** Chi entra in Sestante con la password deve già avere il secondo fattore
(`flow-authn-mfa.yaml`, `not_configured_action: configure`). Chi entra con Google o Apple no: usa il
flusso `default-source-authentication`, che non lo chiede (`docs/LOGIN-SOCIAL.md`). Timone, come
vuole il contratto, non chiede un secondo codice. La segreteria e gli amministratori vedono però
IBAN e dati di minorenni.

**La richiesta.** Per chi è nei gruppi `segreteria` o `admin-multipiattaforma`, chiedere il secondo
fattore anche dopo l'accesso con Google o Apple, e farlo configurare a chi non ce l'ha.

**Una traccia, da provare prima su un Authentik di prova** (nomi e ordini vanno controllati sulla
versione in uso):

```yaml
version: 1
metadata:
  name: Sestante - Secondo fattore dopo Google e Apple per i ruoli globali

entries:
  - model: authentik_policies_expression.expressionpolicy
    id: ruoli-con-secondo-fattore
    identifiers:
      name: sestante-ruoli-con-secondo-fattore
    attrs:
      expression: |
        utente = request.context.get("pending_user") or request.user
        return any(
            ak_is_group_member(utente, name=nome)
            for nome in ("segreteria", "admin-multipiattaforma")
        )

  # Prima della fase di accesso (user login) del flusso usato dalle sorgenti esterne
  - model: authentik_flows.flowstagebinding
    id: secondo-fattore-sorgenti
    identifiers:
      order: -10
      target: !Find [authentik_flows.flow, [slug, default-source-authentication]]
      stage: !Find [authentik_stages_authenticator_validate.authenticatorvalidatestage, [name, default-authentication-mfa-validation]]
    attrs:
      evaluate_on_plan: false
      re_evaluate_policies: true

  - model: authentik_policies.policybinding
    identifiers:
      order: 0
      policy: !KeyOf ruoli-con-secondo-fattore
      target: !KeyOf secondo-fattore-sorgenti
```

**Come verificare:**

- [ ] una persona della segreteria senza secondo fattore entra con Google: deve configurarlo;
- [ ] la stessa persona rientra con Google: deve inserire il codice;
- [ ] un capo senza ruoli globali entra con Google: nessuna richiesta in più;
- [ ] l'accesso con password e quello con passkey non cambiano.

Finché la modifica non c'è, conviene chiedere a segreteria e amministratori di entrare con la
password o con una passkey, non con Google o Apple.

## Token degli inviti fuori da `.env`

Timone conserva il token cifrato nel proprio database (deroga approvata da Andrea Bruno il 31/12/2026). Il
contratto `docs/INTEGRAZIONE-SSO.md` dice ancora «token solo in `.env`»: se si vuole ammetterlo per tutte le
piattaforme, nel § 10 e nella checklist si può scrivere «in `.env`, oppure cifrato nel database della
piattaforma e mai mostrato di nuovo». Su Sestante non cambia nulla.
