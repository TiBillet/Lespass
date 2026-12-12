# Financement participatif : éteint là où il ne sert pas / Crowdfunding: turned off where unused

**Date :** 2026-12-12
**Migration :** Oui — `BaseBillet/migrations/0255_financement_participatif_inutilise.py`
(migration de données, `manage.py migrate_schemas` sur tous les lieux). Elle suit
`BaseBillet 0254_module_crowdfunding_eteint_par_defaut` (module éteint par défaut pour
les nouveaux lieux). `laboutik/migrations/0002_preparer_chaque_lieu.py` est aussi modifiée :
cela ne change que les lieux créés après le déploiement.

**Déploiement :** vider le cache juste après `migrate_schemas`. La Configuration est
un singleton django-solo mis en cache (`SOLO_CACHE`) ; la migration écrit en base sans
toucher ce cache. Sans vidage, un lieu voit encore le module allumé quelques minutes,
et un enregistrement complet de sa Configuration pendant ce délai (bascule d'un module,
retour Stripe) réécrirait l'ancienne valeur.

## Resume / Summary

**Quoi / What :**
- La catégorie « Financement participatif » n'est plus créée d'avance dans chaque lieu.
  Elle naît à la première contribution (`_get_or_create_crowdfunding_price`), ou quand la
  migration et le chargement du plan comptable trouvent des produits « crowdfunding » à y
  ranger.
- La migration 0255 traite les lieux **sans budget contributif** (aucun projet
  `crowds.Initiative`, aucun `crowds.GlobalFunding`) : le module « Financement
  participatif » est éteint, et la catégorie « Financement participatif » est supprimée
  si aucun produit n'y est rangé.
- L'écran « Catégorie » du panneau de caisse (clic long) ne propose jamais cette
  catégorie, et refuse un POST forgé avec son UUID.
/ The crowdfunding category is no longer created in advance. Venues without
contributive budget get the module turned off and the empty category deleted. The POS
panel never offers this category.

**Pourquoi / Why :** le module était allumé par défaut et la catégorie créée partout.
Les gérants la voyaient dans la caisse, alors qu'elle ne range que le produit technique
des contributions en ligne, jamais vendu en caisse.
/ The module was on by default and the category was everywhere, visible in the POS
although it only holds the online contributions product.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/migrations/0255_financement_participatif_inutilise.py` | Nouveau : éteint le module et supprime la catégorie vide des lieux sans budget contributif |
| `laboutik/migrations/0002_preparer_chaque_lieu.py` | La catégorie n'est créée que s'il y a des produits crowds à ranger |
| `laboutik/plan_comptable.py` | Même règle au chargement du plan comptable par défaut |
| `laboutik/serializers.py` | `categories_proposees_dans_le_panneau()` : toutes les catégories sauf « Financement participatif » ; sert aussi à valider le choix |
| `laboutik/views.py` | L'écran Catégorie du panneau utilise `categories_proposees_dans_le_panneau()` |
| `tests/pytest/test_financement_participatif_inutilise.py` | Nouveau : 3 tests de la migration 0255 (schéma dédié) |
| `tests/pytest/test_plan_comptable_unique.py` | 2 tests : sans produit crowds, ni le chargement ni la migration 0002 ne créent la catégorie |
| `tests/pytest/test_panneau_article_mode_gerant.py` | 1 test : la catégorie n'est ni listée ni acceptée par le panneau |

---

## Comment tester (a la main) / Manual test

### Test 1 — lieu sans budget contributif
1. Avant la migration, choisir un lieu sans aucun projet de financement participatif,
   module « Financement participatif » allumé.
2. Lancer `docker exec lespass_django poetry run python manage.py migrate_schemas`.
3. Le journal affiche, pour ce lieu, « module financement participatif éteint » et
   « catégorie « Financement participatif » vide supprimée ».
4. Dans l'admin du lieu, le module est éteint et la catégorie n'existe plus.

### Test 2 — lieu avec un projet
1. Un lieu qui a au moins un projet garde son module et sa catégorie après la migration.

### Test 3 — panneau de caisse
1. Ouvrir la caisse en mode gérant, clic long sur un article, écran « Catégorie ».
2. « Financement participatif » n'apparaît pas dans la liste, même dans un lieu qui a
   des contributions.

### Test 4 — première contribution dans un lieu neuf
1. Créer un lieu neuf : il n'a pas de catégorie « Financement participatif ».
2. Allumer le module, créer un projet, faire une contribution.
3. La catégorie est créée, reliée au compte 754000, et le produit « crowdfunding » y est
   rangé.

### Verifs DB / Playwright
- En dev, la migration a éteint le module et supprimé la catégorie vide dans 75 lieux
  sur 101.
- Pas de scénario Playwright.
