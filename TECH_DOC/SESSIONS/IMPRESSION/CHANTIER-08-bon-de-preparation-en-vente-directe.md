# CHANTIER 08 — Bon de préparation en vente directe

> Spec écrite, relue et validée par le mainteneur le 2027-01-01.
> Plan : [PLAN-08](./PLAN-08-bon-de-preparation-en-vente-directe.md).
> Issue du lot E du [CHANTIER 07](./CHANTIER-07-imprimantes-partagees-et-reseau-local.md).
> Suite : [CHANTIER 09](./CHANTIER-09-commentaire-de-vente.md), le commentaire (prénom, bipper, consigne).

## Le besoin

Au comptoir, le client paie et attend sa commande. Aujourd'hui, seules les commandes de table
partent en cuisine ou au bar. Une vente directe payée doit partir aussi, avec un numéro que
le client et la cuisine ont en commun.

## Décisions du mainteneur

| Sujet | Décision |
|---|---|
| Quand un article part-il ? | Même règle qu'au restaurant : sa catégorie a une imprimante pour ce point de vente (`ImprimanteDeCategorie`). |
| Comment ne pas imprimer ? | On change de point de vente. Pas de case à l'écran. |
| Quand le bon part-il ? | Quand le caissier **valide** le paiement, jamais quand il choisit le moyen. |
| Addition partagée au comptoir | Même règle : à la validation de la 1ʳᵉ part. |
| Nom des articles | Le produit **et son tarif**, toujours, sur le ticket de caisse comme sur les bons. |
| Numéro de commande | Affiché dans la liste des ventes, dans la caisse et dans l'admin. |
| Numéro de vente | Imprimé aussi sur le bon. |
| Double pour le client | Une case sur le **point de vente** : « Imprimer aussi le bon sur le terminal ». Elle vaut en vente directe et pour les envois de table. |
| Plusieurs imprimantes | Le double est **un seul** ticket, avec tous les articles, rangés par imprimante. |
| Réimpression du bon | Indispensable, depuis le détail d'une vente. |

## Hors périmètre

- Un ticket client spécial. Le ticket de caisse garde son contenu.
- Le détail par tarif des tickets X et Z.
- Le commentaire (chantier 09).
- Prévenir la cuisine d'un avoir ou d'une annulation.
- Un écran de cuisine, ou un suivi « prêt / servi ».
- La tireuse et la borne de recharge.

## Ce qui existe déjà

- `EnvoiEnPreparation` (`laboutik/models.py`) : un envoi = les lignes qui partagent un
  `uuid_transaction`. Il porte le numéro du jour, commun à tout le lieu. Le numéro repart à 1 à
  chaque jour de service.
- `enregistrer_l_envoi_en_preparation` et `l_envoi_demande_une_preparation`
  (`laboutik/services_table.py`).
- `imprimer_commande` (`laboutik/printing/tasks.py`) : un ticket par imprimante, nouveaux essais,
  alerte sur l'écran demandeur.
- Le numéro de vente est déjà visible dans la caisse : liste des ventes (`_ligne_vente.html`),
  détail (`hx_detail_vente.html`), ticket de caisse.

Dans un paiement, les lignes de la vente partagent déjà le même `uuid_transaction`. Le mécanisme
des tables s'applique donc tel quel.

## Le moment exact du départ

| Moyen | Le choix du moyen | La validation : le bon part |
|---|---|---|
| Espèces, CB, chèque, offert | ouvre la fenêtre de confirmation, rien n'est écrit | « Valider » de cette fenêtre |
| Carte TiBillet | attend la carte | le débit de la carte |
| Carte TiBillet insuffisante | propose un complément, rien n'est vendu | la validation du complément |
| Addition partagée | ouvre la page de partage | la validation de la 1ʳᵉ part |

## Approches étudiées

1. **Envoyer à l'enregistrement du paiement (choisie).** Rien ne se perd si la tablette s'éteint.
2. Envoyer au clic sur « OK » de l'écran de fin. Écartée : la cuisine attendrait le caissier, et
   une vente payée pourrait ne jamais partir.
3. Un mécanisme séparé, avec son propre compteur. Écartée : deux suites de numéros dans le même
   lieu se confondraient en cuisine.

## Conception

### 1. Modèle (migration `laboutik.0015`)

- `EnvoiEnPreparation.vente` : clé étrangère vers `BaseBillet.Vente`, facultative,
  `related_name="envois_en_preparation"`, `on_delete=CASCADE`. Elle évite de repasser par les
  lignes pour afficher le numéro dans les listes. Facultative : les envois déjà écrits n'en ont
  pas, et leur vente s'affiche sans numéro de commande.
- `PointDeVente.imprimer_le_bon_sur_le_terminal` : booléen, faux par défaut. Libellé : « Imprimer
  aussi le bon sur le terminal ». Aide : « Quand une commande part en préparation, le terminal qui
  l'a prise imprime un double avec tous les articles. »

### 2. Une fonction commune d'envoi

`lancer_l_envoi_en_preparation(request, vente, uuid_de_l_envoi)`, dans `laboutik/views.py`. Elle reprend
ce que fait `CommandeViewSet._ajouter_le_panier_et_envoyer` :

1. Si aucune ligne de l'envoi ne demande une préparation : ne rien faire, renvoyer `None`.
2. Enregistrer l'envoi et son numéro, avec sa vente.
3. Après le commit, lancer `imprimer_commande` (`robust=True` : un broker injoignable ne
   transforme pas un paiement réussi en erreur 500).
4. Après le commit, lancer le double du terminal si la case est cochée (§4).
5. Renvoyer l'envoi.

Elle s'appelle **dans** la transaction, **en dernier**, après l'encaissement de la vente.
L'ordre compte : `encaisser_vente` prend le verrou de numérotation des ventes, puis l'envoi prend
celui du compteur de commandes. Toujours dans cet ordre, deux caisses ne peuvent pas se bloquer.
Dans `_payer_une_part`, l'appel vient donc après l'étape g, et non après l'écriture des lignes.

Les appelants :

| Parcours | Méthode de `laboutik/views.py` | Identifiant de l'envoi |
|---|---|---|
| CB, chèque, offert | `_payer_par_carte_ou_cheque` | `uuid_transaction` du paiement |
| Espèces | `_payer_en_especes` | idem |
| Carte TiBillet | `_payer_par_nfc` | idem |
| Complément, 2ᵉ carte | `_executer_paiement_complementaire` (deux blocs) | idem |
| Addition partagée au comptoir | `PartageViewSet._payer_une_part`, **à la 1ʳᵉ part** | l'uuid donné à `_ecrire_les_lignes_dans_la_vente`, à garder dans une variable |
| Envoi de table | `CommandeViewSet._ajouter_le_panier_et_envoyer` | la clé de l'envoi (inchangé) |

Cas qui n'envoient rien :

- **Paiement d'une table.** Ses lignes sont déjà parties. Elles portent l'uuid de leur envoi, pas
  celui du paiement : la fonction ne trouve rien à envoyer.
- **Retour de consigne** : par carte, il a sa propre méthode. En espèces, il passe par
  `_payer_en_especes` : l'appel y est conditionné à `not consigne_dans_panier`.
- **Mise en pause** : rien n'est vendu. Le bon part quand la vente reprise est payée.
- **Double appui sur « Valider »** : la clé d'idempotence empêche un deuxième paiement, donc un
  deuxième bon.

### 3. Le contenu du bon

```
         CUISINE
     COMMANDE n° 42
     Vente n° 1873
         12:34

 1 x Burger Standard
 2 x Frites Grande

 Pris par Camille D.
```

- **Numéro de vente** : ajouté s'il existe. Une table reçoit le sien à l'encaissement : son bon
  part avant, sans ce numéro. Même chose pour une addition partagée au comptoir, à la 1ʳᵉ part.
  Réimprimé après l'encaissement, le bon porte le numéro.
- **En-tête** : nouvelle clé `numero_de_vente` dans `header`. `subtitle` est déjà pris par la table.
  Deux traducteurs l'écrivent : `printing/escpos_builder.py` et `printing/sunmi_inner.py`. Le ticket
  du test qui compare les deux doit contenir cette clé.
- **Tarif** : « 2 x Blonde Pinte ». Même règle que le ticket de caisse (`formatter_ticket_vente`),
  qui le fait déjà : le produit, puis le tarif. Seule exception, le tarif qui porte exactement le
  nom du produit : « Burger Burger » n'apprend rien. `imprimer_commande` ajoute `pricesold__price` à
  son `select_related`.
- **Vente au poids** : `formatter_ticket_commande` fait aujourd'hui `int(ligne.qty)`. Une table
  refuse les pesées, mais pas la vente directe : 0,350 kg sortirait « 0 x ». Le bon doit écrire
  « 0,350 kg ». Réutiliser l'écriture de `laboutik/affichage_des_ventes.py`.

### 4. Le double du terminal

Si la case du point de vente de l'envoi est cochée et que le terminal a une imprimante active
(`imprimante_du_terminal`) :

```
     COMMANDE n° 42
     Vente n° 1873
         12:34

 CUISINE
 1 x Burger Standard
 2 x Frites Grande
 BAR
 2 x Blonde Pinte

 Pris par Camille D.
```

- Seuls les articles qui partent en préparation y figurent. Pas de prix : ce n'est pas un ticket
  de caisse.
- **Pas de double** si tous les articles sortent déjà sur l'imprimante du terminal.
- Une imprimante de préparation désactivée garde sa section : le double est alors le seul papier.
- Le double passe par `imprimer_async`, la tâche du ticket de caisse : elle a déjà ses nouveaux
  essais et son alerte. Il est donc indépendant des tickets de préparation : un échec de l'un ne
  relance pas l'autre.
- Un seul exemplaire, quel que soit `Printer.copies_des_commandes`.
- Depuis un navigateur sans terminal : pas de double.

### 5. L'écran « Paiement réussi »

```
        ✓ Paiement réussi
   Payé en espèces        14,00 €

        Commande n° 42
   Envoyée : Cuisine, Bar

 [🖨 Ticket caisse]        [ OK ]
```

- Le bloc « Commande » n'apparaît que si ce paiement a envoyé un bon. Un seul helper trouve
  l'envoi, pour les cinq parcours qui rendent cet écran :
  - vente directe : l'envoi dont la clé est l'`uuid_transaction` du paiement ;
  - addition partagée au comptoir : l'envoi de la vente (clé étrangère) ;
  - table : aucun bloc, ses bons étaient déjà partis.
- Une imprimante désactivée est signalée : « Aucun ticket pour : Bar (imprimante désactivée) ».
- Le bouton « Imprimer » devient « Ticket caisse ». Son `data-testid` ne change pas.
- Addition partagée : le numéro s'affiche dans le message de la 1ʳᵉ part, puis sur l'écran de fin.

### 6. Les listes de ventes

- **Caisse, liste** : « Commande 42 » en petit sous le numéro de vente. Plusieurs envois :
  « Commandes 12, 15 ». Une colonne de plus ne tiendrait pas sur un petit terminal.
- **Caisse, détail** : les numéros de commande, et le bouton « Réimprimer le bon » si la vente a au
  moins un envoi.
- **Admin, liste et fiche des ventes** (`VenteAdmin`) : une colonne et un champ « Commande ». Pas de
  recherche par ce numéro : il recommence chaque jour, et se confondrait avec le numéro de vente.
- Nombre de requêtes constant : les envois sont préchargés.

### 7. Réimprimer le bon

`POST /laboutik/paiement/reimprimer_bon/`, avec `uuid_vente`. Relance `imprimer_commande` pour chaque
envoi de la vente, et le double du terminal si la case est cochée. Mêmes permissions que
`imprimer_ticket`. Le message s'affiche dans la même zone que « Ré-imprimer ».

Broker injoignable : le caissier est prévenu, comme dans `CommandeViewSet.reimprimer`.

## Tests

Famille `make test impression`, avec les imprimantes Mock. Un test par comportement :

1. Espèces, CB, carte TiBillet, complément, 2ᵉ carte : un envoi, un numéro, les bons attendus.
2. Article sans imprimante pour ce point de vente : ni envoi, ni numéro.
3. Paiement d'une table : aucun nouvel envoi.
4. Addition partagée : le bon part à la 1ʳᵉ part, pas aux suivantes.
5. Retour de consigne : aucun envoi.
6. Même clé d'idempotence deux fois : un seul envoi.
7. Table puis vente directe : les numéros se suivent.
8. Pesée : « 0,350 kg » sur le bon.
9. Double : deux sections ; absent si la case est décochée ; absent si tout sort déjà sur le
   terminal ; présent pour un envoi de table.
10. Bon de table sans numéro de vente, puis réimprimé avec après paiement.
11. Liste des ventes : numéro affiché, nombre de requêtes constant.
12. Vente mise en pause, reprise, payée : rien à la pause, un seul envoi au paiement.
13. Part payée sur une addition de table : aucun envoi.
14. 1ʳᵉ part au comptoir : bon sans numéro de vente.
15. Imprimante désactivée : signalée sur l'écran de fin.
16. Tarif : présent sur le bon, le double et le ticket de caisse, même quand le produit n'a qu'un
    tarif ; pas répété s'il porte le nom du produit.
17. Carte TiBillet insuffisante : rien ne part avant la validation du complément.
18. E2E (marqueur `caisse`) : payer, lire le numéro à l'écran, le retrouver dans la liste,
    réimprimer.

Les impressions partent après le commit : utiliser `captureOnCommitCallbacks(execute=True)`, comme
`tests/pytest/test_resto_addition_table.py`.

## Documentation

Pages `prendre-des-commandes` et `imprimer-un-ticket`, plus un fichier `CHANGELOG/` avec capture.
