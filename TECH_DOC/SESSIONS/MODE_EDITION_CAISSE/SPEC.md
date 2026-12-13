# Chantier 01 — Mode édition, ordre des tuiles et des catégories, fin du clic long

**Hub :** [INDEX.md](INDEX.md) — décisions D1 à D6.
**Migration :** Non.
**Dépendance ajoutée :** SortableJS 1.15.6 (`laboutik/static/js/ext/Sortable.min.js`, build complet avec
le greffon AutoScroll, licence MIT).
**Relecture :** agent Fable, 2026-12-12 — 20 constats, intégrés dans cette version.

/ Chantier 01 — Edit mode, tile and category ordering, long press removed.

---

## 1. Ce que voit le gérant

1. En mode gérant, **sur l'écran de vente seulement** (`common_user_interface.html`), l'en-tête
   montre un bouton **« Modifier »** (icône `edit`) :
   - grand écran : dans `#menu-large`, avant « Ventes » ;
   - petit écran (< 1200 px, Sunmi, téléphone) : dans `#menu-small`, avant le burger.
   Le gabarit `cotton/header.html` ne l'affiche que si l'appelant passe `bouton_modifier="True"`
   **et** si `card.mode_gerant` est vrai. Les écrans Tables, Ventes et Restaurant ne le passent pas.
2. Un toucher sur « Modifier » passe la caisse en **mode édition** :
   - un bandeau « Mode édition » s'affiche en bas de l'écran, avec un gros bouton **« Terminer »** ;
     il recouvre les boutons VALIDER (`#bt-valider`, `cotton/footer.html` et
     `#addition-bt-valider`, `cotton/addition_footer.html`), qui sont en plus désactivés par CSS ;
   - les tuiles tremblent légèrement (sauf `prefers-reduced-motion`, et jamais pendant un glissé) ;
   - **toucher une tuile** ouvre le panneau article actuel. Rien n'est ajouté au panier.
     Une tuile « Épuisé » (`.article-bloquant`, `pointer-events: none` en vente) redevient
     touchable : c'est là qu'on reçoit du stock ;
   - **appui court puis glisser** une tuile change sa place ; **glisser directement** fait
     défiler la grille ;
   - **toucher une catégorie** filtre la grille, comme en vente ;
   - **glisser une catégorie** change sa place dans le menu.
   Le panier en cours est gardé tel quel.
3. « Terminer » (ou « Modifier » de nouveau) ramène la caisse en vente. Le mode n'est pas mémorisé :
   un rechargement de la page revient en vente.

Le clic long n'existe plus, en vente comme en édition (D6).

## 2. La règle d'ordre (D3, D4)

L'ordre est **global au lieu** : `Product.poids` pour les tuiles, `CategorieProduct.poid_liste`
pour le menu. Toutes les caisses suivent le même ordre.

### 2.1 On redistribue les places déjà occupées

Quand le gérant lâche une tuile, la caisse envoie la liste des tuiles concernées, dans le
nouvel ordre. Le serveur :

1. lit le `poids` actuel de ces produits : ce sont leurs **places** ;
2. trie ces places ;
3. donne la plus petite place au premier produit de la liste, la suivante au deuxième, etc.

Les autres produits du lieu ne bougent pas :

| Vue où l'on glisse | Liste envoyée | Effet |
|---|---|---|
| **« Tous »** | toutes les tuiles **déplaçables** de la grille | ordre libre : une bière peut être en tête de « Tous », une autre en fin (D4) |
| **Une catégorie** | les tuiles déplaçables **visibles** de cette catégorie | l'ordre change **dans** la catégorie ; leurs places dans « Tous » par rapport aux autres catégories ne bougent pas |

Les produits absents de ce PV, et les tuiles non déplaçables (§3), gardent leur place.

### 2.2 Doublons de poids

`Product.poids` n'est pas unique. À la création, le signal `post_save` (`BaseBillet/models.py:2118`)
donne `nombre de produits + 1` ; après des suppressions, deux produits peuvent avoir le même poids.

Règle : **si le lieu contient au moins un doublon de `poids`**, le serveur renumérote d'abord
**tous les produits du lieu** de 1 à N, dans l'ordre `poids, name, uuid`. Puis il lit les places et
redistribue. L'ordre existant est gardé ; seuls les ex-aequo sont départagés, par nom.
`PositiveSmallIntegerField` tient jusqu'à 32 767 produits.

Même règle pour `CategorieProduct.poid_liste` (défaut 0, doublons fréquents), sur toutes les
catégories du lieu.

Tout se fait dans un `transaction.atomic()`, avec `bulk_update`.

### 2.3 Effets hors de la caisse — acceptés (D3)

- `Product.Meta.ordering = ('poids',)` (`BaseBillet/models.py:1714`) : ordre par défaut des
  produits dans l'admin, l'API et les pages publiques qui ne trient pas autrement ;
- `kiosk/credit.py:71` prend le premier produit de recharge TLF par `poids` (normalement un seul).

## 3. Ce qui se glisse, ce qui ne se glisse pas

On utilise l'option SortableJS **`draggable`** (et non `filter`) : seuls les éléments portant la
classe se déplacent **et** servent de repère au dépôt. Le gabarit pose la classe :

| Élément | Classe déplaçable ? |
|---|---|
| Tuile produit (`cotton/articles.html`) | oui : `article-deplacable` |
| Tuile billet (`cotton/billet_tuile.html`, `data-uuid` = `"<event>__<price>"`) | **non** |
| Catégorie issue d'une `CategorieProduct` | oui : `category-item-deplacable` (clé `"deplacable": True` dans le dict de `_construire_donnees_categories`) |
| « Tous », catégories de repli (« Divers », « Adhésions »), pseudo-catégories d'évènement | **non** |

En mode édition, toucher une tuile billet ne fait rien (pas de panneau pour un billet).
Côté serveur, un uuid qui n'est pas un `Product` (ou une `CategorieProduct`) du lieu donne 400.

## 4. Côté serveur

### 4.1 Service — `laboutik/ordre_affichage.py` (nouveau)

```python
def redistribuer_les_places_des_produits(uuids_des_produits_dans_le_nouvel_ordre): ...
def redistribuer_les_places_des_categories(uuids_des_categories_dans_le_nouvel_ordre): ...
```

Chacune : `transaction.atomic()`, renumérotation du lieu si doublon (§2.2), lecture des places,
redistribution, `bulk_update`. `bulk_update` n'émet pas de signal ; aucun signal ne dépend de l'ordre.

### 4.2 Serializers — `laboutik/serializers.py`

- `OrdreDesProduitsSerializer` : `produits` = `ListField(child=UUIDField(), min_length=1)` ;
  `validate_produits` : pas de doublon, tous existent.
- `OrdreDesCategoriesSerializer` : `categories`, même forme, sur `CategorieProduct`.

Pas de `uuid_pv` : l'ordre est global (D3).

### 4.3 Vues — `ModeEditionViewSet` (`viewsets.ViewSet`, `laboutik/views.py`)

| Méthode | URL | Succès | Erreur |
|---|---|---|---|
| POST | `/laboutik/mode-edition/ordre-des-articles/` | 204 | 400 + `laboutik/partial/hx_messages.html` (`_render_erreur_toast`) |
| POST | `/laboutik/mode-edition/ordre-des-categories/` | 204 | idem |

- `permission_classes = [HasLaBoutikTerminalAccess, HasResponsableCaisseEnSession]` et le même
  `handle_exception` que `ArticlePanelViewSet` (`views.py:16598-16608`).
- Garde mode gérant : `_responsable_en_mode_gerant(request)` lu en base, sinon `PermissionDenied` (403).
- Multi-tenant : rien de plus, le schéma du lieu isole les données.

### 4.4 Contexte

`card.mode_gerant` (déjà calculé par `_construire_card_dict`) décide du bouton « Modifier », du
bandeau, et du chargement de `Sortable.min.js` + `mode_edition.js`. Hors mode gérant, rien de tout
ça n'est dans la page.

## 5. Côté navigateur

### 5.1 Fichiers

| Fichier | Rôle |
|---|---|
| `laboutik/static/js/ext/Sortable.min.js` | SortableJS 1.15.6, build complet (AutoScroll inclus : `#products` défile) |
| `laboutik/static/js/mode_edition.js` (nouveau) | entrée/sortie du mode, SortableJS, envoi de l'ordre |
| `laboutik/static/css/mode_edition.css` (nouveau) | bandeau, tremblement, état pendant le glissé |
| `laboutik/static/js/longpress.js` | **supprimé** |

### 5.2 État

Une seule source : la classe `mode-edition` sur `<body>`.
- `manageKey()` (`articles.js:218`) : la branche « mode édition » est la **première** après le test
  `!ele`, avant la garde `stockBloquant` (l.244) et la branche `VC`. Tuile déplaçable → ouvre le
  panneau article (`htmx.ajax('GET', '/laboutik/article-panel/<uuid>/panel/', {target:'#article-panel'})`).
  Autre tuile → rien. Puis `return`.
- CSS : `body.mode-edition .article-bloquant { pointer-events: auto }`.

### 5.3 SortableJS

Deux instances créées au chargement, **désactivées** hors mode édition :

```js
new Sortable(document.querySelector('#products'), {
    draggable: '.article-deplacable',
    animation: 150,
    forceFallback: true,        // même rendu partout (souris, Android, WebView Sunmi)
    fallbackTolerance: 5,       // un mouvement < 5 px reste un toucher (ouvre le panneau)
    delay: 250,                 // au doigt : appui court puis glissé = déplacer
    delayOnTouchOnly: true,     //            glissé direct = défilement de la grille
    touchStartThreshold: 8,     // tolérance de mouvement PENDANT le délai, au-delà : défilement
    supportPointer: false,      // écouteurs touch* non passifs : bloquent le défilement
                                // une fois le glissé commencé (avec pointer*, Chrome Android
                                // peut annuler le glissé par un pointercancel)
    onStart: ..., onEnd: ...,
})
```

Résultat des tests tactiles (émulation Pixel 7, 2026-12-12) :
- `delay: 250` **est nécessaire** : avec `delay: 0`, un glissé direct déplace une tuile au lieu de
  faire défiler (test E2E 9 en échec).
- `supportPointer: false` **n'est pas départagé par l'émulation** : les tests passent aussi avec
  `true`. Il est gardé par construction : avec `touchmove` non passif, SortableJS appelle
  `preventDefault()` pendant le glissé (`_onTouchMove`), ce qui bloque le défilement ; sur un
  `pointermove`, `preventDefault()` ne le bloque pas. À confirmer sur un Sunmi réel.

`#products` et `#categories` ne sont jamais remplacés, seulement leur contenu : les instances
survivent aux rechargements.

### 5.4 Envoi de l'ordre et rechargement

`onEnd` :
1. `evt.oldIndex === evt.newIndex` → rien ;
2. **désactive les deux instances** (le rechargement remplacerait une tuile en plein geste) ;
3. lit les `data-uuid` des `.article-deplacable` dans l'ordre du DOM — en vue catégorie,
   seulement les tuiles visibles ;
4. `htmx.ajax('POST', url, {target: '#messages', swap: 'innerHTML', values: {produits: [...]}})`
   — jamais sans `target` : `base.html` swappe les 400, une erreur remplacerait toute la page ;
5. **dans tous les cas** (succès ou erreur), recharge la grille et le menu, puis réactive les
   instances. En cas d'erreur, le DOM montrait un ordre refusé : le rechargement le corrige.

Pas de logique métier en JS : il envoie une liste, le serveur décide des places.

**Clic après le lâcher** (constaté par le mainteneur, 2026-12-13) : un « click » peut suivre le
lâcher et ouvrir le panneau article, ou sélectionner la catégorie déposée. SortableJS 1.15.6 ne
l'avale que si l'élément n'a pas changé de place (`ignoreNextClick` remis à `false` dès qu'il
bouge), et jamais sous Chrome Android. `onEnd` appelle donc `avalerLeClicQuiSuitLeLacher()` :
un écouteur `click` en capture sur `window`, à usage unique, retiré après 400 ms. `onEnd` n'est
appelé qu'après un vrai glissé : un toucher normal n'est jamais avalé. Tests E2E avec
`clic_parasite_au_lacher=True`.

### 5.5 Rechargement sans perdre la catégorie active

`rechargerLaGrilleDArticles()` (`articles.js:528`) :
- lit avant le rechargement la catégorie active : `data-sel` de `.category-item-active`, ou
  `cat-all` si c'est « Tous » (`#category-all` n'a pas de `data-sel`) ;
- attend les **deux** requêtes (`Promise.all`) ;
- remet `category-item-active` sur le même élément et réapplique le filtre
  (`articlesDisplayCategory`) ;
- renvoie la promesse, pour que `mode_edition.js` réactive SortableJS après.

Ce correctif sert aussi au panneau article, qui a le même défaut aujourd'hui.

### 5.6 Tremblement

Animation sur `transform` des `.article-deplacable` sous `body.mode-edition`, **sauf**
`.sortable-chosen`, `.sortable-ghost`, `.sortable-fallback`, et coupée pendant tout glissé
(classe `glisse-en-cours` sur `<body>`, posée par `onStart`, retirée par `onEnd`). Sinon
l'animation l'emporte sur le `transform` posé par SortableJS et le fantôme ne suit plus le doigt.

## 6. Fin du clic long

| Endroit | Changement |
|---|---|
| `laboutik/static/js/longpress.js` | supprimé |
| `common_user_interface.html` | bloc `longpress.js` et `initLongPress` retirés ; **garder** `configFile` et la fermeture par le voile |
| `articles.js:558-567` | écouteur `longpress` supprimé |
| `articles.js:517`, `views.py:1515-1518, 16572-16580, 17064`, `serializers.py:579-580, 779-780` | commentaires « clic long » → « mode édition » |
| `hx_return_payment_success.html:160` | « via le menu clic long » → « en mode Modifier, sur cet article » |
| `test_panneau_article_mode_gerant.py:119-146` | « Hors mode gérant : ni bouton Modifier ni Sortable » / « En mode gérant : bouton et Sortable chargés » |
| `test_stock_negatif.py:531` | nouveau texte |
| `inventaire/models.py:118` | `help_text` « Le panel d'appui long… » **laissé tel quel** : le changer crée une migration. Signalé au mainteneur |

## 7. Tests

### pytest (`tests/pytest/test_mode_edition_ordre.py`)
1. Sans mode gérant : POST ordre des articles → 403 ; ordre des catégories → 403.
2. Vue catégorie : trois produits aux poids 4, 9, 12 renvoyés à l'envers → 12, 9, 4 ; un produit
   d'une autre catégorie au poids 7 ne bouge pas.
3. Vue « Tous » : un produit passe en tête, un autre en queue.
4. Doublon dans le lieu → renumérotation 1..N, ordre des autres produits gardé.
5. uuid inconnu, en double, ou identifiant de billet (`"<uuid>__<uuid>"`) → 400, aucun poids modifié.
6. Catégories : même règle sur `poid_liste`, doublons à 0 compris.
7. Page de vente : bouton « Modifier » et `Sortable.min.js` présents en mode gérant, absents sinon ;
   tuiles produit avec `article-deplacable`, tuiles billet sans.

Vérification par mutation : chaque test doit être vu échouer avant d'être livré.

### E2E Playwright (`tests/e2e/test_mode_edition_caisse.py`)
Souris (Chromium bureau) :
1. Sans mode gérant : pas de bouton « Modifier ».
2. « Modifier » → toucher une tuile ouvre le panneau, le panier reste vide ; une tuile « Épuisé »
   s'ouvre aussi.
3. Glisser la 3ᵉ tuile en 1ʳᵉ place → l'ordre tient après rechargement de la page.
4. Glisser dans « Snacks » → la grille reste filtrée sur Snacks.
5. Glisser une catégorie → l'ordre du menu tient après rechargement.
6. « Terminer » → un toucher ajoute de nouveau au panier.

**Tactile** (Chromium en émulation téléphone Android : `hasTouch`, `isMobile`, gestes envoyés par
`Input.dispatchTouchEvent` du protocole DevTools, donc de vrais évènements tactiles avec
défilement natif) :
7. Toucher bref sur une tuile → panneau ouvert, pas de glissé.
8. Appui 400 ms puis glisser → la tuile change de place, la page ne défile pas.
9. Glisser directement (sans appui) sur la grille → la grille défile, aucune tuile ne bouge.

Firefox : mêmes tests souris si le navigateur Playwright est installé. L'émulation mobile
(`isMobile`) n'existe pas pour Firefox dans Playwright : le tactile Firefox reste un test manuel.
Sunmi réel : test manuel (fiche CHANGELOG).

## 8. Accessibilité, i18n, data-testid

- Bouton « Modifier » : `aria-pressed`. Bandeau : `role="status"`, `aria-live="polite"`.
- Le glissé n'a pas d'équivalent clavier : l'ordre reste réglable dans l'admin (champ `poids`).
- Textes en français dans `{% translate %}` : « Modifier », « Mode édition », « Terminer »,
  messages d'erreur des serializers. Le mainteneur lance le workflow i18n.
- `data-testid` : `caisse-bouton-modifier`, `caisse-bandeau-mode-edition`, `caisse-bouton-terminer`.

## 9. Hors chantier

- Diffusion en direct aux autres caisses : elles voient l'ordre à leur prochain chargement.
- Panneau catégorie, catégories vides : chantier 02, retiré (D12). Ajout d'articles au point de vente : chantier 03.
