# Demandes de paiement par l'API v2 / Payment requests through API v2

**Date :** 2026-12-15
**Migration :** Oui — `BaseBillet/migrations/0258_demandes_de_paiement.py` (nouveau modèle `DemandeDePaiement`,
nouveau droit `ExternalApiKey.payment_request`). TENANT_APP :
`docker exec lespass_django poetry run python manage.py migrate_schemas --executor=multiprocessing`

## Resume / Summary

**Quoi / What :** un outil extérieur peut demander à Lespass d'encaisser un montant auprès d'un client.
Il envoie `POST /api/v2/payment-requests/` avec une clé API qui a le droit « Demandes de paiement ».
Lespass enregistre une `DemandeDePaiement` et répond 201 avec un `Invoice` schema.org qui contient le lien de
paiement. Une même référence envoyée deux fois donne 200 et la même réponse.
OpenFoodNetwork (CoopCircuit) envoie son propre webhook à `POST /api/v2/payment-requests/<clé>/key/`, car il ne
peut pas encore envoyer d'en-tête. Un adaptateur traduit le contenu OFN en demande.
Pour OFN, et pour le format générique avec `"sendEmail": true`, une tâche Celery trouve ou crée le compte du
client, le rattache à la demande et lui envoie le lien par e-mail (`date_envoi` remplie).
La page de paiement elle-même viendra au lot 3 : le lien `/payer/<uuid>/` n'affiche encore rien.
/ An external tool can ask Lespass to collect an amount from a customer. Lespass stores the request and answers
with a schema.org `Invoice` holding the payment link. OFN uses a URL-key variant with its own payload adapter.
For OFN or with `"sendEmail": true`, a Celery task attaches the customer account and e-mails the link. The
payment page itself comes in lot 3.

**Pourquoi / Why :** CoopCircuit veut proposer « TiBillet » comme moyen de paiement. L'endpoint est générique
pour servir aussi d'autres outils (Dolibarr, Paheko…), avec le mécanisme de clés déjà utilisé par l'API v2.
/ CoopCircuit wants "TiBillet" as a payment method; the endpoint is generic so other tools can use it too.

Conception détaillée : `CONCEPTION_DEV.md` (racine du dépôt).

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/models.py` | Modèle `DemandeDePaiement` (+ méthode `lien_de_paiement()`), droit `ExternalApiKey.payment_request` |
| `BaseBillet/migrations/0258_demandes_de_paiement.py` | Migration du modèle et du droit |
| `BaseBillet/tasks.py` | Tâche `envoyer_la_demande_de_paiement` : compte du client, e-mail « Payer maintenant », `date_envoi` |
| `ApiBillet/permissions.py` | `verify_api_key` : vérifie une clé donnée, que la clé vienne de l'en-tête ou de l'adresse |
| `api_v2/permissions.py` | `CleApiDansLAdresse` : permission de l'adresse avec clé |
| `api_v2/serializers_payment_requests.py` | Serializers du format générique et de l'adaptateur OFN |
| `api_v2/views_payment_requests.py` | `PaymentRequestViewSet` : `create()` et l'action `key` |
| `api_v2/urls.py` | Route `payment-requests` |
| `Administration/admin_tenant.py` | Case « Demandes de paiement » sur les clés API |
| `tests/pytest/test_api_v2_payment_requests.py` | Tests de la vue et de la tâche |
| `api_v2/openapi-schema.yaml` | Les deux adresses `payment-requests`, schémas `PaymentRequestInput`, `Invoice`, `OfnBalanceDueWebhook` |
| `api_v2/GUIDELINES.md` | Section « Payment requests (schema.org/Invoice) » et note sur le droit `paymentrequest` |
| `TECH_DOC/SKILLS/tibillet-api/SKILL.md` | Demandes de paiement dans le périmètre ; droits `payment_request` et `comptabilite` dans la liste |
| `TECH_DOC/SKILLS/tibillet-api/scripts/creer_cle_api.py` | `--perms` accepte `payment_request` et `comptabilite` |
| `TECH_DOC/SKILLS/tibillet-api/references/recettes.md` | Ligne dans la carte des endpoints et recette `curl` |

---

## Comment tester (a la main) / Manual test

Prérequis : serveur de dev (`rsp`) et Celery lancés. Dans l'admin, créer une clé API avec la case
« Demandes de paiement » cochée, et noter la clé. Ou bien, depuis l'hôte :
`python TECH_DOC/SKILLS/tibillet-api/scripts/creer_cle_api.py --tenant lespass --perms payment_request`.

### Test 1 — format générique, sans e-mail
1. Envoyer :
   ```bash
   curl -k -X POST https://lespass.tibillet.localhost/api/v2/payment-requests/ \
     -H "Authorization: Api-Key <clé>" -H "Content-Type: application/json" \
     -d '{"identifier": "FACT-001", "description": "Ma commande", "totalPaymentDue": {"price": "20.00", "priceCurrency": "EUR"}, "customer": {"email": "client@example.com"}}'
   ```
2. Réponse 201 : un `Invoice` avec `url` = `https://lespass.tibillet.localhost/payer/<uuid>/` et
   `paymentStatus` = `PaymentDue`.
3. Aucun e-mail. Dans l'admin, la demande n'a ni compte ni `date_envoi`.
4. Renvoyer la même requête → 200, même réponse, toujours une seule demande.

### Test 2 — format générique, avec e-mail
1. Même requête avec une autre référence et `"sendEmail": true`.
2. Un e-mail « <nom du lieu> : Demande de paiement » arrive. Il montre la référence, le libellé et le montant
   (`20.00 EUR`). Le bouton « Payer maintenant » pointe vers le `url` de la réponse.
3. Dans l'admin, la demande a un compte et une `date_envoi`.
4. Renvoyer la même requête → 200, pas de second e-mail.

### Test 3 — OFN
1. Envoyer le contenu d'exemple OFN (moyen de paiement `TiBillet`, devise `EUR`) à
   `https://lespass.tibillet.localhost/api/v2/payment-requests/<clé>/key/`.
2. Réponse 201. La référence de la demande est `order.number`. L'e-mail part toujours.
3. Même contenu avec un autre moyen de paiement → 200 sans contenu, rien n'est créé.

### Test 4 — cas limites
- Sans clé, clé fausse, ou clé sans le droit → 403.
- Montant ≤ 0, devise différente de celle du lieu, e-mail invalide → 400.
- Adresse connue comme invalide (compte avec `email_error`) et `"sendEmail": true` → 201, mais aucun e-mail ; un
  avertissement dans le log Celery, avec le domaine seulement.

### Tests automatiques
`make test ARGS="tests/pytest/test_api_v2_payment_requests.py"`
