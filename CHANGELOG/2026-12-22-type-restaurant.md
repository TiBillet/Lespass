# Le type « Restaurant » active les tables / The "Restaurant" type turns tables on

**Date :** 2026-12-22
**Migration :** Oui — `laboutik/0012_type_restaurant` (`migrate_schemas`)
**Documentation :** https://doc.tibillet.coop/docs/creer-un-point-de-vente

## Resume / Summary
**Quoi / What :** un point de vente a maintenant trois types : Direct, Billetterie et Restaurant. Un point de vente Restaurant s'ouvre sur la grille des tables. Les cases « Service direct » et « Accepte les commandes » disparaissent de l'admin. / A point of sale now has three types: Direct, Ticketing and Restaurant. A Restaurant opens on the table grid. The "Direct service" and "Accepts orders" checkboxes are gone from the admin.

**Pourquoi / Why :** pour voir les tables, il fallait décocher une case et en cocher une autre. Avec les deux cases cochées, la caisse n'affichait pas les tables. Le type dit tout en un seul choix. / Showing tables needed one box off and another on. The type says it all in one choice.

### Ce que fait la migration / What the migration does
| Avant / Before | Après / After |
|---|---|
| Direct ou Adhésions, avec « Accepte les commandes » coché ou « Service direct » décoché | Restaurant |
| Avancé (valeur « V »), avec un de ces deux réglages | Restaurant (même valeur « V ») |
| Avancé (valeur « V »), sans ces réglages | Direct |
| Billetterie, Cashless, Tireuse | Inchangé |

Un point de vente Direct qui avait les deux cases cochées n'affichait pas les tables. Il s'ouvre maintenant sur la grille des tables.
/ A Direct point of sale with both boxes ticked did not show tables. It now opens on the table grid.

Les colonnes `service_direct` et `accepte_commandes` restent en base, mais ne sont plus lues. Elles sont à supprimer dans la version suivante : l'ancien code les lit encore pendant le déploiement.
/ Both columns stay in the database, unread. Drop them in the next release.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/models.py` | `AVANCE` devient `RESTAURANT` (valeur « V » gardée) |
| `laboutik/migrations/0012_type_restaurant.py` | Donne le type Restaurant aux points de vente en mode commande |
| `laboutik/views.py` | La caisse lit le type au lieu des deux cases |
| `laboutik/serializers.py`, `article_panel_point_de_vente_nouveau.html` | Restaurant proposé à la création d'un point de vente depuis la caisse |
| `common_user_interface.html`, `cotton/header.html` | Grille et boutons « Tables » selon `pv.est_un_restaurant` |
| `Administration/admin/laboutik.py` | Type Restaurant avec sa description, deux cases retirées |
| `create_test_pos_data.py` | Le « Restaurant » de la démo a le type Restaurant |

### Captures / Screenshots
![Les trois types de caisse dans la fiche d'un point de vente](images/2026-12-22-type-restaurant/01-types-de-caisse.jpg)

![La caisse d'un point de vente Restaurant s'ouvre sur la grille des tables](images/2026-12-22-type-restaurant/02-caisse-tables.jpg)

### Documentation

La page explique le nouveau type de caisse « Restaurant ». La ligne « Accepte les commandes » est retirée.
/ The page explains the new "Restaurant" type. The "Accepts orders" line is gone.

Page modifiée et publiée le 2026-12-22 : https://doc.tibillet.coop/docs/creer-un-point-de-vente

Trois captures refaites : la liste des points de vente, le formulaire et les options.

---

## Comment tester (a la main) / Manual test
### Test 1 — créer un restaurant dans l'admin
1. Admin, Caisse & Restaurant, Points de vente : ouvrir un point de vente Direct.
2. Choisir « Restaurant », enregistrer.
3. Ouvrir la caisse sur ce point de vente : la grille des tables s'affiche, avec le bouton « Tables » en haut.
4. Remettre « Direct », rouvrir la caisse : ni grille, ni bouton « Tables ».

### Test 2 — créer un restaurant depuis la caisse
1. Mode gérant, panneau d'un article, Points de vente, « Nouveau point de vente ».
2. Choisir « Restaurant », créer, ouvrir le point de vente : la grille des tables s'affiche.

### Test 3 — après la migration
1. Un point de vente qui avait « Accepte les commandes » coché a le type Restaurant.
2. Les autres points de vente gardent leur type.
