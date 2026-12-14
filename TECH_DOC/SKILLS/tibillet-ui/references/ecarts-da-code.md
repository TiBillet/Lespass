# Écarts connus entre la DA v5 et le code

**Règle** : pour écrire du code, `pages/static/V2/css/V2.css` fait foi. Ces écarts ne se
« corrigent » pas de sa propre initiative : on les signale au mainteneur, qui tranche. Quand un
écart est résolu, retirer sa ligne de ce fichier.

Relevé le 2026-12-14. Les numéros de ligne de `V2.css` bougent : chercher le sélecteur avec
`rg -n`. Les points marqués « déduit » viennent de la lecture des CSS, pas d'un test à l'écran.

## 1. Boutons

| Sujet | DA v5 | Code |
|---|---|---|
| Couleur du primary | Rose `#fb4f7c`, survol `#fa99b2`, actif `#fa3166`, texte encre | Bleu : `--button-primary-fond` = `--loseyan-button-fond #86ceff`, survol `#a5d7f9`. Les roses existent en tokens (`--letchi-button-*`), non branchés. |
| Classe du primary | `.btn--primary` | `.btn-primaire` (24 usages dans V2) ; `.btn--primary` n'est utilisée nulle part. Les trois variantes n'ont pas les mêmes états (actif / focus / désactivé). |
| Primary actif | Différent du survol | `--loseyan-button-active` = `#a5d7f9`, **identique au survol**. |
| Anneau de focus | `3px solid` encre, à 2px | Global : `2px solid var(--color-link)`, mais écrit en `:where()` (spécificité nulle). **Déduit** : le `.btn:focus-visible` de Bootstrap (`outline: 0`) le bat sur `.btn-primaire`, `.btn--secondary`, `.btn--outline`, `.btn--tertiary`, qui n'auraient pas d'anneau au clavier. Seuls `.btn--primary`, `.btn-primary`, `.btn--outline-primary`, `.btn--signature`, `.btn--grad-chaud` et les boutons du compte le reposent. |
| Désactivé | Fond `#f2f0ea`, texte `#584854`, bordure `#ded7cd` | `.btn:disabled { opacity: 0.5 }` ; primary désactivé en fond encre, texte blanc. Contraste à 0,5 non mesuré. |
| Hauteur | 38px | `padding: 10px 18px`, sans hauteur fixe. |
| Bordure de l'outline | `#988264` (3,5:1) | `--color-border-strong` `#ded7cd` (sous 3:1). |
| `.btn--outline-primary` | — | Bordure `--color-primary` (bleu clair) à 1,6:1 sur Papier, alors que son commentaire promet 3:1. |
| « Recharger » (signature) | `.btn--signature` : fond `--grad-fete` + volutes, texte noir 19px gras, halo | `.btn--signature` n'a **aucune règle de base**. « Recharger » utilise `.btn btn-primaire`. |
| Pied de page | Trois appels, Unbounded 900 24px | Deux actifs (« Faire un don » est en commentaire dans `footer.html`). Taille 16 à 20px (24px passait sur deux lignes à 375px). Dégradés écrits en `style=""` hex dans le gabarit, pas les classes `.btn--grad-*`. |
| Lien actif | Encre, soulignement 2px | `.link` n'a pas d'état actif. |
| Filtre actif | Fond encre, texte blanc **gras**, `aria-pressed` | Fond encre, texte blanc non gras, `aria-current="true"` sur un lien (correct pour un lien). |

## 2. Typographie et chiffres

| Sujet | DA v5 | Code |
|---|---|---|
| Graisse des titres | Unbounded Black 900 / ExtraBold 800 | `.page-title` 800, `.section__title` 500 (justifié en commentaire), `h1-h4` 700, `.tb-bloc__titre` 500. 900 seulement sur `.btn--grad`. |
| Unbounded hors titres | Jamais | `.offer-card__title` (18px), `.tb-pastille`, `.tcard`. |
| Solde | « En dégradé chaud » | `.me-card__amount` : Luciole 700, encre, `tabular-nums` ; refus motivé du texte en dégradé. |
| Texte discret | Gris 50 % interdit pour du texte | `--color-text-faint` utilisé 21 fois (`.event-card__meta` 13px, `.module__count`, date…), à 3,7:1. |

## 3. Couleur

| Sujet | DA v5 | Code |
|---|---|---|
| Couleur primaire | Letchi = action principale | `--color-primary` = bleu clair : avatar, `.badge--compteur`, `--tb-accent`, `--bs-primary`. |
| Tags | Catégories neutres, collection choisie par le lieu | Neutres `--cat-*` pour les badges ; les **tags** portent une couleur libre du lieu en `style=""` (`tag.style_attr`, repli `#0dcaf0`). |
| Collections de badges | 4 collections (palettes Létireuz et pastel) au choix du lieu | Absentes du skin V2. Une palette pastel existe dans `static/css/tibillet-admin.css` (admin), contenu non contrôlé. |
| Rôles `--action`, `--succes`… | Définis | Absents : `--color-primary`, `--color-link`, variantes `*-text`. |
| `--grad-nuit` | Linéaire 120° (composition) + radial (ambiance) | Défini deux fois dans `V2.css` : linéaire `160deg` puis radial. Le second gagne partout : le linéaire est inatteignable. |
| `--grad-chaud` | `#e93363 → #e9b322` | Part de `--letchi-fond`. Écart invisible, voulu pour le contraste. |

## 4. Messages, champs, mode sombre

| Sujet | DA v5 (proposition) | Code |
|---|---|---|
| Messages | `.msg--erreur/succes/info/alerte`, erreur en brique `#922220`, icône + titre + teinte | `.callout` (bordure tiretée) et `.callout--erreur` bordé en `--letchi-text` (la DA interdit Letchi pour une erreur). Ailleurs : `.alert alert-info` Bootstrap (`vues/reseau.html`). Toasts partagés `text-bg-success/danger/info/warning`, qui ne se ferment pas seuls (conforme). |
| Champs | Bordure `#988264`, 44px, erreur 2px `#922220` + `aria-invalid` | Bootstrap ; `.compte .form-control` en `--color-border-strong` (sous 3:1). |
| Case à cocher | 24px, bordure `#988264` | `.checkbox-line .box` : 20px, bordure 1,35:1. |
| Mode sombre | Palette complète | Aucun ; `shell.html` force `data-bs-theme="light"`. |

## 5. Volutes

| Fichier | DA | Servi (`static/fond/`) |
|---|---|---|
| `tibillet-volutes-fond-sable.svg` | Opacité **0,04** | Opacité **0,06** (valeur que `README-volutes.md` réserve au mode sombre). Même fichier (md5) que `scan-app/.../tibillet-volutes-fond-nuit.svg`. |
| Volutes blanches de la carte | 0,17 (0,2 sur bouton) | Idem dans le code. **`README-volutes.md` dit 0,04 : il est faux.** |

## 6. Dans le code, à ne pas imiter

Ce sont des modèles qu'un agent pourrait recopier en croyant bien faire.

- **Liseré coloré + fond teinté** : `.compte__encaisser { background: #e8f2f9; border-left: 4px solid var(--color-link); }`.
- **Hex en dur dans des règles** : `#d0a021`, `#30698e`, `#e8e4db`, `#fbd99c`, `#000`, et les dégradés de `footer.html`.
- **`ease` par défaut** : `transition: 0.2s` (boutons primary, `.btn--tertiary`…) et `.35s ease` (`.btn--grad`).
- **Zanana en fond de bouton d'action** (« Initier un paiement »).
- **`.talisman`** : carte en dégradé sans volutes, utilisée par aucun gabarit. La vraie carte est `.tcard`.

## 7. Commentaires périmés dans `V2.css`

Ils décrivent un primary « fond encre, libellé blanc, liseré letchi » ou du letchi qui n'est plus
dans le code. Ne pas s'y fier :

- `:root`, au-dessus de `--color-action-hover` : « Bouton principal : fond encre, libellé blanc, letchi en liseré » ;
- au-dessus de `.btn--outline` : « (fond encre, libellé blanc, liseré letchi) » ;
- section « Mon espace : paiement par QR code » : « .btn-primary est ENCRE en V2 » ;
- section « BOUTONS DES BLOCS » : « même dessin que .btn--primary : fond encre, libellé blanc » ;
- pont Bootstrap : « 234, 59, 105 = --letchi-fond », alors que le triplet vaut `134, 206, 255` (bleu) ;
- au-dessus de `.badge--compteur` : « Letchi assumé », alors qu'il est bleu ;
- pied de page : « Faire un don » décrit en « fond encre » et « bouton blanc cerné » ;
- « Seul !important restant », alors que `.btn--grad` en porte d'autres ;
- commentaire de contraste en tête de `:root` : « 3,0 à 3,9:1 selon la teinte », faux pour zanana (1,8) et violet (4,5).
