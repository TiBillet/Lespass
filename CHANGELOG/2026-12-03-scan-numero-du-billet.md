# Scan : numéro du billet et statut fiable dans la liste / Scan: ticket number and reliable status in the list

**Date :** 2026-12-03
**Migration :** Non

## Resume / Summary

**Quoi / What :** La liste (`POST /scan/list_tickets/`) et la recherche
(`POST /scan/search_ticket/`) de l'API Scan renvoient `number` : les 8 premiers caractères
de l'UUID du billet, en majuscules (`Ticket.numero_uuid`). L'application Scan l'affiche
sur chaque billet de la liste (« N° A1B2C3D4 »).
Elles renvoient aussi `is_scanned` (vrai seulement pour `Ticket.SCANNED`). L'application
lit ce booléen au lieu de deviner le statut dans le libellé traduit.
/ The Scan list and search return the ticket number and an `is_scanned` boolean.

**Pourquoi / Why :** Identifier un billet dans la liste avec le numéro imprimé sur le
billet PDF. Pour un lieu en français, la liste affichait « Déjà scanné » pour tous les
billets valides : l'application lisait mal « Valide et non scanné ».
/ Match the PDF number; French venues saw every valid ticket as already scanned.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/views_scan.py` | Clés `number` et `is_scanned` dans `list_tickets` et `search_ticket` |
| `tests/pytest/test_scan_numero_du_billet.py` | Tests du numéro |
| `tests/pytest/test_scan_liste_billet_scanne.py` | Tests de `is_scanned` |
| Dépôt `Scan` : `js/list.js`, `css/style.css` | Affichage « N° … » ; statut lu dans `is_scanned` |

---

## Comment tester (a la main) / Manual test

### Test 1 — numéro dans la liste
1. Application Scan : ouvrir la liste des billets d'un événement.
2. Attendu : sous le nom, « N° A1B2C3D4 ».
3. Ouvrir le PDF du même billet : son numéro commence par ces 8 caractères.

### Test 2 — recherche par numéro
1. Taper le numéro affiché dans la recherche de l'application.
2. Attendu : le billet est le seul résultat.

### Test 3 — statut dans la liste (lieu en français)
1. Lieu en français, un événement avec un billet scanné et un billet pas encore scanné.
2. Application Scan : ouvrir la liste.
3. Attendu : « Déjà scanné » pour le premier, « Non scanné » et le bouton « Valider »
   pour le second.
