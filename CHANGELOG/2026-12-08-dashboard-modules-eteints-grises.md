# Tableau de bord : les modules éteints restent affichés, grisés / Dashboard: switched-off modules stay visible, greyed out

**Date :** 2026-12-08
**Migration :** Non

## Resume / Summary
**Quoi / What :** Le tableau de bord n'a plus de repli « Découvrir plus de modules ». Tous les modules
sont affichés. Dans chaque domaine, les modules allumés viennent d'abord ; les modules éteints suivent,
grisés, avec leur interrupteur. Une carte éteinte n'a plus de bouton « Ouvrir ». Les gris du tableau
de bord passent de `base-400` à `base-600`, et les boutons verts à texte blanc de `primary-600` à
`primary-700`, pour atteindre le contraste WCAG AA.
Le haut de page est allégé : l'encart « Une idée de module ? », le titre et le sous-titre « Tableau de
bord » (déjà dans la barre haute et le menu) et le titre « Besoin d'un coup de main ? » sont retirés.
L'encart d'aide mentionne désormais la proposition d'idée, avec des marges réduites.
/ The dashboard no longer folds switched-off modules. Every module is shown: lit ones first in each
domain, then the off ones, greyed out. An off card has no "Open" button. Dashboard greys move from
`base-400` to `base-600`, and white-on-green buttons from `primary-600` to `primary-700`, to meet WCAG AA.
The top of the page is lighter: the "module idea" call-out, the dashboard title and subtitle, and the
help block title are gone; the help block text now mentions suggesting an idea, with tighter spacing.

**Pourquoi / Why :** Un lieu ne voyait pas les modules qu'il n'avait pas activés, sauf s'il pensait à
ouvrir le repli. Le tableau de bord sert aussi à faire découvrir les modules. Les textes gris mesuraient
2,6:1 sur le fond papier, et les boutons verts 2,6:1 et 3,4:1 : tous sous le seuil AA de 4,5:1.
Une tireuse éteinte, désormais visible, affichait « Ouvrir le kiosque » alors qu'il n'y a rien à ouvrir.
/ Venues could not see the modules they had not switched on. Grey texts and green buttons were below AA.
An off tap module, now visible, showed an "Open kiosk" button with nothing to open.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `Administration/admin/dashboard.py` | Tri « allumés d'abord » et drapeau `eteinte` par carte dans `_grouper_les_cartes_par_domaine` ; nouvelle fonction `_la_carte_est_allumee` ; pas de lien d'ouverture sur un module générique éteint (`_build_modules_context`) ; suppression de la cascade (`PAS_DE_LA_CASCADE_MS`, `delai_ms`) et de la pastille (`_compter_les_cartes_eteintes`, `modules_eteints`) |
| `Administration/templates/admin/dashboard.html` | Suppression de l'interrupteur « Découvrir plus de modules », de l'état Alpine, de la cellule « Aucun module activé ici », de l'encart « Une idée de module ? » et de l'en-tête « Tableau de bord » |
| `Administration/templates/admin/service.html` | Titre « Besoin d'un coup de main ? » retiré ; texte complété par « ou pour proposer une idée » ; `role="region"`, `aria-label` et `data-testid="dashboard-aide"` ; padding vertical 24 → 16 px (`px-6 py-4`) |
| `Administration/templates/admin/index.html` | Écart entre l'encart d'aide et les modules 32 → 24 px (`gap-6`) |
| `Administration/templates/admin/partials/dashboard_module_card.html` | `tb-carte-off` suit l'état du module (`carte.eteinte`), et non plus l'existence d'une page. Une caisse en V1 n'est donc plus grisée |
| `static/css/tibillet-admin.css` | Suppression du CSS du repli et de la cascade ; six textes gris passent en `base-600` (nom d'une carte éteinte, description, note, sous-titres, compteur) ; `.tb-carte-ouvrir` en `primary-700` plein ; suppression du CSS de l'encart idée (`.tb-cta*`) |
| `tests/pytest/test_admin_tableau_de_bord.py` | Tests du tri, du grisé dans le HTML et de la caisse V1, à la place des tests de la cascade et de la pastille ; l'encart d'aide invite à proposer une idée |
| `tests/pytest/test_verrou_moteur_legacy.py` | Retrait des vérifications de la pastille « Découvrir » ; une tireuse éteinte d'un lieu v2 n'a pas de lien « Open kiosk » |

---

## Comment tester (a la main) / Manual test

### Test 1 — scenario nominal
1. Se connecter à l'admin de `https://lespass.tibillet.localhost/admin/`.
2. Vérifier qu'il n'y a plus de ligne « Découvrir plus de modules ».
3. Dans le domaine « Réseau » : Fédération et Monnaies (allumés) apparaissent avant Newsletter et
   Réseaux sociaux (éteints).
4. Les cartes éteintes ont un fond papier, une bordure en pointillés, une icône et un nom gris, mais
   restent lisibles.

### Test 2 — allumer / éteindre
1. Allumer « Newsletter » avec son interrupteur, confirmer dans la modale.
2. Après le rechargement, la carte passe en tête du domaine « Réseau » et n'est plus grisée.
3. L'éteindre : elle repasse après les modules allumés, grisée.

### Test 3 — bouton « Ouvrir »
1. Tireuses connectées éteinte : pas de bouton « Ouvrir le kiosque » sur sa carte.
2. L'allumer : le bouton apparaît. Caisse allumée : « Ouvrir la caisse » reste en place.
3. « Ouvrir la caisse » a un vert plus foncé, texte blanc bien lisible.

### Test 3 bis — haut de page
1. Plus d'encart « Une idée de module ? », plus de titre ni de sous-titre « Tableau de bord » dans la page.
2. L'encart d'aide n'a plus de titre. Son texte finit par « ou pour proposer une idée ».

### Test 4 — page d'un domaine
1. Cliquer sur le titre d'un domaine.
2. Même ordre : modules allumés d'abord, éteints ensuite, grisés.

### Verifs automatiques
- `docker exec lespass_django poetry run pytest tests/pytest/test_admin_tableau_de_bord.py tests/pytest/test_verrou_moteur_legacy.py -q`
- Contraste mesuré dans Chromium (Playwright) le 2026-12-08 : textes gris à 5,6–6,5:1, bouton « Ouvrir » à 4,8:1.
