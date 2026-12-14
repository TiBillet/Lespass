# Composants de `V2.css` — catalogue

Relevé le 2026-12-14 sur `pages/static/V2/css/V2.css`. Avant de créer une classe, chercher ici,
puis dans le code : `rg -n "^\.nom" pages/static/V2/css/V2.css`. Les sections de `V2.css` ont un
titre en capitales dans un bandeau `/* ===== */` : `rg -n "^   [A-Z]" pages/static/V2/css/V2.css`.

« Modèle » = un gabarit qui l'utilise déjà correctement, à recopier.

## Boutons

| Classe | Usage | Modèle | Pièges |
|---|---|---|---|
| `.btn btn-primaire` | Action principale, un seul par bloc. Bleu clair `--button-primary-fond`, texte encre. | `vues/compte/index.html` (« Recharger ») | Pas d'anneau de focus propre (voir SKILL.md §8). |
| `.btn btn-primary` | Idem, nom Bootstrap, utilisé par le chrome partagé et les autres skins. | — | Ne pas convertir en `.btn--*`. |
| `.btn btn--primary` | Variante BEM définie, **jamais utilisée** dans les gabarits. | — | Pas d'état actif. |
| `.btn btn--secondary` | Action répétée dans des cartes côte à côte. | cartes d'offre | — |
| `.btn btn--outline` | Action d'appoint à côté d'un primary. | — | Bordure `--color-border-strong` (sous 3:1). |
| `.btn btn--outline-primary` | « Ajouter », « Proposer un évènement ». | — | « ÉCART ASSUMÉ » commenté dans le code ; bordure bleue à 1,6:1. |
| `.btn btn--tertiary` | Action d'appoint ambre clair (« Ajouter un évènement », « En savoir plus », « Initier un paiement »). | `vues/agenda.html`, `cotton/V2/event_card.html` | Fond en hex en dur (`#fbd99c`) ; pas d'anneau de focus propre. |
| `.btn--sm` | Petit bouton. | — | Même hauteur pour tous les boutons d'une ligne. |
| `.btn-wrap` > `.btn--grad` | Les appels du pied de page, style brutaliste (Unbounded 900, capitales). **Réservé au pied de page.** | `partials/footer.html` | Exige `--halo` sur `.btn-wrap`, `.btn--grad__next_background`, `.tcard__v`, `.btn--grad-content`. Le gabarit écrit les dégradés en `style=""` hex. |
| `.icon-btn` | Bouton icône. | barre utilisateur | 44px seulement sous `(pointer: coarse)`. Libellé `aria-label` obligatoire. |
| `.link` | Lien dans un texte ou un pied de carte. | — | Toujours souligné ; pas d'état actif. Peut se poser sur un `<button>`. |

## Titres et mise en page

| Classe | Usage | Notes |
|---|---|---|
| `.page-title` | Le seul gros titre de page (Unbounded 800, `--text-display`). | `overflow-wrap: break-word` + `hyphens: auto`. |
| `.page-intro` | Chapeau sous le titre. | `max-width: 62ch`, piton. |
| `.eyebrow` | Petite ligne en capitales au-dessus d'un titre. | Neutre, à garder exceptionnel. |
| `.section`, `.section-head`, `.section__title` | Titre de section (Unbounded 500). | `.section__title .num` = numéro sur la ligne du titre (pages CMS, compteur CSS). |
| `.grid--2`, `--3`, `--4` | Grilles. | Déjà en `minmax(0, 1fr)`. |
| `.visually-hidden` | Texte pour lecteur d'écran seulement. | — |
| `.ink-center-fix` | Correction optique d'un glyphe (2px). | — |

## Cartes et blocs

| Classe | Usage | Notes |
|---|---|---|
| `.card`, `.card--pad` | Carte générique. | `--radius-m`. Jamais une carte dans une carte. |
| `.offer-card` (+ `__title`, `__price`, `__footer`, `__cover`) | Offre : adhésion, ressource, pass. | `__title` en Unbounded 18px (écart). |
| `.event-card` | Événement de l'agenda. | Méta en `--color-text-faint` (sous l'AA). |
| `.service-card`, `.info-card` | Raccourcis et encarts d'information. | — |
| `.module` | Module repliable de « Mon espace », sur `<details>` natif. | Sans JS, accessible au clavier. |
| `.me-card` + `.tcard` | Solde et carte TiBillet. | Voir SKILL.md §7. `.talisman` = code mort. |
| `.callout` (+ `__title`, `__text`, `--erreur`) | Encart, message, invitation. Bordure tiretée. | Pas d'icône ni de `role` intégrés : les ajouter. `--erreur` bordé en letchi (écart). |

## Étiquettes, filtres, progression

| Classe | Usage | Notes |
|---|---|---|
| `.badge` + `--neutral`, `--dark`, `--compteur`, familles `--green/slate/mauve/gold/terracotta/teal/olive/indigo` | Catégories neutres (`--cat-*`). | Jamais une couleur de marque. `--compteur` est bleu (`--color-primary`). |
| Tags du lieu | `style="{{ tag.style_attr }}"` | Couleur choisie par le lieu (`BaseBillet/models.py`), texte noir ou blanc calculé. Ne pas la remplacer. |
| `.tag-pill` + `.is-active` | Filtre. | Lien + `aria-current="true"` (`vues/agenda.html`). Actif : fond encre, texte blanc (non gras). |
| `.filters-row`, `.filter-tabs` | Rangée de filtres, onglets. | — |
| `.progress-track` | Barre de progression. | Ajouter une valeur en texte (`visually-hidden` au minimum). |
| `.timeline` (+ `-item`) | Frise. | — |
| `.avatar` + `--sm/--md/--lg` | Avatar sans photo. | Fond `--color-avatar` ; `--color-primary` ailleurs. |

## Formulaires

| Classe | Usage | Notes |
|---|---|---|
| `.search-input` | Recherche en pilule. | Police ≥ 16px. |
| `.checkbox-line` (+ `.box`) | Case à cocher, ligne entière cliquable. | Case de 20px, bordure à 1,35:1 (la DA veut 24px et `#988264`). |
| `.compte .form-control` | Champs de « Mon espace ». | Bordure `--color-border-strong` (sous 3:1). Ailleurs : Bootstrap. |

## Ce qui n'existe pas (à ne pas croire existant)

- Pas de composant « message » complet (icône + titre + teinte) : partir de `.callout`.
- Pas de bordure de champ conforme à la DA (`#988264`).
- Pas de mode sombre (`shell.html` force `data-bs-theme="light"`).
- `.btn--signature` : seulement des règles d'appui et de focus, **pas de style de base**.
- `V2-reserve.css` : composants de maquette (programme jour par jour, cloche de notifications,
  glisser-déposer…) **chargés par aucun gabarit**. Les rebrancher = les déplacer dans `V2.css`,
  avec accord.
