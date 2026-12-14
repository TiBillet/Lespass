# Paiement par QR code : un tarif en double ne bloque plus un montant / QR code payment: a duplicate price no longer blocks an amount

**Date :** 2026-12-14
**Migration :** Non

## Resume / Summary
**Quoi / What :** la génération d'un QR code de paiement (`/qrcodescanpay/generate_qrcode/`) lit le tarif (`Price`) et le tarif vendu (`PriceSold`) avec `filter().order_by("uuid").first()` au lieu de `get_or_create`. Un doublon en base ne fait plus planter la vue.
/ QR code generation reads `Price` and `PriceSold` with `filter().order_by("uuid").first()` instead of `get_or_create`. A duplicate row no longer crashes the view.

**Pourquoi / Why :** en production (Sentry BILLETTERIE-COOP-WP, 2026-12-11), un vendeur a appuyé 8 fois en 6 secondes sur « Initier un paiement ». Deux POST simultanés ont chacun créé un `Price` « 45.54€ ». Ces tables n'ont pas de contrainte d'unicité. Ensuite, chaque QR code de 45,54 € répondait 500 (`Price.MultipleObjectsReturned`), et cela pour toujours dans ce lieu. Aucun argent n'a été débité : les requêtes plantaient avant la création de la `LigneArticle`.
/ In production, a double tap created two identical `Price` rows. Every later QR code of that amount then answered 500, forever, in that venue. No money was debited.

Le produit (`Product`) garde `get_or_create` : la contrainte `unique_product_non_archive_par_categorie_et_nom` empêche un doublon.
/ `Product` keeps `get_or_create`: a unique constraint prevents duplicates.

Les doublons déjà en production n'ont pas besoin d'être nettoyés : la vue prend toujours le même, celui qui a le plus petit uuid.
/ Existing duplicates need no cleanup: the view always takes the same one.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/views.py` | `QrCodeScanPay.generate_qrcode` : `Price` et `PriceSold` lus par `filter().order_by("uuid").first()`, créés seulement s'ils manquent |
| `BaseBillet/templates/fonctionnel/qrcode_scan_pay/generator.html` | `onsubmit` sur le formulaire : le bouton « Initier un paiement » est désactivé dès le premier appui (POST classique, `hx-disabled-elt` n'agirait pas) |
| `tests/pytest/test_qrcodescanpay_flux_complet.py` | 2 tests : un `Price` en double, un `PriceSold` en double, la génération réussit quand même |

---

## Comment tester (a la main) / Manual test

### Test 1 — doublon de tarif
1. Se connecter avec un compte qui a le droit d'initier un paiement dans le lieu.
2. Ouvrir `/qrcodescanpay/get_generator/`, saisir 12,34 €, générer le QR code.
3. Dans le shell du lieu, dupliquer le tarif créé :
   ```python
   from BaseBillet.models import Price, Product
   p = Price.objects.filter(name="12.34€", product__categorie_article=Product.QRCODE_MA).first()
   Price.objects.create(name=p.name, product=p.product, prix=p.prix)
   ```
4. Générer à nouveau un QR code de 12,34 €.
5. Attendu : le QR code s'affiche (avant le correctif : erreur 500).

### Test 2 — double appui
1. Sur `/qrcodescanpay/get_generator/`, saisir un montant et appuyer sur « Initier un paiement ».
2. Attendu : le bouton se grise tout de suite ; appuyer à nouveau ne fait rien.
3. Le QR code s'affiche une seule fois.

### Test 3 — parcours normal
1. Générer un QR code pour un montant jamais utilisé dans le lieu.
2. Le payer par scan ou par carte NFC.
3. Attendu : paiement validé, comme avant.

### Verifs DB / Playwright
- Tests automatiques : `docker exec lespass_django poetry run pytest /DjangoFiles/tests/pytest/test_qrcodescanpay_flux_complet.py -q`.
- En production (La Halte Paysanne), 2 `LigneArticle` en `CREATED` à 4554 centimes, créées vers 16:00:25 UTC le 2026-12-11, ne seront jamais payées. Elles ne comptent ni dans la clôture (qui lit `VALID`) ni dans la reprise des ventes (classées « non payé »).
