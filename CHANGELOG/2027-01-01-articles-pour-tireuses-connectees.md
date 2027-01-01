# Articles pour tireuses connectées : catégorie et TVA / Connected-tap items: category and VAT

**Date :** 2027-01-01
**Migration :** Non
**Documentation :** https://doc.tibillet.coop/docs/creer-des-articles

## Resume / Summary
**Quoi / What :** Les fûts deviennent « Articles pour tireuses connectées », rangés avec les articles de caisse, avec une catégorie, une TVA et un prix d'achat. Un article enregistré sans TVA prend celle de sa catégorie. / Kegs become "connected-tap items", listed next to POS items, with a category, a VAT rate and a purchase price. An item saved without VAT takes its category's.
**Pourquoi / Why :** Aucun écran ne permettait de donner une catégorie à un fût. Son compte comptable manquait, et l'export FEC était refusé. / No screen could set a keg's category, so its accounting code was missing and the FEC export was refused.

- Si la caisse est éteinte, la page et les catégories de produits sont dans le module Tireuses.
- La catégorie est obligatoire sur un article de tireuse. Le compte comptable ne l'est jamais.
- Fiche d'une catégorie : la TVA est mieux expliquée, et le bouton « Synchroniser la TVA » est sous le champ.
- **Articles de caisse aussi :** un article sans TVA utilisait le taux du lieu. Il prend maintenant la TVA de sa catégorie au prochain enregistrement de sa fiche, et un message le dit.
- Le mot « fût » disparaît des écrans : « article » pour le produit, « réservoir » pour la jauge et le contrôle de vide (admin, écran de la tireuse, messages de refus).
- Liste des articles de tireuse : nouvelle colonne et nouveau filtre « Catégorie ».
- Correction : un point de vente ne propose plus les recharges ni les articles de tireuse dans ses produits. Ceux qui étaient déjà cochés sont retirés au prochain enregistrement de sa fiche. Les recharges restent disponibles en caisse.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `Administration/admin/dashboard.py` | Place de la page dans le menu |
| `Administration/admin/products.py` | Fiches et listes : article de tireuse, article de caisse, catégorie |
| `Administration/admin/laboutik.py` | Produits proposés dans un point de vente |
| `Administration/templates/admin/categorie_product/synchroniser_tva_bouton.html` | Bouton affiché dans le formulaire |
| `controlvanne/` | Textes de l'écran, messages de refus, journaux, README |
| `Administration/templates/admin/inventaire/stock_actions_partial.html` | Texte de confirmation |
| `laboutik/historique_admin.py`, `remettre_a_zero_les_ventes.py` | Nouveau nom |
| `locale/fr/`, `locale/en/` | Nouveau nom, en français et en anglais |
| `TECH_DOC/SESSIONS/CONTROLVANNE/` | Fiche `CHANTIER-10` et index |
| `tests/pytest/` | `test_admin_articles_pour_tireuses.py` (neuf), `test_admin_point_de_vente_type.py`, `test_controlvanne_ecran_calibration.py`, `test_synchronisation_tva_categorie.py` |
| `tests/e2e/test_admin_synchroniser_tva_categorie.py` | Neuf : clic réel sur « Synchroniser la TVA », jusqu'au changement de l'article |

### Captures / Screenshots
![Les articles pour tireuses dans le module Caisse](images/2027-01-01-articles-pour-tireuses-connectees/01-menu-caisse.jpg)
![La catégorie, la TVA et le prix d'achat d'un article pour tireuse](images/2027-01-01-articles-pour-tireuses-connectees/02-fiche-article-tireuse.jpg)
![La TVA d'une catégorie et son bouton](images/2027-01-01-articles-pour-tireuses-connectees/03-fiche-categorie.jpg)

### Documentation

Nouvelle section « Articles pour tireuses connectées » dans « Créer des articles ». La reprise de la TVA de la catégorie et le bouton « Synchroniser la TVA » sont expliqués dans « Créer des catégories d'articles » et « Un plan comptable ».
/ New "connected-tap items" section in the items page. The category VAT shortcut and its sync button are explained in the categories and chart-of-accounts pages.

Pages modifiées : `creer-des-articles`, `creer-des-categories-darticles`, `un-plan-comptable`, `modifier-la-caisse-depuis-la-caisse` (un mot) (slugs inchangés). Captures refaites : formulaire d'un produit de caisse, formulaire d'une catégorie.

---

## A faire a la mise en production / When deploying
- Lancer le workflow de traduction (`makemessages`, puis l'anglais) : une dizaine de textes neufs sont en français seulement.
- Lancer `compilemessages` : le nouveau nom sur la fiche et le bouton « Ajouter » vient du `.po`.

## Comment tester (a la main) / Manual test
### Test 1 — article de tireuse
1. Caisse et tireuses actives : ouvrir « Caisse & Restaurant », puis « Articles pour tireuses connectées ».
2. Ouvrir un article, enregistrer sans catégorie : refusé.
3. Choisir une catégorie qui a une TVA, laisser la TVA vide, enregistrer : la TVA est remplie, un message le dit.

### Test 2 — caisse éteinte
1. Éteindre le module Caisse : la page et « Catégories de produits » sont dans « Tireuses connectées ».

### Test 3 — catégorie
1. Ouvrir une catégorie avec une TVA, cliquer « Synchroniser la TVA », confirmer : tous ses articles prennent le taux.

### Test 4 — article de caisse
1. Ouvrir un produit de caisse sans TVA, dans une catégorie qui a une TVA, et enregistrer : il prend cette TVA, un message le dit.

### Limites
- Un article créé par l'API v2 ne reprend pas la TVA de la catégorie, et sa catégorie n'y est pas obligatoire.
- Les articles de tireuse existants restent sans catégorie jusqu'à la modification de leur fiche.
- Les tirages déjà enregistrés gardent leur TVA.
