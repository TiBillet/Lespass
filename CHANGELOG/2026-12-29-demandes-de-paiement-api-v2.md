# Demandes de paiement par l'API v2 / Payment requests through API v2

**Date :** 2026-12-29
**Migration :** Oui — `BaseBillet/migrations/0267_demandes_de_paiement.py` (nouveau modèle `DemandeDePaiement`,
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
Le client paie avec son portefeuille TiBillet. Le lien est un lien de paiement QR existant
(`/qrcodescanpay/<uuid hex>/process_qrcode/`) : à sa création, la demande reçoit une ligne de paiement QR avec
le même uuid. Seul le compte dont l'e-mail est celui de la demande peut payer. Au paiement, la demande passe à
`PaymentComplete` dans la même transaction que la vente.
/ An external tool can ask Lespass to collect an amount from a customer. Lespass stores the request and answers
with a schema.org `Invoice` holding the payment link. OFN uses a URL-key variant with its own payload adapter.
For OFN or with `"sendEmail": true`, a Celery task attaches the customer account and e-mails the link. The
customer pays with their TiBillet wallet through the existing QR payment link; only the request's e-mail account
may pay, and the request becomes `PaymentComplete` in the same transaction as the sale.

**Pourquoi / Why :** CoopCircuit veut proposer « TiBillet » comme moyen de paiement. L'endpoint est générique
pour servir aussi d'autres outils (Dolibarr, Paheko…), avec le mécanisme de clés déjà utilisé par l'API v2.
/ CoopCircuit wants "TiBillet" as a payment method; the endpoint is generic so other tools can use it too.

Conception détaillée : `CONCEPTION_DEV.md` (racine du dépôt).

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/models.py` | Modèle `DemandeDePaiement` (+ méthode `lien_de_paiement()` : lien de paiement QR), droit `ExternalApiKey.payment_request` |
| `BaseBillet/services_vente.py` | Fonction partagée `creer_la_ligne_de_paiement_qrcode()` (sortie de `QrCodeScanPay.generate_qrcode`) |
| `BaseBillet/views.py` | `QrCodeScanPay` : `generate_qrcode` appelle la fonction partagée ; `process_qrcode` et `valid_payment` refusent un autre compte que celui de la demande ; `_ecrire_la_vente_payee` passe la demande à `PaymentComplete` |
| `BaseBillet/migrations/0267_demandes_de_paiement.py` | Migration du modèle et du droit |
| `BaseBillet/tasks.py` | Tâche `envoyer_la_demande_de_paiement` : compte du client, e-mail « Payer maintenant », `date_envoi` |
| `ApiBillet/permissions.py` | `verify_api_key` : vérifie une clé donnée, que la clé vienne de l'en-tête ou de l'adresse |
| `api_v2/permissions.py` | `CleApiDansLAdresse` : permission de l'adresse avec clé |
| `api_v2/serializers_payment_requests.py` | Serializers du format générique et de l'adaptateur OFN |
| `api_v2/views_payment_requests.py` | `PaymentRequestViewSet` : `create()` et l'action `key` ; une demande neuve crée sa ligne de paiement QR (même uuid, même transaction) |
| `api_v2/urls.py` | Route `payment-requests` |
| `Administration/admin_tenant.py` | Case « Demandes de paiement » sur les clés API |
| `tests/pytest/test_api_v2_payment_requests.py` | Tests de la vue, de la tâche et de la ligne QR créée par l'API |
| `tests/pytest/test_qrcode_demande_de_paiement.py` | Tests du paiement d'une demande par `QrCodeScanPay` |
| `api_v2/openapi-schema.yaml` | Les deux adresses `payment-requests`, schémas `PaymentRequestInput`, `Invoice`, `OfnBalanceDueWebhook` |
| `api_v2/GUIDELINES.md` | Section « Payment requests (schema.org/Invoice) » et note sur le droit `paymentrequest` |
| `TECH_DOC/SKILLS/tibillet-api/SKILL.md` | Demandes de paiement dans le périmètre ; droit `payment_request` dans la liste |
| `TECH_DOC/SKILLS/tibillet-api/scripts/creer_cle_api.py` | `--perms` accepte `payment_request` |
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
2. Réponse 201 : un `Invoice` avec `url` = `https://lespass.tibillet.localhost/qrcodescanpay/<uuid hex>/process_qrcode/`
   et `paymentStatus` = `PaymentDue`.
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

### Test 5 — payer une demande avec le portefeuille
Le paiement QR ne débite que l'ancien Fedow : ce test se fait sur un lieu legacy (`festival`), pas sur `lespass`
(lieu V2) tant que le CHANTIER-01 de `TECH_DOC/SESSIONS/BASCULE_V2/` n'est pas fait.
1. Clé : `python TECH_DOC/SKILLS/tibillet-api/scripts/creer_cle_api.py --tenant festival --perms payment_request`.
2. Envoyer une demande avec `"sendEmail": true` à `https://festival.tibillet.localhost/api/v2/payment-requests/`.
3. Ouvrir l'e-mail dans Mailpit (https://mailpit.tibillet.localhost) et cliquer sur « Payer maintenant ».
4. Se connecter avec l'e-mail de la demande. La page montre le montant, le lieu et le solde. Recharger le
   portefeuille si le solde ne suffit pas.
5. Confirmer : le paiement passe, les e-mails de confirmation partent. Dans l'admin, la vente apparaît, et la
   demande est « PaymentComplete » avec le payeur comme compte.
6. Recliquer sur le lien → « This payment has already been processed ».
7. Renvoyer la même demande à l'API → 200 avec `paymentStatus` = `PaymentComplete`.

### Test 6 — payer avec un autre compte
1. Nouvelle demande, puis ouvrir son lien connecté avec un autre compte.
2. Page d'erreur « Cette demande de paiement est adressée à un autre compte. ». L'adresse de la demande n'apparaît
   pas. Rien n'est débité, la demande reste `PaymentDue`.
3. Se connecter avec l'e-mail de la demande écrit avec d'autres majuscules → le paiement est accepté.

### Test 7 — QR code ordinaire (non-régression)
En admin du lieu, générer un QR code sur `https://festival.tibillet.localhost/qrcodescanpay/get_generator/` et le
payer avec n'importe quel compte : rien ne change.

### Tests automatiques
`make test ARGS="tests/pytest/test_api_v2_payment_requests.py tests/pytest/test_qrcode_demande_de_paiement.py"`

---

## Utiliser l'endpoint / Using the endpoint

Pour tout outil qui peut envoyer un en-tête HTTP (Dolibarr, Paheko, un script…). OFN a son propre format : voir la
section suivante.

**1. Créer une clé API** avec le droit « Demandes de paiement » (admin du lieu, « Paramètres », onglet « Clés API »).
La clé s'affiche une seule fois.

**2. Envoyer la demande :**

```bash
curl -X POST https://<domaine du lieu>/api/v2/payment-requests/ \
  -H "Authorization: Api-Key <clé>" \
  -H "Content-Type: application/json" \
  -d '{
    "identifier": "FACT-2026-0042",
    "description": "Votre commande chez Exemple",
    "totalPaymentDue": {"price": "20.00", "priceCurrency": "EUR"},
    "customer": {"email": "client@example.com"},
    "sendEmail": false
  }'
```

| Champ | Règle |
|---|---|
| `identifier` | Obligatoire, 50 caractères au plus. **Unique dans le lieu**, même entre deux outils : ajouter un préfixe par outil. |
| `description` | Obligatoire, 255 caractères au plus. Repris dans l'e-mail. |
| `totalPaymentDue.price` | Obligatoire, de 0.01 à 9999.99, deux décimales au plus. |
| `totalPaymentDue.priceCurrency` | Obligatoire. La devise du lieu : Lespass ne convertit pas. |
| `customer.email` | Obligatoire. Seul le compte qui a cet e-mail pourra payer. |
| `sendEmail` | Facultatif, `false` par défaut. `true` : Lespass envoie aussi le lien au client par e-mail. |

**3. Lire la réponse :**

```json
{
  "@context": "https://schema.org",
  "@type": "Invoice",
  "identifier": "FACT-2026-0042",
  "description": "Votre commande chez Exemple",
  "totalPaymentDue": {"@type": "PriceSpecification", "price": "20.00", "priceCurrency": "EUR"},
  "customer": {"@type": "Person", "email": "client@example.com"},
  "paymentStatus": "PaymentDue",
  "url": "https://<domaine du lieu>/qrcodescanpay/<uuid hex>/process_qrcode/"
}
```

| Code | Signification |
|---|---|
| 201 | Demande créée. |
| 200 | Référence déjà reçue. Rien n'est modifié ni renvoyé par e-mail, même si le montant a changé. |
| 400 | Contenu invalide. La réponse indique les champs en erreur. |
| 403 | Clé absente, fausse, sans le droit, ou utilisée depuis une autre IP que celle de la clé. |

**4. Transmettre le lien `url` au client**, par une redirection ou un message, sauf si `sendEmail` vaut `true`. Le
client se connecte et paie avec son portefeuille TiBillet.

**5. Savoir si c'est payé :** Lespass ne prévient pas l'outil, et il n'y a pas encore de `GET`. En attendant, renvoyer
la même demande : `paymentStatus` vaut `PaymentComplete` une fois le paiement fait.

Contrat complet : `api_v2/openapi-schema.yaml`.

---

## Configurer le webhook OFN / OFN webhook setup

À faire une fois par lieu, d'abord dans Lespass, puis dans OFN (CoopCircuit). Les libellés OFN sont ceux de
l'interface en français.

**Il faut :**
- un compte administrateur du lieu dans Lespass ;
- le compte OFN du propriétaire ou d'un gestionnaire de l'entreprise qui **coordonne** le cycle de vente. OFN ne lit
  que les webhooks de ces comptes ;
- la même devise des deux côtés (`EUR`) ;
- un lieu dont le portefeuille est sur l'ancien Fedow : le paiement QR ne marche pas encore sur un lieu V2 (voir
  Test 5) ;
- une adresse Lespass publique : OFN refuse les adresses privées. En développement, passer par un tunnel.

### Étape 1 — Lespass : créer la clé API
1. Dans l'admin du lieu, ouvrir « Paramètres », puis l'onglet « Clés API », et ajouter une clé.
2. Donner un nom (par exemple `CoopCircuit`) et cocher **seulement** « Demandes de paiement ». Laisser « Ip source »
   vide, sauf si l'adresse IP du serveur OFN est connue et fixe.
3. Enregistrer, puis **copier la clé tout de suite** : elle s'affiche une seule fois, dans un message.


### Étape 2 — Préparer l'adresse du webhook
Remplacer le domaine du lieu et la clé dans ce modèle. Garder le point qui est dans la clé, et le `/` final :

```
https://<domaine du lieu>/api/v2/payment-requests/<clé>/key/
```

Cette adresse contient la clé : elle est secrète. Ne pas la publier, et la flouter sur les captures.

### Étape 3 — OFN : créer la méthode de paiement
1. Dans l'administration OFN, ouvrir les méthodes de paiement de la boutique, puis « Nouvelle méthode de paiement ».
2. Nom : exactement `TiBillet`, avec ces majuscules et sans espace. Avec un autre nom, Lespass ignore la commande.
3. Fournisseur : « Espèces / chèques / virements / autres ». Actif : « Oui ». Afficher : « Visible par l'acheteur sur
   la boutique ».
4. Cocher la boutique qui l'utilise, enregistrer, puis vérifier que la méthode est proposée dans le cycle de vente.


### Étape 4 — OFN : ajouter le webhook
1. Avec le compte du coordinateur, ouvrir la page du compte, onglet « Paramètres développeurs ». Si l'onglet
   n'apparaît pas, un administrateur de l'instance OFN doit cocher « Montrer la clé API pour cet utilisateur » sur
   la fiche de ce compte.
2. Dans le tableau « Webhook », trouver la ligne « Webhook de post sur une commande passée avec un solde dû ». Les
   autres lignes ne servent pas à TiBillet.
3. Coller l'adresse de l'étape 2 et cliquer sur « Créer ». OFN accepte une seule adresse par ligne : pour la
   changer, supprimer l'ancienne d'abord.

![texte](images/2026-12-29-demandes-de-paiement-api-v2/01-setup-webhook-ofn.png)


### Étape 5 — Vérifier
1. Dans OFN, cliquer sur « Tester le point de terminaison du webhook ». Lespass doit répondre **200** (visible dans
   les logs du serveur). **Aucune demande n'est créée et aucun e-mail ne part, c'est normal :** le test d'OFN utilise
   une méthode de paiement fictive, que Lespass ignore. Ce test vérifie seulement l'adresse et la clé.
2. Passer une vraie commande dans un cycle de vente ouvert, avec la méthode « TiBillet ».
3. Le client reçoit l'e-mail « <nom du lieu> : Demande de paiement », avec le numéro et le montant de la commande.
   La suite est décrite dans le Test 5.
4. Une fois le paiement reçu dans Lespass, **marquer la commande comme payée à la main dans OFN** : Lespass ne
   prévient pas encore OFN.

![texte](images/2026-12-29-demandes-de-paiement-api-v2/02-email-paiement.png)

![texte](images/2026-12-29-demandes-de-paiement-api-v2/03-page-de-paiement.png)


### En cas de problème
| Ce qu'on voit | Cause probable |
|---|---|
| Réponse 403 | Clé mal copiée ou supprimée, case « Demandes de paiement » non cochée, ou « Ip source » différente de l'IP d'OFN |
| Réponse 404 | Adresse mal recopiée : domaine du lieu, ou `/key/` à la fin |
| Réponse 400 | Devise différente de celle du lieu, ou montant ou e-mail invalide. Le détail est dans les logs Lespass |
| Réponse 200, mais pas d'e-mail | Méthode de paiement qui ne s'appelle pas exactement `TiBillet`, ou commande déjà reçue |
| Réponse 201, mais pas d'e-mail | Celery arrêté, serveur d'e-mail en panne, ou adresse du client connue comme invalide |
| Aucune requête reçue | Webhook posé sur un compte qui ne gère pas le coordinateur, mauvaise ligne de webhook, commande sans solde dû, ou adresse privée |

OFN renvoie le webhook quand la réponse n'est pas 2xx. Lespass ne crée jamais deux demandes pour la même commande.

**Si la clé fuit :** créer une nouvelle clé, remplacer l'adresse dans OFN, puis supprimer l'ancienne clé dans Lespass.
