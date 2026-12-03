# Scan : numéro du billet dans la liste / Scan: ticket number in the list

**Date :** 2026-12-03
**Migration :** Non

## Resume / Summary

**Quoi / What :** La liste (`POST /scan/list_tickets/`) et la recherche
(`POST /scan/search_ticket/`) de l'API Scan renvoient `number` : les 8 premiers caractères
de l'UUID du billet, en majuscules (`Ticket.numero_uuid`). L'application Scan l'affiche
sur chaque billet de la liste (« N° A1B2C3D4 »).
/ The Scan list and search return the ticket number, shown on each card by the Scan app.

**Pourquoi / Why :** Identifier un billet dans la liste avec le numéro imprimé sur le
billet PDF. / Match a list entry with the number printed on the PDF ticket.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/views_scan.py` | Clé `number` dans `list_tickets` et `search_ticket` |
| `tests/pytest/test_scan_numero_du_billet.py` | Tests de la liste et de la recherche |
| Dépôt `Scan` : `js/list.js`, `css/style.css` | Affichage « N° … » sur chaque billet |

---

## Comment tester (a la main) / Manual test

### Test 1 — numéro dans la liste
1. Application Scan : ouvrir la liste des billets d'un événement.
2. Attendu : sous le nom, « N° A1B2C3D4 ».
3. Ouvrir le PDF du même billet : son numéro commence par ces 8 caractères.

### Test 2 — recherche par numéro
1. Taper le numéro affiché dans la recherche de l'application.
2. Attendu : le billet est le seul résultat.
