# Activer les tables d'un point de vente depuis l'admin / Enable tables for a point of sale from the admin

**Date :** 2026-12-22
**Migration :** Non
**Documentation :** Aucune page mise à jour : réglage provisoire, le type « Restaurant » doit le remplacer

## Resume / Summary
**Quoi / What :** la case « Service direct » revient dans la fiche d'un point de vente, à côté de « Accepte les commandes ». Pour afficher la grille des tables en caisse : décocher « Service direct » et cocher « Accepte les commandes ». / The "Direct service" checkbox is back in the point of sale form. To show the table grid: untick it and tick "Accepts orders".

**Pourquoi / Why :** « Service direct » est coché par défaut et cache les tables. La case n'était plus dans le formulaire : impossible d'activer les tables depuis l'admin. / "Direct service" is on by default and hides the tables, and could not be changed from the admin.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `Administration/admin/laboutik.py` | `service_direct` dans la section « Options » de `PointDeVenteAdmin` |
| `tests/pytest/test_admin_point_de_vente_type.py` | Test : décocher la case dans l'admin active le mode tables |

### Captures / Screenshots
![Les cases « Service direct » et « Accepte les commandes » de la fiche d'un point de vente](images/2026-12-22-point-de-vente-service-direct/01-options.jpg)

---

## Comment tester (a la main) / Manual test
### Test 1 — activer les tables
1. Admin, Caisse & Restaurant, Points de vente : ouvrir un point de vente où les deux cases sont cochées.
2. Décocher « Service direct », garder « Accepte les commandes » coché, enregistrer.
3. Ouvrir la caisse sur ce point de vente : la grille des tables s'affiche.

### Test 2 — revenir au service direct
1. Cocher « Service direct », enregistrer, rouvrir la caisse : plus de grille ni de bouton « Tables ».
