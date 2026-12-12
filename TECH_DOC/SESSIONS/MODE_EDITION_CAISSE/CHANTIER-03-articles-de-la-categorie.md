# Chantier 03 — Articles de la catégorie : ajouter un article absent de ce PV

**Hub :** [INDEX.md](INDEX.md). **Prérequis :** chantiers 01 et 02.
**Migration :** Non.

/ Chantier 03 — Category articles: add an article that is not shown on this POS.

---

## 1. Ce que voit le gérant (mode édition)

1. Dans une catégorie issue d'une `CategorieProduct` (pas dans « Tous », ni dans « Divers »,
   « Adhésions » ou une pseudo-catégorie d'évènement), une tuile **« + »** termine la grille.
   - Ce n'est **pas** une `.article-container` (le filtre par catégorie et `manageKey` ne la
     voient pas) ni une `.article-deplacable` (SortableJS l'ignore).
   - Une seule tuile, placée en fin de `#products`, affichée par `mode_edition.js` quand la
     catégorie active est déplaçable ; elle porte l'uuid de la catégorie active.
2. La tuile « + » et une section « Articles » du panneau catégorie ouvrent le même écran
   **« Ajouter un article à <catégorie> »** :
   - un champ de recherche (nom) ;
   - la liste des articles du lieu qui **ne sont pas** dans cette catégorie, **visibles ou
     non** dans ce PV. Chaque ligne montre la catégorie actuelle de l'article et, s'il y a
     lieu, « pas dans ce point de vente » et « pas de tarif vendable en caisse ».
3. Toucher un article :
   - il prend cette catégorie (`categorie_pos`) ;
   - il est **ajouté à ce point de vente** s'il n'y était pas (D5) ;
   - un message le dit : « Bière ajoutée à Alcools et à ce point de vente » ;
   - menu et grille se rechargent : la tuile apparaît à la place que lui donne son `poids`
     (inchangé ; voir §3).
4. Un article **sans tarif vendable en caisse** peut être ajouté, mais n'aura pas de tuile.
   L'écran l'annonce avant le toucher, et le message de confirmation le répète.

## 2. Quels articles sont proposés

`Product` du lieu, avec :
- `archive=False` ;
- `methode_caisse` non vide ;
- **sans** les recharges (`METHODES_RECHARGE` et `RECHARGE_TEMPS`) : leur catégorie et leurs PV
  sont gérés par le signal `Asset` (`fedow_core/signals.py`) ;
- `categorie_pos` différente de la catégorie visée.

Recherche : `name__icontains`, 30 résultats au plus, triés par nom. Rafraîchie en HTMX
(`hx-get`, `hx-trigger="input changed delay:300ms"`), zone résultats en `aria-live="polite"`.

Les adhésions sans `methode_caisse` (affichées par la grille, `views.py:803-805`) ne sont pas
proposées : elles sont rangées par le PV Adhésions. Choix assumé.

## 3. La place de l'article ajouté

On ne touche pas au `poids` de l'article : il garde sa place globale (D3). Dans la catégorie, il
apparaît donc là où son poids le range. Le gérant le déplace ensuite au glisser-déposer
(chantier 01). Choix simple : pas de renumérotation cachée à l'ajout.

## 4. Côté serveur

### Serializer — `AjoutArticleACategorieSerializer`
- `uuid_pv` : PV existant, pas de type Billetterie ;
- `produit` : uuid d'un produit de la liste du §2 (même filtre : un POST forgé ne peut pas
  ajouter une recharge).

### Vues — dans `CategoriePanelViewSet` (chantier 02)

| Méthode | URL | Action |
|---|---|---|
| GET | `/laboutik/categorie-panel/<uuid>/articles/?uuid_pv=…&q=…` | écran d'ajout, ou seulement la liste si requête HTMX de recherche |
| POST | `/laboutik/categorie-panel/<uuid>/articles/` | `categorie_pos` + `pdv.products.add(produit)` dans un `transaction.atomic()` |

Garde mode gérant (403). Réponse POST : l'écran avec le message, et
`HX-Trigger: articleModifieDepuisLePanneau`.

La règle « pas de tarif vendable » réutilise `_tarifs_vendables_a_la_caisse()`
(`laboutik/views.py`), la même que celle qui décide des tuiles.

## 5. Tests

### pytest (`tests/pytest/test_categorie_ajout_article.py`)
1. Sans mode gérant → 403.
2. Article d'un autre PV : prend la catégorie **et** entre dans ce PV.
3. Article déjà dans ce PV : prend la catégorie, aucun doublon dans le M2M.
4. Une recharge (POST forgé) → refusée, rien ne change.
5. La recherche filtre par nom et exclut les articles déjà dans la catégorie.
6. Article sans tarif vendable : ajouté, message d'avertissement présent.
7. Le `poids` de l'article ajouté n'a pas changé.

### E2E
1. Mode édition, catégorie « Snacks », « + », recherche « Pizza », toucher → la tuile Pizza
   apparaît dans Snacks au PV Bar.

## 6. i18n, accessibilité

Textes en français : « Ajouter un article », « pas dans ce point de vente », « pas de tarif
vendable en caisse », « %(article)s ajouté à %(categorie)s et à ce point de vente ».
`data-testid` : `categorie-tuile-ajouter`, `categorie-ajout-recherche`,
`categorie-ajout-article-<uuid>`.

Hors périmètre : créer un article neuf depuis la caisse ; retirer un article d'une catégorie
(le panneau article le fait déjà : écran Catégorie, « aucune »).
