# Imprimante de préparation par catégorie et par point de vente, heure des tickets au fuseau du lieu / Preparation printer per category and point of sale, ticket times in the venue's time zone

**Date :** 2026-12-16
**Migration :** Oui — laboutik 0010 et BaseBillet (numéro à régénérer : la 0258 de la PR entre en conflit avec la 0258 de main ; le mainteneur supprime et relance makemigrations). La migration laboutik 0010 crée `ImprimanteDeCategorie` et recopie les imprimantes existantes ; la migration BaseBillet retire `CategorieProduct.printer`. Commande : `poetry run python manage.py migrate_schemas`.
**Documentation :** https://doc.tibillet.coop/docs/imprimer-un-ticket

## Resume / Summary

**Quoi / What :** en mode restaurant, l'imprimante qui reçoit les tickets de préparation dépend de la catégorie **et** du point de vente (nouveau modèle `laboutik.ImprimanteDeCategorie`, unique par catégorie et point de vente). Le champ `CategorieProduct.printer` n'existe plus. La fiche d'une catégorie, dans l'admin, a un tableau « Imprimantes de préparation (mode restaurant) » : une ligne par point de vente, avec une recherche dans les listes. Le ticket de préparation d'un envoi est imprimé sur l'imprimante du point de vente qui a saisi les articles. Le ticket cuisine, le billet imprimé et le reçu de remboursement de carte affichent l'heure dans `Configuration.fuseau_horaire`.
/ In restaurant mode, the preparation printer depends on the category AND the point of sale (`ImprimanteDeCategorie`). `CategorieProduct.printer` is gone. The category admin page gets an inline, one row per point of sale. Kitchen tickets, printed entry tickets and card refund receipts use the venue's time zone.

**Règle / Rule :** pas de ligne pour (catégorie, point de vente) : les articles de cette catégorie ne partent pas en préparation depuis ce point de vente. Ils n'attendent jamais d'être envoyés et ne bloquent pas l'encaissement.
/ No row means no preparation from that point of sale.

**Reprise des données / Data copy :** chaque catégorie qui avait une imprimante la garde, pour chaque point de vente qui la propose (un de ses produits est dans la catégorie, car `PointDeVente.categories` n'existe plus).
/ Existing printers are copied to every point of sale that offers the category through one of its products.

**Pourquoi / Why :** deux points de vente ne pouvaient pas envoyer la même catégorie sur des imprimantes différentes (cuisine de la salle, cuisine de la terrasse), et l'ancien champ n'était pas visible dans l'admin. Côté heure, les trois formats de ticket appelaient `timezone.localtime()` sans fuseau, donc en UTC dans le worker Celery : 1 h de moins à Paris en hiver, 2 h en été.
/ Two points of sale could not send one category to different printers, and the field was not in the admin. The ticket formats used UTC in the Celery worker.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/models.py` | Nouveau modèle `ImprimanteDeCategorie` (unicité catégorie et point de vente) |
| `BaseBillet/models.py` | Retrait de `CategorieProduct.printer` |
| `laboutik/migrations/0010_imprimante_de_categorie_et_suppression_des_commandes.py`, `BaseBillet/migrations/0258_table_de_la_vente_et_part_des_articles.py` | Création, reprise des imprimantes, retrait du champ (numéro BaseBillet à régénérer) |
| `laboutik/services_table.py` | `imprimante_de_la_categorie`, `produit_demande_une_preparation(produit, point_de_vente)`, `noms_des_imprimantes_desactivees` en une requête |
| `laboutik/printing/tasks.py`, `laboutik/printing/formatters.py` | Imprimantes du point de vente de l'envoi ; heure dans le fuseau du lieu pour le ticket de préparation, le billet et le reçu de remboursement |
| `Administration/admin/products.py` | `ImprimanteDeCategorieInline` sur `CategorieProductAdmin`, listes avec recherche dans le navigateur (`UnfoldAdminSelect2Widget`) |
| `tests/pytest/test_admin_imprimante_de_categorie.py`, `tests/pytest/test_formatters_fuseau_du_lieu.py` | Tests de l'inline et du fuseau |
| `tests/pytest/test_resto_addition_table.py`, `tests/pytest/test_plan_comptable_unique.py` | Deux points de vente et deux imprimantes ; la migration de test retire de l'état historique les champs supprimés plus tard |

### Captures / Screenshots
À faire : capture de la fiche d'une catégorie avec le tableau « Imprimantes de préparation (mode restaurant) ».

### Documentation

La page « Imprimer un ticket » ne parle pas de l'imprimante de préparation d'une catégorie : elle est à compléter par une section qui explique le tableau « Imprimantes de préparation (mode restaurant) » de la fiche catégorie, une ligne par point de vente.
/ The "Print a ticket" page does not mention the per-category preparation printer yet.

Reste à écrire : la règle « pas de ligne, pas de préparation depuis ce point de vente ».

---

## Comment tester (a la main) / Manual test

### Test 1 — configuration dans l'admin
1. `migrate_schemas`, puis Admin, Catégories de produits, ouvrir une catégorie (« Plats »).
2. En bas, tableau « Imprimantes de préparation (mode restaurant) » : ajouter « Salle → Imprimante A » et « Terrasse → Imprimante B ». Les deux listes ont une recherche : taper quelques lettres filtre les choix. Enregistrer.
3. Ajouter une 2e ligne « Salle → … » : l'enregistrement est refusé (une seule imprimante par point de vente).

### Test 2 — impression selon le point de vente
1. Caisse en mode restaurant sur « Salle », choisir une table, ajouter un plat avec « Ajouter et envoyer » : le ticket sort sur l'imprimante A (console Celery en mock).
2. Même table depuis « Terrasse » : le ticket sort sur l'imprimante B.

### Test 3 — point de vente sans imprimante
1. Supprimer la ligne « Terrasse ». Depuis la terrasse, ajouter un plat à une table.
2. L'article est ajouté sans préparation (« sans préparation » dans « Déjà commandé »), aucun ticket, et l'encaissement n'est pas bloqué.

### Test 4 — reprise des données
Sur une base qui avait `CategorieProduct.printer` renseigné, après `migrate_schemas` :
```python
# poetry run python manage.py tenant_command shell --schema=<lieu>
from laboutik.models import ImprimanteDeCategorie
for ligne in ImprimanteDeCategorie.objects.select_related("categorie", "point_de_vente", "printer"):
    print(ligne)
```
Une ligne par point de vente qui propose la catégorie, avec l'ancienne imprimante.

### Test 5 — heure des tickets
1. Redémarrer le worker Celery : il ne recharge pas le code seul.
2. Mode restaurant, table, ajouter un article avec « Ajouter et envoyer ».
3. Dans les logs Celery, l'heure du ticket Mock est l'heure de Paris.

### Verifs DB / Playwright
- `poetry run pytest tests/pytest/test_admin_imprimante_de_categorie.py tests/pytest/test_formatters_fuseau_du_lieu.py tests/pytest/test_resto_addition_table.py -q`
- Pas de scénario Playwright : l'inline est un formset Django standard.
