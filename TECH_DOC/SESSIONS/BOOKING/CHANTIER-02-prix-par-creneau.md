# CHANTIER 02 — Tarifs affichés et payés par créneau

**Origine :** PR #492 (Joris), demande de G'Récup (créneaux de 180 minutes).
**Décision :** arrondi au centime par créneau (Jonas et Joris, 2026-11-23). L'arrondi aux
10 centimes, d'abord proposé, a été écarté : il changeait le prix payé même pour des
créneaux d'une heure (9,99 €/h facturés 10 €).

Le prix reste **horaire** en base (`Price.prix`). Le formulaire de réservation affiche
et fait payer des **créneaux**. Un seul calcul : `booking/montants.py`, appelé par le
moteur (`booking_engine.validate_new_booking`), le panier
(`PanierSession.add_resource`), la ligne du panier (`context_processors.py`) et les
libellés du formulaire (`booking/views.py`, `tarifs_du_formulaire`).

## Formulaire de réservation

Le formulaire est à `/booking/<resource>/book/`. Un visiteur non connecté n'a pas le
formulaire : il est redirigé vers `/`, avec l'avertissement « Please login to access
this page. ».

## Tarifs

Le formulaire liste, sous « Tarifs », les tarifs en vente du produit de la ressource
(publiés et non archivés), un choix chacun.

Sortes de tarif :

- **tarif fixe** : `free_price` faux, `prix` supérieur à 0 ;
- **tarif à prix libre** : `free_price` vrai, `prix` est le minimum horaire ;
- **tarif gratuit** : `free_price` faux, `prix` à 0.

Le montant d'un créneau vaut `prix × durée du créneau / 60`, arrondi au centime le plus
proche (au centime supérieur à mi-chemin). Une durée multiple de 60 minutes ne demande
jamais d'arrondi.

| `prix` | Durée du créneau | Valeur exacte | 1 créneau | 3 créneaux |
|--------|------------------|---------------|-----------|------------|
| 10.00  | 40 minutes       | 6,666…        | 6,67      | 20,01      |
| 10.00  | 50 minutes       | 8,333…        | 8,33      | 24,99      |
| 7.00   | 45 minutes       | 5,25          | 5,25      | 15,75      |
| 3.33   | 180 minutes      | 9,99          | 9,99      | 29,97      |

Exemple : des créneaux de 180 minutes, et un produit qui a « Plein tarif » à 12.00
(fixe), « Soutien » à 5.00 (prix libre), « Solidaire » à 0.00 (prix libre),
« Bénévoles » à 0.00 (fixe, donc gratuit) et « Ancien tarif » (archivé) :

    Tarifs :
      ( ) Plein tarif - 36 € / créneau
      ( ) Soutien - prix libre dès 15 € / créneau
      ( ) Solidaire - prix libre
      ( ) Bénévoles - gratuit

Une fois « Soutien » choisi, il montre un champ de montant avec le texte indicatif
« Montant par créneau, 15 € minimum ». Pour « Solidaire » : « Montant par créneau ».

- Un montant s'écrit sans centimes inutiles, selon la langue : « 36 », « 8,33 ».
- **R1** : pour un tarif fixe, le montant payé pour N créneaux vaut N fois le montant
  affiché par créneau (on arrondit chaque créneau, puis on multiplie).
- **R2** : le minimum d'un prix libre est `prix × durée du créneau / 60`, arrondi au
  centime supérieur. Un montant saisi égal à ce minimum est accepté ; un montant
  inférieur est refusé.
- **R3** : le montant saisi pour un prix libre est un montant par créneau : pour N
  créneaux, le montant payé vaut N fois le montant saisi, en réservation directe comme
  en passant par le panier. Il est converti en montant horaire, sans arrondi, dès la
  réception ; le panier le garde sous cette forme.
- Quand la ressource n'a qu'un tarif en vente, et qu'on peut le choisir, il est
  présélectionné.

La ligne d'une ressource dans le panier se lit « N × montant d'un créneau = total ».

## Carte d'une ressource (liste `/booking/`)

La carte affiche le prix d'un créneau, avec l'unité « / créneau », calculé comme le
formulaire (`libelle_prix_de_la_carte_d_une_ressource`, `booking/views.py`) :
« De 45 à 60 € / créneau », « Prix libre dès 15 € / créneau ». Quand les ouvertures de
la ressource ont plusieurs durées de créneau (ou aucune), elle garde le prix horaire :
« De 15 à 20 € / h ». « Gratuit » et « Prix libre » restent sans unité.
Un tarif fixe payant et un prix libre : la carte montre le tarif fixe, suivi de
« ou prix libre » : « 60 € / créneau, ou prix libre » (`_libelle_de_la_carte`). La règle 1
commune de `libelle_prix` (« Prix libre dès X » seul) reste celle des événements et des
adhésions. Un tarif fixe à 0 € ne compte pas : la règle commune s'applique.
Tests : `tests/pytest/test_booking_carte_prix.py`.

## Tests

- Libellés du formulaire : `booking/tests/test_booking_form_prices.py`.
- Montants payés (R1 à R3), sans et avec panier : `tests/pytest/test_booking_montant_par_creneau.py`.
- Ligne du panier : `tests/pytest/test_panier_mvt.py`.

## Reste à faire (remarques de Joris et demandes de lieux)

- Pages de réservation : vérifier quelle image est affichée, celle de la ressource ou
  celle de son produit de ressource.
- Formulaire : retirer la gestion du stock épuisé des tarifs, que les tarifs de ressource
  ne déclenchent jamais.
- Formulaire : retirer la branche « Log in to access this rate. », qui ne s'affiche
  jamais puisque le formulaire exige d'être connecté.
- Formulaire : retirer la branche non HTMX de `book` (`booking/views/book.html`
  manquant) et son commentaire de repli périmé.
- Panier : rendre la ligne d'une ressource moins verbeuse (la durée apparaît encore
  deux fois, « slot » n'est ni traduit ni accordé).
- Formulaire : rendre plus visibles les contours gris trop pâles, surtout les boutons
  radio des tarifs.
- Réservation : afficher la durée des créneaux en heures et minutes, pas seulement en
  minutes.
- Réservation : un délai minimum avant le début d'un créneau, réglable par ressource
  (demande d'un lieu). À trancher : unité, valeur par défaut, affichage dans le
  calendrier, créneau payé trop tard depuis le panier.
- Admin : créer par défaut un calendrier de fermeture vide (`Calendar`) et des créneaux
  hebdomadaires vides (`WeeklyOpening`), pour créer une ressource sans les créer d'abord.
- Un vrai prix par créneau en base (10 € pile pour 3 h) demanderait un chantier à part :
  la durée est portée par chaque `OpeningEntry`, et une même ressource peut mélanger
  plusieurs durées.
- Gabarit mort : `pages/templates/pages/V2/vues/services.html` (page « Adhésions & services »,
  créée le 2026-10-07, rendue par aucune vue depuis le revert `9226b5de`) et l'appel commenté
  à `ressource_card` dans `pages/V2/vues/adhesions.html`. À supprimer, après accord de NothRen.

## Réservation par un administrateur (fait)

Admin > Réservations > Ajouter (`BookingAddForm`, `Administration/admin/resources.py`).
Le moteur : `creer_booking_par_admin` (`booking/booking_engine.py`). Tests :
`booking/tests/test_booking_par_admin.py`.

- **Réservation sur place** : e-mail, tarif, moyen de paiement (espèces, CB, chèque…,
  « offert »), montant total optionnel (défaut : tarif horaire × durée). Même écriture
  comptable que la billetterie de l'admin : vente d'origine ADMIN, ligne validée,
  règlement, encaissement. Jamais de Stripe, aucun mail envoyé.
- **Blocage** : statut `BLOCKED_BY_ADMIN` (« BK »), utilisateur = l'administrateur, aucune
  vente. Le motif est rangé dans `custom_form`. Il prend toute la capacité de la ressource
  sur sa période. On l'annule en passant son statut à « Cancelled ».
- Début et fin libres, à l'heure du lieu : le planning hebdomadaire et les fermetures ne
  s'appliquent pas. La capacité reste respectée (refus si complet ; un blocage est refusé
  tant qu'il reste une réservation sur la période).
- À faire : les traductions EN des nouveaux libellés.

### Limite connue : concurrence entre l'admin et le public

`validate_new_booking` (réservation publique) protège le public contre le public par
l'isolation SERIALIZABLE : les créneaux sont calculés, pas stockés, donc un
`select_for_update` n'aurait rien à verrouiller (problème du « phantom row »).

`creer_booking_par_admin` ne bénéficie pas de cette protection : l'admin Django enveloppe
déjà la page dans une transaction, et PostgreSQL refuse de changer l'isolation en cours de
transaction. Une réservation (ou un blocage) de l'admin et une réservation publique sur la
même ressource, au même instant (quelques millisecondes), peuvent donc passer toutes les deux.

- **Pire cas :** une place de trop sur un créneau, visible dans l'admin, corrigée à la main.
- **Pas de correction :** il faudrait un verrou par ressource (`select_for_update` sur la
  ligne `Resource`) sur le chemin public. Il mettrait en file toutes les réservations d'une
  même ressource, et ne fermerait pas toute la faille (l'instantané d'une transaction
  SERIALIZABLE est pris avant l'attente du verrou). Le coût dépasse le risque.
