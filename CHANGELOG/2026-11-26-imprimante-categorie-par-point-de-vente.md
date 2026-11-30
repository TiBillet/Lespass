# Imprimante de préparation par catégorie ET par point de vente / Preparation printer per category AND point of sale

**Date :** 2026-11-26
**Migration :** Oui — `laboutik/0003_imprimante_de_categorie` (nouveau modèle, champ, reprise des données) puis
`BaseBillet/0230_remove_categorieproduct_printer`. Commande : `poetry run python manage.py migrate_schemas`

## Resume / Summary
**Quoi / What :** En mode restaurant, l'imprimante qui reçoit les tickets de préparation dépend maintenant de la
catégorie **et** du point de vente (nouveau modèle `laboutik.ImprimanteDeCategorie`). Le champ
`CategorieProduct.printer` disparaît. La fiche admin d'une catégorie propose un tableau « Imprimantes de
préparation (mode restaurant) » : une ligne par point de vente. Chaque `CommandeSauvegarde` note le point de vente
qui l'a saisie (`point_de_vente`), qui choisit ses imprimantes. / In restaurant mode, the preparation printer now
depends on the category AND the point of sale (`ImprimanteDeCategorie`). `CategorieProduct.printer` is removed.
The category admin page gets an inline, one row per point of sale. Each saved order records its point of sale.

**Pourquoi / Why :** Deux points de vente ne pouvaient pas envoyer la même catégorie sur des imprimantes
différentes (ex : cuisine de la salle, cuisine de la terrasse). Et le champ n'était pas visible dans l'admin.
/ Two points of sale could not send the same category to different printers, and the field was not in the admin.

**Règle :** pas de ligne pour (catégorie, point de vente) = les articles ne partent pas en préparation depuis ce
point de vente. / No row = no preparation from that point of sale.

**Reprise des données :** chaque catégorie qui avait une imprimante la garde, pour chaque point de vente qui
propose la catégorie (dans ses catégories, ou via un de ses produits). Les commandes existantes prennent le point
de vente de leur vente. / Existing printers are copied to every point of sale offering the category.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/models.py` | Nouveau modèle `ImprimanteDeCategorie` (unicité catégorie + point de vente). `CommandeSauvegarde.point_de_vente` |
| `BaseBillet/models.py` | Retrait de `CategorieProduct.printer` |
| `laboutik/migrations/0003_imprimante_de_categorie.py` | Création + reprise des données |
| `BaseBillet/migrations/0230_remove_categorieproduct_printer.py` | Retrait du champ (après la reprise) |
| `laboutik/services_table.py` | `_imprimante_de_preparation_prevue` (sous-requête `Exists`), `imprimante_de_la_categorie`, `produit_demande_une_preparation(produit, point_de_vente)`. La commande note son point de vente. `noms_des_imprimantes_desactivees` en une requête |
| `laboutik/printing/tasks.py` | `imprimer_commande` lit les imprimantes du point de vente de la commande |
| `laboutik/views.py` | `_refus_si_des_articles_restent_a_envoyer` reçoit le point de vente de la caisse |
| `Administration/admin/products.py` | `ImprimanteDeCategorieInline` sur `CategorieProductAdmin`, listes avec recherche dans le navigateur (`UnfoldAdminSelect2Widget`, sans appel serveur) |
| `Administration/admin/laboutik.py` | `CommandeSauvegardeAdmin` affiche le point de vente |
| `tests/pytest/test_resto_addition_table.py` | `_brancher_la_cuisine` adapté + 4 tests (point de vente de la commande, deux PV / deux imprimantes, PV sans imprimante, imprimante désactivée d'un autre PV) |
| `tests/pytest/test_admin_imprimante_de_categorie.py` | Nouveau : inline affiché, listes Select2 avec toutes les options dans la page, enregistrement, doublon refusé |
| `tests/pytest/test_plan_comptable_unique.py` | `_lancer_la_fonction_de_migration` retire de l'état historique les champs supprimés par des migrations plus récentes (sinon `printer_id does not exist`) |

---

## Comment tester (a la main) / Manual test
### Test 1 — configuration dans l'admin
1. `migrate_schemas`, puis Admin → Catégories de produits → ouvrir une catégorie (ex : « Plats »).
2. En bas, tableau « Imprimantes de préparation (mode restaurant) » : ajouter « Salle → Imprimante A » et
   « Terrasse → Imprimante B ». Les deux listes ont une recherche : taper quelques lettres filtre les choix.
   Enregistrer.
3. Ajouter une 2e ligne « Salle → … » : l'enregistrement est refusé (une seule imprimante par point de vente).

### Test 2 — impression selon le point de vente
1. Caisse en mode restaurant sur « Salle », choisir une table, ajouter un plat, « Envoi prépa » :
   le ticket sort sur l'imprimante A (console Celery en mock).
2. Même table depuis « Terrasse » : le ticket sort sur l'imprimante B.
3. Admin → Commandes : la colonne « Point de vente » montre Salle puis Terrasse.

### Test 3 — point de vente sans imprimante
1. Supprimer la ligne « Terrasse ». Depuis la terrasse, ajouter un plat à une table.
2. L'article est ajouté sans préparation : pas de badge « à envoyer », l'encaissement n'est pas bloqué.

### Test 4 — reprise des données
Sur une base qui avait `CategorieProduct.printer` renseigné, après `migrate_schemas` :
```python
# poetry run python manage.py tenant_command shell --schema=<lieu>
from laboutik.models import ImprimanteDeCategorie
for ligne in ImprimanteDeCategorie.objects.select_related("categorie", "point_de_vente", "printer"):
    print(ligne)
```
Une ligne par point de vente qui propose la catégorie, avec l'ancienne imprimante.

### Verifs DB / Playwright
- `poetry run pytest tests/pytest/test_resto_addition_table.py tests/pytest/test_admin_imprimante_de_categorie.py`
- Pas de scénario Playwright : l'inline est un formset Django standard.
