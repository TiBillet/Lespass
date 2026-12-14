# CHANTIER 02 — Ajouter une recharge au panier, à l'écran « client identifié »

**Date :** 2026-12-13
**Statut :** codé le 2026-12-13 (non commité). Relu par un agent Fable avant le code.

## Le besoin

Faire **adhésion + recharge** (ou billet + recharge) en **un seul paiement**.

Aujourd'hui :
- le bouton « check carte » recharge **tout de suite** (paiement à part). C'est bien pour
  90 % des cas : on ne le change pas ;
- le point de vente Cashless n'existe plus (CHANGELOG 2026-12-13). Plus aucun PV ne porte de
  tuile de recharge par défaut : on ne peut plus mettre une recharge dans le panier.

## L'UX retenue

La recharge s'ajoute **au moment du paiement**, quand le client est déjà identifié par sa carte.

1. Le caissier met une adhésion (ou un billet) au panier, puis VALIDER.
2. Il pose la carte du client. L'écran « client identifié » s'affiche : le client, le détail
   du panier, les moyens de paiement.
3. **Nouveau :** sous le détail, une zone « Ajouter une recharge » : `+1`, `+5`, `+10` (les
   tarifs fixes du produit de recharge payant). Chaque appui ajoute une ligne (ou augmente sa
   quantité). Le détail, le total et les moyens de paiement se mettent à jour. Un bouton
   « Retirer la recharge » enlève toutes les recharges ajoutées.
4. Un seul paiement : une seule vente, la ligne d'adhésion et une ligne par tarif de recharge.

Pourquoi là, et pas un bouton « Ajouter au panier » dans le check carte : une seule pose de
carte. Le client est déjà identifié, la carte rechargée est forcément celle qui paie.

## Quand la zone s'affiche

Toutes les conditions :
- le responsable de la session est en **mode recharge** (`_le_responsable_peut_recharger`) ;
- une **carte** a été posée (`tag_id`) : la recharge crédite une carte. Un client identifié
  par email seul ne voit pas la zone ;
- le panier d'origine ne contient **pas déjà** de recharge (`panier_a_recharges` faux : drapeau
  du panier de la grille). Ainsi, toutes les recharges du panier viennent de la zone ;
- le panier est **en euros** (`_monnaie_du_panier` vaut None) : pas de recharge dans un panier
  en points ;
- il existe au moins un produit de recharge **payante** (RE) dans le lieu.

Seules les recharges **payantes** (RE) sont proposées. Une recharge offerte (cadeau, temps) ne
peut pas être dans un panier payant (`_panier_melange_recharge_cadeau_et_autres_articles`).

## Conséquences acceptées

- Dès qu'une recharge est dans le panier, le paiement par la carte (NFC) disparaît des moyens :
  on ne paie pas une recharge avec le solde qu'elle crée (`_determiner_moyens_paiement`).
- « OFFRIR » (mode gérant) disparaît aussi : on n'offre pas une recharge en euros
  (`_panier_peut_etre_offert`).
- Chaque appui refait l'identification (`identifier_client`), donc relit le solde complet de la
  carte, ancien Fedow compris. Un appui peut prendre un peu de temps.

## Mécanique (serveur d'abord, pas d'état côté JS)

### Où vivent les recharges ajoutées

Dans `#addition-form` (`laboutik/templates/cotton/addition.html`), un conteneur vide :
`<div id="addition-recharges-du-client"></div>`. Il contient des champs cachés
`repid-<produit>--<tarif>` = quantité. Ce sont des lignes de panier ordinaires :
`_extraire_articles_du_panier` les lit déjà, accepte une recharge depuis tout PV, et vérifie le
mode recharge. `payer()` les encaisse donc sans changement.

Le serveur remplit ce conteneur par un **swap hors bande** (`hx-swap-oob`) à chaque affichage
de l'écran « client identifié ». Le contenu est recalculé par le serveur : jamais par le JS.
Le conteneur est au premier niveau de la réponse (hors de `#messages`), comme
`#addition-cle-idempotence`. Chaque champ a un `name` (`additionReset` lit `name.startsWith`).

### Un appui sur `+5`

`hx-post` vers `identifier_client`, `hx-include="#addition-form"` (le panier, la carte, le
client, les recharges déjà ajoutées), `hx-vals` : `{"recharge_du_client": "<produit>--<tarif>"}`.

`identifier_client` :
1. copie le POST ; ajoute 1 à `repid-<produit>--<tarif>` ;
2. extrait le panier comme d'habitude (`_extraire_articles_du_panier` valide produit, tarif,
   droit) ;
3. réaffiche l'écran « client identifié », avec le conteneur hors bande à jour.

Le produit doit être une recharge payante (RE) du lieu, le tarif un tarif fixe de ce produit,
et la zone doit être permise (conditions ci-dessus). Sinon l'appui est ignoré.

**Validation avant l'ajout.** `identifier_client` avale le `ValueError` de
`_extraire_articles_du_panier` (panier vide, total 0). L'appui est donc validé AVANT d'ajouter
la ligne : produit RE du lieu, tarif fixe de ce produit. Les conditions d'affichage se testent
sur le panier reçu, avant l'ajout.

**Appuis rapprochés.** Le voile de chargement n'arrive qu'après 400 ms. Deux appuis rapides
partiraient avec le même conteneur (1 × 5 au lieu de 2 × 5), et « +5 » puis ESPÈCE avant la
réponse ouvrirait la confirmation avec l'ancien total. Les boutons de la zone portent donc
`hx-sync="#messages:drop"` et `hx-disabled-elt="#messages button"` : tous les boutons de la
popup, tuiles de paiement comprises, sont désactivés pendant la requête.

**Plusieurs monnaies payantes.** Si le lieu a plusieurs produits RE, le nom du produit est
écrit devant ses tarifs.

### « Retirer la recharge »

`hx-vals` : `{"retirer_les_recharges_du_client": "1"}`. `identifier_client` retire du POST
copié toutes les lignes des produits de recharge du lieu, puis réaffiche.

### Oublier les recharges

Les recharges ajoutées n'appartiennent qu'à cet écran. Le JS vide le conteneur :
- `additionOublierLeClient()` (nouvelle identification, fin de vente) ;
- `initUrlAddition()` (fermeture de la popup, retour au panier, refus de `payer()`). Le vidage
  est dans `initUrlAddition()` lui-même, pas chez ses appelants.
`additionReset()` supprime déjà tous les champs `repid-*` du formulaire.

Sans ça, une recharge abandonnée partirait avec la vente suivante.

## Autre changement demandé

Admin d'un point de vente, liste « Produits » : les produits de recharge (RE, RC, TM) ne sont
plus proposés. Ils ne servent plus sur une grille (check carte + zone ci-dessus). Un PV qui en
avait les perd au prochain enregistrement du formulaire.

## Tests

- pytest (`tests/pytest/test_recharge_client_identifie.py`) :
  - zone visible : mode recharge + carte + panier adhésion ;
  - zone cachée : sans mode recharge, sans carte (email seul), panier avec recharge de la
    grille, panier en points ;
  - `+5` deux fois : 2 × tarif « 5 », total à jour, champs hors bande à jour, NFC absent ;
  - tarif d'un autre produit, ou recharge offerte : ignoré ;
  - « Retirer » : plus de recharge ;
  - parcours complet : adhésion + 2 × 5 € payés en espèces → une vente, adhésion créée,
    carte créditée de 10 €.
- admin : la liste « Produits » d'un PV ne contient aucune recharge.
- E2E : adhésion, VALIDER, carte, `+5`, `+5`, espèces : succès, solde +10 €.
