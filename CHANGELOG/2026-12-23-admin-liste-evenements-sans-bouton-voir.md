# Liste des évènements allégée / Lighter event list

**Date :** 2026-12-23
**Migration :** Non
**Documentation :** https://doc.tibillet.coop/docs/gerer-les-reservations

## Resume / Summary
**Quoi / What :** dans l'admin, la liste des évènements n'a plus la colonne « Détail » avec son bouton « Voir ». La fiche de détail (billets et réponses aux formulaires) s'ouvre depuis la fiche de l'évènement, avec le bouton « Voir le détail » en haut.
/ In the admin, the event list no longer has the "Détail" column and its "Voir" button. The detail page opens from the event form, with the "Voir le détail" button at the top.
La colonne « Event start » devient « Date » : le début, puis la fin sur la ligne du dessous, sans l'année. Le tri se fait sur le début. La colonne « Ressource utilisée » devient « Ressource ».
/ The start column becomes "Date": start, then end below, without the year, sorted by start. "Ressource utilisée" becomes "Ressource".

**Pourquoi / Why :** alléger la liste. Le bouton faisait double emploi avec celui de la fiche.
/ A lighter list. The button duplicated the one on the event form.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `Administration/admin_tenant.py` | `EventAdmin` : colonne et méthode `event_detail_page_button` retirées ; colonnes « Date » (début et fin) et « Ressource » |
| `BaseBillet/views.py`, `Administration/templates/admin/reservation/event_detail.html`, `event_detail_page.html` | Commentaires : le seul accès est le bouton de la fiche |
| `tests/pytest/test_admin_fiche_detail_evenement.py` | Le test du bouton de la liste vérifie maintenant son absence ; nouveau test de la colonne « Date » |

### Captures / Screenshots
![La liste des évènements : colonne « Date » avec le début et la fin sur deux lignes, sans bouton « Voir ».](images/2026-12-23-admin-liste-evenements-sans-bouton-voir/01-liste.jpg)

### Documentation

La fiche de détail d'un évènement s'ouvre maintenant depuis la fiche de l'évènement, avec le bouton « Voir le détail » : le texte est corrigé dans « Gérer les réservations » et « Créer un nouvel évènement de A à Z ».
/ The detail page now opens from the event form: both pages are corrected.

À refaire après la mise en production : la capture de la liste des évènements dans « Créer un nouvel évènement de A à Z » (§1).

---

## Comment tester (a la main) / Manual test
1. Admin > Évènements : pas de colonne « Détail », pas de bouton « Voir ».
2. Cliquer sur le nom d'un évènement : le bouton « Voir le détail : billets et réponses aux formulaires » est en haut de la fiche.
3. Cliquer dessus : la fiche de détail s'ouvre.
4. Colonne « Date » : un évènement avec une fin affiche deux lignes, un évènement sans fin une seule. Cliquer sur l'en-tête trie sur le début.
5. Module réservation actif : la colonne s'appelle « Ressource ».
