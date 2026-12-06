# Réseaux sociaux : « Publier maintenant », messages de programmation et description vérifiée / Social networks: "Publish now", scheduling messages and description check

**Date :** 2026-12-04
**Migration :** Non

## Résumé / Summary
**Quoi / What :**
- **Bouton « Publier maintenant »** sur chaque ligne de la liste des publications (`/admin/reseaux_sociaux/publication/`), pour une annonce Instagram ou Mastodon « Prévue » ou « Échec », si l'événement n'a pas commencé. Le clic (htmx) désactive le bouton et affiche un spinner. La ligne repasse « Prévue », avec la date de maintenant, et une tâche Celery (`publier_une_annonce_maintenant`) publie. Le fragment se redemande toutes les 2 s jusqu'à « Publiée · Voir » ou au message d'erreur avec le bouton. Un échec est refusé si une autre annonce du même événement, au même moment et sur le même réseau, est déjà prévue, en cours ou publiée. Pas de doublon avec le moteur : `publier_une_annonce` ne prend que l'état « Prévue », sous verrou. / Per-row "Publish now" button (htmx, spinner, double-click guard, polling until the result), through a Celery task; a failure is refused when another announcement of the same moment exists.
- **Message d'erreur de programmation** : un seul message par événement, avec son nom en lien vers son onglet « Réseaux sociaux », et la liste de ce qui manque. Le message « préparation absente » explique quoi faire. / One error message per event, linking to its tab, listing what is missing.
- **Message de succès** : « Programmation de « X » prévue : N annonce(s). Vous pouvez la vérifier dans la liste des publications » (lien vers la liste, cherchée sur le nom de l'événement). / Success message with a link to the publications list.
- **Images en double écartées** : avant l'envoi (Mastodon et Instagram), une image de la galerie dont le contenu (empreinte SHA-256) est déjà dans la liste n'est pas ajoutée une seconde fois, et ne prend pas de place parmi les 4 (Mastodon) ou les 10 (Instagram). Cas typique : la même photo envoyée comme image principale et dans la galerie (deux noms de fichier, même contenu). Une copie recadrée ou réenregistrée n'est pas détectée. / Gallery images whose content is already in the list are skipped (SHA-256), taking no slot. A cropped or re-saved copy is not detected.
- **Description vérifiée** : si un modèle de texte d'un réseau connecté utilise `{description_courte}` ou `{description_longue}` et que cette description de l'événement est vide, la programmation est refusée. **Les modèles par défaut utilisent `{description_courte}`.** / Programming is refused when a used description is empty; the default templates use the short description.

**Pourquoi / Why :** publier à la main sans attendre la date ni risquer un doublon ; comprendre d'un coup d'œil quel événement n'est pas programmé et pourquoi ; ne pas publier un texte avec un trou à la place de la description. / Publish by hand safely; clear scheduling feedback; no text with a gap.

### Fichiers modifiés / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `Administration/admin/reseaux_sociaux.py` | `PublicationAdmin` : colonne `bouton_publier_maintenant`, `raison_de_ne_pas_publier_maintenant`, `rendre_le_bouton`, routes `publier-maintenant/` (POST) et `etat-du-bouton/` |
| `Administration/templates/admin/reseaux_sociaux/bouton_publier_maintenant.html` | Nouveau : le fragment de la colonne (bouton, suivi, publiée, refus) |
| `Administration/templates/admin/reseaux_sociaux/style_du_bouton_publier_maintenant.html` | Nouveau : le spinner |
| `reseaux_sociaux/tasks.py` | Tâche `publier_une_annonce_maintenant` |
| `reseaux_sociaux/publication.py` | `empreinte_du_contenu` ; les images en double sont écartées (Mastodon et Instagram) |
| `tests/pytest/test_reseaux_sociaux_publication.py` | Doublons écartés sur Mastodon, sans prendre de place parmi les 4 |
| `tests/pytest/test_reseaux_sociaux_instagram_publication.py` | Copie de l'affiche dans la galerie écartée ; les 12 diapositives du test « 10 au plus » ont chacune une teinte différente |
| `reseaux_sociaux/programmation.py` | Message « préparation absente » réécrit ; vérification des descriptions utilisées par les modèles |
| `Administration/admin_tenant.py` | `EventAdmin.save_related` : message d'erreur groupé avec lien, message de succès avec lien |
| `tests/pytest/test_reseaux_sociaux_publier_maintenant.py` | Nouveau : lancement, refus, GET refusé, suivi, liste |
| `tests/pytest/test_reseaux_sociaux_programmation.py` | Descriptions vides utilisées ou non ; modèles remis par défaut dans `setUp` |
| `tests/pytest/test_reseaux_sociaux_textes.py` | Messages de succès et d'erreur de la fiche, avec leurs liens |

---

## Comment tester (à la main) / Manual test

**Avant :** redémarrer Celery (`rsc` dans `lespass_django`) : la nouvelle tâche n'est pas connue de l'ancien worker.

### Test 1 — message de succès
1. Module allumé, Mastodon connecté. Ouvrir un événement publié à venir, avec une description courte.
2. Passer le statut à « Com' à faire », enregistrer.
3. Attendu : « Programmation de « X » prévue : 2 annonce(s). Vous pouvez la vérifier dans la liste des publications ». Le lien ouvre la liste, filtrée sur le nom.

### Test 2 — message d'erreur
1. Depuis la liste des événements, passer en « Com' à faire » un événement dont la fiche n'a jamais été ouverte.
2. Attendu : « Annonces non programmées pour X : » (X en lien vers l'onglet « Réseaux sociaux »), puis la liste : « Les textes Instagram et Mastodon n'ont jamais été préparés… ».
3. Vider la description courte d'un événement, le passer en « Com' à faire » : « La description courte de l'événement est vide, alors que vos modèles de texte l'utilisent… ».

### Test 3 — « Publier maintenant »
1. Liste des publications, ligne « Prévue » Mastodon : cliquer « Publier maintenant ».
2. Attendu : le bouton se grise avec un spinner, puis « Publication en cours… », puis « Publiée · Voir ». Le lien ouvre le post. Double-clic rapide : un seul post.
3. Ligne « Échec » seule pour son moment : même déroulé. Si une annonce « Prévue » existe pour le même moment : message « Une autre annonce de ce moment est déjà prévue ou publiée : utilisez sa ligne. »
4. Événement commencé : pas de bouton (tiret).
5. Celery arrêté : le suivi tourne ; l'annonce part au prochain passage du moteur (10 min au plus), puisque sa date est maintenant.

### Test 4 — images en double
1. Un événement dont l'image principale est aussi envoyée dans la galerie (même fichier), plus une autre image de galerie.
2. « Publier maintenant » sur son annonce Mastodon.
3. Attendu : le post a 2 images, pas 3.

### Tests automatiques
`docker exec lespass_django bash -c "ulimit -v 8000000; timeout 900 poetry run pytest tests/pytest/ -q -k reseaux_sociaux"`
