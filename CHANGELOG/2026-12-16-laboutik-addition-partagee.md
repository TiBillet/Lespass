# Partager l'addition entre plusieurs personnes / Share the bill between several people

**Date :** 2026-12-16
**Migration :** Oui — laboutik 0010 et BaseBillet (numéro à régénérer : la 0258 de la PR entre en conflit avec la 0258 de main ; le mainteneur supprime et relance makemigrations). Le modèle `PartDesArticles` est créé par la migration BaseBillet.
**Documentation :** Aucune page : à écrire (partager une addition, à table ou au comptoir)

## Resume / Summary

**Quoi / What :** la tuile « PARTAGER » des moyens de paiement ouvre une page pleine où chaque personne paie sa part : des articles choisis, un montant, ou le reste. Une part est un règlement sur la `Vente` EN_ATTENTE de l'addition. La dernière part encaisse la vente (numéro, empreinte, ticket). Cela marche pour une table et au comptoir. La tuile remplace l'ancien paiement mixte (une répartition du total entre espèces, CB et chèque), qui n'existe plus.
/ The "SHARE" tile opens a full page where each person pays a part: chosen articles, an amount, or the rest. One part is one payment on the bill's pending sale; the last part settles it. Works for tables and at the counter. It replaces the old split payment, which is gone.

**Règles / Rules :**
- Une part ne dépasse jamais le reste ; une part égale au reste est la dernière.
- Un article payé ne peut plus être choisi. Une part « montant » ne marque aucun article.
- Le reste annoncé par l'écran est comparé au reste relu sous verrou : s'il a changé (autre terminal), la part est refusée avec « L'addition a changé ».
- Moyens d'une part : espèces, CB et chèque seulement (pas de cashless dans le partage : TODO dans `services_addition_partagee.py`).
- Une part ne s'annule pas (les lignes sont chaînées) : on corrige après l'encaissement.
- `payer()` et la clôture de caisse refusent une addition en cours de partage, même clôture forcée.
- Au comptoir, la première part fait du panier une vente en attente sans table. « Reprendre plus tard » libère la caisse ; l'addition attend dans l'écran Ventes, bloc « N ventes en attente », sous le nom « Partage commencé » avec le déjà payé et le reste. Un seul bouton, « Reprendre » : la caisse s'ouvre sur la page de partage. Pas de « Supprimer » : de l'argent est déjà encaissé. La caisse ne rouvre pas le partage toute seule au chargement.
- À table, le bandeau de la table montre « Déjà payé …, reste … » et un bouton « Reste … » qui rouvre la page de partage.

**Pourquoi / Why :** l'ancien paiement mixte ne permettait pas de séparer une addition entre les personnes qui ont consommé.
/ The old split payment could not divide a bill between the people who consumed.

**Modèle / Model :** les lignes de la vente ne sont jamais coupées. `PartDesArticles` (`reglement`, `ligne`, `quantite` > 0) note les unités d'une ligne payées par une part « articles » : les unités encore dues d'une ligne valent `qty` moins la somme de ses parts. `Reglement.uuid` est la clé de la part. Une part déjà payée liste ses articles depuis ses `PartDesArticles`. Une erreur d'égalité entre règlements et lignes donne un message « vente incohérente » (409), jamais une erreur 500.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/services_addition_partagee.py` | Nouveau : règles du partage, `enregistrer_les_unites_payees`, `ventes_partagees_du_comptoir`, `ouvrir_l_addition_du_panier` |
| `laboutik/services_table.py` | `montants_du_partage_de_la_vente`, `unites_payees_par_ligne` |
| `BaseBillet/models_vente.py`, `BaseBillet/services_vente.py` | `PartDesArticles` ; `ajouter_reglement(..., uuid=None)` |
| `laboutik/views.py`, `laboutik/urls.py` | `PartageViewSet` (route `partage/`), tuile PARTAGER, gardes de `payer` et de la clôture, reprise par `?partage=<uuid>` |
| `laboutik/templates/laboutik/partial/hx_partage_addition.html`, `_reprendre_le_partage.html` | Nouveau : page de partage, reprise |
| `laboutik/templates/laboutik/partial/_tuiles_paiement.html`, `_encaisser_la_table.html`, `_addition_de_table.html`, `_ventes_en_pause.html` | Tuile PARTAGER, bouton « Reste », déjà payé, ligne « Partage commencé » |
| `laboutik/static/css/partage_addition.css`, `ventes.css` | Styles de la page et de la liste |
| `tests/pytest/test_addition_partagee.py` | Nouveau : tests du partage |

### Captures / Screenshots
À faire : capture de la page de partage (articles, montant, reste, parts payées).
À faire : capture de l'écran Ventes avec un « Partage commencé ».

---

## Comment tester (a la main) / Manual test

### Test 1 — une table partagée en trois
1. Point de vente en salle, Table X : ajouter 2 burgers et 3 cafés (« Ajouter et envoyer »).
2. « Encaisser », moyens de paiement, PARTAGER : la page pleine s'ouvre, le reste égale le total.
3. Choisir 1 burger, « Payer en CB » : message « Part payée », le burger passe en « 1 payée ».
4. « Montant », taper 10, « Payer en espèces » : « Part payée ».
5. « Le reste », « Payer en chèque » : écran de succès, table libre.
6. Admin, Ventes : la vente a 3 règlements, un numéro, et ses lignes font le total.

### Test 2 — reprendre plus tard, à table
1. Payer une part sur une table, puis « Reprendre plus tard ».
2. Le bandeau de la table montre « Déjà payé …, reste … » et un bouton « Reste … ».
3. Un paiement de toute l'addition (VALIDER, ou un POST de `payer` avec le total complet rejoué depuis un autre terminal) est refusé : « L'addition a changé », un seul règlement en base.

### Test 3 — comptoir
1. Service direct : panier de 2 burgers, PARTAGER, payer 10 € en espèces.
2. Le panier de la caisse se vide. « Reprendre plus tard ».
3. Recharger la caisse : le partage ne se rouvre pas tout seul. Écran Ventes : « Partage commencé, 10,00 € déjà payé », « Reste … ». « Reprendre » ouvre la caisse et la page de partage ; payer le reste.

### Test 4 — clôture
1. Laisser une addition en partie payée, lancer la clôture : refus « Une addition est en cours de partage ». Le refus tient aussi avec « Tout clôturer quand même ». Terminer l'addition : la clôture passe.

### Verifs DB / Playwright
- `poetry run pytest tests/pytest/test_addition_partagee.py -v`
- Scénario Playwright à écrire : `tests/e2e/test_caisse_addition_partagee.py` (parcours du test 1).
