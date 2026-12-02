# Admin événements : lien et horaire dans l'avertissement de créneau, colonne pourcentage retirée / Event admin: link and time slot in the slot warning, percentage column removed

**Date :** 2026-12-02
**Migration :** Non

## Resume / Summary
**Quoi / What :**
- Les avertissements « ressource déjà bloquée » et « d'autres événements ont lieu sur ce créneau », affichés après l'enregistrement d'un événement, rendent le nom de chaque événement cité cliquable (vers sa fiche admin) et ajoutent son horaire.
- Liste des événements (`/admin/BaseBillet/event/`) : la colonne « Pourcentage de ticket valide » est retirée, la colonne « Valid tickets » devient « Billets ».
/ The "resource already blocked" and "other events in this slot" warnings link each cited event to its admin page and show its time slot. The event list drops the valid-ticket percentage column and renames "Valid tickets" to "Billets".

**Pourquoi / Why :** l'admin voit tout de suite quand a lieu l'événement en conflit et peut l'ouvrir en un clic. Le pourcentage encombrait la liste. / The admin sees when the conflicting event happens and opens it in one click. The percentage cluttered the list.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `Administration/admin_tenant.py` | `EventAdmin._lien_et_horaire_de_l_evenement()` (nouveau) ; avertissements en `format_html` ; colonne et annotation du pourcentage supprimées ; libellé « Billets » |
| `tests/pytest/test_event_admin_avertissement_creneau.py` | 3 tests : lien + horaire (×2), nom échappé |
| `tests/pytest/test_event_admin_jauge_zero.py` | Supprimé : il testait le pourcentage, qui n'existe plus |

Nouvelles chaînes traduisibles : « Billets », et les deux avertissements (placeholders passés de `%(x)s` à `{x}`). Le workflow i18n est à lancer.

---

## Comment tester (a la main) / Manual test

### Test 1 — ressource déjà bloquée
1. Créer un événement A de 9h à 11h qui bloque une ressource.
2. Créer un événement B de 10h à 12h qui bloque la même ressource, enregistrer.
3. Attendu : avertissement orange « La ressource « … » est déjà bloquée sur ce créneau par : « A » (Lun 5 mars 2035 09:00 → 11:00). »
4. Cliquer sur « A » : la fiche admin de A s'ouvre.

### Test 2 — autre événement sur le créneau
1. Créer un événement C de 10h à 12h, sans ressource, enregistrer.
2. Attendu : « D'autres événements ont lieu sur ce créneau : « A » (… 09:00 → 11:00). », nom cliquable.
3. Événement sur deux jours : la date de fin s'affiche en entier. Événement sans fin : seul le début s'affiche.

### Test 3 — liste des événements
1. Ouvrir `/admin/BaseBillet/event/`.
2. Attendu : plus de colonne pourcentage ; la colonne des billets s'appelle « Billets » et affiche « 3 / 50 ».

### Verifs automatiques
- `docker exec lespass_django poetry run pytest tests/pytest/test_event_admin_avertissement_creneau.py -q`
