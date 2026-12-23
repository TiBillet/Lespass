# Création d'un espace en 4 étapes / Create a venue in 4 steps

**Date :** 2026-12-22
**Migration :** Non
**Documentation :** https://doc.tibillet.coop/docs/creer-un-espace-pour-mon-collectif

## Résumé / Summary
**Quoi / What :** Créer son espace ne demande plus que 4 étapes au lieu de 7 : votre identité, le code reçu par e-mail, votre lieu, la création. L'adresse se choisit sur la carte et reste facultative. La recherche dans le recensement national des tiers-lieux est retirée, ici et dans la proposition d'évènement.
/ Creating a venue now takes 4 steps instead of 7. The address is picked on the map and is optional. The national third-places directory search is removed, here and in event proposals.

**Pourquoi / Why :** Le parcours était trop long et trop compliqué. Le logo, les textes et les évènements se remplissent mieux dans l'administration.
/ The flow was too long and complicated. Logo, texts and events are better filled in the admin.

### Fichiers modifiés / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `onboard/views.py`, `urls.py`, `serializers.py` | L'étape « Votre lieu » prend l'adresse et lance la création. Étapes adresse, présentation et évènements retirées. |
| `onboard/templates/onboard/` | 4 écrans, une seule saisie de l'e-mail, panneau à jour. |
| `BaseBillet/views.py`, `event_wizard/_form_lieu.html`, `_form_carte.html` | Recherche Tiers-Lieux retirée de la proposition d'évènement. |
| `BaseBillet/services/`, `BaseBillet/static/js/tierslieux_search.js` | Supprimés. |
| `onboard/tests/`, `tests/pytest/test_event_wizard_*.py` | Tests adaptés. |

### Captures / Screenshots
![L'étape « Votre lieu » : nom, adresse web et adresse sur la carte](images/2026-12-22-wizard-court/01-votre-lieu.jpg)
![La première étape, avec une seule saisie de l'e-mail](images/2026-12-22-wizard-court/02-identite.jpg)

---

## À faire au moment de la mise en production
La page de doc décrit encore les 7 étapes, car la production les affiche. À la mise en ligne :
- introduction : « en 7 étapes » devient « en 4 étapes » ;
- étape 1 : retirer « Confirmation de l'email » et refaire la capture ;
- étape 3 : retirer le recensement national, ajouter l'adresse facultative et le bouton **Créer mon espace** ;
- supprimer les étapes 4, 5 et 6, puis renuméroter la création en « Étape 4 / 4 » ;
- « La suite » : dire que le logo, les textes et les évènements s'ajoutent depuis l'administration ;
- ajouter alors la section `### Documentation` dans ce fichier.

## Comment tester (à la main)
### Test 1 : création sans adresse
1. Ouvrir `https://tibillet.localhost/onboard/`.
2. Remplir l'identité, puis saisir le code (en dev, n'importe quel code de 6 chiffres passe).
3. Donner un nom. L'adresse web se remplit toute seule.
4. Cliquer sur **Créer mon espace**. La page d'attente s'affiche, puis le lien vers l'admin.

### Test 2 : adresse
1. Chercher une adresse ou cliquer sur la carte : rue, code postal et ville se remplissent.
2. Vider seulement la rue, puis valider : le message « Adresse incomplète » s'affiche.
3. Vider les trois champs, puis valider : l'espace est créé sans adresse.

### Test 3 : ancien brouillon
Un brouillon arrêté sur « Adresse », « Présentation » ou « Évènements » reprend à « Votre lieu ».

### Test 4 : proposition d'évènement
Sur `/event/wizard/place/`, chercher un lieu inconnu : le message « Aucune adresse ne correspond à
votre recherche. » s'affiche. « Créer un nouveau lieu » mène toujours à la carte.
