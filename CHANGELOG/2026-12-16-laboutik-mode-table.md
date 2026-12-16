# Caisse : mode restaurant avec tables, et une seule vente pour tout / POS: restaurant mode with tables, and one single sale for everything

**Date :** 2026-12-16
**Migration :** Oui — laboutik 0010 et BaseBillet (numéro à régénérer : la 0258 de la PR entre en conflit avec la 0258 de main ; le mainteneur supprime et relance makemigrations)
**Documentation :** https://doc.tibillet.coop/docs/creer-un-point-de-vente

## Resume / Summary

**Quoi / What :** un point de vente qui n'est pas en « service direct » ouvre la caisse sur un plan de salle. Le même écran de vente sert tous les points de vente. En salle, on choisit une table, on commande, on envoie en préparation, puis on encaisse l'addition de la table.
/ A point of sale that is not "direct service" opens the POS on a table grid. The same sales screen serves every point of sale. At a table, staff order, send to preparation, then pay the table's bill.

- **Choix de la table.** La grille est affichée sous l'en-tête, avec un onglet par catégorie de table (et « Autres » pour les tables sans catégorie ; pas d'onglets s'il y a une seule catégorie ou aucune). Chaque tuile montre le nom et le statut écrit (Libre / Occupée / Servie). « Nouvelle table » crée une table temporaire et la choisit (nom vide = « Table N », nom déjà pris = la table existante est reprise). « Continuer sans table » est le seul bouton du pied : il ouvre la vente au comptoir. Le bouton « Tables » de l'en-tête ramène à la grille.
- **Tables définitives et temporaires.** Les tables définitives se règlent dans l'admin (module Caisse, « Tables » et « Catégories de table », onglet « Configurer »). La caisse ne peut pas les supprimer : seules les tables temporaires créées en caisse ont « Supprimer la table », et seulement si elles ne doivent rien. Dans l'admin, une table qui a déjà eu une vente ne se supprime plus (elle s'archive), et une table qui doit encore de l'argent ne s'archive pas. Un nom déjà pris par une table temporaire cachée est expliqué.
- **Un ticket, une vente.** Une table choisie affiche un bandeau (nom, statut, bouton « Changer ») et un bloc repliable « Déjà commandé » avec les articles et leur état (envoyé en préparation, ou sans préparation quand la catégorie n'a pas d'imprimante pour ce point de vente). Le bas du ticket n'a qu'un bouton principal : « Ajouter et envoyer » tant que le panier a des articles, « Encaisser » quand le panier est vide et que la table doit quelque chose (même à 0 €). « Réimprimer » refait les tickets de préparation, un par envoi.
- **Lignes écrites dès la commande.** « Ajouter et envoyer » écrit les articles du panier en lignes de la `Vente` EN_ATTENTE de la table (une seule vente par table), les envoie en préparation, imprime un ticket par envoi (découpé par imprimante de catégorie) et passe la table à Occupée. Le prix est figé à la commande. Le stock n'est pas sorti : il est réservé (lignes au statut « créée »). Il sort à l'encaissement, quand les lignes passent à « validée ».
- **Encaisser une table.** Espèces, CB, chèque, cashless (carte NFC) et OFFRIR (mode gérant) marchent sur une table, ainsi que le partage (voir le CHANGELOG de l'addition partagée). Une table payée libère la table, et le bouton OK de l'écran de succès ramène à la grille. Une addition qui contient un article en points ne se paie pas en cashless. Une carte TiBillet complétée par un autre moyen affiche sa répartition sur l'écran de succès, par exemple « paiement mixte (carte TiBillet 10.00 € · espèce 2.00 €) ».
- **Solidité.** Le paiement garde le verrou de la table et de la vente. Si l'addition a changé entre l'écran et la validation (autre terminal), le paiement est refusé avec « L'addition a changé ». Un double appui sur Valider n'encaisse qu'une fois. De même, « Ajouter et envoyer » et « Mettre en pause » portent une clé d'envoi (`cle_idempotence_envoi`, renouvelée après chaque envoi réussi) : si la réponse se perd et que le caissier appuie de nouveau, rien n'est écrit une deuxième fois. Si la session de la caisse n'a plus de responsable (déploiement en plein service, session perdue), les boutons de table et de pause renvoient vers l'écran d'ouverture au lieu de ne rien faire. En cashless sur l'ancien Fedow, l'addition est relue juste avant le débit réseau : une table encaissée ou modifiée entre-temps sur un autre terminal est refusée avant que la carte soit débitée. Une vente dont les règlements ne valent plus la somme des lignes donne un message « vente incohérente », jamais une erreur 500. Si Celery est arrêté, l'ajout à la table réussit et « Réimprimer » affiche un message. L'impression refait 3 essais sur la seule imprimante en échec, puis alerte les caisses ; une imprimante désactivée est signalée à l'envoi.
- **Clôture.** La clôture liste les tables non encaissées avec leur reste. « Tout clôturer quand même » annule leurs ventes (lignes gardées dans une vente annulée, hors rapports), sort leurs articles du stock en « Perte/casse » (servis mais pas payés, motif = la table), libère les tables et efface les ventes en pause. Une part déjà payée ou une vente réglée entre-temps est épargnée. Sans aucune vente encaissée, la clôture forcée libère quand même les tables, sans créer de J. Pendant un partage commencé, la clôture reste refusée, même forcée.
- **Appui long sur « - ».** Dans le ticket, un appui d'une seconde sur « - » enlève toute la ligne, un clic court enlève un article.
- **Un seul gabarit.** `common_user_interface.html` sert tous les points de vente ; seuls la grille des tables et sa feuille de style dépendent de `pv.service_direct`. Le mode édition de la caisse (bouton « Modifier », tuile « + », glisser-déposer) fonctionne donc aussi en salle.
- **Check carte.** « Check carte » est dans le ticket, et la zone « Recharger » s'affiche dès que le point de vente est connu.

**Pourquoi / Why :** le mode restaurant n'enregistrait rien pour une table : `id_table` était posté, mais aucune vue ne le lisait. Une seule `Vente` EN_ATTENTE avec ses `LigneArticle` porte maintenant la table, le partage et la pause, ce qui supprime la double écriture `CommandeSauvegarde` + vente et les incohérences possibles entre les deux.
/ Restaurant mode recorded nothing for a table. A single pending `Vente` with its lines now carries tables, sharing and pauses, which removes the double write and the desync risk.

### Refonte interne « une seule vente » / Internal "one sale" refactor

Refactoring interne, sans changement de comportement pour le caissier / Internal refactoring, no change for the cashier.

- `Vente.table` : FK facultative vers `laboutik.Table`, en PROTECT, hors empreinte. Une table qui a eu une vente ne se supprime plus en base, elle s'archive.
- `PartDesArticles` (`reglement`, `ligne` en PROTECT, `quantite` > 0) : les unités d'une ligne payées par une part « articles ». Aucune ligne n'est jamais coupée.
- Les lignes d'une vente de caisse naissent au statut « créée » (O). Un point d'encaissement unique, `encaisser_et_valider` (`laboutik/validation_des_lignes.py`), encaisse la vente, passe ses lignes O en V et sort le stock, dans une seule transaction. Les pastilles de stock des tuiles et le contrôle de stock montrent le stock disponible (réel moins réservé). `/api/v2/sales/` n'expose une ligne de caisse qu'une fois sa vente encaissée, et la place dans la fenêtre `start`/`end` selon l'heure d'encaissement de sa vente (une table commandée à 23h50 et payée à 00h30 sort le lendemain).
- `BaseBillet/services_vente.py:appliquer_le_paiement_a_un_article` recalcule les montants d'une ligne déjà écrite (part en jetons cadeau, article offert) tant que la vente est en attente : c'est ce qui permet le cashless et OFFRIR sur une table.
- `CommandeSauvegarde` et `ArticleCommandeSauvegarde` n'existent plus : modèles, admin, serializers et routes historiques (`ouvrir`, `ajouter`, `servir`, `payer`, `annuler`) sont supprimés. Restent sur `CommandeViewSet` : `ajouter_a_la_table`, `envoyer_en_preparation`, `reimprimer`, `ajouter_table`, `supprimer_table`. Un envoi est l'ensemble des lignes qui partagent un `uuid_transaction`.
- La fiche d'une vente (admin) montre sa Table, et l'inline des articles montre le Statut de chaque ligne (créée = stock réservé, validée = encaissée).

### Déploiement / Deployment

Les migrations sont destructives : `DeleteModel` de `CommandeSauvegarde` et `ArticleCommandeSauvegarde`, `RemoveField` de `CategorieProduct.printer`. **Redémarrer gunicorn, daphne et celery AVANT `migrate`.** Sinon l'ancien code lit des colonnes ou des tables supprimées, et les lieux répondent en 500 pendant toute la migration des lieux. `CommandeSauvegarde` est vide en production : aucune donnée n'est perdue. La reprise des imprimantes (`CategorieProduct.printer` vers `ImprimanteDeCategorie`) est faite par la migration laboutik 0010 (voir le CHANGELOG de l'imprimante par catégorie et point de vente).
/ Destructive migrations: restart gunicorn, daphne and celery BEFORE `migrate`, or the old code reads removed columns and every venue returns 500 during the migration. `CommandeSauvegarde` is empty in production.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/services_table.py` | Nouveau : addition de table (vente en attente, résumé du bandeau, lignes, envoi, réimpression, clôture, abandon, suppression, refus des tables définitives) |
| `laboutik/validation_des_lignes.py` | Nouveau : `encaisser_et_valider`, stock réservé et disponible, pastilles de stock |
| `laboutik/views.py` | `point_de_vente` (grille ou écran de table, un seul gabarit), `CommandeViewSet` (`ajouter_a_la_table`, `envoyer_en_preparation`, `reimprimer`, `ajouter_table`, `supprimer_table`), `_ecrire_les_lignes_dans_la_vente`, moyens d'une table, paiement sous verrou, clôture forcée, `_terminer_le_service` |
| `laboutik/models.py`, `laboutik/serializers.py`, `laboutik/migrations/0010_imprimante_de_categorie_et_suppression_des_commandes.py` | Suppression de `CommandeSauvegarde` et `ArticleCommandeSauvegarde` ; migration |
| `BaseBillet/models_vente.py`, `BaseBillet/models.py`, `BaseBillet/migrations/0258_table_de_la_vente_et_part_des_articles.py` | `Vente.table`, `PartDesArticles`, retrait de `CategorieProduct.printer` ; migration à régénérer |
| `BaseBillet/services_vente.py` | `ouvrir_vente(..., table=None)`, `appliquer_le_paiement_a_un_article` |
| `api_v2/views.py`, `wsocket/broadcast.py` | `/sales` sans ligne non encaissée ; pastilles de stock disponible |
| `Administration/admin/laboutik.py`, `Administration/admin/dashboard.py`, `Administration/admin_tenant.py` | `TableAdmin` (tables définitives, garde de suppression et d'archivage), entrées « Tables » et « Catégories de table », Table et Statut dans la fiche d'une vente |
| `laboutik/templates/cotton/tables_definition.html`, `cotton/bt/table.html`, `cotton/header.html`, `views/tables.html` | Grille des tables avec onglets, modale « Nouvelle table », bouton « Tables » |
| `laboutik/templates/laboutik/views/common_user_interface.html` | Gabarit unique de vente ; `views/restaurant_interface.html` supprimé |
| `laboutik/templates/cotton/addition.html`, `cotton/addition_footer.html`, `partial/_addition_de_table.html`, `partial/_encaisser_la_table.html`, `partial/_pastille_de_table.html` | Bandeau de table, « Ajouter et envoyer » / « Encaisser », pastille mobile |
| `laboutik/templates/laboutik/partial/hx_cloture_tables_ouvertes.html`, `hx_alerte_impression.html`, `hx_return_payment_success.html`, `hx_display_type_payment.html` | Alerte de clôture, alerte d'impression, retour à la grille après paiement, total attendu |
| `laboutik/static/js/addition.js`, `footer.js`, `longpress.js` | Boutons du ticket, appui long sur « - » |
| `laboutik/static/css/addition_table.css`, `restaurant_interface.css`, `addition.css`, `overlay.css`, `palette.css`, `views.css` | Styles du bandeau, de la grille et des alertes |
| `laboutik/printing/tasks.py` | Impression d'un envoi depuis ses lignes, nouveaux essais, alerte |
| `laboutik/README.md` | Tableau des modèles |
| `tests/pytest/test_resto_addition_table.py`, `test_resto_touches_et_tables.py`, `test_lignes_des_la_commande.py`, `test_addition_payee_en_nfc_et_offerte.py`, `test_admin_tables_definitives.py`, `test_panneau_article_mode_gerant.py` | Tests du mode table et de la vente unique |
| `tests/e2e/test_mode_edition_caisse.py`, `tests/e2e/test_caisse_vente_en_points.py` | Mode édition en salle, appui long |

### Captures / Screenshots
À faire : capture de la grille des tables avec ses onglets par catégorie.
À faire : capture de l'écran de vente avec une table choisie (bandeau, « Déjà commandé », « Ajouter et envoyer »).
À faire : capture de l'alerte de clôture avec des tables non encaissées.

### Documentation

La page « Créer un point de vente » dit que la case « Accepte les commandes » n'est pas encore disponible dans la caisse : ce n'est plus vrai.
/ The "Create a point of sale" page says table ordering is not available yet: no longer true.

Reste à écrire : le choix d'une table, « Ajouter et envoyer », « Encaisser » et la clôture avec des tables ouvertes. La page `ajouter-des-tables` décrit l'ancienne caisse V1 et dit que la caisse actuelle ne gère pas les tables : à réécrire pour la caisse actuelle, avec les tables définitives et leurs catégories.

---

## Comment tester (a la main) / Manual test

Prérequis : un point de vente avec « service direct » décoché et « Accepte les commandes » coché (par exemple « Terrasse » de `create_test_pos_data`), une catégorie « Cuisine » avec une imprimante pour ce point de vente, une catégorie « Boissons » sans imprimante.

### Test 1 — configurer les tables
1. Admin, module Caisse, onglet « Configurer » : « Tables » et « Catégories de table » sont là.
2. Créer les catégories « Salle » et « Terrasse », puis des tables dans chacune. Une table créée en caisse via « Nouvelle table » n'apparaît pas dans la liste admin.

### Test 2 — grille et choix d'une table
1. Ouvrir la caisse sur ce point de vente : la grille s'affiche, avec les onglets « Salle », « Terrasse » (et « Autres » si besoin). Flèches gauche et droite au clavier : on change d'onglet. Une seule catégorie : pas d'onglets.
2. « Nouvelle table », nom « Terrasse 4 », « Créer et choisir » : l'écran de vente s'ouvre, le bouton « Tables » de l'en-tête affiche « Terrasse 4 ». Nom vide : « Table N ». Nom déjà pris : la table existante est choisie. Recharger : pas de doublon.
3. « Continuer sans table » est le seul bouton du pied de la grille ; un paramètre `force_service_direct` ajouté à la main dans l'URL est ignoré.
4. Sur un point de vente en service direct : pas de grille.

### Test 3 — commander, envoyer, réimprimer
1. Choisir une table libre : bandeau « Nom · Libre », « Ajouter et envoyer » grisé tant que le panier est vide.
2. Ajouter 2 plats et 3 boissons, « Ajouter et envoyer » : panier vidé, bandeau « Occupée », un ticket cuisine pour les plats seulement. Dans « Déjà commandé », les plats sont « envoyé en préparation », les boissons « sans préparation ».
3. Admin, Ventes : une seule vente « En attente » avec la table et ses lignes au statut « créée ». Stock réel inchangé, aucun mouvement de stock.
4. « Réimprimer » : le ticket ressort, une fois par envoi.
5. Retour de consigne, tarif au poids ou prix libre : « Ajouter et envoyer » refuse, rien n'est écrit.
6. Stock bloquant de 4 : commander 3 en table, vendre 2 au comptoir est refusé (« 2 dans le panier, 1 en stock »), en vendre 1 passe.
7. Réponse perdue : outils de développement de Chrome, réseau « Offline » juste après l'appui sur « Ajouter et envoyer », puis réseau rétabli et nouvel appui. Message « Déjà ajouté à la table … Rien n'a été envoyé une deuxième fois. » ; une seule fois les articles dans « Déjà commandé ».

### Test 4 — encaisser
1. Panier vide, « Encaisser », espèces : la vente est réglée et numérotée, 3 lignes « validée », le stock sort, la table est libre. OK ramène à la grille.
2. Avec un article dans le panier, seul « Ajouter et envoyer » est proposé ; « Encaisser » revient quand le panier est vide.
3. Cashless : carte créditée de jetons cadeau et de monnaie locale, la table se paie, la vente garde ses lignes, la part en jetons est répartie sur elles. OFFRIR en mode gérant : les lignes deviennent entièrement offertes (TVA 0, règlement « offert »).
4. Carte avec 6 € seulement pour 15 € : compléter en espèces, le succès affiche « paiement mixte (carte TiBillet 6.00 € · espèce 9.00 €) ».
5. Terminal A : ouvrir les moyens de paiement. Terminal B : ajouter un article. Valider sur A : « L'addition a changé ». Double appui rapide sur Valider : un seul encaissement.
6. Arrêter Celery : « Ajouter et envoyer » réussit, une seule commande apparaît ; « Réimprimer » affiche « Les tickets n'ont pas pu être envoyés », sans 500.
7. Couper l'imprimante, envoyer : environ 90 s plus tard l'alerte s'affiche en bas ; rétablir et « Réimprimer ». Désactiver l'imprimante : l'envoi le signale tout de suite.

### Test 5 — table à 0 € et suppression
1. Commander un article à 0 € : « Encaisser » est visible et propose VALIDER.
2. Table temporaire qui ne doit rien : « Supprimer la table », « Confirmer » : retour à la grille. Table qui doit de l'argent : pas de bouton. Table définitive : pas de bouton ; un POST forcé sur `/laboutik/commande/supprimer_table/` répond 400.
3. Admin, Tables : une table qui doit de l'argent ne s'archive pas et ne se supprime pas ; une table qui a eu une vente s'archive mais ne se supprime pas (page « objets protégés » pour une suppression groupée).

### Test 6 — clôture
1. Laisser une table non encaissée, clôturer : l'alerte liste la table et son reste. « Retour » ne clôture rien. « Tout clôturer quand même » : le Z est fait, la table est libre, sa vente est annulée. Inventaire : un mouvement « Perte/casse » par article de la table, motif « Addition abandonnée à la clôture : <table> », stock réel diminué d'autant.
2. Juste après une clôture (aucune vente encaissée), ajouter un plat à une table, clôturer et forcer : message « Aucune vente à clôturer », la table est libre, aucune nouvelle clôture dans l'admin.
3. Avec une part déjà payée (partage en cours) : la clôture est refusée, même forcée.

### Test 7 — appui long et mode édition
1. Ticket : une ligne à × 4. Clic court sur « - » : × 3. Appui long d'une seconde : la ligne part, le total est juste, le badge de la tuile disparaît, un seul clic sur VALIDER suffit ensuite. Relâcher avant 1 s : simple -1.
2. Responsable en mode gérant, sur un point de vente en salle : « Modifier » montre le bandeau et la tuile « + » ; « + » ouvre l'ajout d'un article sans erreur dans la console ; glisser une tuile puis « Terminer » garde l'ordre. Hors mode gérant : ni « Modifier » ni « + ».

### Verifs DB / Playwright
- `poetry run pytest tests/pytest/test_resto_addition_table.py tests/pytest/test_resto_touches_et_tables.py tests/pytest/test_lignes_des_la_commande.py tests/pytest/test_addition_payee_en_nfc_et_offerte.py tests/pytest/test_admin_tables_definitives.py tests/pytest/test_panneau_article_mode_gerant.py -q`
- `poetry run pytest tests/e2e/test_mode_edition_caisse.py tests/e2e/test_caisse_vente_en_points.py -q`
- Base neuve : `poetry run python manage.py makemigrations --check --dry-run` répond « No changes detected ».
- Aucun test E2E du parcours « envoyer puis encaisser » : à écrire.
