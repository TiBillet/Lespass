# Partager l'addition (remplace le paiement mixte) / Share the bill (replaces split payment)

**Date :** 2026-11-30
**Migration :** Non

## Resume / Summary
**Quoi / What :** La tuile MIXTE devient « PARTAGER ». Elle ouvre une page pleine ou
chaque personne paie sa part : des articles choisis, un montant, ou le reste. Une part =
un reglement sur la vente EN_ATTENTE de l'addition. La derniere part encaisse la vente
(numero, empreinte, ticket). Marche pour une table et au comptoir.
/ The MIXED tile becomes "SHARE": a full page where each person pays their part (chosen
articles, an amount, or the rest). One part = one payment on the bill's pending sale; the
last part settles it. Works for tables and direct service.

**Pourquoi / Why :** L'ancien mixte repartissait le total entre especes, CB et cheque en
une seule fois. On ne pouvait pas separer une addition entre les personnes qui ont
consomme. / The old split payment could not divide a bill between people.

Regles :
- une part ne depasse jamais le reste ; une part egale au reste est la derniere ;
- un article paye ne peut plus etre choisi ; une part « montant » ne marque aucun article ;
- le reste annonce par l'ecran est compare au reste relu sous verrou ;
- especes, CB, cheque seulement (pas de cashless : TODO dans `services_addition_partagee.py`) ;
- comptoir : la 1re part fait du panier une addition sans table ; l'ecran de vente la
  rouvre tant qu'elle n'est pas terminee ;
- `payer()` et la cloture de caisse refusent une addition en cours de partage ;
- pas d'annulation d'une part (lignes chainees) : corriger apres encaissement.

Aucun nouveau modele : `Reglement` (uuid = cle de la part), `LigneArticle`
(`uuid_transaction` = cle de la part), `CommandeSauvegarde` (unites payees en commande PAID,
addition du comptoir sans table).

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/services_addition_partagee.py` | Nouveau : regles du partage |
| `laboutik/services_table.py` | Fonctions par vente, montants du partage, addition sans table |
| `BaseBillet/services_vente.py` | `ajouter_reglement(..., uuid=None)` |
| `laboutik/views.py` | `PartageViewSet`, gardes (payer, cloture), reprise, retrait du mixte |
| `laboutik/urls.py` | Route `partage/` |
| `laboutik/templates/laboutik/partial/hx_partage_addition.html` | Nouveau : page pleine |
| `laboutik/static/css/partage_addition.css` | Nouveau |
| `laboutik/templates/laboutik/partial/_reprendre_le_partage.html` | Nouveau : reprise au chargement |
| `_tuiles_paiement.html`, `_encaisser_la_table.html`, `_addition_de_table.html`, `addition_footer.html`, `win_bottom_right.html`, `common_user_interface.html`, `restaurant_interface.html` | Tuile, bouton « Reste », deja paye, reprise |
| `hx_paiement_mixte.html`, `paiement_mixte.css` | Supprimes |
| `tests/pytest/test_addition_partagee.py` | Nouveau (21 tests) |
| `tests/pytest/test_paiement_mixte.py`, `tests/e2e/test_caisse_paiement_mixte.py` | Supprimes |

---

## Comment tester (a la main) / Manual test

### Test 1 — une table partagee en trois
1. Salle (pas de service direct), Table X : ajouter 2 burgers et 3 cafes.
2. Encaisser → moyens de paiement → PARTAGER : la page pleine s'ouvre, reste = total.
3. Choisir 1 burger, « Payer en CB » : message « Part payee », le burger passe en « 1 payée ».
4. « Montant », taper 10, « Payer en espèces » : message « Part payée ».
5. « Le reste », « Payer en chèque » : ecran de succes, table libre.
6. Admin : la vente a 3 reglements, un numero, les lignes font le total.

### Test 2 — reprendre plus tard
1. Payer une part sur une table, puis « Reprendre plus tard ».
2. Le bandeau de la table montre « Déjà payé …, reste … » et un bouton « Reste … ».
3. VALIDER classique est refuse tant que le partage n'est pas fini.

### Test 3 — comptoir
1. Service direct : panier de 2 articles → PARTAGER → payer 10 € en especes.
2. Le panier de la caisse se vide ; « Retour » n'est plus propose.
3. Recharger la page : l'ecran de partage se rouvre tout seul. Payer le reste.

### Test 4 — cloture
1. Laisser une addition en partie payee, lancer la cloture : refus « Une addition est en
   cours de partage ». Terminer l'addition, la cloture passe.

### Verifs DB / Playwright
- `poetry run pytest tests/pytest/test_addition_partagee.py -v`
- Scenario Playwright a ecrire : `tests/e2e/test_caisse_addition_partagee.py` (parcours du test 1).
