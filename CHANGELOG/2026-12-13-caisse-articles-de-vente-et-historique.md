# Caisse : articles de vente seulement, historique admin, minimum de 1 € en ligne seulement / POS: sale articles only, admin history, 1 € minimum online only

**Date :** 2026-12-13
**Migration :** Non
**Documentation :** https://doc.tibillet.coop/docs/modifier-la-caisse-depuis-la-caisse (sections 6 et « Une trace de chaque modification »)
**Spec :** `TECH_DOC/SESSIONS/MODE_EDITION_CAISSE/CHANTIER-06-articles-de-vente-et-historique.md`

## Résumé / Summary
**Quoi / What :**
- Le mode édition de la caisse ne modifie plus que les **articles de vente**. Une adhésion, un billet, une recharge, un retour de consigne : tuile estompée et fixe ; la toucher ouvre « Seuls les articles de vente se modifient depuis la caisse… administration ». Le serveur refuse toutes les actions sur ces articles (403), le glisser-déposer aussi (400). « Ajouter au point de vente » ne propose que des articles de vente. « Appliquer ce taux aux N articles » épargne les autres.
- Chaque modification faite depuis la caisse s'écrit dans l'**historique de l'admin** (bouton « Historique » de la fiche), au nom du responsable de caisse : « Depuis la caisse : tarif « Pinte » : 3,00 → 3,50 € », « catégorie : Alcools → Softs ; TVA : 20 → 10 % », etc.
- Admin : le refus d'un tarif **entre 0 et 1 €** ne vaut plus que pour un produit vendu en ligne (billet, adhésion, ressource) : c'est un minimum de Stripe. Un article de caisse ou un fût peut valoir 0,50 €.
- / Edit mode only changes sale articles; every POS change is written into the admin history; the 0-1 € refusal only applies to products sold online.

**Pourquoi / Why :** une adhésion et un billet se vendent aussi en ligne, avec des réglages que la caisse ne connaît pas ; les modifications de prix et de TVA depuis la caisse doivent laisser une trace ; le minimum de 1 € vient de Stripe et n'a pas lieu d'être en caisse. / Online products need the admin; POS changes need a trail; the 1 € minimum is Stripe's.

### Fichiers modifiés / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `laboutik/serializers.py` | `filtre_des_articles_modifiables_depuis_la_caisse()`, `l_article_se_modifie_depuis_la_caisse()` ; `OrdreDesProduitsSerializer` refuse un autre article ; `articles_ajoutables_au_point_de_vente()` : articles de vente ; `methodes_de_caisse_ajoutables_a_un_point_de_vente()` supprimée |
| `laboutik/historique_admin.py` | **Nouveau** : `noter_dans_l_historique_de_l_admin()` |
| `laboutik/views.py` | `ArticlePanelViewSet.initial()` (garde centrale), `panel()` (renvoi), historique dans `_repondre_avec_rechargement_de_la_grille()` et 6 actions ; clé `modifiable_en_caisse` des tuiles ; « appliquer » limité |
| `laboutik/templates/laboutik/partial/article_panel_admin_seulement.html` | **Nouveau** |
| `laboutik/templates/cotton/articles.html` | `article-deplacable` ou `article-admin-seulement` |
| `laboutik/templates/laboutik/partial/article_panel_tarifs.html` | protection « adhésion » retirée (garde centrale) |
| `laboutik/static/js/articles.js` | en mode édition, un toucher sur une tuile hors vente ouvre aussi le panneau (le renvoi) |
| `laboutik/static/css/mode_edition.css` | tuile hors vente estompée |
| `BaseBillet/models.py` | `Product.est_vendu_en_ligne()` (méthode, pas de migration) |
| `Administration/admin/products.py` | minimum 0-1 € jugé par `POSPriceInlineFormSet` selon le produit ; aucun pour `FutPriceInlineForm` |
| `Administration/admin/prices.py` | `PriceChangeForm.clean` : minimum seulement si le produit est vendu en ligne |
| `tests/pytest/test_admin_tarif_entre_0_et_1_euro.py` | **Nouveau** : 6 tests |
| `tests/pytest/test_panneau_article_mode_gerant.py`, `test_panneau_categorie.py`, `test_point_de_vente_ajout_article.py` | hors vente, historique |
| `tests/pytest/test_vente_en_points.py` | 0,50 € accepté pour un article de caisse (nouvelle règle) |

Nouvelles chaînes à traduire (msgid FR) : « Seuls les articles de vente se modifient depuis la caisse. », « Une adhésion se modifie dans l'administration… », « Un billet se modifie dans l'administration… », « Cet article est géré par TiBillet ou dans l'administration. », « Cet article se modifie dans l'administration. », « Seuls les articles de vente se rangent depuis la caisse. », « Depuis la caisse : %(message)s », « tarif « %(nom)s » : %(avant)s → %(apres)s %(unite)s », « catégorie : %(avant)s → %(apres)s », « TVA : %(avant)s → %(apres)s %% », « couleur : … », « icône : … », « aucune », « créée pour l'article « %(article)s » », « créé avec l'article « %(article)s » », « ajouté au point de vente « %(nom)s » », « TVA : … (appliquée depuis la catégorie « %(categorie)s ») ».


### Captures / Screenshots

Une tuile hors vente renvoie à l'administration / A non-sale tile points to the admin :

![Une tuile hors vente renvoie à l'administration](images/2026-12-12-caisse-mode-edition/07-article-hors-vente.jpg)

### Documentation

Sections « Ce qui reste dans l'administration » et « Une trace de chaque modification » : articles de vente seulement, historique de l'administration.
/ Sections on what stays in the admin and on the admin history.

---

## Comment tester (à la main) / Manual test

### Test 1 — articles hors vente
1. Caisse « Bar », « Modifier » : la tuile « Retour Consigne » est estompée et ne se glisse pas.
2. La toucher : « Seuls les articles de vente se modifient depuis la caisse. »
3. « Tous », « + » : aucune adhésion ni retour de consigne proposé.

### Test 2 — historique
1. Changer le prix de « Coca » depuis la caisse (3,00 → 3,50), puis le remettre.
2. Admin, « Articles de caisse », Coca, bouton « Historique » : deux lignes « Depuis la caisse : tarif « Tarif Coca » : 3,00 → 3,50 € », au nom du responsable.
3. Crayon de « Snacks », changer la TVA et cocher « Appliquer » : historique de la catégorie et de chaque article.

### Test 3 — minimum de 1 €
1. Admin, un article de caisse : tarif à 0,50 € → enregistré.
2. Admin, une adhésion : tarif à 0,50 € → « Un tarif ne peut pas être entre 0€ et 1€ ».

### Tests automatiques
- `tests/pytest/test_admin_tarif_entre_0_et_1_euro.py`, `test_panneau_article_mode_gerant.py -k "hors_vente or historique"`, `test_panneau_categorie.py`, `test_point_de_vente_ajout_article.py`
