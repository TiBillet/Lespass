# Exploration 7 : importer tout l'historique de l'ancien Fedow dans `fedow_core`

Mission en lecture seule : aucun fichier modifié, aucune commande en écriture, aucune donnée de prod lue. Aucun chiffre de prod n'a été mesuré ici. Les chiffres cités viennent du code et des docs. Les requêtes à lancer sur un instantané sont en fin de rapport.

Préfixes : `F/` = `/home/jonas/TiBillet/dev/Fedow/`, `L/` = `/home/jonas/TiBillet/dev/Lespass/`.

---

## 0. Prémisses à corriger (vérifié dans le code)

1. **La chaîne `previous_transaction` est propre à chaque asset.** Elle n'est pas commune à tous les assets. `_previous_asset_transaction()` lit `self.asset.transactions…order_by('datetime').last()` (`F/fedow_core/models.py:546-549`), et `save()` l'utilise (`:639`). Elle est fourchue par la concurrence : 320 forks sur le FED (`F/TECH_DEV/DRIFT/README.md` §6).
2. **`VID` et `TRF` ne sont jamais écrits.**
   - « Vider et délier » (VOID) n'écrit que des lignes `REFUND` (`F/fedow_core/serializers.py:241-256`), puis délie la carte (`:260-272`).
   - Aucun code ne crée `TRF` ou `VID` : grep de tous les `Transaction.objects.create` et `Transaction(`, aucun `RunPython` dans `F/fedow_core/migrations`. Le pickaxe git ne trouve que le commit de tests `9bbfa99`.
   - `save()` n'a aucune branche TRF ou VID : effet nul.
3. **`BNK` existe sur les assets locaux.** `local_asset_bank_deposit` (`F/fedow_core/views.py:439-470`) refuse le FED (`F/fedow_core/validators.py:139-140`). Le montant vaut le solde entier du lieu (`:149`).
4. **`reconcile_tokens` est passé en prod la nuit du 10 au 11/06** (`L/TECH_DOC/SESSIONS/FEDOW_IMPORT/HANDOFF.md:136`). La commande a ensuite été **supprimée** (`b70431c`, « Remove obsolete »). Il faudra la restaurer pour une seconde passe.
5. **SUB et BDG sont hors périmètre par construction.** SUB exige un asset SUBSCRIPTION (`models.py:669`). BDG porte sur des assets BADGE (`serializers.py:867`, `views.py:722`). Aucun ne peut toucher TLF, TNF, TIM ou FID.

---

## 1. Sémantique : option (a) normaliser, ou (b) garder la règle V1

### Vérifié dans le code

**Effets V1 sur les soldes** (`F/fedow_core/models.py:643-811`) :

| Action | Effet V1 | Lignes |
|---|---|---|
| CRE | crédite le receiver (= sender = lieu) | 649-664 |
| SUB | crédite le receiver | 667-679 |
| REF | débite le lieu, crédite l'usager | 682-704 |
| SAL, QRS | débit / crédit | 707-748 |
| FUS | débit / crédit | 751-759 |
| RFD | débite seulement, sauf FED vers un lieu non primaire | 762-781 |
| BNK | débite seulement | 783-800 |
| COR | crédite le receiver si receiver ≠ primaire, sinon débite le sender | 802-811 |
| FST, TRF, VID, BDG | aucun effet | — |

**Règle V2** (`L/fedow_core/services.py:843-873`) :
- pas de débit pour FST, CRE, RFL, BTR ;
- crédit du receiver s'il n'est pas `None` et si l'action n'est pas BTR.

**Écarts entre V1 et V2, sender et receiver gardés tels quels :**
- **REF→RFL** : V2 ne débite pas le lieu (constat confirmé).
- **RFD local** et **BNK→DEP** : V2 crédite le receiver.
- **COR** : absent de V2.
- **TRF, VID** : V2 débite et crédite (sans objet : aucune ligne).

**L'écart REF est le plus gros, et l'audit B4 l'a raté.** B4 (`02-audit-profond.md:78-81`) ne parle que de RFD et BNK. Si on garde CRE (qui crédite le lieu) et qu'on mappe REF→RFL (sans débit), le solde V2 du lieu vaut le solde V1 **+ Σ de toutes ses recharges**.

### Option (a) : normaliser à l'import

Mapping :
- CRE avec `receiver=None` (effet nul) ;
- REF→RFL (crédite l'usager) ;
- RFD et BNK→DEP avec `receiver=None` ;
- COR et MIG en nouveaux codes V2 sans effet.

Ce qui casse :
- **Exact seulement si ΣCRE = ΣREF par asset.** CRE et REF ont le même wallet (`wallet_origin`, asserts `:657` et `:701`). Le code actuel écrit toujours la paire (`serializers.py:1463-1520`, `:988-1022`). L'ancienne méthode « ex methode » (`:1277-1280`) et les CRE orphelines (`models.py:556-561`) peuvent casser l'égalité. Sinon le solde du lieu est faux de s = ΣCRE − ΣREF. Il faut alors une ligne d'ajustement inventée, contraire à « à l'identique ».
- On perd le receiver V1 de RFD et BNK : il faut le garder dans `metadata`.
- Les lignes importées dépendent des règles V2 du moment. Une évolution future (par ex. faire débiter RFL) recalculerait l'historique autrement.

### Option (b) : `migrated=True` et règle V1 figée

On garde sender, receiver et le sens V1. Le code d'action est renommé (REF→RFL, BNK→DEP).

Ce qui casse :
- Seul `verify_transactions` refait les soldes à partir des lignes. Il lui faut une branche `migrated`, qui s'ajoute au correctif B1 déjà nécessaire.
- `TransactionService.creer` ne rejoue jamais l'historique : rien à changer.
- `BankTransferService.calculer_dette` (`services.py:1027-1053`, FED seulement `:1075-1078`) : rien pour le local. **Au futur import du FED**, les RFD FED migrés compteraient comme une dette du pot central déjà réglée par BNK : il faudra exclure `migrated`.

### Effets communs aux deux options

| Lecteur | Effet |
|---|---|
| `seo/observatoire.py:532` (SAL V2) et `:662-664` (RFL hors FED) | **double comptage** avec `statistiques_reseau` de l'ancien Fedow (SAL+QRS, REF : `F/fedow_core/views.py:1866-1904`). Il faut exclure `migrated=True`. |
| `laboutik/reports.py:893-898`, `comptabilite/rapport.py:2350-2356` | ne lisent que `Token`, pas `Transaction` : pas d'impact de sémantique. Le « reste sur carte » devient juste. |
| « Mon compte » (`BaseBillet/views.py:2376-2400`) | ne lit que l'ancien Fedow : rien ne change tant que la vue n'est pas modifiée (voir §8). |
| `verify_transactions` | B1 confirmé. Débits exclus : seulement `[FIRST, CREATION]` (`:204`). Tous les receivers sont crédités (`:212-216`), alors que `services.py` exclut RFL et BTR. Avec `--tenant`, les transactions sont filtrées par tenant (`:195-197`) : faux écarts sur les assets fédérés. `--fix-tokens` écrit une valeur absolue sans verrou (`:350-357`). |

**Recommandation : (b).** C'est la seule option exacte ligne par ligne par construction : la formule V1 est celle validée par le DRIFT. Elle est indépendante des futures règles V2, et elle ne demande qu'une fonction (la vérification).

---

## 2. Le cas COR : la première analyse a raison

### Vérifié dans le code

- `reconcile_tokens` calcule le solde attendu avec des listes **sans COR** (`git show fbe0c47:…reconcile_tokens.py:9-16, 53-64`).
- Il calcule `ecart = attendu − token.value` (`:70`), puis crée une COR du montant de l'écart (`:93-111`).
- Effet de la COR (`models.py:808-811`) : `token.value` rejoint exactement l'attendu **hors COR**.
- DRIFT §9 point 1 (`README.md:231-233`) le dit explicitement : la COR est « exclue du calcul d'attendu pour ne pas se neutraliser ».
- §10.1 « oublie » donc COR **volontairement**. Compter COR donne un écart de −C, c'est-à-dire un double comptage.

### Formule exacte

Pour un wallet w et un asset a :

```
attendu(w,a) = Σ amount [receiver=w, action ∈ {SAL,QRS,REF,FUS,CRE,SUB}]
             − Σ amount [sender=w,   action ∈ {SAL,QRS,REF,FUS,RFD,BNK}]
             + [a=FED ∧ w lieu ∧ w≠primaire] · Σ amount [receiver=w, RFD]
```

FST, TRF, VID, BDG et **COR** sont exclus. Après la nouvelle action, on ajoute **MIG** aux débits.

On a `token.value = attendu + C + L`, avec C = effets des COR et L = pertes non tracées. Après la réconciliation, C = −L(avant le 11/06). D'où `token.value = attendu + L(après le 11/06)`.

### Supposé

L(après le 11/06) n'est probablement pas nul. Le correctif F() empêche les lost-updates. Mais le cas « token écrit, INSERT échoue » subsiste : il est documenté dans `serializers.py:1414-1426` et DRIFT §7 (dernière ligne). Il faut donc **mesurer `attendu` contre `token.value` avant MIG**, et refaire une réconciliation si besoin.

Bug mineur de `reconcile_tokens` : si l'écart du wallet primaire est positif, sender = receiver = primaire. La branche `:811` **débite** au lieu de créditer. Cela ne concerne que le FED.

---

## 3. Les transactions FED dans l'historique d'un usager

### Vérifié dans le code

- **FUS** : une ligne par token (`serializers.py:651-666`). Chaque ligne n'a qu'un asset.
- **QRS en cascade** : une ligne par asset (`serializers.py:1124-1150`).
- **Chaîne** : propre à chaque asset (§0).

Pour un asset local donné, il suffit d'importer `WHERE asset_id = X` : FST, toutes les lignes, puis MIG. La chaîne de cet asset est close : aucune ligne FED n'y est référencée. Le FED reste dans sa propre chaîne, côté ancien Fedow.

Pour garder la chaîne lisible et vérifiable en V2, mettre dans `metadata.legacy` :
- `hash` et `previous_transaction` (uuid et hash) ;
- `last_check` ;
- `card.uuid` et `primary_card.uuid` (ce sont les uuid **Fedow** des cartes, pas `qrcode_uuid`) ;
- `checkout_session_id_stripe` et `subscription_first_datetime`.

Ce sont les champs de `dict_for_hash` (`models.py:519-539`) absents des colonnes V2. Le hash pourra ainsi être recalculé. Les forks sont à documenter, pas à réparer.

Le hash V2 est individuel et nullable (`L/fedow_core/models.py:502-508`). Laisser `hash=null` et `migrated=True`, comme prévu dans la docstring du modèle (`:490-500`).

---

## 4. Cartes

### Vérifié dans le code : actions qui remplissent `card` / `primary_card`

| Action | card | primary_card | Référence |
|---|---|---|---|
| SAL | toujours | toujours | asserts `models.py:718`, `:725` |
| REF local et sa CRE | oui | oui | `serializers.py:1310-1318`, `:1489-1500` |
| REF/CRE Lespass | non | non | `:997-1009` |
| RFD en caisse | oui | oui | `:251-253` |
| RFD en ligne | non | non | `views.py:654-664` |
| FUS | oui | non | `models.py:753` |
| QRS | non | non | `serializers.py:1150-1151` |
| BNK, COR, FST | non | non | — |

Les cartes Fedow ont `first_tag_id` et `qrcode_uuid` (`F/fedow_core/models.py:1144-1147`). V2 : `card` et `primary_card` sont des FK nullables vers `CarteCashless` (`L/fedow_core/models.py:581-607`).

**Créer toutes les cartes en local est à proscrire.**
- D3 refuse le rattrapage en lot.
- D1 refuse les cartes d'un lieu legacy.
- Créer un `Detail` pour une origine legacy déclenche la **raison 6** (`L/Customers/bascule_vers_v2.py:138`) : le lieu d'origine ne pourrait plus basculer.

**Alternative retenue :**
- FK posée seulement si la carte existe déjà en local (`tag_id = first_tag_id`) ;
- sinon `card=None` ;
- toujours `metadata.legacy.card = {first_tag_id, number_printed, qrcode_uuid, uuid_fedow}`, même chose pour la carte primaire.

L'usage reste possible sans FK : les wallets portent l'uuid legacy. Au premier scan, `obtenir_wallet_carte_depuis_fedow` fait un `get_or_create(uuid=wallet_uuid)` et rattache le wallet éphémère (`laboutik/views.py:1679-1690`). Les tokens importés deviennent alors joignables.

### Supposé

Le nombre exact de lignes avec carte est à mesurer (requête R3).

---

## 5. `tenant` obligatoire

### Vérifié dans le code

- `Transaction.tenant` est NOT NULL (`L/fedow_core/models.py:691-698`).
- `Asset.tenant_origin` est NOT NULL et PROTECT (`:146-152`).
- Le check 3 de `verify_transactions` exige tenant = origine de l'asset ou membre de `federated_with`.
- Correspondance lieu ↔ tenant : `FedowConfig.fedow_place_uuid` (`fedow_connect/models.py:96`, application tenant). Repli : `Place.lespass_domain` vers `Domain`, avec la fragilité acceptée en D1.

### Règle proposée

| Cas | tenant |
|---|---|
| SAL, QRS | tenant du lieu receiver, s'il est l'origine ou fédéré ; sinon tenant d'origine de l'asset |
| CRE, REF, RFD local | tenant d'origine (asserts `models.py:657`, `:701`, `:768`) |
| BNK | tenant du lieu sender s'il est membre ; sinon origine |
| FUS (sans lieu), COR (pivot primaire), MIG, FST | tenant d'origine de l'asset |
| Lieu hors tenant (instance `.re`, `lespass_domain` « None », lieu disparu) | tenant d'origine de l'asset, plus `metadata.legacy.place = {uuid, name}` ; wallet importé avec `origin=None` |
| **Asset dont le lieu d'origine n'est pas un tenant de cette base** | **import impossible** (`tenant_origin` NOT NULL). Ne jamais lancer MIG sur cet asset : on l'importe sur l'autre instance, ou il reste en legacy. |

`Asset.federated_with` et `Federation.assets` doivent être remplis depuis les fédérations legacy. Sinon le check 3 échoue et la caisse refuse l'asset (02b, finding « fédération cassée »).

---

## 6. La nouvelle action « Migration vers V2 » (MIG)

### Vérifié dans le code

**Migration Django : quasi gratuite.** Les `choices` ne sont pas une contrainte SQL.
- Django 4.2.30 (`F/poetry.lock:683-690`) classe `choices` dans `non_db_attrs`.
- `_field_should_be_altered()` ne modifie rien dans ce cas (sources Django 4.2.30, `base/schema.py:1508-1523`).
- Une migration `AlterField` (comme `0024`) reste à faire pour que `makemigrations --check` passe. Elle est **sans SQL**, donc sans reconstruction de table SQLite.

**Ce que Lespass fait d'un code inconnu : BLOQUANT.**
- `TransactionSimpleValidator.action` est un `ChoiceField` (`L/fedow_connect/validators.py:143`), utilisé par `TokenValidator.last_transaction` (`:170`).
- Côté Fedow, `last_transaction` = dernière transaction du couple (wallet, asset) (`F/fedow_core/models.py:424-431`), envoyée pour **tous** les tokens, même à 0 (`F/fedow_core/serializers.py:154-170`, `:557`).
- Après MIG, la dernière transaction de chaque token migré **est** MIG. Les validateurs `WalletValidator`, `CardValidator` et `PaginatedTransactionValidator` lèvent alors une exception (`fedow_api.py:588-595`, `:1303-1310`, `:1449-1456`).
- Conséquences : `NFCcard.retrieve` en caisse, « Mon compte », le remboursement FED, `fedow_public.retrieve_transactions` (`fedow_public/views.py:94`) et `transactions_table` (non protégé) cassent.
- **Lespass doit connaître `MIG` et être déployé (`.coop` ET `.re`) avant la première MIG.**
- LaBoutik V1 n'est pas touché : son `TokenValidator` n'a pas de `last_transaction` (`LaBoutik/fedow_connect/validators.py:120-131`).

**Le signal `post_save` de l'ancien Fedow** ne concerne que SUB (`F/fedow_core/signals.py:18-23`) : MIG n'a aucun effet de bord.

### Conception proposée

Dans `Transaction.save()` :
```python
if self.action == Transaction.MIGRATION:   # 'MIG'
    assert self.asset.category in [TLF, TNF, TIM, FID]
    assert self.amount > 0 and self.amount == token_sender.value  # on vide tout
    assert self.receiver_id == Configuration.get_solo().primary_wallet_id  # pivot, comme BNK/COR
    token_sender.value -= self.amount      # pas de crédit
```

Place dans la chaîne :
- MIG passe par `save()` : `previous_transaction` = dernière transaction de l'asset, hash normal.
- Les MIG sont créées **une par une**, asset gelé, sinon de nouveaux forks apparaissent.
- La dernière MIG d'un asset devient la tête de chaîne : c'est le sceau du registre V1.

Faut-il l'importer dans `fedow_core` ? **Oui**, comme ligne `MIG` sans effet. C'est le lien entre les deux registres : **même uuid** (tous les uuid importés sont conservés, unicité en `L/fedow_core/models.py:479-485`). Pas de transaction d'« ouverture » séparée : le solde V2 vient de l'historique rejoué. Il faut ajouter `MIG` et `COR` aux `choices` V2 (migration sans SQL côté PostgreSQL aussi).

### Supposé

Le choix du receiver est à arbitrer. Primaire = convention « sortie du registre ». Il crée un `Token(primaire, asset)` à 0, comme COR le fait déjà (`models.py:626-629`).

---

## 7. Ordre et idempotence

**Ordre recommandé : gel → MIG à 0 → instantané → import.** L'ordre inverse (instantané → import → MIG) laisse une fenêtre : une vente ou un remboursement legacy après l'instantané donne une MIG plus petite que le solde importé, donc de l'argent créé.

Le gel tient pour ces raisons (vérifié) :
- `archive=True` bloque `TransactionW2W` (`serializers.py:1159`), QRS (`:867`, `:906`) et la recharge Lespass (`queryset archive=False`).
- FUS reste permise sur un asset archivé (`:1193`), mais ne déplace que des tokens > 0.
- RFD et BNK local prennent `value > 0` : rien après MIG.

**Clé d'idempotence :** `Transaction.uuid` legacy (unique en V2). On saute les uuid déjà présents et on vérifie que les champs sont identiques. `Token.value` est **posé en absolu** à la valeur rejouée, jamais incrémenté.

**Granularité : une transaction PostgreSQL par asset.** C'est l'unité de la chaîne et de MIG. L'unité de bascule reste la fédération entière (02b). Une coupure en cours d'import n'écrit rien : on relance sur le même instantané.

**Barrière avant d'ouvrir :** pour chaque (wallet, asset), solde V2 rejoué (hors MIG) = `MIG.amount`, et Σ V2 = Σ MIG.

**Coupure entre MIG et import :** l'asset est à 0 en legacy et absent en V2, donc l'argent est gelé des deux côtés. On garde l'instantané pour reprendre. Il n'existe pas aujourd'hui d'action d'annulation : une COR créditrice fonctionnerait, mais fausse la formule (COR exclue).

---

## 8. « Mon compte » après l'import

### Vérifié dans le code

- `transactions_table` (`BaseBillet/views.py:2376-2400`) et `admin_my_cards` (`:1920-1945`) ne lisent que l'ancien Fedow.
- **Piège de l'uuid identique** : `_agreger_tokens_locaux` saute un token local si un token distant porte le même uuid d'asset (`:1335-1342`). L'ancien Fedow renvoie le token migré à 0 : **l'usager voit 0**.
- Garde `lieu_en_moteur_legacy()` (`:1477`, `:1904`) et garde `module_monnaie_locale` (`:1329`) : un usager qui consulte depuis un lieu legacy ne voit pas sa TLF migrée.

### À changer

1. Ajouter `MIG` aux validateurs (§6).
2. Pour les assets migrés, le token local l'emporte sur le token distant.
3. Afficher les tokens migrés de l'usager quel que soit le moteur du lieu consulté.
4. Historique, recommandation simple : deux sections.
   - « Fedow (FED) » : ancien Fedow, filtré sur les assets non migrés (la paire MIG apparaît sinon).
   - « Monnaies locales » : `fedow_core`, `sender` ou `receiver` = `user.wallet`, triées par **datetime** (pas `id` : `Meta.ordering=['id']`, `models.py:709`, donne l'ordre d'import).

**Usager FED + TLF :** le FED reste lu en legacy, la TLF en V2. La ligne MIG importée explique le passage.

---

## 9. Volumétrie

### Vérifié dans les docs et le code

| Chiffre | Source |
|---|---|
| 201 419 lignes au total | `F/fedow_core/models.py:875` |
| dont 159 128 sans checkout | `:869` |
| ~235 000 lignes (copie plus récente) | `F/fedow_core/views.py:1891` |
| 78 931 lignes FED | `:848` |
| 145 763 lignes (09/06) | 02b `:552` |
| 24 365 liées à un CheckoutStripe | `10-contre-expertises…:166` |
| 38 159 wallets, dont 12 268 orphelins (6 423 avec transactions) | 02b `:663` |
| 2 090 tokens TLF > 0 (17 053 €), 727 TNF > 0 (9 194 €) | 02b `:663` |

### Supposé

- Part locale ≈ 235 000 − FED − SUB/BDG, soit au plus ~150 000 lignes.
- Les 24 365 CheckoutStripe sont presque tous FED (11 510 REF + 11 512 CRE + 785 RFD, 02b `:606`).

**Conséquences :**
- Import en `bulk_create` par lots de ~2 000, une transaction PostgreSQL par asset : quelques secondes à quelques minutes, WAL de l'ordre de 100 Mo.
- Aucun verrou sur des lignes chaudes : asset neuf, tokens neufs, wallets neufs créés avant.
- Index à maintenir : 5 index plus les uniques sur `uuid` et `hash` (`L/fedow_core/models.py:706-718`). Lancer `ANALYZE` après.
- Lire l'**instantané** SQLite (`.backup`), jamais la prod.
- Le signal `post_save` d'Asset ne fait rien dans le schéma public (`L/fedow_core/signals.py:55-75`). Aucun produit de recharge n'est créé, il faudra les créer dans le tenant.

---

## Table définitive : action V1 → V2 (option b)

Pour toutes les lignes importées : `migrated=True`, uuid legacy, `metadata.legacy` (§3, §4), `checkout_stripe=None` (l'uuid Fedow n'est pas un `Paiement_stripe`), checkout gardé dans `metadata`.

| V1 | Code V2 | sender / receiver | Effet sur les soldes (lignes migrées) | tenant |
|---|---|---|---|---|
| FST | FST | gardés (montant 0) | aucun | origine |
| CRE | CRE | gardés (lieu → lieu) | +receiver | origine |
| REF | RFL | gardés | **−sender +receiver** (règle V1) | origine |
| SAL | SAL | gardés | −s +r | lieu receiver, sinon origine |
| QRS | QRS | gardés | −s +r | lieu receiver, sinon origine |
| FUS | FUS | gardés | −s +r | origine (ou lieu de la carte s'il est membre) |
| RFD (local) | RFD | gardés | **−sender seulement** | origine |
| BNK (local) | DEP | gardés (receiver = primaire legacy) | **−sender seulement** | lieu sender, sinon origine |
| COR | **COR (nouveau)** | gardés | **aucun** (§2) | origine |
| MIG | **MIG (nouveau)** | gardés | **aucun** (barrière : = solde rejoué) | origine |
| TRF, VID | TRF, VOI | — | aucun (0 ligne attendue, à vérifier par R1) | origine |
| SUB, BDG | non importés | — | — | — |

Avec l'option (a), la table est identique sauf : CRE `receiver=None`, RFD et DEP `receiver=None`, et un ajustement par asset si ΣCRE ≠ ΣREF.

---

## Modifications de code nécessaires

### Lespass

1. `fedow_connect/validators.py:121-142` : ajouter `MIG` (et `MIGRATION`) à `TYPE_ACTION`. **À déployer en premier, sur `.coop` et `.re`.**
2. `fedow_core/models.py:437-461` : ajouter `COR` et `MIG` aux choix, plus une migration sans SQL.
3. `verify_transactions.py` :
   - corriger B1 (`:204`, `:212-228`) en partageant les listes avec `services.py:843-873` ;
   - ajouter la règle V1 pour les lignes `migrated` ;
   - recalculer sans filtre tenant (`:195-197`) ;
   - faire écrire `--fix-tokens` en `atomic` + `select_for_update`, ou le désactiver.
4. `services.py:843-873` : ajouter COR et MIG à « sans débit » et « sans crédit », par défense.
5. Nouvelle commande `importer_historique_fedow` :
   - lit l'instantané, un asset à la fois, à blanc par défaut ;
   - crée wallets (uuid legacy, y compris orphelins et primaire), asset (uuid legacy), `federated_with` et `Federation.assets` ;
   - écrit les lignes et pose les `Token` en absolu ;
   - applique la barrière MIG.
6. Wallet du lieu : le wallet legacy du lieu (`wallet_origin`) doit être celui que trouve `get_or_create_wallet_tenant` (`services.py:255-335`, nom « Lieu {schema} »). Sinon deux wallets pour un même lieu.
7. `Customers/bascule_vers_v2.py` :
   - **raison 5** (`:128`) compte les assets legacy archivés : un lieu dont la monnaie est migrée **ne pourra jamais basculer**. Exclure les assets présents dans `fedow_core.Asset` ;
   - même chose pour les raisons 3 et 4 (`:101`) chez les partenaires.
8. `BaseBillet/views.py:1329`, `:1335-1342`, `:1477`, `:1904`, `:2376`, `:1920` : voir §8.
9. `seo/observatoire.py:532` et `:662` : exclure `migrated=True`.

### Ancien Fedow

1. `models.py:498-517` : `MIGRATION='MIG'` dans `TYPE_ACTION`, plus la branche `save()` (§6), plus la migration `AlterField` (sans SQL).
2. Nouvelle commande `migrer_vers_v2 --asset … [--apply]` :
   - archive l'asset ;
   - vérifie `attendu == token.value` pour chaque token ;
   - crée les MIG en séquence (`atomic` par asset), pour usagers, wallets éphémères et lieux ;
   - rend la liste (uuid MIG, wallet, montant).
3. Restaurer `reconcile_tokens` (`fbe0c47`) : MIG dans les débits, COR toujours exclue, corriger le sens quand le primaire est sous-compté.

---

## Risques classés

### BLOQUANT

- **B-1 : MIG inconnu de Lespass.** Dès la première MIG, la lecture de carte en caisse, « Mon compte » et le remboursement FED plantent pour chaque porteur de l'asset (§6). Panne générale, pas de perte d'argent directe.
- **B-2 : import avec les règles V2 brutes (B4 tel quel).** REF→RFL sans débit : le wallet d'un lieu ayant rechargé 50 000 € de TLF en reçoit 50 000 € de plus. Le BNK local verse le solde entier (`validators.py:149`) : en cas de reprise de cette logique, **50 000 € payés à tort**.
- **B-3 : COR importée avec son effet.** La correction compte deux fois. Exemple : un lieu sous-compté de 35 € reçoit 35 € créés de nulle part. Les 98 € de dérive locale sont doublés.
- **B-4 : instantané avant MIG sans gel.** Un usager a 20 TLF importés ; il paie 5 chez un partenaire legacy ; la MIG retire 15 ; il dispose de 20 en V2. **5 € créés.**
- **B-5 : MIG sur un asset impossible à importer** (origine `.re`, lieu disparu, partenaire sous LaBoutik V1 donc raison 2). Les soldes tombent à 0 sans contrepartie : **argent détruit**.
- **B-6 : `verify_transactions --fix-tokens` après import (B1).** Les soldes sont réécrits avec la mauvaise formule. Exemple : tous les lieux perdent ou gagnent le montant de leurs recharges.

### MAJEUR

- Dérive résiduelle après le 11/06 (« token écrit sans transaction ») : sans nouvelle réconciliation, la barrière échoue ou fige un écart.
- Deux wallets pour un même lieu : ventes créditées sur l'un, remboursements et virements sur l'autre.
- Raison 5 : le lieu migré reste bloqué en legacy.
- Uuid identique et dédoublonnage : l'usager voit 0 alors qu'il a de l'argent. Risque de réclamations, voire de double remboursement.
- Pas d'action d'annulation de MIG : si l'import échoue, l'asset reste gelé.
- Futur import du FED : `calculer_dette` comptera les RFD migrés comme dette du pot central, déjà payée par BNK. **Double virement.**
- Création de cartes ou de `Detail` en lot : raison 6 sur des lieux legacy.

### MINEUR

- Observatoire en double comptage.
- `id` V2 sans rapport avec la chronologie.
- Produits de recharge absents (signal ignoré dans le schéma public).
- Réimpression du reçu de vidage avec un uuid présent dans les deux registres (`laboutik/views.py:15131-15136`).
- 2 cartes au `first_tag_id` hors format (02b) : à mettre en `metadata`, sans FK.

---

## Requêtes à lancer sur l'instantané (supposé : à mesurer)

- **R1** : nombre par `action` et par catégorie d'asset (vérifier TRF = VID = 0, compter COR sur le local).
- **R2** : par asset local, ΣCRE − ΣREF (s = 0 ? c'est ce qui décide entre a et b).
- **R3** : nombre de lignes avec `card_id` / `primary_card_id` non nuls, par action, sur les assets locaux.
- **R4** : par token local, `attendu` (formule §2) − `token.value` (doit être 0 avant MIG).
- **R5** : forks par asset local (requête §10.3 du DRIFT, adaptée).
- **R6** : places des transactions locales sans `FedowConfig` correspondant (tenant de repli).

Attention : en SQLite, les UUID sont stockés **sans tirets** (DRIFT §10.2).
