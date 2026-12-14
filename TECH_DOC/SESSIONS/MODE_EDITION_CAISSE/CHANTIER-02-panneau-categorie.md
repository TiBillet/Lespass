# Chantier 02 — Panneau catégorie : nom, couleur, icône, création depuis le menu

**Hub :** [INDEX.md](INDEX.md). **Prérequis :** chantier 01 (mode édition).
**Migration :** Non.

/ Chantier 02 — Category panel: name, color, icon, creation from the menu.

> **RÉDUIT le 2026-12-13, avant commit (décisions D12 et D14 de l'[INDEX](INDEX.md)).**
> Ce qui reste : le **crayon** de la catégorie active, en mode édition, ouvre l'écran
> « Catégorie <nom> » (`categorie_panel.html`, `ModeEditionViewSet.categorie_formulaire` /
> `categorie_modifier`, URL `/laboutik/mode-edition/categories/<uuid>/`) : **TVA** (pastilles +
> « Appliquer ce taux aux N articles »), **couleur** (avec la pastille « Actuelle » pour une
> couleur hors palette), **icône**. `CategorieModifierSerializer` ne porte plus le nom.
> Ce qui est retiré : modification du nom, case « + » de création, catégories vides
> (« vide ici ») dans le menu, noms figés, catégories système filtrées par nom (la validation
> passe par `categories_proposees_dans_le_panneau()`, qui exclut le financement participatif).
> Les §1 à §7 ci-dessous décrivent la première version, pour l'historique.
> / REDUCED: the pencil only edits color, icon and VAT; name, creation and empty
> categories are gone.

---

## 1. Ce que voit le gérant (mode édition)

1. **Toutes les catégories** sont dans le menu, même celles qui n'ont aucun article dans ce
   PV. Celles-là sont estompées, avec la mention « vide ici ». Hors mode édition, elles
   restent cachées comme aujourd'hui.
2. La catégorie active porte un petit bouton **crayon**. Le toucher ouvre le **panneau
   catégorie** dans `#article-panel` (même tiroir que le panneau article).
   Toucher la catégorie elle-même filtre toujours la grille : le crayon évite le conflit
   entre « filtrer » et « modifier ». Le crayon passe au-dessus de `.category-touch`
   (`categories.css`), sinon il n'est pas touchable. Pas de crayon sur « Tous », les catégories
   de repli ni les pseudo-catégories d'évènement.
3. Le panneau catégorie modifie :
   - le **nom** ;
   - la **couleur de fond** (palette pastel de l'admin) ;
   - l'**icône** (liste `ICON_POS`).
   Chaque modification recharge le menu et la grille : la couleur des articles sans couleur
   propre suit, le liseré aussi.
4. En bas du menu, une case **« + »** ouvre le formulaire « Nouvelle catégorie » (nom, couleur,
   icône). La catégorie est créée **en dernière place** du menu.

## 2. Réutilisation

| Existant | Usage ici |
|---|---|
| `article_panel_entete.html` | en-tête du panneau |
| `article_panel_choix_couleur.html` (`nom_du_champ="couleur_fond"`) | pastilles de couleur |
| `article_panel_choix_icone.html` (`nom_du_champ="icon"`) | grille d'icônes |
| `PanneauArticleNouvelleCategorieSerializer` | création : nom unique, couleur de la palette, icône connue |
| `couleur_de_texte_pour_un_fond_pastel()` (`Administration/admin/products.py:237`) | calcule `couleur_texte` |
| `categories_proposees_dans_le_panneau()` (`laboutik/serializers.py:784`) | liste des catégories du menu en mode édition (exclut « Financement participatif ») |
| La règle d'ordre de `categorie_nouvelle` (`views.py:17175`, `Max("poid_liste")` l.17201-17204) | même règle pour la création depuis le menu |

Le formulaire de création actuel est lié à un article (`/article-panel/<uuid>/categorie/nouvelle/`).
On garde ce chemin pour le panneau article, et on ajoute une version sans article.

## 3. Piège : les catégories retrouvées par leur nom

Certaines catégories sont retrouvées par leur **nom** dans le code : « Cashless »
(`fedow_core/signals.py:99`), les catégories système des écarts et des jetons repris
(`BaseBillet/services_vente.py`, noms dans `laboutik/plan_comptable_par_defaut.py:245-247`),
« Financement participatif ». Renommée, la catégorie serait recréée en double au prochain appel.

Règle : ces catégories ne sont **pas renommables** (champ nom en lecture seule, et refus côté
serializer). Les catégories système (écarts, jetons repris, financement participatif) ne sont
pas dans le menu d'édition du tout. « Cashless » y est, mais son nom est figé.

## 3 bis. Piège : une couleur hors palette

Les catégories des fixtures et celles de l'admin peuvent avoir une couleur **hors** palette
pastel (ex. Softs `#0891B2`). Le formulaire n'aurait alors aucune pastille cochée, et
l'envoyer **effacerait** la couleur.

Règle : si la couleur actuelle n'est pas dans la palette, le formulaire affiche en tête une
pastille **« Actuelle »** de cette couleur, cochée. Le serializer de modification accepte la
couleur actuelle de la catégorie en plus de la palette.

## 4. Côté serveur

### Serializer — `CategorieModifierSerializer`
- `name` : obligatoire, nettoyé, unique sans tenir compte des majuscules **en excluant la
  catégorie modifiée**.
- `couleur_fond` : vide, une couleur de la palette, ou la couleur actuelle (§3).
- `icon` : vide ou `ICON_POS` (`_valider_un_nom_d_icone`).

### Vues — `CategoriePanelViewSet` (`viewsets.ViewSet`)

| Méthode | URL | Action |
|---|---|---|
| GET | `/laboutik/categorie-panel/<uuid>/` | formulaire de modification (méthode `afficher` : jamais `detail`, DRF pose `self.detail = None` sur chaque ViewSet) |
| POST | `/laboutik/categorie-panel/<uuid>/` | enregistre nom, couleur, icône ; recalcule `couleur_texte` |
| GET | `/laboutik/categorie-panel/nouvelle/` | formulaire de création |
| POST | `/laboutik/categorie-panel/nouvelle/` | crée la catégorie, `poid_liste = max + 1` |

Garde mode gérant identique au chantier 01 (403 sinon). La catégorie « Financement
participatif » est refusée (404) : elle n'est pas dans `categories_proposees_dans_le_panneau()`.
Réponse : le panneau, avec `HX-Trigger: articleModifieDepuisLePanneau` (recharge menu et grille,
catégorie active gardée grâce au correctif du chantier 01, §5.5).

### Menu en mode édition
`_construire_donnees_categories` (`views.py:1236`) reçoit `mode_gerant`. En mode
gérant, il ajoute les catégories de `categories_proposees_dans_le_panneau()` qui n'ont pas
d'article dans ce PV, avec `"vide_ici": True`. Le gabarit leur met la classe
`category-item-vide`, cachée par CSS sauf sous `body.mode-edition`. Hors mode gérant, rien ne
change : elles ne sont pas envoyées.

## 5. Tests

### pytest (`tests/pytest/test_panneau_categorie.py`)
1. Sans mode gérant : GET et POST → 403.
2. Modifier nom, couleur, icône : enregistrés ; `couleur_texte` recalculée.
3. Nom déjà pris par une autre catégorie → erreur ; garder son propre nom → accepté.
4. Couleur hors palette mais actuelle → acceptée ; autre couleur hors palette → refusée.
5. Création depuis le menu : `poid_liste` = max + 1.
6. « Financement participatif » → 404.
7. Mode gérant : les catégories vides ici sont dans la page avec `category-item-vide` ;
   hors mode gérant, elles n'y sont pas.

### E2E
1. Mode édition, crayon sur « Snacks », couleur changée → tuiles et liseré changent, la grille
   reste filtrée sur Snacks.
2. « + » → nouvelle catégorie, visible en fin de menu (estompée : vide ici).

## 6. i18n, accessibilité

Textes en français : « Modifier la catégorie », « Nouvelle catégorie », « vide ici »,
« Actuelle ». Crayon : `aria-label="{% translate 'Modifier la catégorie' %}"`, icône
`aria-hidden`. `data-testid` : `categorie-bouton-crayon-<uuid>`, `categorie-panel`,
`categorie-bouton-nouvelle`.

Hors périmètre : supprimer ou archiver une catégorie (reste dans l'admin).

## 7. Constaté pendant le codage (2026-12-12)

- **Catégorie active perdue au rechargement** : htmx pose les attributs définitifs des éléments
  à id (`#category-all`) au « settle », ~20 ms APRÈS la résolution de la promesse de
  `htmx.ajax`. La remise de la catégorie active doit attendre `htmx:afterSettle`
  (`articles.js:remplacerLeContenuEtAttendre`). Ce défaut touchait aussi le chantier 01.
- **Le bandeau recouvrait le bas du menu** : la case « + » et les dernières catégories
  n'étaient pas touchables. `#categories` a désormais la même marge basse que `#products`
  en mode édition.
- **Pastille « Actuelle »** : la grille passe de 12 à 13 colonnes (`panel-pastilles-grille--avec-actuelle`),
  sinon la dernière teinte passe à la ligne.
- Vérifié en largeur téléphone dans Chrome : crayon, « + », panneau, pastille « Actuelle ».
