# CHANTIER 06 — Vérification du créneau en direct dans l'admin

> **Hub :** [INDEX.md](INDEX.md) · **Date :** 2026-12-30
> **Statut :** spec validée par le mainteneur et codée le 2026-12-30, non commitée.
> **Contraintes :** skills `djc` et `unfold` · aucune opération git de l'assistant ·
> pas de `makemessages` · `ruff format` seulement sur les fichiers neufs.

## 1. Intention

Sur la fiche événement de l'admin, l'alerte « créneau déjà occupé » n'arrive qu'après
l'enregistrement (`EventAdmin._avertir_si_le_creneau_est_deja_occupe`). On veut la voir
pendant la saisie des dates, et y inclure les ressources choisies par le lieu.

**Non-objectifs :** bloquer l'enregistrement ; changer le formulaire public
(voir [CHANTIER-05](CHANTIER-05-calendrier-des-disponibilites.md)).

## 2. Réglages (décision du mainteneur)

Deux champs sur `BaseBillet.Configuration`, onglet « Réglages », juste après
`allow_concurrent_bookings`. Pas de nouveau singleton.

| Champ | Type | Défaut |
|---|---|---|
| `verifier_creneau_en_direct` — « Vérifier le créneau pendant la saisie d'un événement » | booléen | coché *(choix de l'assistant)* |
| `ressources_a_surveiller` — « Ressources à surveiller » | M2M vers `booking.Resource`, champ de recherche sans le menu « ⋮ » | vide |

- `ressources_a_surveiller` est retiré de la page si `module_booking` est éteint. La
  liste est alors ignorée.
- Le booléen ne commande que l'affichage en direct. L'alerte à l'enregistrement reste.
- La liste sert **aux deux** : en direct et à l'enregistrement *(choix de l'assistant)*.
- Une migration `BaseBillet` (0267 à ce jour).

## 3. Ce que voit l'admin

Une zone sous « Date de fin ». Elle s'affine à chaque information :

| Saisi | Fenêtre regardée | Titre de la zone |
|---|---|---|
| Rien, ou date illisible | aucune | zone vide |
| Date de début | toute la journée | « Déjà prévu ce jour-là » |
| + heure de début | de cette heure à la fin de la journée, plus ce qui est en cours à cette heure | « Déjà prévu ce jour-là à partir de 20:00 » |
| + date de fin sans heure | du début à la fin de ce jour de fin | « Déjà prévu sur cette période » |
| + heure de fin | le créneau exact | « Ce créneau est déjà occupé » |

- « Ressource bloquée » s'ajoute aux ressources surveillées, sans doublon.
- Si la fenêtre est libre : « Rien d'autre de prévu », avec la même précision.
- Si la fin est avant le début : « La date de fin est avant la date de début ».
- Une journée va de minuit à minuit, à l'heure du lieu (`Configuration.get_tzinfo()`).

```
Début  [12/03/2027] [20:00]     Fin  [12/03/2027] [23:00]

⚠ Ce créneau est déjà occupé
  Événements
  • « Concert Jazz »  (Ven 12 mars 2027 19:00 → 22:00)
  Ressources
  • Salle de répétition : réservée par Camille D. (20:00 → 21:00)
  • Studio : bloqué par « Résidence » (18:00 → 23:00)
  Vous pouvez quand même enregistrer.
```

Les liens s'ouvrent dans un nouvel onglet. Pas de liseret coloré ni de fond teinté.

**Écart voulu :** à l'enregistrement, un événement sans date de fin reste un instant
(règle actuelle). En direct, on montre la suite de la journée, car la saisie est en cours.

## 4. Approches

1. **HTMX seul, sans JavaScript maison — retenue.** Voir § 5.
2. **Fichier JS qui surveille les champs.** Écartée : HTMX couvre tous les cas testés.
3. **Calcul des conflits en JS à partir d'un JSON.** Écartée : règles en double.

## 5. Forme technique

**Déclenchement.** Unfold 0.89 charge déjà htmx 2.0.4 et n'a rien pour écouter les
dates. Le calendrier de Django (`DateTimeShortcuts.js`) écrit la valeur sans émettre
`change`, puis appelle `focus()`. On écoute donc les deux :

```html
<div hx-get="{{ url_de_verification }}"
     hx-trigger="load,
                 change from:(#id_datetime_0, …, #id_ressource_bloquee) delay:300ms,
                 focusin changed from:(#id_datetime_0, …) delay:300ms"
     hx-include="#id_datetime_0, …, #id_ressource_bloquee"
     hx-sync="this:replace" aria-live="polite"></div>
```

- `changed` évite une requête quand on revient dans un champ sans le modifier.
- `load` vérifie un événement existant dès l'ouverture de sa fiche.
- Testé le 2026-12-30 sur un banc avec les vrais fichiers JS : raccourci « Aujourd'hui »,
  saisie au clavier, retour dans un champ sans changement. Pas testés : `load`, le clic
  dans la grille du calendrier et la liste d'heures (même code : valeur puis `focus()`).

**Code.**
- `Administration/verification_creneau.py` (neuf) : une fonction cherche les événements
  et les réservations sur une fenêtre. Elle reprend les filtres actuels (archivés,
  famille de l'événement et actions bénévoles exclus ; réservations lues par
  `get_existing_bookings_for_resource`).
- `EventAdmin` : l'alerte à l'enregistrement appelle cette fonction. Ses textes et ses
  tests actuels ne changent pas. Une URL admin en lecture seule rend le partial, avec
  `admin_view` et `TenantAdminPermissionWithRequest`, car il contient des noms.
- La zone est un champ en lecture seule placé après `end_datetime`, retiré par
  `get_fieldsets` si le réglage est décoché.
- Partial : `Administration/templates/admin/event/partials/verification_creneau.html`.

## 6. Tests

**pytest :** chaque ligne du tableau § 3 ; événement en cours d'édition ignoré ;
ressource non surveillée ignorée ; ressource surveillée signalée en direct et à
l'enregistrement ; module réservation éteint ; réglage décoché ; accès refusé à un
non-admin ; nom d'événement échappé ; `test_event_admin_avertissement_creneau.py` intact.

**E2E :** date choisie par clic dans le calendrier, puis heure par la liste, puis fin :
la zone se met à jour à chaque étape.

Chaque test est vu échouer sur une mutation volontaire avant livraison.

## 7. Livrables

Code, migration, tests, `CHANGELOG/` avec capture, page de doc, chaînes i18n signalées.
