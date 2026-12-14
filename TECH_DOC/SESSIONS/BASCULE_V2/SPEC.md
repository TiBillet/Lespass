# SPEC — Bascule des anciens lieux vers le moteur V2

**Date :** 2026-12-13. **Statut :** brouillon, à relire par le mainteneur puis par Fable.
**Décisions :** [00-DECISION.md](./00-DECISION.md) (D-01 à D-22). Cette SPEC ne les rediscute pas.
**Sources :** les rapports de [recherche/](./recherche/). Les références `fichier:ligne` viennent de
ces rapports. Elles sont à revérifier au moment de coder : le code bouge.

> **Règle D-22 — pas de sur-ingénierie.** Chaque garde-fou de cette SPEC cite le cas réel qui le
> justifie. Si un relecteur propose un garde-fou pour un cas qui n'arrive pas sur le terrain, on
> ne l'ajoute pas.

---

## 1. Les trois registres en jeu

| Registre | Où | Ce qu'il contient pour un lieu ancien |
|---|---|---|
| Ancien Fedow | `/home/jonas/TiBillet/dev/Fedow`, base SQLite | Les jetons (soldes) et l'historique des transactions de toutes les monnaies, FED compris. **Il fait foi pour les soldes** (D-13). |
| LaBoutik V1 | une base Postgres par lieu | Le catalogue, les membres, les ventes de comptoir (`ArticleVendu`), les tickets Z. Sa table `Assets` n'est qu'une copie des jetons Fedow, réécrite à chaque lecture de carte : **on ne l'importe pas**. |
| Lespass | `fedow_core` (moteur V2), `BaseBillet` (`Vente`, `LigneArticle`, `Reglement`), `comptabilite` (clôtures) | Les ventes en ligne, les adhésions, les billets. Pour un lieu ancien, `fedow_core` est vide. |

Après la migration d'un lieu :
- sa monnaie et son historique sont dans `fedow_core` ;
- les jetons de cette monnaie valent 0 dans l'ancien Fedow ;
- ses ventes V1 sont des ventes Lespass, renumérotées avec les autres ;
- le FED de ses clients reste dans l'ancien Fedow, lu par la cascade comme aujourd'hui.

## 2. Les prérequis constatés (rien ne se migre avant)

| # | Constat | Preuve | Fiche |
|---|---|---|---|
| P-1 | `verify_transactions` est faux : ses règles de débit et de crédit ne suivent pas `services.py` (bug B1 de l'audit, jamais corrigé, contrairement à ce que dit `../FEDOW_IMPORT/HANDOFF.md`). Il rend toujours le code 0. `--fix-tokens` écrit sans verrou. | `fedow_core/management/commands/verify_transactions.py:204`, `:212-228`, `:351-357` | 02 |
| P-2 | Aucun test ne prouve la conservation de la monnaie. | recherche 06 §2 | 02 |
| P-3 | Les scripts de copie de la production du chantier 05-R ne sont plus sur le disque. | recherche 06 §3 | 02 |
| P-4 | Lespass plante sur un code d'action Fedow inconnu. Dès la première action « Migration vers V2 », « Mon compte » cache tous les jetons (FED compris) et le remboursement FED en ligne s'exécute mais s'affiche en échec. | `fedow_connect/validators.py` (`ChoiceField` sur `last_transaction.action`) ; recherche 10 Q4 | 03 |
| P-5 | La V2 n'a pas de paiement QR. | `BaseBillet/views.py` `QrCodeScanPay` ; recherche 10 N-1 | 01 |
| P-6 | Rien ne prouve que les soldes de l'ancien Fedow ont été réconciliés depuis juin. `reconcile_tokens` a été supprimé (`b70431c`). Une écriture de solde sans transaction reste possible (le solde est écrit avant l'insertion de la transaction). | `Fedow/fedow_core/serializers.py:1414-1426` | 02, 09 (mesure sur copie) |

## 3. Migrer une monnaie : l'ordre des opérations

C'est le cœur du chantier. L'ordre est celui de la recherche 07, validé par la recherche 10 (Q1).
Il garantit que **l'argent n'est jamais dans deux registres à la fois**.

0. **Prérequis déployés.** Lespass connaît l'action « Migration vers V2 » (P-4), et les fiches 01 à 06
   sont en production.
1. **Contrôle de départ, sur une copie de la base Fedow.** Pour chaque jeton de la monnaie, le solde
   recalculé depuis l'historique égale `token.value`. Formule : §5.2. Tout écart est arbitré avec le
   mainteneur avant de continuer.
2. **Isoler** la monnaie si elle est partagée (§4).
3. **Geler.**
   - Éteindre le serveur LaBoutik V1 du lieu, s'il en a un.
   - Mettre une date d'expiration sur la clé API LaBoutik dans l'ancien Fedow (réversible).
   - Archiver la monnaie dans l'ancien Fedow.
   - Vider le cache de Fedow **après** l'archivage, ou attendre plus de 120 secondes.
   - Contrôle : une vente sur cette monnaie est refusée.
4. **Instantané S0** de la base Fedow. On note le nombre de transactions de la monnaie, la date de la
   dernière, et la somme des jetons.
5. **Passage à blanc de l'import** sur S0, sans rien écrire. Barrière : pour chaque wallet, le solde
   rejoué égale `token.value`. Si la barrière échoue : STOP. Rien n'est écrit, on désarchive et on
   rend la clé.
6. **Mise à zéro** dans l'ancien Fedow : une transaction « Migration vers V2 » par jeton non nul,
   une à la fois. **Tous** les wallets : personnes, cartes anonymes, wallets orphelins, lieux.
7. **Instantané S1.** Contrôle : entre S0 et S1, seules les transactions de migration ont été ajoutées,
   plus d'éventuelles opérations encore permises sur une monnaie archivée (fusion, remboursement,
   remise en banque), listées une par une.
8. **Import réel** depuis S1 dans `fedow_core`, une transaction PostgreSQL par monnaie.
   Barrière : pour chaque wallet, solde rejoué = montant de sa transaction de migration.
   Somme V2 = somme des migrations. `verify_transactions` corrigé rend 0 écart.
9. **Bascule du lieu** (fiche 04), puis une vente de test et un vidage de carte de test.
   Contrôle : le vidage ne rend que du FED côté ancien Fedow.
10. **Surveillance.** Toute transaction sur la monnaie archivée après la migration est une alerte.
    On ne désarchive jamais une monnaie migrée.

**Point de non-retour :** l'étape 6. Avant elle, on revient en arrière en désarchivant et en rendant
la clé. Après elle, on va jusqu'au bout depuis S1.

## 4. Les monnaies partagées

### 4.1 Hors CLAF : isoler, puis migrer comme une monnaie propre (D-09)

1. Dans l'ancien Fedow, retirer **la monnaie** de ses fédérations (commande `federations --remove_asset`),
   sans retirer les lieux.
2. Vider le cache de Fedow **après** ce retrait. La commande le vide avant : une vente entre les deux
   remettrait l'ancienne liste en cache.
3. Dans Lespass, retirer les partenaires de `AssetFedowPublic.federated_with` et vider
   `pending_invitations`. Aucun outil ne le fait aujourd'hui. Sans ça, les raisons 3 et 4 retiennent
   les partenaires pour toujours, et leur paiement QR compte une monnaie que Fedow refuse.
4. Solder par une remise en banque (`local_asset_bank_deposit`) les jetons de cette monnaie détenus par
   les **wallets des lieux partenaires**. Ce sont des créances sur le lieu d'origine.
5. Les jetons des **usagers** ne bougent pas. Ils restent dépensables chez le lieu d'origine et migrent
   avec lui. On prévient les partenaires.

### 4.2 CLAF : une seule nuit (D-08)

- Tous les lieux CLAF basculent la même nuit. Un lieu oublié ne verrait plus la monnaie.
- Pas de LaBoutik V1 à couper. On gèle par l'archivage, puis on vide le cache.
- Les monnaies de la fédération se migrent l'une après l'autre (§3), jamais en parallèle.
- Les wallets des lieux CLAF sont importés avec leurs créances (D-21). La fiche 05 doit être en
  production avant la nuit.
- En V2, on crée la `Federation` (tous les lieux, toutes les monnaies) **et** on remplit
  `Asset.federated_with` : la cascade lit la première, `verify_transactions` lit le second.
- Prérequis : la fiche 01 (paiement QR en V2). CLAF ne paie que par QR.

## 5. Importer l'historique de l'ancien Fedow (fiche 06)

### 5.1 Le principe

- On lit une **copie** de la base SQLite, jamais la production. Les uuid y sont stockés sans tirets.
  Les dates sont en UTC.
- On importe, monnaie par monnaie, **toutes** ses transactions, création comprise (D-02, D-03).
  Chaque monnaie a sa propre chaîne `previous_transaction` : aucune transaction FED n'y apparaît.
- Chaque transaction importée garde son **uuid legacy** (clé d'idempotence, unique en V2) et porte
  `migrated=True`. `hash` reste vide. L'ancien hash et les champs sans colonne V2 vont dans
  `metadata.legacy`.
- Les jetons V2 sont **posés** à la valeur rejouée, jamais incrémentés.
- La transaction « Migration vers V2 » est importée aussi, sans effet sur les soldes. Son uuid relie
  les deux registres.

### 5.2 Le calcul des soldes : la règle V1 est gardée (option b)

Les règles de calcul ne sont pas les mêmes dans les deux moteurs. Exemple : en V1, une recharge
débite le wallet du lieu ; en V2, non. Rejouer l'historique avec les règles V2 donnerait des soldes
faux. On garde donc la **règle V1** pour toute transaction `migrated=True`. Seul
`verify_transactions` a besoin de la connaître.

Solde attendu d'un wallet `w` pour une monnaie `a` (formule de l'ancien Fedow, recherche 07 §2) :

```
attendu(w, a) = Σ montant [receiver = w, action ∈ {SAL, QRS, REF, FUS, CRE, SUB}]
              − Σ montant [sender = w,   action ∈ {SAL, QRS, REF, FUS, RFD, BNK, MIG}]
```

Les corrections (`COR`) sont **exclues** : `reconcile_tokens` les a calculées hors du solde attendu.
Les compter ferait apparaître l'écart deux fois. La ligne propre au FED de la formule complète ne
concerne pas les monnaies migrées.

| Action V1 | Code V2 | Effet sur les soldes (transaction migrée) |
|---|---|---|
| FST | FST | aucun |
| CRE | CRE | crédite le receiver |
| REF | RFL | débite le sender, crédite le receiver |
| SAL, QRS, FUS | SAL, QRS, FUS | débite le sender, crédite le receiver |
| RFD | RFD | débite le sender seulement |
| BNK | DEP | débite le sender seulement |
| COR | COR (nouveau en V2) | aucun |
| MIG | MIG (nouveau en V2) | aucun en V2 |
| SUB, BDG | non importées | — |

Le lieu de chaque transaction (`tenant`, obligatoire en V2) suit la règle de la recherche 07 §5.

### 5.3 Les wallets et les cartes

- **Wallets de personnes et de cartes anonymes :** même uuid dans les deux moteurs. On les crée s'ils
  manquent.
- **Wallet du lieu :** le wallet de la Place existe déjà en local avec l'uuid legacy. On le nomme
  « Lieu {schema} », pour que `get_or_create_wallet_tenant` le retrouve. Un seul wallet par lieu,
  contrôlé avant l'import.
- **Cartes :** on pose le lien vers la carte seulement si sa copie locale existe déjà (`tag_id` =
  `first_tag_id`). Sinon, on garde ses identifiants dans `metadata.legacy`. On ne crée pas les cartes
  en masse.
- **Cartes anonymes :** l'import remplit `carte.wallet_ephemere` quand la copie locale existe.
  Cas réel à couvrir (recherche 10, N-2) : un porteur qui lie sa carte après la migration perdrait
  l'accès à ses jetons migrés si ce lien manque. La fiche 04 traite le rattachement des cartes
  copiées plus tard.

## 6. Lespass branché sur le moteur du lieu (fiche 04)

Après la migration, ces endroits lisent ou dépensent encore l'ancien Fedow. Chacun reçoit son
comportement V2 et son test.

| Endroit | Problème réel après migration | Preuve |
|---|---|---|
| Vidage de carte en caisse | Sans mise à zéro, le client est remboursé deux fois. Avec la mise à zéro : correct. Test obligatoire. | `laboutik/views.py` `_vider_la_carte_sur_l_ancien_fedow` + `fedow_core/services.py` `rembourser_en_especes` |
| Paiement QR | Voir fiche 01. | `BaseBillet/views.py` `QrCodeScanPay` |
| « Mon compte » : soldes | Le jeton local est caché par le jeton distant de même uuid, qui vaut 0. | `BaseBillet/views.py` `_agreger_tokens_locaux` |
| « Mon compte » : historique | Ne lit que l'ancien Fedow. | `BaseBillet/views.py` `transactions_table` |
| Borne | Additionne les deux moteurs (affichage seulement). | `kiosk/carte.py` |
| Récompenses (adhésion, scan de billet), recharge cadeau de l'API v2 | Visent l'asset legacy : une fois archivé, elles échouent sans bruit. | `BaseBillet/tasks.py`, `api_v2/views.py` |
| `Price.fedow_reward_asset`, `ExternalApiKey.gift_asset`, `Initiative.asset` | Pointent vers l'asset legacy, sans équivalent V2. | `BaseBillet/models.py`, `crowds/models.py` |
| `get_or_create_wallet` | `IntegrityError` à la première connexion d'un porteur importé dont le wallet existe avec une autre origine. | `fedow_connect/fedow_api.py:623-626` |
| Cascade : TNF partagées | Une TNF partagée peut passer devant celle du lieu (D-10). | `fedow_core/services.py` `obtenir_assets_accessibles` |
| Cartes d'un lieu legacy (D1, Q-01) | Refusées au scan d'un lieu V2 sans copie locale. À lever. | `QrcodeCashless/services.py` `_trouver_le_lieu_d_origine` |

**Chemin de bascule dédié.** La bascule en un clic (`Customers/bascule_vers_v2.py`) refuse tout lieu
retenu par une raison. Un lieu migré reste retenu par les raisons 2 (LaBoutik V1), 3 et 4 (fédérations),
5 (monnaie propre, archivées comprises), 6 (cartes) et 7 (recharges Stripe passées). Le lieu migré passe
donc par une commande réservée au superuser, lancée à l'étape 9 du §3. La raison 6 est réécrite pour ne
plus compter les cartes d'un lieu migré.

## 7. Importer LaBoutik V1 (fiche 07)

### 7.1 Lecture

- `pg_dump` de la base V1 du lieu, restauré dans un Postgres à part. Jamais de connexion à une base V1
  de production pendant l'import.
- Les données personnelles des membres sont importées (D-05). Les dumps restent sur une machine prévue
  pour ça. Les rapports d'import ne contiennent que des comptages.

### 7.2 Le catalogue

- Articles → `Product` + `Price`. Deux articles de même nom → un seul `Product` avec plusieurs `Price`.
- Un article venu de Lespass a déjà pour uuid un `Price.uuid` : on le rapproche, on ne le recrée pas.
- Catégories, points de vente, TVA, tables, imprimantes Sunmi : copiés.
- Les produits de recharge se rattachent par la monnaie (`Product.asset`), donc **après** la fiche 06.

### 7.3 Les ventes

- Une `Vente` par `uuid_paiement`. Une `LigneArticle` par ligne `ArticleVendu`, avec le taux de TVA
  écrit sur la ligne.
- Écriture sans `save()` sur `LigneArticle` (les déclencheurs enverraient des données à V1, à Fedow ou
  par mail), comme la reprise 05-R.
- Doublons (D-16), rapprochés et non réimportés :

| Vente déjà dans Lespass | Clé |
|---|---|
| Vente en ligne, remboursement | `ArticleVendu.uuid` = `LigneArticle.uuid` |
| Virement reçu | `uuid` = uuid de la transaction Fedow |
| Billet vendu en caisse V1 | `metadata.lespass_reservation` = `Reservation.uuid` |
| Adhésion vendue en caisse V1 | `ArticleVendu.hash_fedow` = hash de la transaction liée à la `Membership` ; on prend le vrai moyen de paiement (espèces ou CB) de V1 |

- Cas particuliers : lignes `FR` exclues et lignes `depuis_fractionne` importées (comme le ticket Z V1) ;
  cashback = une vente à deux articles, CB en plus et espèces en moins ; vidage de carte = règlement
  FED, règlement espèces, et part de monnaie locale déduite ; Oceco → recharge cadeau ; badges ignorés.
- Le `hash_fedow` de V1 n'est fiable que si le ticket n'a pas de recharge (bug d'écrasement,
  `LaBoutik/webview/views.py:1028-1034`). Sinon, on rapproche avec Fedow par carte, monnaie et montant.

### 7.4 Renumérotation et clôtures (D-14, D-15)

- Lieu fermé pendant l'opération, ventes en ligne comprises, ou verrou des ventes du lieu tenu dans
  une seule transaction.
- Toutes les ventes du lieu (V1 importées + V2 existantes) sont renumérotées par date, avec une clé de
  tri stable pour les ventes de même date.
- Empreintes HMAC recalculées. Toutes les clôtures du lieu supprimées puis relancées, J par J, à partir
  du numéro 1.
- `verify_integrity` et `verify_clotures` repassent au vert.

### 7.5 « Au centime »

- Référence : le ticket Z **recalculé** depuis le dump V1 (les ventes V1 ont pu être modifiées après
  coup, le ticket Z stocké ne suffit pas).
- Égalité exacte exigée sur le **TTC** : par ligne, par encaissement, par journée et par clôture V1
  (par taux, par point de vente, par moyen de paiement), puis au total.
- Le HT et la TVA suivent la règle V2 (D-19). Le rapport montre l'écart avec la TVA V1, sans l'exiger
  nul.
- Toute ligne V1 est soit importée, soit rapprochée d'un doublon, soit exclue avec une raison écrite.

## 8. Basculer la caisse (fiche 08)

1. Nouvelle app sur chaque terminal, appairage par PIN V2.
2. Couper LaBoutik V1 :
   - éteindre le serveur V1 (la révocation de clé seule ne stoppe pas les ventes en espèces) ;
   - date d'expiration sur sa clé dans l'ancien Fedow le jour J, révocation après validation ;
   - la clé LaBoutik se reconnaît à son nom `{lieu}:{email}` (celle de Lespass : `lespass_{lieu}:{email}`).
3. **Seulement après** la coupure de la clé LaBoutik : vider `Place.cashless_rsa_pub_key` dans l'ancien
   Fedow. Sans ça, la caisse V2 du lieu est refusée par Fedow, et son FED s'affiche à 0 sans erreur.
   Dans l'autre ordre, la clé LaBoutik passerait sans signature.
4. Vider `Configuration.server_cashless` côté Lespass.

## 9. Les fiches de chantier

| Fiche | Contenu | Dépend de |
|---|---|---|
| 01 | Paiement QR en V2 : lecture du solde (monnaie V2 + FED legacy), débit local atomique puis FED legacy pour le reste, écriture de la vente. La tireuse fait déjà ce montage. | — |
| 02 | `verify_transactions` corrigé (règles partagées avec `services.py`, règle V1 pour `migrated`, code de sortie, `--fix-tokens` retiré) ; réconciliation en lecture seule entre une copie SQLite et `fedow_core` ; test de conservation de la monnaie ; pile de copie de la production recréée. | — |
| 03 | Ancien Fedow : action « Migration vers V2 », commande de migration d'une monnaie, commande pour vider `cashless_rsa_pub_key`. Lespass : nouvelle action connue, **déployé avant** toute migration. | 02 |
| 04 | Lespass branché sur le moteur du lieu (§6) et chemin de bascule dédié. | 01 |
| 05 | Créances entre lieux dans `fedow_core` : remise en banque d'une monnaie partagée. | 02 |
| 06 | Import de l'historique de l'ancien Fedow (§5). | 02, 03 |
| 07 | Import de LaBoutik V1 (§7). | 06 |
| 08 | Bascule de la caisse (§8). | 07 |
| 09 | Répétitions sur une copie de la production, procédure de nuit chronométrée. | toutes |
| 10 | Pilote sur un lieu simple (monnaie propre, LaBoutik V1), puis la nuit CLAF. | 09 |

## 10. À mesurer sur une copie de la production (comptages seulement)

- Par monnaie locale : nombre de transactions par action ; présence de TRF et VID (attendu : 0) ; nombre
  de COR.
- Par jeton : écart entre le solde recalculé (§5.2) et `token.value`.
- Nombre de lignes avec carte, par action.
- Nombre de lieux retenus par chaque raison de la bascule.
- Par lieu V1 : nombre d'`ArticleVendu`, nombre de lignes `FR` sans rattachement, nombre de doublons
  par forme.
- Composition de la fédération CLAF : lieux, monnaies, présence de TNF.

## 11. Ce qui n'est pas dans ce chantier

- La migration du FED et l'extinction de l'ancien Fedow (chantier suivant).
- Le kiosque qui crédite de la TLF locale au lieu du FED (`../TODO/PRIORITE-KIOSK-recharge-fed-ancien-fedow.md`) :
  sujet distinct, à trancher à part.
