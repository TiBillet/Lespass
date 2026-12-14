# Tableau de bord : boîte FED réservée aux lieux V2 avec caisse ou monnaie locale / Dashboard: FED box for V2 venues with POS or local currency only

**Date :** 2026-12-14
**Migration :** Non

## Resume / Summary
**Quoi / What :** la boîte « Monnaie fédérée (FED) » du tableau de bord ne s'affiche plus que si le module fédération est allumé, que le lieu est sur le moteur V2 (pas legacy), et que le module caisse OU le module monnaie locale est allumé. Un lieu legacy (V1) n'a plus la boîte, et l'ancien Fedow n'est plus appelé pour lui.
/ The FED box now needs the federation module, a V2 venue, and the POS or local currency module. Legacy (V1) venues no longer get it, and the old Fedow is not called for them.

**Pourquoi / Why :** en production (La Filature, lieu V1, 2026-12-14), la boîte affichait « Solde indisponible pour le moment : Fedow ne l'a pas donné ». Fedow répondait 403 sur `GET wallet/<uuid>/` : quand un serveur LaBoutik V1 a fait la poignée de main, Fedow exige une signature faite avec la clé RSA de la caisse (`HasKeyAndPlaceSignature`), que Lespass n'a pas. L'ancien Fedow ne sera plus modifié. La boîte suit maintenant les modules de la caisse V2 et des monnaies.
/ For V1 venues Fedow answers 403 (till signature required). The old Fedow will not change; the box now follows the V2 POS and currency modules.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `Administration/admin/tableau_de_bord.py` | `_monnaie_federee_du_lieu()` : None pour un lieu legacy, ou sans caisse ni monnaie locale ; docstrings |
| `Administration/templates/admin/partials/dashboard_chiffres.html` | Commentaires de la boîte FED mis à jour (aucun changement d'affichage) |
| `tests/pytest/test_admin_tableau_de_bord_chiffres.py` | `_modules()` reçoit `caisse` ; le test legacy dit désormais « pas de boîte FED » ; 2 tests (caisse et monnaie éteintes ; caisse seule ou monnaie seule suffit) |

---

## Comment tester (a la main) / Manual test

### Test 1 — lieu legacy (V1)
1. Ouvrir l'admin d'un lieu legacy avec le module fédération allumé (en prod : La Filature).
2. Attendu : pas de boîte « Monnaie fédérée (FED) » sur l'accueil.
3. Dans les logs : plus de ligne `Tableau de bord : solde FED du lieu illisible chez Fedow : … 403` pour ce lieu.

### Test 2 — lieu V2
1. Lieu V2, fédération allumée, caisse allumée, monnaie locale éteinte : la boîte s'affiche.
2. Caisse éteinte, monnaie locale allumée : la boîte s'affiche.
3. Caisse et monnaie locale éteintes : pas de boîte.
