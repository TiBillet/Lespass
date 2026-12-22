# Caisse : créer un article depuis la caisse / POS: create an article from the POS

**Date :** 2026-12-22
**Migration :** Non
**Documentation :** https://doc.tibillet.coop/docs/modifier-la-caisse-depuis-la-caisse
**Spec :** `TECH_DOC/SESSIONS/MODE_EDITION_CAISSE/CHANTIER-07-nouvel-article.md`

## Résumé / Summary
**Quoi / What :** en mode édition, l'écran « Ajouter à <point de vente> » a un bouton « Créer un nouvel article » : nom, prix de vente, prix d'achat (facultatif), catégorie, couleur et icône. L'article prend la TVA de sa catégorie, entre dans le point de vente, et sa tuile apparaît tout de suite. / In edit mode, a "Create a new article" button: name, sale price, optional purchase price, category, color and icon. The article takes its category's VAT and its tile appears at once.

**Pourquoi / Why :** vendre un nouvel article en plein service sans passer par l'administration. La catégorie est obligatoire, car elle porte le compte comptable de la vente. / Sell a new article without leaving the POS. The category is required: it carries the sale's accounting account.

### Fichiers modifiés / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/serializers.py` | `NouvelArticleSerializer` ; un prix comme « 1e30 » ou « -0 » est refusé avec un message (aussi dans l'écran « Tarifs ») |
| `laboutik/views.py` | `ModeEditionViewSet.nouvel_article_formulaire` et `nouvel_article` |
| `laboutik/urls.py` | `/laboutik/mode-edition/articles/nouveau/` (GET, POST) |
| `laboutik/templates/laboutik/partial/nouvel_article.html` | nouveau formulaire |
| `laboutik/templates/laboutik/partial/point_de_vente_ajout_article.html` | bouton « Créer un nouvel article » |
| `tests/pytest/test_nouvel_article_depuis_la_caisse.py` | nouveau, 31 tests |
| `tests/e2e/test_mode_edition_caisse.py` | parcours complet ; attente du branchement de htmx (test « Pizza » instable) |

Nouvelles chaînes à traduire (msgid FR) : « Créer un nouvel article », « Nouvel article », « Prix de vente », « Prix d'achat (facultatif, sert à calculer le bénéfice) », « TVA du lieu », « Aucune catégorie : créez-en une dans l'administration. », « Créer l'article », « L'article prend la TVA de sa catégorie… », « Donnez un nom à l'article. », « Choisissez une catégorie. », « Un article porte déjà ce nom. Choisissez un autre nom. », « Prix d'achat : %(erreur)s », « créé à %(prix)s €, ajouté au point de vente « %(nom)s » », « « %(article)s » créé et ajouté à %(point_de_vente)s. »

### Captures / Screenshots

Le formulaire « Nouvel article » / The "New article" form :

![Le formulaire « Nouvel article »](images/2026-12-22-caisse-creer-un-article/02-formulaire.jpg)

Le bouton / The button :

![Le bouton « Créer un nouvel article »](images/2026-12-22-caisse-creer-un-article/01-ajouter.jpg)

Après la création / After the creation :

![Le message après la création](images/2026-12-22-caisse-creer-un-article/03-article-cree.jpg)

### Documentation

Nouvelle sous-section « Créer un nouvel article » : quoi remplir, la TVA reprise de la catégorie, et ce qui se règle ensuite. La page « Créer des articles » y renvoie.
/ New subsection on creating an article from the POS, linked from the "Créer des articles" page.

---

## Comment tester (à la main) / Manual test

### Test 1 — création
1. Caisse en mode gérant, « Modifier », vue « Tous », tuile « + ».
2. Chercher « Limonade maison », puis « Créer un nouvel article » : le nom est déjà rempli.
3. Prix 3,50, prix d'achat 1,20, catégorie « Softs », « Créer l'article ».
4. Attendu : message de succès, tuile en fin de grille avec « TVA 10 % · 707000 ».
5. Dans l'administration, la fiche montre un prix d'achat de 120 centimes. « Historique » montre la création.

### Test 2 — refus
1. Reprendre le même nom : « Un article porte déjà ce nom. », la saisie est gardée.
2. Prix d'achat « abc » : « Prix d'achat : Montant invalide », aucun article créé.
3. Prix « 1e30 » : « Montant trop élevé », aucun article créé. Même refus dans l'écran « Tarifs » d'un article.

### Test 3 — une autre caisse
1. Avec une seconde caisse ouverte, panier vide : la nouvelle tuile y apparaît toute seule.

### Tests automatiques
- `tests/pytest/test_nouvel_article_depuis_la_caisse.py`
- `tests/e2e/test_mode_edition_caisse.py::test_creer_un_article_depuis_la_vue_tous`
