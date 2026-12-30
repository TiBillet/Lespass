# Webhooks signés / Signed webhooks

**Date :** 2026-12-30
**Migration :** Non. Redémarrer Celery
**Documentation :** https://doc.tibillet.coop/docs/recevoir-des-evenements-en-temps-reel-avec-les-webhooks (section « Vérifier qu'un envoi vient de TiBillet »)

## Resume / Summary
**Quoi / What :** chaque webhook envoyé porte une signature, dans l'en-tête `X-TiBillet-Signature`. Avec le secret du webhook, l'outil qui le reçoit vérifie que l'envoi vient de TiBillet et n'a pas été modifié.
/ Each webhook call is signed, in the `X-TiBillet-Signature` header. With the webhook's secret, the receiver checks that TiBillet sent it, unchanged.

**Pourquoi / Why :** issue GitHub 551. L'adresse d'un webhook était sa seule protection : toute personne qui la connaît pouvait envoyer une fausse réservation ou une fausse adhésion.
/ GitHub issue 551: anyone who knew the URL could send a fake booking or membership.

**La signature** : `sha256=` puis le HMAC-SHA256 du corps, en hexadécimal, comme les webhooks de GitHub. La vérifier est facultatif : un outil qui ne le fait pas marche comme avant.

**Le secret**
- Chaque webhook a le sien. Il est calculé avec `SECRET_KEY`, le lieu et le numéro du webhook : rien n'est gardé en base
- Il est sur la fiche du webhook dans l'admin, et dans la réponse de l'API à la création
- La liste de l'API ne le donne pas : une clé qui a seulement le droit « Webhooks » ne doit pas pouvoir imiter un envoi
- Pour en changer, supprimer le webhook et en créer un autre. Si `SECRET_KEY` change, tous les secrets changent

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/models.py` | `Webhook.secret_de_signature` |
| `BaseBillet/tasks.py` | `appeler_un_webhook` signe le corps envoyé |
| `Administration/admin_tenant.py` | Le secret sur la fiche du webhook |
| `api_v2/views_webhooks.py`, `api_v2/serializers_webhooks.py` | Le secret dans la réponse à la création |
| `api_v2/openapi-schema.yaml`, `api_v2/GUIDELINES.md`, `TECH_DOC/SKILLS/tibillet-api/` | La signature et le secret |
| `tests/pytest/test_webhooks_api.py` | 6 tests de plus |

i18n : 1 nouvelle chaîne traduisible, workflow i18n à lancer par le mainteneur.

### Captures / Screenshots
![Le secret de signature sur la fiche d'un webhook (nom inventé, secret flouté)](images/2026-12-30-webhook-signature/01-secret-de-signature.jpg)

### Documentation

Nouvelle section « Vérifier qu'un envoi vient de TiBillet » : où trouver le secret, et comment vérifier la signature.
/ New section "Checking that a call comes from TiBillet": where to find the secret, and how to check the signature.

Reste à faire : publier ce changement à la mise en ligne. Le texte est prêt dans la pull request.

---

## Comment tester (a la main) / Manual test

### Test 1 : vérifier une signature
1. Admin, **Paramètres**, onglet **Webhooks** : créer un webhook, actif, avec une adresse d'écoute (par exemple https://webhook.site), puis rouvrir sa fiche et copier le **Secret de signature**
2. Cliquer sur **Test**
3. Copier le corps reçu dans un fichier `corps.json`, sans rien changer ni ajouter de retour à la ligne à la fin, puis : `openssl dgst -sha256 -hmac "<secret>" corps.json`
4. Attendu : la même suite de caractères que dans l'en-tête `X-TiBillet-Signature`, après `sha256=`

### Verif automatisee / Automated check
```bash
docker exec lespass_django poetry run pytest tests/pytest/test_webhooks_api.py -v
```
