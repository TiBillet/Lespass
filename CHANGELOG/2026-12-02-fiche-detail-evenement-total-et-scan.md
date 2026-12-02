# Fiche de détail d'un événement : total des billets et boutons de scan / Event detail page: ticket total and scan buttons

**Date :** 2026-12-02
**Migration :** Non

## Resume / Summary
**Quoi / What :**
- La fiche de détail admin d'un événement (`/event/<pk>/admin_show_event_detail/`) affiche une nouvelle carte « Total des billets valides » : la somme payée pour les billets scannés et non scannés.
- Le tableau des billets gagne une colonne « Scan » avec les boutons « SCAN 1 » et « SCAN N », comme la liste des billets (`/admin/BaseBillet/ticket/`).
/ The admin event detail page shows a "valid tickets total" card and a "Scan" column with the "SCAN 1" / "SCAN N" buttons of the ticket list.

**Pourquoi / Why :** suivre la recette et scanner à l'entrée sans quitter la fiche de l'événement. / Follow revenue and scan at the door without leaving the event page.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/views.py` | `admin_show_event_detail` : calcul de `total_amount_of_valid_tickets` ; `_build_tickets_table` : colonne « Scan » ; nouvelle fonction `_build_scan_buttons_cell` |
| `Administration/templates/admin/reservation/event_detail.html` | Carte « Total des billets valides » |
| `tests/pytest/test_admin_fiche_detail_evenement.py` | 4 tests : total (billet annulé exclu), SCAN 1, SCAN N, pas de bouton sur un billet scanné |

Nouvelles chaînes traduisibles : « Total des billets valides », « Scan ». Le workflow i18n est à lancer.

---

## Comment tester (a la main) / Manual test

### Test 1 — total
1. Ouvrir la fiche d'un événement avec des billets payés (bouton « Voir » dans la liste des événements).
2. Attendu : la carte « Total des billets valides » vaut la somme de la colonne « Montant » des billets scannés et non scannés.
3. Un billet annulé ou en attente ne compte pas. Un billet offert compte 0 €.

### Test 2 — scan
1. Sur la fiche, filtre « Statut du billet » = non scanné (filtre par défaut).
2. Cliquer « SCAN 1 » sur une ligne : retour à la fiche, le billet n'apparaît plus (il est scanné), le compteur « Billets scannés » augmente de 1.
3. Sur une réservation de plusieurs billets, cliquer « SCAN N » : tous ses billets passent en scanné.
4. Filtre « Scanné » : les lignes n'ont pas de bouton (« — »).

### Verifs automatiques
- `docker exec lespass_django poetry run pytest tests/pytest/test_admin_fiche_detail_evenement.py -q`
