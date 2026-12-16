# Une seule vente, étape 7 : suppression des commandes / One sale, step 7: orders removed

**Date :** 2026-12-09
**Migration :** Oui — `laboutik/migrations/0005_suppression_des_commandes.py` (supprime les tables de `CommandeSauvegarde` et `ArticleCommandeSauvegarde`, sans reprise de données)

## Resume / Summary
**Quoi / What :**
- **`CommandeSauvegarde` et `ArticleCommandeSauvegarde` sont supprimés** (`laboutik/models.py`). Une addition de table, un partage du comptoir et une vente en pause sont une `Vente` EN_ATTENTE et ses `LigneArticle` O. Un envoi, ce sont les lignes qui partagent un `uuid_transaction` (un nouvel uuid à chaque envoi). / Both order models are gone: a sale and its lines carry everything.
- **Fin de l'écriture en double** :
  - `services_table.ajouter_le_panier_a_la_table` devient `ouvrir_l_addition_de_la_table(table, point_de_vente, operateur)` : verrou de la table, vente en attente (ouverte si besoin), table OCCUPEE. La caisse écrit ensuite les lignes de l'envoi (`views._ecrire_les_lignes_dans_la_vente`). `_ecrire_les_lignes_de_la_commande` est retirée.
  - `services_addition_partagee.ouvrir_l_addition_du_panier(point_de_vente, operateur)` ouvre la vente du partage directement. `cloturer_l_addition_sans_table` est retirée : il n'y a plus rien à marquer.
  - `cloturer_l_addition(table)` (sans la vente) : la table redevient LIBRE si elle n'a plus de vente en attente.
  - `_cloturer_l_addition_payee` : après un paiement, une table encore occupée qui n'a plus de vente en attente est libérée. Le panier en cours a déjà été écrit dans la vente par le paiement.
  - Retirés : `commandes_a_payer_de_la_table`, `commandes_a_payer_de_la_vente`, `ventes_reglees_de_l_addition_de_la_table`, `STATUTS_DES_COMMANDES_A_PAYER`, `STATUTS_DES_ARTICLES_A_PAYER`. La suppression d'une table, l'abandon des additions et la fin de service ne touchent plus de commande.
- **Routes historiques supprimées** (`CommandeViewSet`) : `ouvrir/`, `ajouter/<uuid>/`, `servir/<uuid>/`, `payer/<uuid>/`, `annuler/<uuid>/`, et leur garde `_refus_si_commande_d_une_addition`. Aucun écran ne les appelait. Restent : `ajouter_a_la_table`, `envoyer_en_preparation`, `reimprimer`, `ajouter_table`, `supprimer_table`. Serializers `CommandeSerializer` et `ArticleCommandeSerializer` supprimés. / Historic routes removed; no screen used them.
- **Admin** : `CommandeSauvegardeAdmin` supprimé (et son entrée commentée du menu). La fiche d'une vente montre maintenant sa **Table**, et l'inline de ses articles le **Statut** de chaque ligne (créée = stock réservé, validée = encaissée). / Sale page shows its table and each line's status.
- **Tests** :
  - portés sur le flux actuel (envoi à la table, puis paiement avec `id_table`) : paiement d'une table en espèces, CB, chèque et NFC (`test_caisse_ecrit_la_vente.py`), parcours 4 NFC à deux monnaies (`test_caisse_une_ligne_par_article.py`), P12 NFC (`test_caracterisation_caisse.py`), refus d'un tarif au poids, en points ou non fiduciaire à la table ;
  - supprimés, car ils ne testaient que les routes retirées : `ouvrir`/`ajouter`/`payer`/`annuler` d'une commande, retour de consigne et offert par `payer_commande`. Les mêmes règles restent couvertes sur la route actuelle (`test_resto_addition_table.py`, `test_addition_payee_en_nfc_et_offerte.py`) ;
  - les assertions sur les commandes sont remplacées par des assertions sur la vente et ses lignes (statut O / V, uuid d'envoi).
- Docs : `laboutik/README.md` (tableau des modèles).

**Pourquoi / Why :** fin du chantier « une seule vente ». L'argent et le service vivent dans un seul objet. / End of the "one sale" work.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/models.py`, `laboutik/migrations/0005_suppression_des_commandes.py` | Deux modèles supprimés |
| `laboutik/services_table.py` | `ouvrir_l_addition_de_la_table`, `cloturer_l_addition(table)` ; fonctions de commande retirées |
| `laboutik/services_addition_partagee.py` | `ouvrir_l_addition_du_panier` sans commande ; `cloturer_l_addition_sans_table` retirée |
| `laboutik/views.py` | Envoi, partage, clôture après paiement et fin de service sans commande ; routes historiques retirées |
| `laboutik/serializers.py` | Serializers de commande retirés |
| `laboutik/printing/tasks.py` | Commentaire |
| `Administration/admin/laboutik.py`, `Administration/admin/dashboard.py` | Admin des commandes retiré |
| `Administration/admin_tenant.py` | `VenteAdmin` : Table ; inline des articles : Statut |
| `laboutik/README.md` | Tableau des modèles |
| `tests/pytest/` (12 fichiers) | Voir ci-dessus |

**i18n :** aucune nouvelle chaîne (« Statut » et « Table » existent déjà). Une quinzaine de chaînes ne sont plus utilisées (messages des serializers et des routes retirés, « Order article », etc.) : le prochain makemessages les marquera obsolètes. Le workflow de traduction est à lancer par le mainteneur.

---

## Comment tester (a la main) / Manual test
1. Appliquer la migration : `poetry run python manage.py migrate_schemas --executor=multiprocessing`.
2. Admin : la page « Commandes » n'existe plus. Ouvrir une vente de table : le champ « Table » et la colonne « Statut » des articles sont là.
3. Envoyer 2 burgers à une table, puis 1 bière. Admin : une seule vente « En attente », avec sa table, 2 lignes au statut « créée ». Le ticket cuisine sort pour les burgers.
4. « Réimprimer » : le ticket des burgers ressort.
5. Payer la table en espèces avec un café au panier : la vente est réglée, 3 lignes « validée », la table est libre.
6. Partager une table (une part articles, puis le reste) et un panier du comptoir : les deux se terminent, la table est libérée.
7. Mettre en pause, reprendre, payer ; mettre en pause, puis clôturer en forçant : rien ne change par rapport à l'étape 6.
8. Une table temporaire à 0 € : « Supprimer la table » l'archive et annule sa vente.
9. E2E : `tests/e2e/test_caisse_ventes_en_pause.py` et les tests de la caisse resto.
