# Code promo dans l'admin et l'export des billets, export des ventes sans erreur 400 / Promo code in ticket admin and export, sales export without 400

**Date :** 2026-12-07
**Migration :** Non

## Resume / Summary

**Quoi / What :**
- L'export des billets a deux nouvelles colonnes, `price_paid` (prix payé après remise) et
  `promotional_code` (code promo utilisé). La colonne `payment_method` est remplie pour les
  billets vendus en ligne : elle est lue sur la ligne de vente.
- L'admin des billets affiche une colonne et un champ « Code promo ». L'admin des
  réservations affiche une colonne et un champ « Codes promo ».
- « Tout sélectionner » puis l'action « Exporter » (ventes, billets, réservations de
  ressources) part des filtres de la liste, et non plus d'une liste d'identifiants.
- L'export des ventes précharge la ligne d'origine des avoirs (une requête par avoir en moins).

/ Ticket export gets `price_paid` and `promotional_code` columns, and a filled
`payment_method` for online tickets. Ticket and booking admins show the promo code.
"Select all" + "Export" now uses the list filters instead of a list of ids. The sales
export prefetches the credit notes' original line.

**Pourquoi / Why :** issue #493. Pour compter les repas payés et offerts, un lieu a dû
reprendre 35 lignes à la main : l'export des billets n'avait ni le code promo ni le prix
payé. L'export de toutes les ventes renvoyait « Bad Request (400) » : django-import-export
écrit un champ caché par objet sélectionné, et Django refuse un formulaire de plus de
1 000 champs (`DATA_UPLOAD_MAX_NUMBER_FIELDS`).
/ A venue had to count paid vs offered meals by hand; exporting all sales returned a 400
(one hidden field per selected object, over Django's 1,000-field limit).

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/models.py` | `Ticket.ligne_de_vente()`, `code_promo()`, `moyen_de_paiement()` ; `Reservation.noms_des_codes_promo()` |
| `Administration/importers/ticket_exporter.py` | Colonnes `price_paid`, `promotional_code` ; `payment_method` lu sur la ligne si besoin |
| `Administration/admin_tenant.py` | `TicketAdmin` : colonne, champ et préchargement des lignes de vente ; `ReservationAdmin` : colonne et champ ; `credit_note_for` dans `_articles_des_ventes_pour_l_export` ; mixin sur `VenteAdmin` et `TicketAdmin` |
| `Administration/admin/mixins.py` | Nouveau `ExportToutSelectionnerParLesFiltresMixin` |
| `Administration/admin/resources.py` | Mixin sur `BookingAdmin` |
| `tests/pytest/test_export_billets_code_promo.py` | Nouveaux tests |

---

## Comment tester (a la main) / Manual test

### Test 1 — export des billets avec un code promo
1. Créer un code promo -100 % sur un produit billet.
2. Réserver en ligne un billet avec le code, et un billet plein tarif.
3. Admin > Billets > Exporter (CSV ou XLSX).
4. Billet avec code : `price_paid` = 0, `promotional_code` = nom du code, `payment_method` = offert.
5. Billet plein tarif : `price_paid` = prix du tarif, `promotional_code` vide, `payment_method` = moyen en ligne.

### Test 2 — code promo dans les admins
1. Admin > Billets : la colonne « Code promo » montre le code du billet offert, vide pour l'autre.
2. Ouvrir la fiche du billet : champ « Code promo » en lecture seule.
3. Admin > Réservations : la colonne « Codes promo » montre le code ; même chose sur la fiche.

### Test 3 — exporter toutes les ventes
1. Admin > Ventes, filtrer (ex. nature = Vente).
2. Cocher la case d'en-tête, puis « Sélectionner les N ventes ».
3. Action « Exporter » : on arrive sur la page d'export, les filtres sont dans l'adresse.
4. Choisir le format, exporter : le fichier contient les articles des ventes filtrées, sans erreur 400.
5. Même essai sur Billets et sur Réservations de ressources.

### Test 4 — sélection à la main
1. Cocher 3 ventes à la main, action « Exporter » : le formulaire habituel, le fichier ne contient que ces 3 ventes.

### Verifs DB / Playwright
- Tests automatiques : `make test ARGS="tests/pytest/test_export_billets_code_promo.py"`
- Le test 3 n'a pas d'E2E : à faire à la main dans le navigateur.
