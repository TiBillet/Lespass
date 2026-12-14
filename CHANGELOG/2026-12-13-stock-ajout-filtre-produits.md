# Ajout d'un stock : seuls les articles de vente sans stock sont proposés / Stock creation: only sale articles without a stock are offered

**Date :** 2026-12-13
**Migration :** Non

## Resume / Summary
**Quoi / What :** dans l'admin, page « Ajouter un stock », la recherche du champ « Produit » ne propose plus que les articles de vente (VT) qui n'ont pas encore de stock. Le filtre reconnaît le champ par les paramètres de l'autocomplétion (`app_label`, `model_name`, `field_name`), et non plus par l'en-tête `Referer`.
/ On the "Add stock" admin page, the product search only offers sale articles (VT) without a stock yet. The filter identifies the field from the autocomplete parameters, no longer from the `Referer` header.

**Pourquoi / Why :** les articles qui avaient déjà un stock étaient proposés, puis refusés à l'enregistrement (contrainte OneToOne). Sans `Referer`, tous les produits étaient proposés.
/ Products that already had a stock were offered, then refused on save. Without a `Referer`, every product was offered.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `Administration/admin/products.py` | `ProductAdmin.get_search_results` : filtre VT + sans stock, détection du champ par les paramètres GET |
| `Administration/admin/inventaire.py` | `StockAdmin.get_form` : plus de menu « ⋮ » (lien « Afficher l'objet Produit ») à côté du champ Produit |

---

## Comment tester (a la main) / Manual test

### Test 1 — scenario nominal
1. Aller sur `https://lespass.tibillet.localhost/admin/inventaire/stock/add/`.
2. Ouvrir la liste du champ « Produit ».
3. Vérifier : seuls des articles de vente apparaissent.
4. Vérifier : aucun article qui figure déjà dans la liste des stocks n'apparaît.
5. Vérifier : pas de bouton « ⋮ » à droite du champ « Produit ».

### Test 2 — autres autocomplétions de produits
1. Ouvrir un événement et la liste de ses produits : les billets sont toujours proposés.
2. Vérifier qu'aucun produit archivé n'est proposé.

### Verifs DB
```bash
docker exec -it lespass_django poetry run python manage.py tenant_command shell --schema=lespass
>>> from BaseBillet.models import Product
>>> Product.objects.filter(methode_caisse="VT", stock_inventaire__isnull=True, archive=False).count()
```
Ce nombre doit égaler le nombre de produits proposés (toutes pages confondues).
