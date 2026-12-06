# Nouvelle adresse de la documentation / New documentation address

**Date :** 2026-12-04
**Migration :** Non

## Resume / Summary
**Quoi / What :** tous les liens vers la documentation pointent vers
`https://notes.liiib.re/docs/a65fc672-d634-4f49-bec3-212439df49eb/` au lieu de
`https://tibillet.github.io/documentation_v3/`. Les anciens liens profonds (CGU, adhésions,
Stripe, caisse, fédération, fiches fonctionnalités du site vitrine) pointent tous vers la racine
de la nouvelle doc.
/ All documentation links now point to the new notes.liiib.re page. Former deep links all point
to the root of the new documentation.

**Pourquoi / Why :** la documentation a déménagé sur Docs (notes.liiib.re).
/ The documentation moved to Docs (notes.liiib.re).

L'adresse est écrite une seule fois : `DOCUMENTATION_URL` dans `TiBillet/settings.py`.
Python la lit avec `settings.DOCUMENTATION_URL`. Les gabarits la lisent avec
`{{ DOCUMENTATION_URL }}`, grâce au context processor `documentation_context`. Les deux rendus
sans requête (mail Celery d'onboarding, composant Stripe de l'admin) reçoivent la valeur dans
leur contexte. Dans les textes traduisibles, l'URL sort du msgid : c'est la variable
`{{ DOCUMENTATION_URL }}`. Le msgid « melting funds » devient un msgid français.
/ The address is written once, in `TiBillet/settings.py` (`DOCUMENTATION_URL`). Python reads
`settings.DOCUMENTATION_URL`, templates read `{{ DOCUMENTATION_URL }}` through a context
processor. Renders without the request get it in their context. Translatable strings no longer
contain the URL.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `TiBillet/settings.py` | Nouvelle constante `DOCUMENTATION_URL` + context processor déclaré dans `TEMPLATES` |
| `BaseBillet/context_processors.py` | Nouveau `documentation_context` → `{{ DOCUMENTATION_URL }}` |
| `seo/features.py`, `seo/views.py` | `DOC_BASE` supprimé ; les 10 `doc_url` et `softwareHelp` lisent `settings.DOCUMENTATION_URL` |
| `Administration/admin/help_messages_dictionnary.py` | 5 liens d'aide de l'admin → `settings.DOCUMENTATION_URL` |
| `Administration/admin/products.py` | Le composant Stripe passe `DOCUMENTATION_URL` (rendu sans requête) |
| `onboard/tasks.py` | Le mail « prêt » passe `DOCUMENTATION_URL` (tâche Celery, sans requête) |
| `seo/templates/seo/base.html`, `landing.html`, `partials/tibillet_community_links.html` | Lien « Documentation » du site vitrine |
| `Administration/templates/admin/service.html` | Bouton documentation de l'admin |
| `Administration/templates/admin/product/product_list_before.html` | Correction : le cadre « contrôle Stripe » de la liste des produits était vide (des espaces entre `component` et `endcomponent` remplaçaient le texte du composant) |
| `Administration/templates/admin/product/checkstripe_component.html` | Lien sous le contrôle Stripe (l'URL n'est plus dans un `{% trans %}`) |
| `onboard/templates/onboard/steps/01_identity.html`, `06_launch.html`, `emails/ready.html` | Liens de l'embarquement et du mail « prêt » |
| `BaseBillet/templates/commun/partials/error_useful_links.html` | Liens utiles des pages d'erreur |
| `BaseBillet/templates/commun/offcanvas/contact.html` | Lien doc du formulaire de contact (msgid modifié) |
| `BaseBillet/templates/fonctionnel/partials/scan_carte_lier.html` | Lien CGU à la liaison de carte (msgid modifié) |
| `BaseBillet/templates/htmx/views/my_account/tirelire_remboursement.html`, `pages/templates/pages/V2/vues/compte/index.html` | Lien « monnaie fondante » (msgid modifié, en français) |
| `tests/pytest/test_pages_appel_action.py` | URL d'exemple du bloc « appel à l'action » |

---

## Comment tester (a la main) / Manual test

### Test 1 — liens visibles
1. Site vitrine (schéma public) : menu « Documentation » et bouton de la page d'accueil.
2. Admin d'un lieu : bouton documentation, aide des adhésions, contrôle Stripe d'un produit.
3. Mon compte → tirelire : lien « monnaie fondante ».
4. Offcanvas contact : lien « documentation ».
5. Scan d'une carte vierge → « les conditions générales ».
6. Onboarding : étape identité (CGU) et étape lancement.
7. Attendu : chaque lien ouvre `https://notes.liiib.re/docs/a65fc672-…/`.

### Test 2 — traductions
Les msgid du contact, de la liaison de carte et de la monnaie fondante ont changé.
Après le workflow i18n (mainteneur), vérifier ces 3 textes en anglais.

### Verifs
- `rg 'documentation_v3' -g '!CHANGELOG/**' -g '!TECH_DOC/**' -g '!locale/**'` → seulement un commentaire historique dans `Customers/middleware.py`.
- `rg 'notes.liiib.re/docs'` → seulement `TiBillet/settings.py` (et l'URL d'exemple du test d'appel à l'action).
- Changer `DOCUMENTATION_URL` dans settings, relancer le serveur : tous les liens suivent.
