# Tables définitives : admin, protection en caisse, onglets par catégorie / Permanent tables: admin, POS protection, category tabs

**Date :** 2026-12-06
**Migration :** Non

## Resume / Summary
**Quoi / What :**
- FR : Les tables définitives du restaurant se configurent dans l'admin (module Caisse → « Tables » et « Catégories de table », onglet « Configurer »). La caisse ne peut plus supprimer une table définitive : seules les tables temporaires créées en caisse gardent le bouton « Supprimer la table ». La grille de choix de table en caisse range les tables par catégorie, avec un onglet par catégorie (+ « Autres » pour les tables sans catégorie). Dans le module Caisse de l'admin, « POS products » et « POS categories » passent dans « Gérer » ; « Points of sale » et « Primary cards » dans « Configurer ».
- EN: Permanent tables are configured in the admin. The POS can no longer delete a permanent table. The POS table picker groups tables by category with tabs. POS products/categories moved to "Manage", points of sale/primary cards to "Configure".

**Pourquoi / Why :**
- FR : L'admin des tables existait mais n'était accessible depuis aucun menu, et un serveur pouvait archiver par erreur une table du plan de salle. Avec beaucoup de tables, une grille unique devient difficile à lire.
- EN: The table admin was unreachable, a waiter could archive a floor-plan table, and a single grid is hard to read with many tables.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `Administration/admin/laboutik.py` | `TableAdmin` : seulement les tables définitives, formulaire nom/catégorie/ordre/archive, `ephemere=False` forcé |
| `Administration/admin/dashboard.py` | Entrées « Tables » et « Catégories de table » dans le module Caisse ; rangement Gérer/Configurer ; descriptions |
| `laboutik/services_table.py` | Exception `TableDefinitive`, refus dans `supprimer_la_table` ; clé `ephemere` dans `resume_de_l_addition` |
| `laboutik/views.py` | `supprimer_table` : message 400 pour une table définitive ; `point_de_vente` construit `onglets_des_tables` |
| `laboutik/templates/laboutik/partial/_addition_de_table.html` | Bouton « Supprimer la table » seulement pour une table temporaire |
| `laboutik/templates/cotton/tables_definition.html` | Onglets par catégorie (pattern ARIA tabs) + un panneau par onglet + petit script de bascule |
| `laboutik/static/css/restaurant_interface.css` | Style des onglets ; `.tables-grid[hidden]` |
| `tests/pytest/test_resto_addition_table.py` | Tests de suppression : table temporaire ; 2 tests table définitive |
| `tests/pytest/test_resto_touches_et_tables.py` | 2 tests grille par catégorie |
| `tests/pytest/test_admin_tables_definitives.py` | Nouveau : liste admin, création, rangement Gérer/Configurer |

---

## Comment tester (a la main) / Manual test

### Test 1 — admin des tables
1. Admin → module Caisse → onglet « Configurer » : « Points de vente », « Cartes primaires », « Tables », « Catégories de table » y sont. « Produits de caisse » et « Catégories » sont sous « Gérer ».
2. Créer deux catégories « Salle » et « Terrasse », puis des tables dans chacune.
3. Une table créée en caisse via « Nouvelle table » n'apparaît PAS dans la liste admin.

### Test 2 — grille des tables en caisse
1. Ouvrir un point de vente qui accepte les commandes, sans table choisie.
2. Une barre d'onglets « Salle », « Terrasse » (+ « Autres » s'il y a des tables sans catégorie). Le premier onglet est actif.
3. Toucher « Terrasse » : seules ses tables s'affichent. Flèches gauche/droite au clavier : passent d'un onglet à l'autre.
4. Avec une seule catégorie (ou aucune) : pas de barre d'onglets, la grille seule.

### Test 3 — suppression en caisse
1. Choisir une table définitive vide : pas de bouton « Supprimer la table ».
2. Créer « Test temp » via « Nouvelle table » : le bouton est présent, la suppression fonctionne.
3. POST forcé sur `/laboutik/commande/supprimer_table/` avec l'uuid d'une table définitive → 400 « Cette table est définitive… », la table n'est pas archivée.

### Verifs automatiques
```
poetry run pytest tests/pytest/test_resto_addition_table.py tests/pytest/test_resto_touches_et_tables.py tests/pytest/test_admin_tables_definitives.py -q
```
