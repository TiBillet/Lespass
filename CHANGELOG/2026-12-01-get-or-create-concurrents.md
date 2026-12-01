# Plus de doublons de portefeuille du lieu ni de produit vendu sous charge / No more duplicate venue wallet or sold product under load

**Date :** 2026-12-01
**Migration :** Non

## Resume / Summary

**Quoi / What :** la création du portefeuille du lieu (`WalletService.get_or_create_wallet_tenant`) et du produit vendu (`ProductSold`, nouvelle fonction `obtenir_ou_creer_produit_vendu`) passe sous un verrou PostgreSQL `pg_advisory_xact_lock`. Plusieurs requêtes simultanées ne créent plus qu'une seule ligne. Tous les sites qui créaient un `ProductSold` appellent maintenant cette fonction. Un `ProductSold` déjà en double est relu sans erreur (le plus petit `uuid`) ; un portefeuille du lieu déjà en double fait toujours planter l'appel, volontairement.
/ The venue wallet and the sold product (`ProductSold`) are now created under a PostgreSQL advisory lock: concurrent requests create a single row. Every `ProductSold` creation site calls the new function. An existing duplicate `ProductSold` is read without error; an existing duplicate venue wallet still raises, on purpose (it holds money, a human repairs it).

**Pourquoi / Why :** le banc de charge a montré deux `get_or_create` sans contrainte d'unicité. Dix tireuses qui démarrent ensemble créaient 3 portefeuilles « Lieu … » (puis 4 074 réponses 500 en 10 min) ; la première vente d'un article sur deux caisses créait 2 `ProductSold` (puis 253 ventes refusées). Fiche : `TECH_DOC/SESSIONS/CHARGE/CHANTIER-09-get-or-create-concurrents.md`.
/ The load bench found two `get_or_create` without unique constraint, causing permanent 500 errors after a concurrent first creation.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/services_vente.py` | Nouvelle fonction `obtenir_ou_creer_produit_vendu` (lecture sans verrou, puis verrou, relecture, création) ; `tarif_vendu_d_un_produit_systeme` l'utilise |
| `fedow_core/services.py` | `WalletService.get_or_create_wallet_tenant` : lecture par `get()`, puis verrou et `get_or_create` sous verrou |
| `laboutik/views.py` | 3 sites (vente, vente NFC, billet en caisse) passent par la fonction ; import `ProductSold` retiré |
| `controlvanne/billing.py` | `facturer_tirage` passe par la fonction |
| `BaseBillet/services_refund.py` | `get_or_create_pricesold_refund` passe par la fonction (import local) |
| `api_v2/views.py` | Recharge de portefeuille : passe par la fonction |
| `ApiBillet/serializers.py` | `get_or_create_price_sold` : le `get()`/`create()` du `ProductSold` passe par la fonction |
| `BaseBillet/validators.py` | Réservation gratuite (`method_F`) : passe par la fonction |
| `BaseBillet/views.py` | QR code de paiement : passe par la fonction |
| `Administration/admin_tenant.py` | Formulaire de réservation admin : passe par la fonction |
| `Administration/management/commands/launch_payment.py`, `_demo_data_v2_ventes.py` | Passent par la fonction |
| `tests/pytest/test_get_or_create_concurrents.py` | Nouveau : 4 tests (dont 2 de concurrence réelle, 10 fils) |
| `TECH_DOC/SESSIONS/CHARGE/CHANTIER-09-get-or-create-concurrents.md`, `INDEX.md` | Fiche du chantier, ligne 09 |

---

## Comment tester (a la main) / Manual test

### Test 1 — tests automatiques
```bash
docker exec lespass_django poetry run pytest tests/pytest/test_get_or_create_concurrents.py -q
```
Attendu : 4 passed. Pour voir le bug : remettre en tête de `obtenir_ou_creer_produit_vendu`
un simple `ProductSold.objects.get_or_create(...)` → `assert 10 == 1`.

### Test 2 — le banc de charge sans contournement
1. Dans une copie locale de `preparer_banc_de_charge.py`, retirer la création d'avance du
   portefeuille du lieu et des `ProductSold`.
2. `make bench-preparer` puis `make bench`.
3. Attendu : aucune réponse 500 sur `/controlvanne/api/tireuse/authorize/` ni sur le
   paiement en caisse ; un seul portefeuille « Lieu festival-01 ».

### Test 3 — caisse, première vente d'un article neuf
1. Créer un article neuf dans l'admin, l'ajouter à un point de vente.
2. Le vendre en caisse (espèces), puis une seconde fois.
3. Attendu : les deux ventes passent ; en base, un seul `ProductSold` pour cet article.

### Verifs DB
```bash
docker exec lespass_django poetry run python manage.py shell -c "
from django.db.models import Count
from django_tenants.utils import schema_context
from BaseBillet.models import ProductSold
with schema_context('lespass'):
    print(list(ProductSold.objects.values('product', 'event').annotate(n=Count('uuid')).filter(n__gt=1)))
"
```
Liste vide attendue pour les articles vendus après ce changement (des doublons plus
anciens peuvent exister : ils sont lus sans erreur).

### Tests relancés pour ce chantier
- `test_get_or_create_concurrents.py` + 20 fichiers voisins (fedow_core, virement, vidage,
  caisse, tireuse, controlvanne, paiement, avoirs, points, API v2 recharge, QR code,
  caractérisation admin/API) : 487 passed.
- 10 fichiers billetterie / panier / réservation / remboursement Stripe : 171 passed.
- `manage.py check` : aucune erreur.
