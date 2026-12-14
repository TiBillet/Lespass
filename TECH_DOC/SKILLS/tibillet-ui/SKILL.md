---
name: tibillet-ui
description: Interface et direction artistique du skin V2 de TiBillet/Lespass (pages publiques, « Mon espace », blocs CMS) — couleurs, dégradés, volutes, carte, typographie, boutons, badges, messages, formulaires, responsive, accessibilité, états HTMX. À charger DÈS qu'on touche à `pages/static/V2/css/V2.css` ou à un gabarit de `pages/templates/pages/V2/`, ou qu'on crée, modifie ou relit un écran public V2 : « ajoute un bouton », « mets de la couleur », « c'est moche », « refais cette carte », « message d'erreur », « ce formulaire », « ça casse sur mobile », « c'est accessible ? », « respecte la DA », « charte ». Remplace le plugin `lespass-design-system`. Ne couvre PAS l'admin Unfold (skill `unfold`) ni la caisse LaBoutik.
---

# tibillet-ui — l'interface du skin V2

Ce skill dit **comment habiller un écran du skin V2** sans trahir la direction artistique (DA)
et sans casser l'accessibilité. Le skill `djc` reste la règle de code : Django, HTMX, i18n,
`data-testid`, `CHANGELOG/`. La section 9 en reprend seulement ce qui touche à l'interface.

## 1. Quelle source croire

| Ordre | Source | Rôle |
|---|---|---|
| 1 | **Accessibilité** (WCAG 2.2, RGAA) | Plancher : jamais sous l'AA pour du **code neuf**. La DA vise l'AAA. |
| 2 | **Le code** : `pages/static/V2/css/V2.css` et `pages/templates/pages/V2/` | **Fait foi pour écrire du code.** On réutilise ses tokens et ses classes. |
| 3 | **La DA v5** : `TECH_DOC/DESIGN/design-V2/da-tibillet v5.html` | Les **intentions** et les règles. Résumée dans `references/da-v5.md`. |

- **DA et code divergent** : le code gagne pour ce qu'on écrit. On ne « corrige » jamais l'écart
  de sa propre initiative : on le signale au mainteneur. Liste : `references/ecarts-da-code.md`,
  à lire avant tout travail d'interface (boutons, focus, typographie, couleur, messages, champs).
- **Le code existant est sous l'AA** (il l'est par endroits) : on ne le recopie pas dans du code
  neuf, et on le signale. On ne le réécrit pas sans accord.
- **Le code contient aussi des choses à ne pas imiter** (hex en dur, liseré coloré, `ease` par
  défaut). Elles sont listées dans `ecarts-da-code.md`. Un modèle trouvé dans `V2.css` n'est pas
  une preuve qu'il est bon.
- `README-volutes.md` est **faux** sur un point : il donne 0,04 pour les volutes blanches de la
  carte. La DA et le code disent 0,17 (0,2 sur les boutons dégradés).
- Pour une valeur précise de la DA, lire `references/da-v5.md`. Le HTML de la DA (600 Ko, surtout
  des images en base64) ne s'ouvre qu'en dernier recours, pour une valeur absente du résumé.

### Les skills de design généralistes

`hallmark`, `ui` et `ui-ux-pro-max` sont utiles pour **relire**, pas pour **décider**. Quand ils
contredisent la DA ou le code, la DA et le code gagnent :

| Skill | Ce qu'il dit | Ce qui s'applique ici |
|---|---|---|
| `hallmark` | Couleurs en OKLCH, un thème parmi 20 avec rotation, fichiers `tokens.css` et `.hallmark/` | Hex existants, une seule DA, **un seul fichier de style** (`V2.css`). Utiliser seulement `hallmark audit`. |
| `hallmark` | 8 états par élément cliquable | Les 5 de la DA (normal, survol, actif, focus, désactivé) + le chargement HTMX (§9). |
| `hallmark` | Pas de texte cliquable sur deux lignes ; pas de numéro à côté d'un titre | V2 autorise le retour à la ligne des boutons sous 30rem et numérote ses sections sur la ligne du titre (`.section__title .num`). |
| `ui` | Ombres plutôt que bordures ; rayon extérieur = intérieur + padding | Filet `--color-border` + `--shadow-card` ; trois rayons fixes, pas deux rayons de carte par écran. |
| `ui` | Entrées en cascade avec flou, 600-800 ms | Pas d'animation d'entrée. Seul mouvement d'état : l'enfoncement de 1px. |
| `ui-ux-pro-max` | Toasts qui disparaissent en 3-5 s | Un message ne disparaît pas avant d'avoir été lu. |
| `ui-ux-pro-max` | Rebond, échelle 0,95-1,05 au clic ; Google Fonts ; rouge « danger » générique | Pas de rebond ni d'échelle ; deux polices auto-hébergées ; rouge brique `#922220` (proposition DA). |

Compatibles et bienvenus : `text-wrap: balance` sur les titres, `font-variant-numeric:
tabular-nums` sur les montants et les heures (déjà dans le code), alignement optique des icônes,
contraste, cibles de 44px, libellés visibles.

## 2. Où vivent les choses

| Quoi | Où | Règle |
|---|---|---|
| Style du skin | `pages/static/V2/css/V2.css` | Le seul fichier où l'on écrit le style V2. |
| Réserve | `pages/static/V2/css/V2-reserve.css` | Composants de maquette non branchés. **Chargé par aucun gabarit.** |
| Socle des blocs CMS | `pages/static/pages/css/tb-blocs.css` | **Ne jamais modifier.** On surcharge dans `V2.css`. |
| Gabarits | `pages/templates/pages/V2/` (`shell.html`, `partials/`, `vues/`) | Résolus par `pages.services.gabarit_skin()` (voir `djc`). |
| Volutes | `static/fond/tibillet-volutes-*.svg` | Via `--volute-fond` / `--volute-blanc`. |
| Polices | `pages/static/V2/fonts/` | Auto-hébergées. Aucun appel à Google. |
| Toasts | `BaseBillet/templates/commun/toasts.html` | Partagés par tous les skins. |
| `www/static/` | copie de `collectstatic` | **Ne jamais modifier.** |

Ordre de chargement (`shell.html`) : Bootstrap 5.3 → `commun/css/vars.css` →
`commun/css/tibillet.css` → `tb-blocs.css` → `booking/css/benevolat.css` → **`V2.css`** →
`swal.css`. Bootstrap Icons est chargé.

**`V2.css` a trois blocs `:root`** : tokens de rôle et échelles (en tête), **tokens de marque**
(« Variable depuis la DA V2 »), pont Bootstrap. Un token de marque se range dans le deuxième.

**Trois pièges de surcharge :**
- **Jetons du socle CMS (`--tb-*`)** : une surcharge posée sur `:root` ne fait **rien**.
  `tb-blocs.css` les déclare sur `.tb-page` même, et l'ancêtre le plus proche gagne toujours. Ils
  se surchargent sur `.tb-page` (section « PAGE CMS » de `V2.css`).
- **Pas de `!important`** pour battre Bootstrap : redéfinir la variable `--bs-*` sur l'élément
  (voir le pont Bootstrap).
- **Jamais le bleu Bootstrap `#0d6efd` en dur** : `tests/pytest/test_marque.py` fait échouer la
  suite.

## 3. La règle qui tranche tout

**La couleur apparaît sur les gestes qui appartiennent à TiBillet. Elle disparaît là où le
lieu parle.**

- Geste TiBillet (couleur assumée) : la carte, le solde, la recharge, le tunnel de paiement,
  l'action principale, le pied de page de la plateforme.
- Contenu du lieu (encre et papier) : l'affiche, le nom d'un événement, l'image d'une soirée,
  l'identité d'un autre lieu.
- Catégories et tags : **jamais les couleurs de TiBillet**. Les tags portent la couleur que le
  lieu a choisie (`tag.style_attr`, texte noir ou blanc calculé pour le contraste) : c'est sa
  couleur à lui, on n'y touche pas.

Un écran = **une dominante** + du neutre autour. Vert, jaune et bleu ne sortent que dans leur
rôle : succès, alerte, info/lien. Les quatre couleurs à parts égales font un « effet drapeau ».

## 4. Les tokens à utiliser

Toujours **par leur nom** (`var(--…)`). Une valeur qui manque devient un token du `:root` concerné,
avec un commentaire FALC, puis on la référence. Pas de hex en dur dans une règle neuve.

**Marque** (fonds pleins, dégradés, aplats) : `--letchi #e93363`, `--zanana #e9b322`,
`--chouchou #259d49`, `--loseyan #4296cc`, `--violet #8b5fb0` (liaison bleu ↔ rose, pas une
couleur de marque). **Jamais en texte sur fond clair** : sur Papier, letchi 3,87:1, chouchou
3,30:1, loséyan 3,06:1, zanana 1,81:1 (violet 4,54:1, juste à l'AA).

**Texte** : `--color-text` (encre `#17141a`, la seule en AAA), `--color-text-muted` (piton,
6,9:1), `--color-link` (= `--loseyan-text #3578a3`), `--letchi-text #d22e59`,
`--chouchou-text #1e7e3a`. **`--color-text-faint` (`#808080`, 3,7:1) n'est pas du texte
lisible** : le code s'en sert pour de petits textes, ne pas l'imiter.

**Fond sous du texte encre** : `--letchi-fond #ea3b69` et non `--letchi` (4,63:1 au lieu de 4,45).

**Rôles** : `--color-primary` vaut **le bleu du bouton** (`--loseyan-button-fond #86ceff`), pas
letchi. Il colore aussi l'avatar, `.badge--compteur`, `--tb-accent` et `--bs-primary`.

**Neutres** : `--sable` (fond de page), `--papier` / `--color-surface` (blocs posés dessus),
`--color-border` (brume), `--color-border-strong`, `--color-hover`. Jamais de blanc pur en fond
de page.

**Échelles** : `--space-1` à `--space-8` (4, 8, 12, 16, 24, 32, 48, 64 px) ; `--radius-s` 8px
(vignettes), `-m` 12px (cartes, champs), `-l` 16px (grands blocs), `-pill` (boutons, badges,
filtres) ; `--text-2xs` à `--text-2xl` en **rem** (elles suivent la taille de police du
navigateur) et `--text-display` (le seul gros titre) ; `--shadow-card`, `--shadow-panel` ;
`--container-max` 1280px.

**Mouvement** : `--dur-fast` 150ms, `--dur-base` 200ms, `--ease-out`, `--ease-in-out`. Jamais le
`ease` par défaut, jamais de rebond. On anime couleur, opacité et `transform`, jamais la mise en
page.

## 5. Dégradés

On ne relie en fondu que **deux voisines sur la roue**. Deux complémentaires font de la boue.

- Autorisés : `--grad-chaud` (letchi → zanana), `--grad-frais` (zanana → chouchou),
  `--grad-calme` (loséyan → chouchou), bleu ↔ rose **via le violet**.
- **Interdits** : letchi ↔ chouchou (brun au milieu), loséyan ↔ zanana (vert sale).
- Fonds d'ambiance radiaux : `--grad-fete` (en-tête, temps fort), `--grad-soiree` (billetterie
  du soir), `--grad-lagon` (adhésion, accueil), `--grad-soleil` (dons, recharge réussie),
  `--grad-jardin` (initiatives), `--grad-aurore` (section légère), `--grad-nuit` (concert ; il
  n'y a pas de mode sombre).
- `--grad-ruban` : la signature, **en filet fin et long**. Jamais en grand aplat.

Un seul gros dégradé par écran, un fond d'ambiance par page au plus, angles 120° ou 135° (jamais
45°). Pas de dégradé sous du texte long, **pas de texte en dégradé**. Texte blanc interdit sur
un dégradé qui passe par Zanana (1,9:1).

## 6. Typographie

Deux polices, pas une de plus : **Unbounded** (`--font-display`) pour les titres, **Luciole**
(`--font-text`) pour tout le reste. Luciole est conçue pour les personnes malvoyantes : on ne la
« rend pas plus folle ».

**Graisses du code** (elles font foi, la DA disait 800-900 partout) : `.page-title` 800 (le seul
gros titre de page) ; `.section__title` 500 (Unbounded est large, à 22px en gras elle écrasait le
titre de page) ; `h1-h4` 700 par défaut ; 900 seulement sur les appels du pied de page
(`.btn--grad`).

**Piège** : `h1, h2, h3, h4` sont en Unbounded par défaut. Un titre de carte (`h3` dans une carte)
doit reposer `font-family: var(--font-text)`, comme le font tous les `__title` du code.

**Les chiffres sont la signature** : prix, soldes et heures toujours traités de la même façon. Le
code tranche : **Luciole gras, encre, `tabular-nums`** (`.me-card__amount`, prix des cartes).
Le solde en dégradé chaud proposé par la DA n'est pas retenu (texte en dégradé = illisible).

Garde-fous : Unbounded jamais dans un paragraphe ni dans un bouton (sauf `.btn--grad`) ; pas de
gros dégradé derrière un titre Unbounded ; titres en romain, jamais en italique ;
`text-wrap: balance` sur les titres courts.

## 7. Fonds, volutes et carte

**Imbrication des fonds** :
1. Fond de page : volutes brun-sable sur `--sable` (`body` le fait déjà).
2. Premier bloc posé dessus : `--papier`, **jamais de volutes**.
3. Bloc à l'intérieur : volutes d'une des cinq couleurs.

Pas de volutes de couleur directement sur le fond de page, pas de troisième niveau.

**Texte sur aplat de couleur** : le **logo** est toujours blanc. Le **texte** blanc n'y passe
qu'en grand (24px, ou 18,66px gras) et jamais sur Zanana : blanc sur zanana 1,92:1, loséyan
3,25:1, chouchou 3,50:1, letchi 4,10:1, violet 4,81:1.

**La carte TiBillet = `.tcard`** (`vues/compte/index.html`) : aplat `--letchi`, volutes blanches
`.tcard__v` à 0,17, `.tcard__top`, `.tcard__logo` (logo blanc), `.tcard__num` (sans style
propre), `.tcard__invite` ; `.tcard--vide` la grise quand aucune carte n'est liée. Elle se pose
dans un bloc papier (`.me-card`). **`.talisman` est du code mort** (aucun gabarit, et
c'est un dégradé sans volutes) : ne pas s'en servir.

## 8. Composants — réutiliser avant de créer

Le catalogue complet, avec un gabarit modèle pour chacun, est dans `references/composants.md`.
Le chercher avant d'écrire une classe : `rg -n "^\.nom" pages/static/V2/css/V2.css`.

| Besoin | Classe en usage | À savoir |
|---|---|---|
| Action principale | `.btn btn-primaire` | Classe réellement utilisée (24 fois dans V2). **Un seul par bloc.** |
| Action répétée dans des cartes | `.btn btn--secondary` | Blanc, bordure `--color-border-strong`. |
| Action d'appoint | `.btn btn--outline` | À côté d'un primary, jamais seule. |
| Lien | `.link` | Toujours souligné. |
| Message, encart | `.callout` (+ `.callout--erreur`) | Voir §10 : ajouter l'icône et le `role`. |
| Filtre | `<a class="tag-pill">` + `.is-active` + `aria-current="true"` | `aria-pressed` seulement sur un `<button>` bascule. |
| Carte | `.card`, `.offer-card`, `.event-card`, `.info-card` | Jamais une carte dans une carte. |
| Titres | `.eyebrow`, `.page-title`, `.page-intro`, `.section__title` | Un `.eyebrow` neutre au besoin, pas sur chaque section. |

**Pièges des boutons** :
- `.btn-primaire`, `.btn-primary` et `.btn--primary` **ne sont pas des alias exacts** : l'état
  actif n'existe que pour les deux premiers, l'anneau de focus et le désactivé que pour les deux
  derniers.
- **Le focus clavier manque probablement** sur `.btn-primaire`, `.btn--secondary`,
  `.btn--outline` et `.btn--tertiary` : le `:focus-visible` de Bootstrap (`outline: 0`) bat
  l'anneau global de `V2.css`, écrit en `:where()` (spécificité nulle). Déduit des CSS, non vu à
  l'écran : **tester au clavier**, et reposer `:focus-visible` sur toute variante neuve.
- Les `:hover` / `:active` de Bootstrap lisent des `--bs-btn-*` que nos classes ne définissent
  pas : toute variante neuve **repose chaque état**, avec `.btn` devant.
- Les classes du chrome partagé (`.btn-primary`, `.btn-outline-primary`) restent telles quelles :
  ne pas les convertir en `.btn--*`.

## 9. Interactions HTMX (détail et exemples : skill `djc`)

- **Overlay de chargement** : `#tibillet-spinner` (`commun/loading.html`) s'allume tout seul après
  400 ms sur toute requête HTMX. **Ne rien ajouter** sur un lien ou un formulaire. Jamais
  `data-loading-class` sans `data-loading-delay` : l'overlay clignoterait sur toute requête.
- **État « chargement » d'un bouton** : `data-loading-disable`, **sans délai** (c'est ce qui
  empêche le double clic).
- **Spinner local** : il porte son propre délai, `role="status"` et un texte `visually-hidden`.
- **Zone mise à jour par HTMX** : `aria-live="polite"`.
- **Erreur de validation** : le serveur renvoie le partial avec ses erreurs en **422**, affiché
  sous le champ. Pas de JSON pour piloter l'interface.
- **Toast** : `django.messages` + en-tête `HX-Trigger`, rendu par `commun/toasts.html`. Ces toasts
  ne se ferment pas seuls et portent `role="alert"` (erreur) ou `role="status"` : c'est conforme
  à la DA, ne pas ajouter d'`autohide`.
- **Navigation sans clignotement** : `hx-get` + `hx-target="body"` + `hx-push-url`, en gardant
  `href` pour le fonctionnement sans JavaScript.
- **Données pour le JavaScript** : attributs `data-*`, jamais `window.xxx = {{ json }}`.
- Chaque élément interactif a un `data-testid` ; chaque icône décorative `aria-hidden="true"` ;
  textes en `{% translate %}`, en français.

## 10. Accessibilité

| Mesure | Seuil |
|---|---|
| Texte courant | 4,5:1 minimum, 7:1 visé |
| Texte large (24px, ou 18,66px gras) | 3:1 minimum, 4,5:1 visé |
| Bordure de champ, icône seule, contour de focus | 3:1 |
| Zone cliquable | 44 × 44 px sur écran tactile |
| Interligne / longueur de ligne | ≥ 1,5 / ≤ 80 caractères |

- **Mesurer chaque couple texte / fond ajouté.** Valeurs de la DA : `references/da-v5.md` §7.
- **Une information ne passe jamais par la couleur seule.** Un message = icône + titre en mots +
  teinte. Le code n'a pas de composant complet : partir de `.callout`, ajouter une icône Bootstrap
  Icons (`aria-hidden="true"`), `role="alert"` pour une erreur, `role="status"` pour le reste.
  Dire ce qui s'est passé et ce qui ne s'est pas passé (« aucun montant débité »).
- **Erreur ≠ Letchi** : Letchi est la couleur de l'action. `.callout--erreur` est bordé en
  `--letchi-text` : écart signalé, ne pas le reproduire ailleurs.
- **États** : normal, survol, actif (différent du survol), focus clavier visible, désactivé
  lisible qui dit pourquoi (« Complet »). Jamais `outline: none` sans remplaçant.
- **Champ** : libellé visible relié par `for` (jamais le placeholder seul), erreur sous le champ
  liée par `aria-describedby` et qui dit comment corriger, `autocomplete`, police ≥ 16px (sinon
  iOS zoome).
- **Mouvement réduit** : le bloc global coupe les transitions et l'enfoncement de `.btn`,
  `.icon-btn` et `.tag-pill`. Un **nouvel** élément qui bouge au clic s'ajoute à ce bloc ; une
  `@keyframes` n'y est pas coupée : à éviter, ou à couper à la main.
- Icônes : Bootstrap Icons, jamais d'emoji en guise d'icône.

## 11. Responsive

- **Points de rupture du code** (en rem) : 22.5, 30, 36, 47.99, 61.99 / 62 / 62.001, 68.75.
  Réutiliser ceux-là. `61.99rem` doit rester aligné sur `explorer.js`.
- **`html` et `body` sont en `overflow-x: clip`** : un élément trop large ne crée **jamais** de
  barre de défilement, il est **coupé en silence**. Vérifier à 320, 375, 414 et 768 px qu'aucun
  contenu n'est tronqué au bord droit.
- Les boutons passent sur deux lignes sous 30rem (voulu : mieux qu'un libellé tronqué). Entre
  30rem et 48rem, `.btn` reste en `nowrap` : un libellé long peut déborder.
- `.icon-btn` fait 44px seulement sous `@media (pointer: coarse)` : la densité bureau est gardée
  à la souris.
- Une grille d'images utilise `minmax(0, 1fr)` (comme `.grid--2/3/4`) ; une image dans un bloc
  CMS a un `aspect-ratio`. Gros titre : `overflow-wrap: break-word` + `hyphens: auto` (comme
  `.page-title`).
- La barre collante occupe `5rem` (`--tb-sticky-top`) : une ancre a besoin de `scroll-margin-top`.
- `ul` n'a pas de puces (`list-style: none` global).

## 12. Garde-fous contre l'interface générique

- **Pas de liseré coloré** (`border-left` de couleur) ni de fond teinté pour « mettre en valeur »
  un bloc : utiliser la structure (section, titre, ordre). `.compte__encaisser` le fait : ne pas
  l'imiter.
- **Pas de chiffre inventé** : un compteur, une statistique ou un témoignage vient des données.
- **Pas de faux habillage** (fausse barre de navigateur, faux téléphone) autour d'une capture.
- **Pas d'animation d'entrée**, pas de survol qui soulève une carte, pas de carte dans une carte,
  pas de second cadre autour d'une carte Leaflet.
- **Pas de sur-titre en capitales sur chaque section** : un `.eyebrow` reste exceptionnel.
- **Pas de couleur de marque pour décorer** : une couleur sort dans son rôle ou pas du tout.
- Plus d'espace entre deux groupes qu'à l'intérieur d'un groupe. Pas de valeur isolée (14px,
  18px, 30px) : `--space-*` et `--radius-*`.

## 13. Avant de dire « fini »

1. Ouvrir la page dans Chrome sur `https://lespass.tibillet.localhost/` (pas `:8002`), aux quatre
   largeurs. Un changement CSS non vu à l'écran n'est pas vérifié.
2. Chercher ce qui est **coupé** au bord droit (`overflow-x: clip` ne montre rien d'autre).
3. Passer la page au clavier (Tab) : focus visible sur chaque bouton, y compris `.btn-primaire`.
4. Contrôler le contraste des couples texte / fond ajoutés.
5. Activer « réduire les animations » dans le système et vérifier que rien ne bouge plus.
6. Dans le compte rendu : lister tout écart DA / code rencontré, même non corrigé.

## Fichiers de référence

- `references/composants.md` — tous les composants de `V2.css`, avec leur gabarit modèle et
  leurs pièges. À lire avant de créer une classe.
- `references/ecarts-da-code.md` — les écarts DA ↔ code, et les choses du code à ne pas imiter.
- `references/da-v5.md` — le texte de la DA v5 et ses valeurs (dégradés en CSS, contrastes,
  messages, formulaires, badges, mode sombre proposé).

**Maintenance** : si tu modifies un token, un composant ou une règle de `V2.css`, mets ce skill à
jour dans le même commit. Un écart résolu se retire de `ecarts-da-code.md`.
