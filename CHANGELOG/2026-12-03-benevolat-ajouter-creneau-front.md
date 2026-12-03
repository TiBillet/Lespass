# Bénévolat : ajouter un créneau depuis la page publique / Volunteering: add a slot from the public page

**Date :** 2026-12-03
**Migration :** Non

## Résumé / Summary
**Quoi / What :** sur la page publique d'un planning, l'équipe du lieu voit un bouton « + » dans
l'en-tête de chaque jour. Il ouvre une fenêtre « Ajouter un créneau » avec les mêmes champs que
l'admin : tâche, début, fin, nombre de postes. La tâche se choisit dans la liste des tâches
existantes, ou se crée dans la fenêtre (« + Ajouter une nouvelle tâche » : nom et consignes).
Un seul envoi crée la tâche et le créneau. Un nom de tâche déjà pris (majuscules ignorées)
réutilise la tâche existante. Un lien renvoie vers la fiche du planning dans l'admin pour les
besoins récurrents.
/ Venue admins get a "+" button on each day header of the public planning. It opens an "Add a
slot" dialog with the admin fields. The task is picked from the list or created on the fly
(name and notes). One submit creates both. An existing task name is reused.

**Pourquoi / Why :** ajouter un besoin ponctuel sans quitter le planning ni passer par l'admin.
/ Add a one-off need without leaving the planning page.

### Fichiers modifiés / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `booking/views_benevolat.py` | `NouveauCreneauSerializer`, actions `ajouter_un_creneau` (GET fenêtre, POST création) et `champ_de_la_tache` (bascule liste / nouvelle tâche) |
| `booking/urls.py` | Routes `benevolat/<slug>/ajouter-un-creneau/` et `.../champ-tache/` |
| `booking/benevolat.py` | `construire_le_planning` renvoie `user_est_admin` |
| `booking/templates/booking/benevolat/partials/ajouter_un_creneau.html` | Nouveau : la fenêtre |
| `booking/templates/booking/benevolat/partials/champ_de_la_tache.html` | Nouveau : le bloc « Tâche » (liste ou nouvelle tâche) |
| `booking/templates/booking/benevolat/partials/bouton_ajouter_un_creneau.html` | Nouveau : le bouton « + » d'un jour |
| `booking/templates/booking/benevolat/partials/grille.html`, `jours_mobile.html` | Inclusion du bouton « + » |
| `booking/static/booking/css/benevolat.css` | Style du bouton « + », des `select` / `textarea` et des heures côte à côte |
| `tests/pytest/test_benevolat_ajouter_creneau.py` | Nouveau : 13 tests |
| `tests/e2e/test_benevolat_flow.py` | 3 tests E2E : nouvelle tâche (desktop, bascule du bloc), erreur 422 dans la fenêtre, ajout en vue mobile (375 px) |

---

## Comment tester (à la main) / Manual test

### Test 1 — tâche existante
1. Se connecter en admin du lieu, ouvrir `/booking/benevolat/bar-associatif/`.
2. Cliquer sur le « + » d'un jour (grille desktop, puis vue mobile sous 760 px).
3. Vérifier le titre « Ajouter un créneau : <jour> » et le lien « l'admin » (fiche du planning).
4. Choisir une tâche, 18:00 → 21:00, 2 postes, « Ajouter le créneau ».
5. Attendu : la fenêtre se ferme, toast « Créneau ajouté. », le créneau apparaît ce jour-là.

### Test 2 — nouvelle tâche
1. « + » d'un jour, puis « + Ajouter une nouvelle tâche » : le select est remplacé par nom + consignes.
2. « ← Choisir une tâche existante » remet la liste ; revenir sur « nouvelle tâche ».
3. Nom « Accueil », consignes « Badge à l'entrée », heures vides (journée), 1 poste.
4. Attendu : toast « Nouvelle tâche créée », la ligne « Accueil » apparaît dans la grille, consignes affichées.
5. Refaire avec le nom « ACCUEIL » : toast « avec la tâche qui existait déjà », pas de doublon dans l'admin des tâches.

### Test 3 — erreurs
- Une seule heure remplie → message dans la fenêtre, rien créé.
- Nouvelle tâche sans nom → message, le bloc « nouvelle tâche » reste affiché avec les consignes saisies.
- Aucune tâche choisie → « Choisis une tâche. »

### Test 4 — droits
- Visiteur anonyme ou compte non admin : aucun bouton « + » ; les routes répondent 403.

### Playwright
- `make e2e-visible benevolat` (ou `make e2e ARGS="tests/e2e/test_benevolat_flow.py -k 'creneau or erreur_de_saisie'"`).

### Limite connue
- Le « + » n'existe que sur les jours affichés, c'est-à-dire les jours qui ont déjà au moins un
  besoin. Pour un jour vide, passer par l'admin.
