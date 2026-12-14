# Rapport — Fedow legacy : ce qu'il faut lire pour migrer les tokens locaux et cadeau

Mission en lecture seule. Je n'ai rien écrit et lancé aucune commande en base. Côté git, seulement `log`, `show`, `diff` et `branch`.

**Ce que j'ai vérifié :**
- Fedow, branche `benchmark` : elle ne diffère de `main` que par `fedowallet_django/settings.py`.
- Fichiers Fedow lus : `fedow_core/{models,serializers,views,permissions,validators,signals,admin}.py`, les commandes de gestion, les migrations (aucune ne contient `RunPython` ni `RunSQL`), `CHANGELOG.md`, `TECH_DEV/DRIFT/README.md`.
- Docs Lespass lus : FEDOW_IMPORT 02 (§3, §7), 10 (§6), 03 (S3), QRCODECASHLESS CHANTIER-02.
- Code Lespass lu : `fedow_core/models.py`, `services.py`, `verify_transactions.py`, `fedow_connect/{models,fedow_api}.py`, `QrcodeCashless/models.py`, `Customers/models.py`.
- LaBoutik : uniquement `sync_fedow`.

Tous les chemins Fedow ci-dessous sont relatifs à `/home/jonas/TiBillet/dev/Fedow/`, ceux de Lespass à `/home/jonas/TiBillet/dev/Lespass/`.

---

## 1. Catégories d'Asset

**Vérifié dans le code** (`fedow_core/models.py:176-197`) :

| Code | Libellé | Sens |
|---|---|---|
| `TLF` | Fiduciaire | Monnaie locale adossée à l'euro. Remboursable au lieu d'origine (`serializers.py:235-238`). **C'est une dette en euros envers le porteur.** |
| `TNF` | Cadeau | Monnaie cadeau. **Elle peut aussi être achetée en euros** : `TransactionRefilFromLespassSerializer` accepte TLF, TNF, TIM et FID avec un `checkout_session_id_stripe` (`serializers.py:894-900, 948-970`). Le vidage de carte la « rembourse » comme le TLF (`serializers.py:235-238`). |
| `FED` | Fiduciaire fédérée | Monnaie Stripe. Un seul asset FED existe (`models.py:340-344`). Il reste sur l'ancien Fedow. |
| `TIM` | Monnaie temps | Pas d'euros derrière. |
| `FID` | Points de fidélité | Pas d'euros derrière. |
| `BDG` | Badgeuse | Montants toujours à 0 (`serializers.py:826`, `views.py:735`). |
| `SUB` | Adhésion | Le jeton reçoit le montant de l'adhésion (`models.py:667-679`). |

- Il n'existe aucune autre catégorie.
- La V2 ne connaît que TLF, TNF, FED, TIM et FID, avec les mêmes codes (`fedow_core/models.py:65-99`). SUB et BDG n'ont pas d'équivalent.
- « Local » = asset créé par un lieu (`wallet_origin` = wallet du lieu, `serializers.py:408`).
- Seuls TLF et FED sont « fiat » pour Fedow (`accepted_assets_fiat`, `models.py:1093-1099`).

**Supposé / à vérifier** : est-ce que LaBoutik V1 rend vraiment des espèces pour du TNF au vidage ?

## 2. Token

**Vérifié :**
- Champs : `uuid`, `value` (`PositiveIntegerField`, « en centimes »), `wallet`, `asset`. Couple `(wallet, asset)` unique (`models.py:400-453`).
- Depuis le correctif du drift, `value` est mis à jour par un delta en `F()` (`models.py:825-835`). Avant, c'était `token.save()`, avec des pertes en concurrence.
- Un jeton est créé à la volée pour l'émetteur et le destinataire de chaque transaction (`models.py:621-629`). Tout wallet présent dans une transaction a donc une ligne Token.
- **Un écart peut encore naître après le correctif.** Hors REFILL, les deux `UPDATE` de Token sont validés (autocommit) **avant** l'`INSERT` de la transaction (`models.py:828-838`). Le code le dit lui-même (`serializers.py:1416-1425`). Un `INSERT` qui échoue (« database is locked ») laisse le solde déjà débité, sans transaction. Il n'y a pas d'`ATOMIC_REQUESTS` dans les settings.
- **Solde fiable**, recalculé selon la logique exacte de `save()` :
  - crédits au destinataire : CRE, SUB, REF, SAL, QRS, FUS ;
  - plus RFD au destinataire seulement si l'asset est FED, que le destinataire est un lieu et n'est pas le primaire ;
  - débits à l'émetteur : REF, SAL, QRS, FUS, RFD, BNK.
- **Il faut exclure `COR` du recalcul.** La commande de réconciliation (code dans `git show fbe0c47:fedow_core/management/commands/reconcile_tokens.py`) calculait l'écart sans `COR`, puis recalait le jeton. Après correction, `token.value` vaut donc la somme hors `COR`. Si on inclut `COR`, on compte l'écart deux fois.
- Il faut ensuite comparer jeton par jeton avec `token.value`, et prendre LaBoutik comme troisième source en cas d'écart (DRIFT §1).

**Supposé / à vérifier :**
- `reconcile_tokens` a-t-elle tourné en prod ? Elle a été **supprimée comme « obsolète »** dans b70431c (2026-11-11). Rien dans le dépôt ne prouve qu'elle ait été lancée.
- Il faut compter les transactions `COR` en base. DRIFT §1 documente 98 € d'écart sur des monnaies locales.

## 3. Transaction

**Champs vérifiés** (`models.py:456-517`) : `uuid`, `hash` (unique), `ip`, `checkout_stripe` (lien vers le CheckoutStripe de Fedow), `sender` et `receiver` (tous deux obligatoires), `asset`, `card`, `primary_card` (liens vers les Card de Fedow), `previous_transaction` (lien vers une autre transaction, obligatoire ; le FIRST pointe sur lui-même), `datetime`, `amount` (entier positif), `comment`, `metadata` (JSON), `subscription_type`, `subscription_first_datetime`, `subscription_start_datetime`, `last_check`, `action`.

Effets réels de `save()` (`models.py:643-811`) :

| Action (code V1) | Émetteur | Destinataire | Qui l'écrit |
|---|---|---|---|
| FIRST `FST` | — | — (montant 0) | signal `signals.py:70-85` |
| CREATION `CRE` | — (émetteur = destinataire) | +montant | serializers 988, 1489 |
| SUBSCRIBE `SUB` | **pas débité** | +montant | `get_action` 1272 |
| REFILL `REF` | −montant | +montant | 1008, 1286 ; rattrapage |
| SALE `SAL` | −montant | +montant | 1303 |
| QRCODE_SALE `QRS` | −montant | +montant | 1138 |
| FUSION `FUS` | −montant | +montant | 660 |
| REFUND `RFD` | −montant | +montant **seulement** si FED, lieu et non primaire (`models.py:778-781`) ; pour un asset local, le destinataire doit être le lieu d'origine et **n'est pas crédité** (`models.py:766-768`) | 251, `views.py:661` |
| DEPOSIT `BNK` | −montant (l'émetteur doit être un lieu) | **pas crédité** (destinataire = primaire) | `views.py:465` (local), 537 (FED) |
| CORRECTION `COR` | −montant si le destinataire est le primaire | +montant si le destinataire n'est pas le primaire | ancienne commande `reconcile_tokens` |
| TRANSFER `TRF`, VOID `VID`, BADGE `BDG` | aucun effet | aucun effet | VID et TRF : aucun code hors tests ne les crée (`git log -S`). BDG a un montant de 0. |

- **Table DRIFT §8.1 : confirmée.** Elle oublie seulement `COR`.
- **B4 : confirmé.** Un REFUND local et un DEPOSIT ne créditent pas le destinataire.
- **Point nouveau** : le DEPOSIT existe aussi **pour les monnaies locales** (`views.py:440-476`, `validators.py:125-159`). C'est la remise en euros d'un lieu fédéré, ou du lieu d'origine, qui vide son jeton.

**Supposé / à vérifier** : le nombre de lignes TRF, VID et COR en prod sur chaque asset local.

## 4. Wallets et porteurs

**Vérifié :**
- Wallet d'utilisateur : `FedowUser.wallet` (`models.py:1008`).
- Wallet de lieu : `Place.wallet` (`models.py:1017`).
- Wallet primaire : `Configuration.primary_wallet` (`models.py:961`).
- Wallet éphémère : `Card.wallet_ephemere` (`models.py:1155`). `Card.get_wallet()` **en crée un** dès qu'une carte n'a ni utilisateur ni wallet (`models.py:1158-1170`).
- **Wallets orphelins** : le VOID ne vide que les monnaies **du lieu demandeur** et le FED (`serializers.py:235-243`). Il détache ensuite le wallet éphémère (`serializers.py:273`). Les jetons d'un asset A vidés chez un lieu B fédéré restent sur un wallet que plus aucune carte ne pointe. `lost_my_card_by_signature` détache aussi la carte (`views.py:367-376`).
- Le primaire ne porte normalement rien en monnaie locale : un DEPOSIT ne le crédite pas.
- **Retrouver tous les porteurs** : `Token.filter(asset=A)` sur tous les wallets, puis classer chaque wallet par `user`, `card_ephemere`, `place` ou `primary`. Ce qui reste est orphelin.
- Il faut faire **l'union avec les wallets présents dans des transactions**. Sinon un jeton à 0 mais dont le recalcul donne un solde positif (écart) disparaît.

## 5. Fédération : unité minimale de migration

**Vérifié :**
- `Federation(places, assets)` (`models.py:913-918`).
- `Place.federated_with()` accepte : les assets de toutes ses fédérations (non archivés), **plus le FED automatiquement**, plus ses propres assets (`models.py:1053-1076`). Le résultat est mis en cache 120 s.
- Une vente exige que l'asset soit accepté par le lieu qui encaisse (`models.py:714`, `serializers.py:1300`).
- Côté Lespass, le moteur se règle **par lieu** (`Customers/models.py:38-46`) et la V2 accepte les mêmes fédérations (`services.py:105-123`).

**Conséquence :** l'unité minimale est la **composante connexe du graphe lieux ↔ monnaies locales**, FED exclu. Prenons un asset A et le lieu P0 qui l'a créé. Il faut basculer :
- P0 ;
- tous les lieux des fédérations qui contiennent A ;
- puis, de proche en proche, les autres monnaies locales que ces lieux acceptent.

Il faut ajouter **les lieux sortis de la fédération** : leur wallet garde ses créances (la fédération se modifie dans l'admin, `admin.py:15-17`, et par la commande `federations --remove_*`).

Cas CLAF : un TLF fédéré entre environ 36 lieux (`TECH_DOC/SESSIONS/FEDOW_IMPORT/14-spec-tests-federation-inter-lieux.md:12`).

Le jeton d'un lieu B pour l'asset A est **une créance de B sur A**, à rembourser en euros par une remise en banque locale (DEPOSIT).

## 6. Cartes

**Vérifié :**
- Champs Fedow (`models.py:1141-1156`) : `uuid` (clé, **différent du QR**), `first_tag_id` (unique, 8 caractères), `complete_tag_id_uuid`, `qrcode_uuid` (unique), `number_printed` (unique), `user`, `origin` (Origin = lieu + génération), `primary_places` (lien plusieurs-à-plusieurs), `wallet_ephemere`.
- Correspondance Lespass (CHANTIER-02 §4.1 étape 6, `QrcodeCashless/models.py:48-87`) :
  - `tag_id` ← `first_tag_id`
  - `number` ← `number_printed`
  - `CarteCashless.uuid` ← **`qrcode_uuid`**
  - `detail` ← Detail(lieu, génération)
- `Transaction.card` en V1 pointe sur `Card.uuid` de Fedow. **La jointure doit passer par `first_tag_id`.**
- CHANTIER-02, décision D3 : **pas de rapatriement en lot**. La plupart des cartes porteuses n'existent donc pas dans Lespass.
- CHANTIER-02, décision D1 : une carte d'un lieu legacy est refusée au scan.

**Supposé / à vérifier** : où vont les cartes primaires (`primary_places`) en V2 (CartePrimaire ou ResponsableCaisse) ?

## 7. Plusieurs instances Lespass

**Vérifié :**
- Fedow n'a aucune notion d'instance. Seul `Place.lespass_domain` porte l'information : texte libre, non modifiable (`models.py:1033`).
- Il est rempli à la création avec `tenant_config.domain()` (`fedow_api.py:739, 753` ; `validators.py:52-56`).
- `PlaceAPI.update` ne fait rien (`views.py:958-959`) : le domaine reste celui d'origine.
- Les utilisateurs et les wallets sont **globaux** à Fedow. L'email est unique (`models.py:1003`). Dans Lespass, `user.wallet.uuid` vaut l'uuid Fedow (`fedow_api.py:619-631`).

**Conséquence :** un script lancé depuis une instance doit prendre ses lieux par le `FedowConfig.fedow_place_uuid` de **ses** tenants (`fedow_connect/models.py:96-101`), pas par le suffixe du domaine. Des porteurs peuvent n'avoir de compte que sur l'autre instance. Une composante qui mélange `.coop` et `.re` ne peut pas entrer dans une seule base V2.

**Supposé / à vérifier** : les chiffres de B7 (lieux `.re`, `xxx.None`) n'ont pas été revérifiés. Ce sont des données de prod.

## 8. Base de données et accès

**Vérifié :**
- Fedow tourne sur **SQLite** (`fedowallet_django/settings.py:132-137`). Postgres est commenté dans les settings et le `docker-compose.yml`.
- En SQLite, les UUID sont stockés **sans tirets** (DRIFT §10.2).
- La sauvegarde borg fait un instantané cohérent par l'API backup de SQLite (CHANGELOG 2026-11-11).

**Routes de lecture qui existent vraiment :**

| Route | Permission | Remarque |
|---|---|---|
| `POST transaction/list_by_asset/` | clé du lieu + signature d'un wallet | Tout l'asset si c'est le lieu d'origine, **sans CREATION**, **sans le champ `card` ni le checkout** (`TransactionSimpleSerializer`), **pas de pagination** (`views.py:1647-1680`) |
| `GET transaction/` | clé du lieu seule pour un lieu Lespass (extension S6, `permissions.py:268-269`) | Renvoie **toutes** les transactions de Fedow, avec le sérialiseur de carte qui appelle `get_wallet()` (`views.py:1723-1725`) |
| `GET transaction/<uuid>/` | **ouvert à tous** (`views.py:1807-1808`) | — |
| `GET wallet/<uuid>/` | clé du lieu | Jetons filtrés sur les assets acceptés par le lieu demandeur (`serializers.py:154-170`) |
| `GET asset/<uuid>/` (+ `retrieve_total_by_place`, `total_by_place_with_uuid`, `retrieve_bank_deposits`) | clé du lieu | Totaux, et wallets **de lieux seulement** |
| `GET card/<tag>/`, `card_tag_id_retrieve`, `card_number_retrieve`, `qr_retrieve` | clé du lieu | **Ces routes écrivent** : `get_wallet()` crée un wallet éphémère (`views.py:294-357, 378-393`) |
| `GET statistiques_reseau/` | clé racine | Agrégats seulement |

**Aucune route ne liste les porteurs d'un asset, ni les cartes, ni les wallets.** Il faut donc lire une copie SQLite ou écrire une commande Fedow en lecture seule. Ce sont les seules voies sûres.

## 9. Pièges d'argent

**Vérifié :**
- Unités : centimes entiers partout (`models.py:403`). Pas d'arrondi dans Fedow.
- Pas de solde négatif en V1 : entier positif, avec la contrainte CHECK que Django pose sur SQLite. En V2, `IntegerField` accepte le négatif (`fedow_core/models.py:362`).
- **Assets archivés** : on ne peut plus vendre avec, mais on peut encore les rembourser (vidage sans filtre `archive`, `serializers.py:235`) et les fusionner (`serializers.py:1192-1194`). Il faut donc les migrer.
- **`archive=True` ne gèle pas un asset.** Le remboursement, la fusion et le DEPOSIT local (`validators.py:127` porte sur `Asset.objects.all()`) passent encore. En plus, le cache des assets acceptés dure 120 s et `archive_asset` ne le vide pas (`views.py:200-209`).
- **Stripe en attente** : sans objet pour les monnaies locales. Les checkouts locaux sont `FROM_LESPASS` et créés de façon synchrone (`serializers.py:959-970`). En revanche, un paiement Lespass encore en cours déclenchera `refill_from_lespass_to_user_wallet` **après** l'instantané.
- LaBoutik V1 écrit sur Fedow de façon synchrone. Je n'ai trouvé aucun mécanisme qui rejoue les écritures `sync_fedow=False` plus tard.
- **Chaîne de hash** : elle est forkée (DRIFT §6). Le hash V1 n'est pas recalculable en V2, car il inclut l'uuid de la Card Fedow, le `checkout_session_id` et le maillon précédent (`models.py:519-539`).
- La commande `assets --create --wallet_origin` accepte n'importe quel wallet comme origine (`commands/assets.py:48-59`). Un asset peut donc avoir une origine qui n'est pas un lieu.

**Supposé / à vérifier** : l'unité de TIM et FID (centièmes ?) côté LaBoutik.

---

## Table de correspondance proposée (legacy → `fedow_core` V2)

**Asset**

| V1 | V2 |
|---|---|
| `uuid` | `uuid` (garder le même) |
| `name`, `currency_code`, `category` (TLF/TNF/TIM/FID) | identiques |
| `wallet_origin` | wallet **« Lieu {schema} »** du tenant (`services.py:255-334`), **pas** l'uuid du wallet de Place Fedow |
| — (via `Place.uuid`) | `tenant_origin` = Client dont `FedowConfig.fedow_place_uuid` vaut `Place.uuid` |
| `archive` | `archive` ; `active=True` |
| `created_at` | `created_at` : **attention, `auto_now_add`**, il faut une mise à jour après création |
| `img`, `comment`, `id_price_stripe` | perdus ou mis de côté (pas de champ V2 ; `id_price_stripe` est réservé au FED) |

**Federation**

| V1 | V2 |
|---|---|
| `uuid`, `name`, `description` | identiques (`name` est unique en V2 : risque de collision) |
| `places` | `tenants` (lieux convertis en Client) |
| `assets` | `assets` (sans FED, ni SUB, ni BDG) |
| — | `created_by` : à décider |

**Wallet** (`AuthBillet.Wallet`)
- Utilisateur, éphémère, orphelin : même `uuid` ; `public_pem` ← `public_pem` ; `origin` à décider.
- Lieu : correspondance vers le wallet « Lieu {schema} ».
- Primaire : aucune correspondance (doit porter 0 en local).

**Token**

| V1 | V2 |
|---|---|
| `uuid` | `uuid` |
| `wallet` | wallet converti |
| `asset` | `asset` |
| `value` | `value`, **après** réconciliation recalcul hors COR = `token.value` |

**Transaction**

| V1 | V2 |
|---|---|
| `uuid` | `uuid` ; `id` auto ; `migrated=True` ; `hash=None` (hash V1 rangé dans `metadata`) |
| `sender` | wallet converti |
| `receiver` | wallet converti, **ou `None`** pour : RFD local, BNK, COR dont le destinataire est le primaire |
| `action` | FST→FST, CRE→CRE, **REF→RFL**, SAL→SAL, QRS→QRS, FUS→FUS, RFD→RFD, **BNK→DEP** ; COR : exclure du recalcul ; TRF/VID : vérifier qu'il y en a 0 |
| `amount`, `datetime`, `ip` | identiques |
| `comment` | `comment` (`None` devient `''`) |
| `metadata` | `metadata` (`None` devient `{}`), enrichi de `previous_transaction`, du hash V1, de `last_check`, de l'uuid et du `session_id` du checkout V1, de `subscription_first_datetime` |
| `card`, `primary_card` | `CarteCashless` retrouvée par **`tag_id = Card.first_tag_id`** |
| `checkout_stripe` | `checkout_stripe` : **ne pas copier** (en V2 c'est l'uuid d'un `Paiement_stripe` Lespass). Le retrouver par la metadata, sinon `None`. |
| `subscription_type`, `subscription_start_datetime` | identiques |
| — | `tenant` (obligatoire) : FST/CRE/REF → lieu d'origine ; SAL/QRS/RFD → lieu destinataire ; FUS → lieu d'origine de la carte (`serializers.py:1320`), sinon origine de l'asset ; DEP/COR → le côté qui est un lieu, sinon l'origine |

**Card → CarteCashless**
- `tag_id` ← `first_tag_id` ; `number` ← `number_printed` ; `uuid` ← `qrcode_uuid` ; `detail` ← Detail(tenant de `Origin.place`, `Origin.generation`).
- `user` ← utilisateur Lespass retrouvé par l'email du FedowUser.
- `wallet_ephemere` ← Wallet(uuid = uuid du wallet éphémère).

---

## Risques classés

### Bloquants

1. **Migrer une monnaie partagée lieu par lieu.** Exemple : 50 € de TLF CLAF migrés en V2 chez P1, alors que P2 est encore en V1. Le LaBoutik de P2 lit toujours 50 € chez Fedow : le porteur dépense deux fois, et 50 € sont créés. `archive` ne gèle pas (voir §9). Unité = composante connexe (§5). Il faut couper les LaBoutik V1 et les appels Lespass legacy de toute la composante, et solder les jetons V1.
2. **Copie brute des transactions (B4 étendu).** Un festival rembourse 3 000 € en espèces (RFD local) : le recalcul V2 (`verify_transactions.py:204-226` crédite tout destinataire) attribue 3 000 € de jetons au lieu. Pareil pour les remises en banque (BNK) et les corrections (COR). Les codes d'action renommés (REF/RFL, BNK/DEP) faussent aussi les statistiques. Ensuite `--fix-tokens` « corrige » vers la mauvaise valeur.
3. **`Token.value` non prouvé.** On ne sait pas si `reconcile_tokens` a tourné. Et une vente dont l'INSERT a échoué débite le client sans laisser de transaction (§2). Exiger, jeton par jeton, recalcul hors COR = `token.value`, et arbitrer chaque écart avec LaBoutik.
4. **Porteurs hors utilisateurs.** Cartes anonymes de festival (wallets éphémères), wallets orphelins après un VOID : 2 000 cartes à 3 € font 6 000 € de dette qui disparaît. Les cartes n'existent pas dans Lespass (D3) : il faut les créer avec leur wallet éphémère.
5. **Mauvais wallet de lieu.** Les jetons des lieux posés sur le miroir `FedowConfig.wallet` (`fedow_api.py:770`) sont invisibles pour la V2, qui utilise « Lieu {schema} ». Les créances entre lieux sont perdues, et `wallet_origin` est faux (B2).
6. **Deux instances (B7).** Une composante à cheval sur `.coop` et `.re` ne peut pas migrer d'un bloc. Des porteurs n'ont pas de compte dans l'instance qui migre. `lespass_domain` n'est pas fiable.

### Majeurs

7. **Lecture par l'API.** Les routes de carte et `GET transaction/` **écrivent dans Fedow** (création de wallets éphémères) et chargent le seul verrou d'écriture SQLite. `list_by_asset` perd la carte et les CREATION. Lire plutôt une copie SQLite.
8. **TNF acheté en euros** (achat Lespass) : classer par catégorie sous-estime la dette en euros.
9. **Filtrer `archive=False` perd la dette** des monnaies archivées, qu'on peut encore rembourser.
10. **Jointure des cartes par `Card.uuid`** au lieu de `first_tag_id` : lien faux ou cassé.
11. **`tenant` obligatoire en V2.** Une FUSION vient d'une carte dont le lieu d'origine est parfois legacy ou sur l'autre instance ; un DEPOSIT ou une COR n'a pas de lieu naturel.
12. **Lieux sortis d'une fédération** qui gardent des jetons A : créances oubliées.
13. **`checkout_stripe` n'a pas le même sens** en V1 et en V2 : le copier crée une référence fausse.
14. **Recharges Lespass en vol.** Une recharge locale déclenchée par Lespass après l'instantané crédite la V1 après la bascule. Il faut basculer le flux Lespass au même instant.
15. **Hash V1 forké** et impossible à recalculer : le ranger en metadata, ne jamais le revérifier en V2.

### Mineurs

16. `created_at` en `auto_now_add` : la date d'origine est perdue.
17. `comment` et `metadata` à `None` en V1, non nuls par défaut en V2.
18. Unité de TIM et FID à confirmer.
19. Collision possible sur le nom de fédération en V2.
20. Cache de 120 s sur les assets acceptés.
21. Les lignes importées arrivent après les ventes V2 récentes, car la V2 trie par `id`.
22. Assets dont l'origine n'est pas un lieu (commande `assets --create --wallet_origin`).
23. Il reste à confirmer qu'il y a 0 ligne TRF, VID et SUB sur les assets locaux.