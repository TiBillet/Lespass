# Prix libre plafonné à 9 999,99 € / Open price capped at €9,999.99

**Date :** 2026-12-15
**Migration :** Non

## Resume / Summary
**Quoi / What :** un montant choisi librement (adhésion, billet, réservation de ressource, panier,
API v2 `reservedTicket`) ne peut plus dépasser 9 999,99 €. La borne est la constante
`PRIX_VENDU_MAXIMUM` (`BaseBillet/models.py`). Les champs de saisie ont `max="9999.99"`.
/ A free amount can no longer exceed €9,999.99 (`PRIX_VENDU_MAXIMUM`), in every validator and form.

**Pourquoi / Why :** le plafond était 999 999,99 €, mais la colonne `PriceSold.prix` est
`numeric(6, 2)` : 9 999,99 € au plus. Une adhésion saisie à 12 000 € faisait planter la
requête (`DataError: numeric field overflow`, erreur 500, Sentry BILLETTERIE-COOP-WT).
/ The cap was €999,999.99 but `PriceSold.prix` is `numeric(6, 2)`: a €12,000 membership raised
a 500 error (numeric field overflow).

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/models.py` | Constante `PRIX_VENDU_MAXIMUM = Decimal("9999.99")`, juste avant `PriceSold` |
| `BaseBillet/validators.py` | Billets (prix libre) et adhésion : plafond = `PRIX_VENDU_MAXIMUM` |
| `BaseBillet/services_panier.py` | `add_ticket`, `add_membership`, `add_resource` : idem |
| `booking/booking_engine.py` | Réservation directe à prix libre : idem |
| `api_v2/serializers.py` | Prix d'un `reservedTicket` : idem |
| `BaseBillet/templates/commun/adhesion/form.html` | `max="9999.99"` (×2) et contrôle JS |
| `BaseBillet/templates/commun/formulaires/reservation.html` | `max="9999.99"` |
| `booking/templates/booking/partials/book_form.html` | `max="9999.99"` et contrôle JS |
| `tests/pytest/test_adhesion_erreurs_dans_le_formulaire.py` | Test : 12 000 € refusé dans le formulaire, aucune adhésion créée |

---

## Comment tester (a la main) / Manual test

### Test 1 — adhésion à prix libre trop élevée
1. Ouvrir une adhésion à prix libre sur un lieu de test.
2. Saisir 12000 dans le montant, valider.
3. Attendu : le navigateur bloque (champ invalide). En forçant l'envoi (retirer `max` dans
   l'inspecteur), le message « The amount is too high. » s'affiche dans le formulaire, pas
   d'erreur 500.

### Test 2 — montant à la borne
1. Même adhésion, saisir 9999.99.
2. Attendu : redirection vers Stripe, sans erreur.

### Verifs DB / Playwright
- Pytest : `tests/pytest/test_adhesion_erreurs_dans_le_formulaire.py::test_un_prix_libre_au_dessus_du_maximum_est_refuse_dans_le_formulaire`.
- E2E existant : `tests/e2e/test_numeric_overflow_validation.py` (vérifie `max <= 999999.99`, reste vrai).
- Prod : l'appel en échec a créé une `Membership` « en attente de paiement » à 12 000 € sur
  `la-compagnie-des-tiers-lieux` (aucune transaction autour de la requête). À regarder dans l'admin.
