# Invitation au bénévolat sur la page d'un évènement / Volunteering invitation on the event page

**Date :** 2026-12-13
**Migration :** Oui — `BaseBillet/0257_event_invitation_benevolat` (ajout de `Event.afficher_invitation_benevolat`, coché par défaut).
`docker exec lespass_django poetry run python manage.py migrate_schemas --executor=standard`

## Résumé / Summary
**Quoi / What :** la page d'un évènement affiche « Je veux être bénévole sur cet évènement » à côté du bouton de réservation quand un planning bénévole actif a un créneau à venir le même jour. Le bouton ouvre le planning sur la semaine de l'évènement. Il y a un bouton par planning concerné. Une case de la fiche évènement, « Afficher une invitation au planning bénévole » (cochée par défaut), permet de le retirer.
/ The event page shows an "I want to volunteer" button when an active volunteer planning has an upcoming need on the same day. One button per planning; a checkbox on the event form turns it off.

**Pourquoi / Why :** le planning bénévole montre déjà les évènements de chaque jour. Le chemin inverse invite le public à venir aider le jour d'un évènement.
/ The planning already lists each day's events; this is the reverse path.

### Règles
- Même jour : la règle des jours est celle du planning (`jours_ou_afficher_un_evenement`). Un évènement de moins de 24 h compte pour son jour de début.
- Seulement si le planning est actif, si le créneau n'est pas terminé, si le module bénévolat est allumé, et si la case de l'évènement est cochée.
- Le bouton est visible aussi sans être connecté. Le planning demande la connexion au moment de s'inscrire.
- Pas d'évènement fédéré (venu d'un autre lieu) : les plannings sont ceux du lieu.
- Fiche évènement (admin) : la case est dans le bloc « Publish ». Elle est masquée quand le module bénévolat est éteint.

### Fichiers modifiés / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/models.py` | Champ `Event.afficher_invitation_benevolat` |
| `BaseBillet/migrations/0257_event_invitation_benevolat.py` | Migration du champ |
| `booking/benevolat.py` | `plannings_qui_cherchent_du_monde_pour_l_evenement()` |
| `BaseBillet/views.py` | `EventMVT.retrieve` : contexte `plannings_benevoles_de_l_evenement` |
| `Administration/admin_tenant.py` | Champ dans le bloc « Publish » ; `get_fieldsets` le retire si le module bénévolat est éteint |
| `pages/templates/pages/classic/partials/evenement_invitation_benevolat.html` | Nouveau partial (bouton(s)) |
| `pages/templates/pages/classic/vues/evenement.html` | Inclusion (`btn btn-lg btn-secondary`) |
| `pages/templates/pages/V2/vues/evenement.html` | Inclusion (`btn btn--secondary`, taille du bouton de réservation) |
| `pages/templates/pages/faire_festival/vues/evenement.html` | Inclusion (`bouton-inscription`) |
| `tests/pytest/test_benevolat_invitation_evenement.py` | 9 tests |

**i18n :** 3 nouvelles chaînes (libellé et aide de la case, texte du bouton). Le workflow i18n est à lancer par le mainteneur.

---

## Comment tester (à la main) / Manual test

### Test 1 — le bouton apparaît
1. Activer le module bénévolat du lieu. Avoir un planning actif avec un créneau à venir.
2. Ouvrir un évènement publié du même jour. En dev : `https://lespass.tibillet.localhost/event/reunion-dequipe-270106-2030-45374758/` (skin V2) ou `https://festival.tibillet.localhost/event/bal-de-cloture-fanfare-et-guinguette-270107-1800-4020745f/` (skin faire_festival).
3. Le bouton « Je veux être bénévole sur cet évènement » est à côté du bouton de réservation.
4. Cliquer : le planning s'ouvre sur la semaine de l'évènement (`?semaine=AAAA-MM-JJ`).

### Test 2 — le bouton n'apparaît pas
- Décocher « Afficher une invitation au planning bénévole » sur la fiche de l'évènement.
- Ou : passer le planning en inactif.
- Ou : un évènement un jour sans créneau.
- Ou : éteindre le module bénévolat (la case disparaît aussi de la fiche évènement).

### Test 3 — plusieurs plannings
Deux plannings actifs avec un créneau le même jour : deux boutons, avec le nom de chaque planning sous son bouton.

### Tests automatiques
`make test ARGS="tests/pytest/test_benevolat_invitation_evenement.py"` : 9 tests. Chacun a été vu en échec sur une mutation volontaire.
