# Alertes pour les admins du lieu, et clé Brevo chiffrée deux fois / Venue admin alerts, and the double-encrypted Brevo key

**Date :** 2026-12-07
**Migration :** Oui — `alertes/migrations/0001_initial.py` (nouvelle app tenant).
`docker exec lespass_django poetry run python manage.py migrate_schemas`

## Resume / Summary

**Quoi / What :**
- Nouvelle app `alertes` : un journal des problèmes que l'admin du lieu est seul à
  pouvoir régler. Un module signale avec `alertes.services.signaler_aux_admins()`.
  Le récap du matin montre les alertes pas encore envoyées (rubrique « Alertes à
  régler », en tête), puis les marque comme envoyées. Liste en lecture seule dans
  l'admin, dans l'onglet « Alertes » de la page renommée « Rapports et alertes »
  (Configuration générale).
  / New `alertes` app: a log of problems only the venue admin can fix. The morning
  recap shows unsent alerts first, then marks them as sent. Read-only admin list.
- Brevo est le premier module branché : un refus `401` de la clé API crée une alerte.
  L'exception est toujours relevée (Sentry la voit).
  / Brevo is the first module: a `401` creates an alert; the exception is still raised.
- Correction : enregistrer les réglages Brevo une seconde fois chiffrait la clé déjà
  chiffrée. Brevo recevait un jeton Fernet et répondait « Key not found ».
  / Fix: saving the Brevo settings again encrypted the already encrypted key.

**Pourquoi / Why :** 10 échecs `send_to_brevo` sur La Cabine (Sentry
BILLETTERIE-COOP-WH / WJ, 2026-12-03 au 06), vus seulement par l'équipe technique.
Cause probable : le double chiffrement de la clé.
/ 10 `send_to_brevo` failures on one venue, seen only in Sentry. Likely cause: the
double encryption.

Spec : `TECH_DOC/SESSIONS/ALERTES_ADMIN/SPEC.md`

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `alertes/` (neuf) | App, modèle `Alerte` + `CodeAlerte`, `signaler_aux_admins`, migration `0001` |
| `TiBillet/settings.py` | `'alertes'` dans `TENANT_APPS` |
| `BaseBillet/tasks.py` | `send_to_brevo` signale un `401` avant de relever l'exception |
| `Administration/admin_tenant.py` | `BrevoConfigAdmin.save_model` ne chiffre que si une nouvelle clé est saisie ; import de l'admin des alertes |
| `Administration/admin/alertes.py` (neuf) | `AlerteAdmin`, lecture seule |
| `Administration/admin/dashboard.py` | Menu « Envoi des rapports » renommé « Rapports et alertes » ; onglets « Envoi des rapports \| Alertes » |
| `Administration/recap_quotidien.py` | Rubrique `_rubrique_alertes`, marquage après l'envoi |
| `tests/pytest/test_alertes.py` (neuf) | 22 tests (T1 à T16 de la spec) |

---

## Comment tester (a la main) / Manual test

### Test 1 — la clé Brevo survit à un second enregistrement
1. Admin du lieu, « Brevo » : si une clé existe, supprimer les réglages Brevo.
2. Saisir une clé API Brevo valide, enregistrer, puis « Test Api » : « Api OK ».
3. Cliquer de nouveau sur « Enregistrer », puis « Test Api » : toujours « Api OK ».

### Test 2 — une clé refusée arrive dans le récap
1. Réglages Brevo : saisir une clé fausse (`xkeysib-fausse`).
2. Faire une adhésion avec la case newsletter cochée (Celery doit tourner : `rsc`).
3. Admin, Configuration générale → « Rapports et alertes » → onglet « Alertes » : une ligne « Brevo refuse la connexion… », 1 fois.
4. Refaire une adhésion : la même ligne passe à 2 fois.
5. Avoir un destinataire dans « Envoi des rapports », puis lancer le récap (le flush de
   démo ou la tâche horaire après 7 h) : la rubrique « Alertes à régler » est en tête,
   son lien mène aux réglages Brevo. La ligne passe à « Envoyée dans le récap ».

### Verifs DB
```bash
docker exec lespass_django poetry run python manage.py tenant_command shell --schema=lespass -c \
  "from alertes.models import Alerte; print(list(Alerte.objects.values('code', 'nombre', 'envoyee_dans_le_recap')))"
```

### Réparer La Cabine (prod, au mainteneur)
Dans un shell Django sur le schéma `la-cabine` :
```python
from BaseBillet.models import BrevoConfig
from fedow_connect.utils import fernet_decrypt
config = BrevoConfig.get_solo()
print(config.get_api_key()[:8])   # « gAAAAABx » = clé chiffrée deux fois
```
Si elle commence par `gAAAA` : `config.api_key = fernet_decrypt(config.api_key)`, puis
`config.save(update_fields=["api_key"])`, puis « Test Api » dans l'admin.
Sinon, la clé a été révoquée chez Brevo : le lieu en saisit une nouvelle.
