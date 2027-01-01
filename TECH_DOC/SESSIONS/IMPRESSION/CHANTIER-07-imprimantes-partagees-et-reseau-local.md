# CHANTIER 07 — Imprimantes partagées et réseau local

> **Statut au 2027-01-01 :** lots A, B, C, D et F codés, non commités, **non essayés sur du
> vrai matériel**. Lot E à faire.

## Le besoin

1. Un terminal a sa propre imprimante (Sunmi V2s).
2. Plusieurs terminaux partagent une imprimante : Sunmi Cloud, Epson en ethernet, ou
   imprimante intégrée d'un V2s posé sur une borne d'accueil.
3. Une imprimante de commandes écoute des points de vente et des catégories, quel que soit le
   terminal.
4. Ce peut être la même imprimante partout. Le ticket client et la commande se règlent à deux
   endroits différents de l'admin.

| Besoin | État |
|---|---|
| 1 | Codé. L'imprimante se crée à l'appairage (lot D). |
| 2, Sunmi Cloud | Corrigé par le lot A. |
| 2, Epson et Sunmi en réseau local | Lot B. |
| 2, imprimante intégrée d'une autre tablette | Lot C. |
| 3 | Fonctionne pour les commandes de table. Vente directe : lot E. |
| 4 | Lot F. |

## Décisions du mainteneur (2027-01-01)

- L'imprimante de la borne kiosque est abandonnée (YAGNI).
- L'imprimante réseau est pilotée par la tablette qui fait la vente, pas par le serveur.
- La vente directe aura son propre mécanisme (lot E), à ne pas coder maintenant.
- `Printer.host` est nécessaire (lot C).
- Un ticket raté alerte **seulement** l'écran qui l'a demandé, commande comprise. Un écran = une
  session : tablette ou navigateur (`identifiant_de_l_ecran`, `laboutik/printing/base.py`).
- L'imprimante se range par taille de papier, pas par modèle (lot D).

## Lot A — Corrections (codé)

- **Identifiants Sunmi Cloud.** L'admin les écrivait en clair, l'impression les lit chiffrés :
  toute impression levait `InvalidToken`. Ils se saisissent maintenant dans deux champs à part,
  chiffrés par `save_model`. La migration `laboutik.0013` chiffre les valeurs déjà en clair.
- **Réponse de Sunmi.** Délai de 10 secondes. Une erreur HTTP, une réponse illisible ou un
  `code` différent de 1 est un échec, donc un nouvel essai.
- **Alerte** (`laboutik/printing/alertes.py`). Un ticket raté, client ou commande, alerte
  le seul écran qui l'a demandé, tablette ou navigateur. Un ticket client fait 3
  nouveaux essais (5, 10 et 20 secondes) au lieu de 10 : au-delà, le client est parti.
- **Ticket de commande.** Numéro du jour, nom de la personne qui a pris la commande, nombre de
  copies par imprimante (`Printer.copies_des_commandes`). Le numéro vit dans
  `EnvoiEnPreparation`. Il est commun à toutes les imprimantes d'un envoi, et ne change pas à la
  réimpression. Il repart à 1 à l'heure de fermeture du lieu + 2 h, comme la clôture automatique.
  Le legacy avait un compteur par groupe d'impression, remis à zéro par un cron.
- **Commentaire de commande : non fait.** La V2 n'a aucun endroit où le saisir. Il se fera avec
  le texte libre du lot E.

## Lot B — Imprimantes du réseau local (codé)

Le serveur est sur internet, l'imprimante est derrière la box : il ne peut pas la joindre.
L'ancien backend « Sunmi LAN » envoyait depuis le serveur, et ne marchait donc pas en ligne.

```
vente -> Celery -> backend (prépare les octets) -> Redis, groupe du terminal
      -> ImpressionReseauConsumer (ws/impression-reseau/)
      -> impressionReseauLocal.js (un ticket à la fois)
      -> ImprimanteReseauPlugin (Kotlin, connexion TCP) -> imprimante
échec -> même websocket -> alerte sur la caisse
```

| Type dans l'admin | Port | Octets |
|---|---|---|
| Réseau local : ESC/POS (Epson et compatibles) | 9100 | `python-escpos` |
| Réseau local : Sunmi | 80 | requête HTTP `/cgi-bin/print.cgi` |

Contraintes :

- Une page web ne peut pas ouvrir de connexion TCP : **un nouvel APK est nécessaire**. Avec
  l'ancien, la caisse affiche l'alerte « Ticket non imprimé ».
- La tablette ne recommence que si la connexion n'a pas pu s'ouvrir. Plus tard, des octets sont
  peut-être partis, et le ticket sortirait deux fois.
- Une vente faite dans un navigateur n'a pas de tablette : pas d'impression réseau.

**Limite connue.** Redis ne garde pas les messages. Si le websocket de la tablette est coupé au
moment de l'envoi, le ticket est perdu sans alerte. La Sunmi interne a la même limite. À traiter
si le terrain le montre : accusé de réception de la tablette, et alerte s'il manque.

**Largeur.** Sur une imprimante 80 mm, le ticket réseau garde la mise en colonnes de 32 caractères
de la Sunmi interne : il n'occupe pas toute la largeur.

**Ticket de test.** Il passe par une caisse appairée, que le message de l'admin nomme.

### À essayer sur le matériel

1. Epson ou compatible : accents, « € », QR code, coupe du papier.
2. Sunmi en réseau local : l'imprimante accepte-t-elle la requête, et répond-elle « 200 » ?
3. Imprimante éteinte : l'alerte arrive après trois essais, soit au plus 16 secondes.
4. Deux caisses qui vendent en même temps sur la même Epson.

## Lot C — `Printer.host` : la tablette qui porte l'imprimante (codé)

- `Terminal.printer` dit où sortent MES tickets. Plusieurs caisses peuvent désigner la même
  imprimante. `Printer.host` dit quelle tablette imprime pour de vrai.
- Seule la tablette hôte écoute le canal de l'imprimante (`imprimante_appartient_au_terminal`,
  `imprimante_integree_au_terminal`). Un ticket partagé ne sort donc qu'une fois.
- Le champ est obligatoire pour le type « Sunmi Inner », et vidé pour les autres types.
- Migration `laboutik.0014` : une imprimante intégrée utilisée par un seul terminal prend ce
  terminal pour hôte. Avec zéro ou plusieurs terminaux, l'hôte reste vide : il faut le choisir
  dans l'admin. En attendant, la caisse reçoit l'alerte « Ticket non imprimé ».

`SPEC.md` §6 écarte `Printer.terminal` **à la place de** `Terminal.printer`. Ici les deux existent,
et le partage reste possible.

## Lot D — Papier et création à l'appairage (codé)

Décision du mainteneur : on range **par taille de papier, pas par modèle de Sunmi**. Le modèle
n'est pas enregistré.

- `Printer.dots_per_line` n'a plus que deux valeurs : « 57 ou 58 mm » (384) et « 80 mm » (576).
  La migration range les anciennes valeurs : moins de 576 devient 384.
- Quand une caisse est appairée sur une tablette Sunmi, son imprimante intégrée est créée
  (`laboutik/printing/appairage.py`). Le modèle vient du `User-Agent`, qu'Android écrit
  lui-même : **l'APK actuel suffit**.

  | Modèle | Papier proposé |
  |---|---|
  | V2s | 57 mm |
  | V3 Mix | 80 mm |
  | D3 mini et autres Sunmi V2, V3, D2, D3 | 57 mm, faute de savoir |

- L'admin demande de vérifier le papier (`Printer.papier_a_verifier`), sur la liste des terminaux
  et sur celle des imprimantes, jusqu'à ce que la fiche de l'imprimante soit enregistrée.
- Un nouvel appairage reprend l'imprimante du terminal. Il ne remplace jamais l'imprimante
  choisie pour les tickets.

**Limite.** La largeur sert à la Sunmi Cloud, à la Sunmi en réseau local et au Mock. La Sunmi
interne et l'Epson en réseau local gardent des lignes de 32 caractères : sur du papier de 80 mm,
le ticket est juste mais n'occupe pas toute la largeur.

**À vérifier sur le matériel :** le `User-Agent` d'un V2s, d'un V3 Mix et d'un D3 mini. Le modèle
reçu est écrit dans le journal de Django à chaque appairage.

## Lot E — Numéro de commande en vente directe (ne pas coder maintenant)

Le client paie, et reçoit un ticket avec son numéro de commande. Avant l'impression, la caisse
demande un texte libre et/ou un numéro de bipper.

Questions à trancher avant la spec :

- Quels points de vente demandent ces informations ? Une case par point de vente ?
- Le ticket client porte-t-il le numéro, le bipper, ou les deux ?
- Un ticket part-il aussi en préparation ? `EnvoiEnPreparation` peut porter le numéro, le bipper
  et le texte libre.
- Le même texte libre sert-il aux commandes de table (le commentaire du lot A) ?

## Lot F — Les commandes se règlent sur la fiche de l'imprimante (codé)

- **Fiche imprimante, bloc « Commandes à préparer »** : les couples catégorie + point de vente.
  Le bloc n'est plus sur la fiche catégorie.
- Un couple déjà pris par une autre imprimante est refusé, et le message nomme cette imprimante.
- **Fiche imprimante, lecture seule** : les terminaux qui y sortent leurs tickets.
- **Fiche terminal** : le choix de l'imprimante du ticket client y reste. Un terminal n'a qu'une
  imprimante de tickets ; le régler sur l'imprimante permettrait deux réponses contraires.

## Tests

`make test impression` lance toute la famille. Chaque scénario s'annonce dans le journal, et
l'imprimante Mock y écrit les tickets. Les scénarios sont dans
`tests/pytest/test_impression_scenarios.py`.

**Reproduire à la main.** Les données de démo branchent le point de vente « Restaurant » sur
deux imprimantes Mock : « Cuisine (mock) » (Restauration) et « Comptoir bar (mock) » (Alcools,
Softs, Boissons chaudes, Snacks). Les tickets sortent dans `logs/celery.logs`.

## Ce qui reste

- **Réseau local depuis un Raspberry Pi** (annoncé « Bientôt » dans la doc). Le client du Pi
  (`laboutik_client_pi_desktop_v2`) a déjà un serveur Node local. Il faut y ajouter une route qui
  envoie les octets reçus à l'imprimante, et l'appeler depuis `impressionReseauLocal.js` quand le
  plugin Android est absent. `print()` de `thermalPrinterTcp.js` ne convient pas tel quel : il
  ajoute des lignes et une coupe au ticket, et ne remonte pas les erreurs.

1. Essais matériels des lots B, C et D.
2. APK signé, pour le lot B seulement.
3. Lot E, après réponse aux questions.

**Écarté (décision du mainteneur) :** envoyer de l'ESC/POS brut à la Sunmi interne. Le protocole
du SDK Sunmi suffit. Un ticket reste donc traduit deux fois : `escpos_builder.py` et
`sunmi_inner.py`. Tout bloc ajouté d'un côté s'ajoute de l'autre ; le test
`test_la_sunmi_interne_imprime_les_memes_lignes_que_l_imprimante_escpos` le vérifie.
