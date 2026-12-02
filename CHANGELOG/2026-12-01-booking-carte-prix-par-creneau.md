# Liste des ressources : prix de la carte par créneau / Resource list: per-slot card price

**Date :** 2026-12-01
**Migration :** Non

## Resume / Summary

**Quoi / What :**
- La carte d'une ressource sur `/booking/` affiche le prix d'un créneau, avec son unité : « De 45 à 60 € / créneau », « Prix libre dès 15 € / créneau ». Même calcul et mêmes arrondis que le formulaire de réservation (`booking/montants.py`).
- Si les ouvertures de la ressource ont plusieurs durées de créneau (ou aucune), la carte garde le prix horaire avec « / h » : « De 15 à 20 € / h ».
- « Gratuit » et « Prix libre » (sans montant) restent sans unité.
- Un tarif fixe payant et un prix libre : la carte montre le tarif fixe, suivi de « ou prix libre » : « 60 € / créneau, ou prix libre ». Avant, seul « Prix libre dès X » apparaissait. Les événements et adhésions ne changent pas.
- / The resource card on `/booking/` shows the per-slot price with its unit, computed like the booking form. Mixed or missing slot durations: hourly price with "/ h". Paid fixed price + open price: "60 € / créneau, ou prix libre".

**Pourquoi / Why :**
Retour d'un lieu après le chantier « tarifs par créneau » (CHANTIER-02) : le formulaire et le panier parlaient en créneaux, mais la carte affichait le prix horaire sans unité (« De 15 à 20 € » pour des créneaux de 3 h payés 45 à 60 €).
/ User feedback: the card showed the hourly price with no unit while the form and cart talk in slots.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `BaseBillet/services_libelle_prix.py` | `libelle_prix` : paramètre `unite` optionnel, ajouté après un montant (`ajouter_l_unite`) |
| `booking/views.py` | `libelle_prix_de_la_carte_d_une_ressource`, `_libelle_de_la_carte` (tarif fixe + prix libre) ; `_group_resources` précharge les ouvertures |
| `pages/static/V2/css/V2.css` | Carte de ressource : un prix long passe sur deux lignes, le bouton « Réserver » reste à droite |
| `tests/pytest/test_booking_carte_prix.py` | Nouveau : prix de la carte (fourchette, arrondi, prix libre, tarif fixe + prix libre, durées mélangées, gratuit, page) |
| `tests/pytest/test_libelle_prix.py` | Tests du paramètre `unite` |

### Traductions / Translations
Nouveaux msgid : « / créneau », « / h » et « %(prix)s, ou prix libre ». Lancer `makemessages` puis traduire en EN (« / slot », « / h », « %(prix)s, or pay what you want »).

---

## Comment tester (a la main) / Manual test

### Test 1 — tarif fixe et prix libre
1. Admin : une ressource avec des ouvertures de 180 minutes, un tarif fixe à 20 €/h et un tarif à prix libre (minimum 15 €/h). Il faut au moins deux ressources, sinon `/booking/` ouvre directement la seule ressource.
2. Ouvrir `/booking/`.
3. La carte affiche « 60 € / créneau, ou prix libre ». Le bouton « Réserver » reste à droite du prix, comme sur les autres cartes.

### Test 2 — prix libre seul
1. Archiver le tarif fixe.
2. La carte affiche « Prix libre dès 45 € / créneau ».

### Tests automatiques
`docker exec lespass_django poetry run pytest tests/pytest/test_booking_carte_prix.py tests/pytest/test_libelle_prix.py -q`
