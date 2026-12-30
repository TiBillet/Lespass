# Webhooks par l'API v2 et test d'une clé / Webhooks through API v2 and key check

**Date :** 2026-12-28
**Migration :** Oui : `BaseBillet/0267_externalapikey_webhook`, un booléen et un contrôle d'adresse (`docker exec lespass_django poetry run python /DjangoFiles/manage.py migrate_schemas`). Redémarrer Celery
**Documentation :** https://doc.tibillet.coop/docs/recevoir-des-evenements-en-temps-reel-avec-les-webhooks (sections « Créer un webhook » et « Créer un webhook avec l'API »)

## Resume / Summary
**Quoi / What :** un outil d'automatisation (n8n, par exemple) peut lister, créer et supprimer les webhooks du lieu (`/api/v2/webhooks/`), et vérifier sa clé (`/api/user/keytest/`).
/ An automation tool can list, create and delete the venue's webhooks, and check its key.

**Pourquoi / Why :** issue GitHub 551. n8n demande qu'un déclencheur crée et supprime lui-même son webhook, et qu'une clé soit testée quand on l'enregistre. Les webhooks se géraient seulement dans l'admin.
/ GitHub issue 551: n8n requires a trigger to manage its own webhook, and a key to be checked when saved.

**Gérer les webhooks**
- Un nouveau droit de clé, « Webhooks », ouvre tous les webhooks du lieu, y compris ceux créés dans l'admin
- Pour créer un webhook, la clé doit aussi avoir le droit sur les données envoyées (`membership` ou `reservation`)
- Redemander un webhook qui existe déjà ne crée pas de doublon : il est réactivé
- Supprimer une clé ne supprime pas ses webhooks : ils se suppriment dans l'admin

**L'adresse d'un webhook** : une seule règle pour l'API et pour l'admin
- Elle doit être en https, car une adhésion contient des données personnelles
- Elle doit contenir un nom de domaine, pas une adresse IP
- Un webhook déjà créé avec une autre adresse marche encore, mais il faudra la corriger pour modifier sa fiche dans l'admin
- En développement (`DEBUG`), toutes les adresses sont acceptées

**Tester une clé**
- `keytest`, qui existait déjà, donne aussi le nom du lieu
- `ip_valid` est vrai pour une clé sans adresse IP : elle marche depuis partout

**Envoyer les webhooks** : les deux tâches passent par une seule fonction, `envoyer_au_webhook`
- Un webhook supprimé pendant un envoi ne revient plus. n8n supprime son webhook de test dès qu'il a reçu l'évènement
- Une adresse en https ne mène plus à une adresse en http par une redirection : des données personnelles pourraient passer en clair. Un webhook déjà dans ce cas est désactivé à son prochain envoi : corriger son adresse dans l'admin

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/models.py`, `BaseBillet/migrations/0267_externalapikey_webhook.py` | Le droit `ExternalApiKey.webhook`, et le contrôle de `Webhook.url` |
| `Administration/utils.py` | Ce contrôle : `valider_l_adresse_d_un_webhook` |
| `api_v2/views_webhooks.py`, `api_v2/serializers_webhooks.py`, `api_v2/urls.py` | La route `/api/v2/webhooks/` (SubscribeAction) |
| `BaseBillet/tasks.py` | `envoyer_au_webhook`, à la place du même code écrit dans les deux tâches |
| `AuthBillet/views.py` | `keytest` : nom du lieu, `ip_valid` |
| `Administration/admin_tenant.py` | Le droit « Webhooks » sur la clé. Bouton « Test » : cas du webhook supprimé pendant l'envoi |
| `api_v2/GUIDELINES.md`, `api_v2/openapi-schema.yaml`, `TECH_DOC/SKILLS/tibillet-api/` | Documentation des deux routes |
| `tests/pytest/test_webhooks_api.py`, `tests/pytest/test_cle_api_keytest.py`, `tests/pytest/fabriques_cle_api.py` | Nouveaux : 42 et 6 tests, et la fabrique de clé qu'ils partagent |
| `tests/PIEGES.md`, `TECH_DOC/SKILLS/tibillet-test/SKILL.md` | Un piège : tester un envoi HTTP |

i18n : 4 nouvelles chaînes traduisibles, workflow i18n à lancer par le mainteneur.

### Captures / Screenshots
![Le droit « Webhooks » sur la fiche d'une clé API](images/2026-12-28-api-webhooks/01-droit-webhooks-cle-api.jpg)

### Documentation

La partie « Créer un webhook » dit quelle adresse donner. Nouvelle section « Créer un webhook avec l'API » : la clé et les droits à donner à un outil d'automatisation (n8n, par exemple), puis les requêtes pour les développeur·euses. La partie « Tester » précise qu'une adresse en https qui renvoie vers http désactive aussi le webhook.
/ The "Creating a webhook" part tells which address to give. New section "Creating a webhook with the API": the key and rights to give to an automation tool, then the requests for developers. The "Tester" part adds that an https address redirecting to http also turns the webhook off.

Reste à faire : publier ces changements à la mise en ligne. Le texte est prêt dans la pull request.

---

## Comment tester (a la main) / Manual test
Prérequis : `H=lespass.tibillet.localhost`, et une adresse en https qui reçoit des requêtes POST (`<adresse>`, par exemple https://webhook.site).

### Test 1 : tester une clé
1. Admin, Clés API : créer une clé avec « Webhooks » et « Adhésions ». `K="Api-Key <clé>"`
2. `curl -sk -H "Authorization: $K" "https://$H/api/user/keytest/"` : `200`, le nom du lieu, `webhook` et `membership` à `true`
3. Même commande avec une clé inventée : `403`

### Test 2 : créer, recevoir, supprimer
1. `curl -sk -X POST -H "Authorization: $K" -H "Content-Type: application/json" -d '{"object": "membership", "target": "<adresse>"}' "https://$H/api/v2/webhooks/"` : `201`, avec son `identifier`
2. Même commande : `200`, même `identifier`
3. Avec `"object": "reservation"` : `403`, la clé n'a pas le droit « Réservations »
4. Admin, Paramètres, Webhooks : le webhook est là, actif. Valider une adhésion : l'adresse la reçoit
5. `curl -sk -X DELETE -H "Authorization: $K" "https://$H/api/v2/webhooks/<identifier>/"` : `204`, le webhook a disparu de l'admin

### Test 3 : l'adresse
Avec `DEBUG=0`, dans l'admin comme avec la commande du test 2 :
1. `http://example.org/abc` et `https://203.0.113.10/abc` : refusées, avec une phrase qui dit quoi corriger
2. `https://example.org/abc` : acceptée

### Verif automatisee / Automated check
```bash
docker exec lespass_django poetry run pytest tests/pytest/test_webhooks_api.py tests/pytest/test_cle_api_keytest.py -v
```
