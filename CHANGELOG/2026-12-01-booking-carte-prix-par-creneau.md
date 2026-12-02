# Liste des ressources : prix de la carte par créneau / Resource list: per-slot card price

**Date :** 2026-12-01
**Migration :** Non

## Resume / Summary

**Quoi / What :**
- La carte d'une ressource sur `/booking/` affiche le prix d'un créneau, avec son unité : « De 45 à 60 € / créneau », « Prix libre dès 15 € / créneau ». Même calcul et mêmes arrondis que le formulaire de réservation (`booking/montants.py`).
- Si les ouvertures de la ressource ont plusieurs durées de créneau (ou aucune), la carte garde le prix horaire avec « / h » : « De 15 à 20 € / h ».
- « Gratuit » et « Prix libre » (sans montant) restent sans unité.
- / The resource card on `/booking/` shows the per-slot price with its unit, computed like the booking form. Mixed or missing slot durations: hourly price with "/ h".

**Pourquoi / Why :**
Retour d'un lieu après le chantier « tarifs par créneau » (CHANTIER-02) : le formulaire et le panier parlaient en créneaux, mais la carte affichait le prix horaire sans unité (« De 15 à 20 € » pour des créneaux de 3 h payés 45 à 60 €).
/ User feedback: the card showed the hourly price with no unit while the form and cart talk in slots.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/services_libelle_prix.py` | `libelle_prix` : paramètre `unite` optionnel, ajouté après un montant (`ajouter_l_unite`) |
| `booking/views.py` | `libelle_prix_de_la_carte_d_une_ressource` ; `_group_resources` précharge les ouvertures |
| `tests/pytest/test_booking_carte_prix.py` | Nouveau : prix de la carte (fourchette, arrondi, prix libre, durées mélangées, gratuit, page) |
| `tests/pytest/test_libelle_prix.py` | Tests du paramètre `unite` |

### Traductions / Translations
Nouveaux msgid : « / créneau » et « / h ». Lancer `makemessages` puis traduire en EN (« / slot », « / h »).
