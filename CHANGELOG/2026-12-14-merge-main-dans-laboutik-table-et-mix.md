# Fusion de `main` dans `laboutik-table-et-mix` : corrections et migrations regroupées / Merging `main` into `laboutik-table-et-mix`: fixes and grouped migrations

**Date :** 2026-12-14
**Migration :** Oui — les migrations de la branche sont remplacées par deux nouvelles :
`laboutik/0010_imprimante_de_categorie_et_suppression_des_commandes` (avec reprise des
imprimantes) puis `BaseBillet/0258_table_de_la_vente_et_part_des_articles`. Elles passent
après les dernières migrations de `main` (laboutik `0009`, BaseBillet `0257`).
Commande : `poetry run python manage.py migrate_schemas`. Une base de dev qui avait les
anciennes migrations doit être recalée (voir plus bas).

## Resume / Summary
**Quoi / What :** relecture de la fusion de `main` (110 commits) dans la branche. Trois
erreurs de résolution corrigées, deux conflits de sens entre `main` et la branche réglés,
et les migrations de la branche regénérées après celles de `main`.
/ Review of the `main` merge. Three conflict-resolution errors fixed, two semantic
conflicts between `main` and the branch settled, branch migrations regenerated on top of
`main`'s.

**Pourquoi / Why :** `test_cloture_caisse.py` ne se chargeait plus (erreur d'indentation),
le graphe des migrations avait deux têtes dans `BaseBillet`, et deux tests de `main`
échouaient contre le code de la branche.
/ A test file no longer loaded, the migration graph had two heads, and two `main` tests
failed against the branch code.

**Migrations / Migrations :** les anciennes migrations de la branche sont supprimées :
BaseBillet `0230_remove_categorieproduct_printer`, `0231_vente_table`,
`0232_part_des_articles` ; laboutik `0003_imprimante_de_categorie`,
`0004_commande_en_pause`, `0005_suppression_des_commandes`. Elles sont remplacées par :
- `laboutik 0010` : crée `ImprimanteDeCategorie`, **recopie** `CategorieProduct.printer`
  vers une ligne par point de vente qui propose la catégorie (un de ses produits est
  dans la catégorie : `PointDeVente.categories` n'existe plus depuis laboutik `0004`), puis supprime
  `CommandeSauvegarde` et `ArticleCommandeSauvegarde` ;
- `BaseBillet 0258` (après `laboutik 0010`) : retire `CategorieProduct.printer`, ajoute
  `Vente.table`, crée `PartDesArticles`.
La reprise des commandes (point de vente d'une commande) et le choix « En pause » ne sont
pas repris : les commandes sont supprimées.
/ The printer copy is kept; the order-related steps are dropped since orders are deleted.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `tests/pytest/test_cloture_caisse.py` | Méthode remise dans la classe ; plus de `CommandeSauvegarde` ; un seul appel au broker attendu (une J ne demande plus d'e-mail) |
| `api_v2/views.py` | Les deux lignes d'import de `BaseBillet.models` gardées par la résolution n'en font plus qu'une |
| `laboutik/views.py` | Commentaires anglais du paiement réalignés sur le français ; `_total_de_l_addition_lu` passe par `_calculer_total_panier_centimes` (garde « prix × quantité » de `main`) |
| `tests/pytest/test_ecran_succes_solde_total.py` | « Pas de TiBillet » vérifié dans le cadre de la carte seulement : le libellé « carte TiBillet » du paiement mixte est voulu |
| `tests/pytest/test_plan_comptable_unique.py` | Commentaire : `printer` est retiré par BaseBillet 0258 |
| `laboutik/migrations/0010_imprimante_de_categorie_et_suppression_des_commandes.py` | Nouvelle migration (schéma + reprise des imprimantes) |
| `BaseBillet/migrations/0258_table_de_la_vente_et_part_des_articles.py` | Nouvelle migration |
| `laboutik/models.py` | Import de `CategorieProduct` rétabli (le module ne se chargeait plus) |
| `laboutik/validation_des_lignes.py` | Stock suivi lu avec `stock_suivi_du_produit_ou_none`, filtre `afficher_en_caisse` (règles de `main`) |
| `laboutik/templates/...` (7 gabarits) | Plus de `tag_id_cm` / `card.tag_id` : le responsable de caisse est en session |
| `laboutik/templates/laboutik/views/common_user_interface.html` | `longpress.js` rechargé : il sert à l'appui long sur « moins » (`addition.js`) |
| `laboutik/templates/laboutik/views/restaurant_interface.html` | Plus d'appui long sur les tuiles : plus rien ne l'écoutait, et `longpress.js` avalait le clic (un appui de 600 ms n'ajoutait rien) |
| `Administration/admin/dashboard.py` | Clé `laboutik.carteprimaire` retirée. `laboutik.pointdevente` reste dans « Gérer », comme sur `main` |
| `tests/pytest/test_admin_commande_restaurant_visible.py` | Supprimé : `CommandeSauvegarde` et son admin n'existent plus |
| `tests/pytest/test_caisse_une_ligne_par_article.py` | Tests des commandes portés vers `ajouter_a_la_table` ; nouveau test : ajouter un tarif au poids ou un prix libre à une addition ouverte est refusé |
| `tests/pytest/test_panneau_article_mode_gerant.py` | Nouveau test : l'écran restaurant n'a pas d'`initLongPress(` sur les tuiles |
| `tests/pytest/test_caracterisation_caisse.py`, `test_vente_en_points.py`, `tests/e2e/test_caisse_ventes_en_pause.py` | Paramètre `tag_id_cm` retiré des envois |
| `tests/pytest/test_caisse_responsable_ouverture.py` | Le terminal de test demande le français : le message « carte primaire sans responsable » a maintenant une traduction anglaise |
| `laboutik/views.py`, `laboutik/templates/cotton/tables_definition.html` | Commentaires : plus de « carte primaire » ni `card.tag_id` |

---

## Comment tester (a la main) / Manual test

### Test 1 — base neuve
1. Créer un lieu neuf (ou une base vide) puis `poetry run python manage.py migrate_schemas`.
2. Vérifier que `laboutik 0010` passe avant `BaseBillet 0258` dans la sortie.
3. `poetry run python manage.py makemigrations --check --dry-run` → « No changes detected ».

### Test 2 — reprise des imprimantes depuis une base de `main`
1. Sur une copie de base de `main`, régler une imprimante sur une catégorie
   (`CategorieProduct.printer`) proposée par un point de vente.
2. Passer sur la branche et lancer `migrate_schemas`.
3. Dans l'admin LaBoutik, le point de vente a une « Imprimante de préparation » pour
   cette catégorie, avec la même imprimante.

### Recaler une base de dev qui avait les anciennes migrations
Les tables sont déjà dans l'état final : on retire les anciens noms de
`django_migrations` dans chaque schéma, puis on marque les nouveaux comme appliqués.
```python
# poetry run python manage.py shell
from django.db import connection
anciennes = [
    ("BaseBillet", "0230_remove_categorieproduct_printer"), ("BaseBillet", "0231_vente_table"),
    ("BaseBillet", "0232_part_des_articles"),
    ("laboutik", "0003_imprimante_de_categorie"), ("laboutik", "0004_commande_en_pause"),
    ("laboutik", "0005_suppression_des_commandes"),
    # Noms de la premiere fusion, avant de passer apres les migrations de main.
    # / Names from the first merge, before moving after main's migrations.
    ("BaseBillet", "0239_table_de_la_vente_et_part_des_articles"),
    ("BaseBillet", "0258_merge_20261214_1224"),
    ("laboutik", "0003_imprimante_de_categorie_et_suppression_des_commandes"),
    ("laboutik", "0010_merge_20261214_1200"),
]
with connection.cursor() as c:
    c.execute("select table_schema from information_schema.tables where table_name='django_migrations'")
    for (schema,) in c.fetchall():
        for app, nom in anciennes:
            c.execute(f'delete from "{schema}".django_migrations where app=%s and name=%s', [app, nom])
```
Puis : `poetry run python manage.py migrate_schemas --fake`.

### Verifs automatiques
- `poetry run pytest tests/pytest/ booking/tests/ -q`
- `poetry run pytest tests/pytest/test_garde_aucun_amount_fois_qty.py tests/pytest/test_ecran_succes_solde_total.py tests/pytest/test_cloture_caisse.py -q`
