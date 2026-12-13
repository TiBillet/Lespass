Je n'ai rien écrit : ni fichier, ni base, ni commande git d'écriture. J'ai lu le code de Lespass sur la branche `panneau-cliclong-laboutik`, et celui de l'ancien Fedow dans `/home/jonas/TiBillet/dev/Fedow`, qui est sur la branche `benchmark` et non `main`.

# Verdict

Le schéma de `fedow_core` peut recevoir une reprise de solde : un Token par client, plus une Transaction d'ouverture marquée `migrated=True`. Mais **trois choses bloquent** avant toute exécution :

1. **`verify_transactions` ne peut pas servir de contrôle.** Il est désynchronisé de `services.py` : le bug B1 de l'audit est toujours là. Sur un solde importé sans historique, `--fix-tokens` **remettrait le solde à 0**.
2. **Le solde resterait aussi dans l'ancien Fedow.** Quatre chemins le lisent ou le dépensent encore pour un lieu V2 : le vidage de carte, la borne, « Mon compte » et le paiement QR. D'où double remboursement en espèces, double affichage et double dépense.
3. **Il n'existe aucune action « reprise / solde d'ouverture ».** `CREATION` est la seule action traitée de la même façon par `services.py` et par `verify_transactions`.

Les tableaux ci-dessous ont tous le même format : affirmation, puis preuve (fichier:ligne).

---

## 1. Les modèles de `fedow_core`

### Vérifié dans le code

| Affirmation | Preuve |
|---|---|
| `Asset.uuid` est la clé primaire, avec `default=uuid4` et `editable=False`. Elle peut recevoir l'uuid de l'ancien Fedow à la création (`editable` ne joue que dans les formulaires). | `fedow_core/models.py:101-105` |
| Catégories d'Asset : TLF, TNF, FED, TIM, FID. SUB et BDG ont été retirées. | `models.py:65-99` |
| `tenant_origin` et `wallet_origin` sont obligatoires (PROTECT). | `models.py:134-152` |
| Créer un FED local est refusé, sauf si le réglage `FEDOW_AUTORISER_ASSET_FED_LOCAL` est activé. | `models.py:242-296` |
| Asset n'a aucun champ pour l'uuid d'origine ni de métadonnées. Seul `unique_fed_asset` le contraint. | `models.py:214-237` |
| `Token.value` est un `IntegerField` signé, en centimes. Un seul Token par couple (wallet, asset). | `models.py:362-378`, migration `0001_initial.py:102` |
| Dans l'ancien Fedow, `value` est un `PositiveIntegerField` en centimes, avec la même unicité. | `Fedow/fedow_core/models.py:403`, `:453` |
| `Transaction.id` est un BigAutoField. `uuid` est unique, « conservé pour les imports ». | `models.py:471-485` |
| `hash` peut être nul et doit être unique, avec un plan en 3 phases. | `models.py:487-508` |
| Le champ `migrated` existe (défaut False). | `models.py:514-517` |
| `datetime` n'est pas `auto_now_add`, justement pour pouvoir importer des dates historiques. | `models.py:607-613` |
| Les champs d'abonnement de l'ancien Fedow sont gardés. | `models.py:642-652` |
| `sender` est obligatoire, `receiver` facultatif. | `models.py:523-543` |
| `amount` est un `PositiveIntegerField` : impossible d'importer un solde négatif en une seule transaction. | `models.py:562` |
| `tenant` est obligatoire (PROTECT). | `models.py:691-697` |
| Il n'y a **aucune** contrainte d'unicité sur `checkout_stripe` (le correctif M1 n'est pas fait). | migration `0001:100-106`, qui ne crée que deux contraintes |
| Les codes d'action diffèrent entre les deux moteurs : recharge `RFL` contre `REF`, vidage `VOI` contre `VID`, dépôt `DEP` contre `BNK`. SUB et BDG n'existent pas en V2. | `models.py:437-447`, `Fedow/fedow_core/models.py:498` |
| `Federation` (tenants, assets, invitations) et le M2M `Asset.federated_with` sont deux mécanismes séparés : M6 n'est pas corrigé. | `models.py:731-825`, `:203-209` |
| Rien ne lit `migrated`, sauf l'admin. | `fedow_core/admin.py:704` |
| Il n'existe **aucune** commande `import_fedow_data` ni `recalculate_hashes`. Seules existent `verify_transactions` et `bootstrap_fed_asset`. Le plan d'import complet n'a jamais été codé. | `fedow_core/management/commands/` ; plan dans `TECH_DOC/SESSIONS/LABOUTIK/DONE/Session 01 - construction UX/phase6_migration.md` |
| Créer un Asset déclenche un signal qui crée un produit de recharge, 4 tarifs et le rattachement aux points de vente cashless. Il agit dans le **schéma courant**, pas dans celui de `tenant_origin`. Dans le schéma public, il ne fait rien. | `fedow_core/signals.py:55-95` |

### Ce qui manque pour un import

- Une action « reprise » / solde d'ouverture.
- Un champ « uuid d'origine » sur Asset et Token.
- Un moyen de passer `uuid`, `datetime` et `migrated` à `TransactionService.creer`, qui impose `timezone.now()` et un uuid aléatoire (`services.py:882-898`).
- Un journal des passages de l'import.

## 2. Écriture des mouvements et `verify_transactions`

### Vérifié dans le code

**Comment un mouvement est écrit.**
- `TransactionService.creer` fait, dans un `atomic` : débit, puis crédit, puis création de la Transaction (`services.py:835-898`).
- Actions sans débit : FIRST, CREATION, REFILL, BANK_TRANSFER (`:843-848`).
- Action sans crédit : BANK_TRANSFER (`:867`).
- `crediter` fait un `get_or_create` puis verrouille la ligne et **ajoute** au solde existant (`:370-383`).
- `debiter` verrouille et revérifie le solde (`:566-591`).

**Ce que vérifie `verify_transactions` exactement** :
1. Les trous dans la suite des `id` (simple avertissement, `:116-169`).
2. Pour chaque Token : `value == Σ(amount reçus) − Σ(amount envoyés, hors FST et CRE)` (`:171-258`).
3. La transaction a pour lieu celui de l'asset, ou un lieu de `asset.federated_with`, sans tenir compte de `Federation` (`:260-330`).

**B1 n'est PAS corrigé dans Lespass.**
- La commande ne dispense de débit que FIRST et CREATION (`verify_transactions.py:204`), alors que `services.py:843-848` en dispense aussi REFILL et BANK_TRANSFER.
- Elle compte BANK_TRANSFER comme un crédit (`:212-216`), alors que les services ne créditent pas.
- `--fix-tokens` écrit sans verrou (`:352-357`).
- Conséquence en production normale : le portefeuille du lieu reçoit les ventes (`receiver = asset.wallet_origin`, `laboutik/views.py:11868`) et envoie les recharges sans être débité (`sender = asset.wallet_origin`, `:9533`). La commande le déclare donc divergent.
- Le HANDOFF affirme « B1 déjà dans le code porté » : c'est **faux** pour ce fichier, qui n'a qu'un seul commit (`e41954a5`).

**Ce qu'elle dirait d'un solde importé sans historique.**
- `ERROR … value=X, attendu=0`.
- Avec `--fix-tokens`, le Token passe à **0** : l'argent importé est effacé.

**Les actions possibles pour une ouverture de solde.**
- REFILL depuis le portefeuille du lieu : le Token du client est cohérent, mais celui du lieu reçoit un débit fantôme dans le contrôle.
- CREATION ou FIRST : cohérent des deux côtés. C'est la seule option sans modifier le code. `CREATION` n'est lue par aucun rapport (seulement `services`, `verify` et les tests).

**`laboutik/management/commands/verify_integrity.py`** ne vérifie que la chaîne des ventes (LigneArticle) et celle des clôtures (`:1-31`). Un import qui n'écrit aucune LigneArticle ne la touche pas.

**Rejouer tout l'historique demanderait :**
- de traduire les codes d'action ;
- de normaliser la sémantique (B4) ;
- que chaque transaction ait un `tenant` et un `sender` ;
- que les cartes existent en local (`card` est une FK) ;
- le FED, impossible à créer en local ;
- de ne pas passer par `creer`, qui date à « maintenant » et revérifie les soldes.

### Supposé

- Le solde d'ouverture (une Transaction CREATION ou une nouvelle action « reprise », `migrated=True`, avec un uuid déterministe) est bien plus sûr que rejouer l'historique.
- L'historique peut rester consultable dans l'ancien Fedow : « Mon compte » le lit déjà là-bas (`BaseBillet/views.py:2376-2386`).

## 3. Les portefeuilles

### Vérifié dans le code

| Affirmation | Preuve |
|---|---|
| `Wallet` contient `uuid` (clé primaire), `origin` (facultatif), `public_pem` et `name`. | `AuthBillet/models.py:106-122` |
| `TibilletUser.wallet` est un OneToOne. | `AuthBillet/models.py:134` |
| **Un usager a bien le même uuid de portefeuille dans les deux moteurs** : `get_or_create_wallet` pose `uuid = réponse de Fedow`, et lève « Wallet and member mismatch » si les deux diffèrent. | `fedow_connect/fedow_api.py:613-636` |
| `declarer_wallet_user_a_fedow` répare un portefeuille divergent par des Transaction FUSION. | `fedow_connect/services.py:35-115` |
| `fusionner_wallet_ephemere` refuse de fabriquer un portefeuille (`WalletUserAbsent`). | `services.py:449-463` |
| Une carte liée porte le portefeuille de la personne, avec le même uuid. | `QrcodeCashless/services.py:148-171` |

**Piège dans `get_or_create_wallet`.** Il appelle `Wallet.objects.get_or_create(uuid=…, origin=connection.tenant)` (`fedow_api.py:623-626`). Si la copie locale existe déjà avec une **autre** origine (créée par l'import, par la lecture d'une carte ou par le rapatriement, `QrcodeCashless/services.py:251-253`), la lecture échoue, la création tente une clé primaire en double, et on obtient une `IntegrityError`.

**Portefeuille du lieu.**
- `get_or_create_wallet_tenant` cherche `origin=tenant` et `name="Lieu <schema>"`. À la création, il prend un uuid **aléatoire** sous verrou consultatif (`services.py:299-335`).
- Ce n'est donc **pas** le portefeuille de la place dans l'ancien Fedow (`FedowConfig.fedow_place_wallet_uuid`, lu à `laboutik/views.py:2687`). Celui-ci est copié en local par `AssetValidator` (`fedow_connect/validators.py:78-81`).
- La caisse V2 crédite les ventes sur `asset.wallet_origin` et prend les remboursements du vidage sur `get_or_create_wallet_tenant` (`laboutik/views.py:14841`).
- L'admin impose ce portefeuille aux nouveaux Assets (`fedow_core/admin.py:387`).
- La fiche TODO (`TECH_DOC/SESSIONS/TODO/FEDOW-wallet-du-lieu-lien-en-base.md`) confirme : pas d'unicité, et le nom dépend du schéma.

### Supposé

- Un Asset importé doit prendre `wallet_origin = get_or_create_wallet_tenant(lieu)`, et non la copie du portefeuille de la place.
- Le jeton que le portefeuille de la place détient sur sa propre monnaie dans l'ancien Fedow (la « caisse » du lieu) n'a pas d'équivalent utile en V2. Décision au mainteneur.

## 4. Les cartes

### Vérifié dans le code

**Le modèle.** `CarteCashless` (SHARED) a `tag_id`, `uuid` et `number` uniques, `user` (PROTECT) et `wallet_ephemere` (OneToOne, SET_NULL). `Detail.origine` pointe vers le lieu (`QrcodeCashless/models.py:18-82`).

**Une carte anonyme en V2.** C'est un Wallet local avec **le même uuid** que son portefeuille éphémère dans l'ancien Fedow. Il est rattaché à `carte.wallet_ephemere` de façon paresseuse par `obtenir_wallet_carte_depuis_fedow`, seulement si Fedow répond `is_wallet_ephemere` et que la carte n'a pas d'usager (`laboutik/views.py:1678-1693`). Ordre de résolution : `user.wallet`, puis `wallet_ephemere`, puis Fedow (`:1698-1734` ; même ordre à la borne, `kiosk/carte.py:63-90`).

**Le rapatriement** (`fabriquer_le_miroir_de_la_carte`) :
- crée la carte et sa propriétaire, mais **ne pose pas** `wallet_ephemere` (`QrcodeCashless/services.py:217-253`) ;
- **refuse** une carte dont le lieu d'origine est legacy ou introuvable (`:438-462`). Ce contrôle ne joue que si la carte manque en local : une carte locale est rendue sans contrôle (`:111-113`).

**`relier_les_cartes_rapatriees`** relie les cartes sans propriétaire. Passage à blanc par défaut, `--executer` pour écrire (`relier_les_cartes_rapatriees.py:1-35`). C'est un bon modèle pour le script d'import.

### Supposé

- Importer le solde d'une carte anonyme revient à créer le Wallet avec l'uuid éphémère de l'ancien Fedow, plus le Token, plus éventuellement `carte.wallet_ephemere` si la carte existe en local. Le scan suivant retrouvera le Wallet par `get_or_create(uuid=…)`.
- Si la carte est ensuite liée à une personne, l'ancien Fedow fusionne son portefeuille éphémère, et la caisse fusionne celui en local (`CarteService.lier_a_user`, puis `fusionner_wallet_ephemere`). C'est cohérent **seulement si** le solde legacy a été mis à zéro.

## 5. Lecture du solde après bascule : où se fait la double somme

### Vérifié dans le code

| Endroit | Ce qui est lu | Risque après import, si le solde reste dans l'ancien Fedow |
|---|---|---|
| Caisse V2 : `obtenir_solde_complet_carte` (`laboutik/views.py:1817-1901`), cascade, écran de succès | local + **FED seulement** de l'ancien Fedow (`_jeton_fed_de_la_fiche`, `:1737-1756`) | **Sûr**, pas de double |
| Débit legacy de la caisse et de la tireuse : `_debiter_legacy` (`:2231-2299`), `controlvanne/billing.py:298,597` | FED seulement, uuid de la monnaie explicite | Sûr |
| **Vidage de carte en caisse** : `card/refund` de l'ancien Fedow reprend FED + **TLF/TNF du lieu** (`views.py:2370-2420`, aperçu `:2687-2697` ; Fedow `serializers.py:235-243`, archivées comprises), puis `rembourser_en_especes` reprend TLF/TNF local + FED (`services.py:671-684`) | les deux moteurs | **Double remboursement en espèces** |
| **Borne** `lire_la_carte_pour_la_borne` | distant TLF (de **n'importe quel** lieu) + FED, **plus** local TLF + FED (`kiosk/carte.py:35-38`, `138-142`, `100-107`) | **Double affichage** |
| **« Mon compte »** `get_distant_fedow_tokens` (`BaseBillet/views.py:1428-1491`) et la fiche admin (`:1885-1910`) | tous les jetons de l'ancien Fedow + les jetons locaux (si `module_monnaie_locale`, `:1329-1330`), dédoublonnés par uuid d'asset en **gardant le distant** (`:1335-1341`) | Avec un nouvel uuid : **deux lignes**. Avec l'uuid legacy repris : le solde local est **masqué** par une valeur legacy figée |
| **Paiement QR** : `get_total_fiducial_and_all_federated_token` additionne FED + TLF du lieu + TLF fédérées (`fedow_api.py:498-535`), débit via `to_place_from_qrcode` (`BaseBillet/views.py:3160,3218,3259` ; `validators.py:1700`) | ancien Fedow **seulement**, sans branche V2 | Dépense du solde legacy encore possible ; solde importé invisible |
| Récompenses (adhésion, scan de billet) et recharge cadeau de l'API v2 | créditent un `AssetFedowPublic` legacy sans vérifier le moteur (`BaseBillet/tasks.py:2284-2296`, `2333-2370` ; `models.py:2473` ; `api_v2/views.py:943-1090`) | De l'argent **neuf** apparaît encore du côté legacy après l'import |
| Historique « Mon compte » `transactions_table` | ancien Fedow seulement (`BaseBillet/views.py:2376-2386`) | Les mouvements V2 n'y apparaissent pas (déjà le cas aujourd'hui) |
| Rapports de solde moyen | Tokens TLF locaux (`comptabilite/rapport.py:2350`, `laboutik/reports.py:893`) | Les soldes importés y entrent (voulu) |

### Supposé, à vérifier dans l'ancien Fedow

- Archiver l'asset legacy bloque les paiements et les recharges W2W (`Fedow/fedow_core/serializers.py:867`, `1159`).
- Mais il **ne bloque pas** `card/refund` ni la fusion à la liaison (`:1189`, `:235-238`).
- La mise à zéro des TLF/TNF legacy doit donc se faire **côté Fedow**. Lespass n'a aucun appel API qui reprenne la monnaie locale sans le FED (`card/refund` reprend tout).

## 6. La cascade de paiement V2

### Vérifié dans le code

- Ordre fixe : TNF, puis TLF, puis FED (`laboutik/views.py:6629`). Le FED local est toujours absent (garde `Asset.save`), il est pris en charge par l'étape legacy (`:11540-11546`).
- **Pour chaque catégorie, une seule monnaie : `assets_accessibles.filter(category=…).first()`**, triée par **nom** (`views.py:6677-6688` ; `services.py:115-123` ; tireuse `controlvanne/billing.py:88-93`).
- Ne sont accessibles que les monnaies du lieu, plus celles de ses `Federation`, actives et non archivées.

Conséquences pour un import :
- Un TNF ou TLF importé (`tenant_origin` = le lieu, actif) est dépensé **avant** le FED. Le cadeau passe en premier.
- **Si le lieu a deux monnaies actives de même catégorie, ou une monnaie fédérée dont le nom passe avant, la seconde est ignorée par la cascade et par le total.** Elle reste dans `tokens_locaux` et le vidage la reprend (filtre par catégorie et lieu, `services.py:679-681`).
- Une monnaie partagée avec d'autres lieux encore legacy ne peut pas être reprise seule : ces lieux continueraient de débiter la version legacy.

## 7. Idempotence (rejouer le script sans double crédit)

### Vérifié dans le code

**Ce qui aide :**
- `Transaction.uuid` unique (`models.py:479-485`). Avec un uuid déterministe, par exemple dérivé de l'uuid du Token legacy, une Transaction écrite **dans le même `atomic`** que `crediter` fait échouer le second passage et annule le crédit.
- `Asset.uuid` reprenable : `get_or_create` est alors idempotent. Mais attention au masquage dans « Mon compte » (§5).
- `Token` unique par (wallet, asset).
- `CarteCashless.wallet_ephemere` est un OneToOne.

**Ce qui ne protège pas :**
- `crediter` **ajoute** au solde : un second passage sans garde double le solde (`services.py:380`).
- Pas de champ « uuid d'origine » sur Asset ni sur Token.
- Pas de table de journal des passages.
- Pas d'unicité sur `checkout_stripe`.
- Le portefeuille du lieu n'a pas d'unicité sur (origin, name).

---

## Ce qui est prêt

- Les champs `Transaction.uuid`, `migrated`, `hash` (facultatif) et `datetime` (non automatique).
- Les montants en centimes partout, et le Token unique par (wallet, asset).
- Les uuid de portefeuille alignés avec l'ancien Fedow, pour les usagers comme pour les cartes anonymes.
- Le rapatriement des cartes et `relier_les_cartes_rapatriees`.
- Les verrous de `crediter` et `debiter`.
- La cascade qui lit le FED legacy à part.
- `CREATION` comme action d'ouverture compatible avec `verify_transactions`.

## Ce qui manque (à écrire)

1. **Corriger `verify_transactions`** :
   - même liste de dispense de débit que `services.py` (REFILL, BANK_TRANSFER) ;
   - pas de crédit pour BANK_TRANSFER ;
   - un verrou dans `--fix-tokens` ;
   - interdire `--fix-tokens` sur les jetons importés.
2. **Choisir l'action d'ouverture** : soit `CREATION` documentée, soit une nouvelle action « reprise ». Dans ce cas : changer les `choices` (une migration `AlterField`), et l'ajouter aux actions sans débit dans `services.py` **et** dans `verify_transactions`.
3. **Écrire directement** : une fonction d'import qui écrit la Transaction (uuid déterministe, `migrated=True`, datetime, métadonnées legacy) plus `crediter`, dans un seul `atomic`, sans passer par `creer`.
4. **Gérer les lectures legacy d'un lieu V2** :
   - ne plus additionner les TLF/TNF legacy du lieu au vidage, à la borne, dans « Mon compte » et au paiement QR ;
   - **ou** les mettre à zéro côté Fedow, gel compris.
   - Il faut aussi brancher les récompenses et la recharge cadeau de l'API v2 sur le moteur V2.
5. **Lancer l'import dans le contexte du lieu** (`tenant_context(lieu)`) : sinon le signal de l'Asset crée ses produits dans le mauvais schéma, ou n'en crée aucun.
6. **Basculer le moteur hors de la bascule en un clic** : les raisons 5, 6 et peut-être 3, 4 et 7 refusent toujours ce lieu (`Customers/bascule_vers_v2.py:123-164`). Il faut aussi `module_monnaie_locale=True`.
7. **Unicité** : `Client.wallet`, ou une contrainte sur le portefeuille du lieu. Un champ d'uuid legacy sur Asset et Token est facultatif.

## Risques classés

### Bloquants

- **B-1 : double remboursement en espèces.** Une carte importée est vidée en caisse V2. `card/refund` rend la TLF legacy du lieu, puis `rembourser_en_especes` rend la TLF importée. L'argent sort deux fois du tiroir (`laboutik/views.py:2370-2420`, `services.py:671-711`).
- **B-2 : `verify_transactions --fix-tokens` efface ou fausse les soldes.** Un solde importé sans transaction est remis à 0. Un import en REFILL rend le portefeuille du lieu divergent, et `--fix-tokens` y écrirait une valeur négative (`verify_transactions.py:204,212-228,352-357`).
- **B-3 : double dépense par le paiement QR.** Après import, la personne paie encore par QR avec la TLF legacy (`fedow_api.py:519-528`, `BaseBillet/views.py:3259`), et à la caisse avec la TLF importée.
- **B-4 : monnaie partagée avec des lieux legacy** (raisons 3 et 5). Les autres lieux continuent de débiter la version legacy pendant que ce lieu débite la copie locale. Il y a deux registres pour le même argent.

### Majeurs

- **M-a : borne.** Le solde affiché est doublé (`kiosk/carte.py:138-142`). Elle compte déjà aujourd'hui la TLF d'autres lieux.
- **M-b : « Mon compte ».** Soit deux lignes, soit le solde local masqué par une valeur legacy figée, selon le choix d'uuid (`BaseBillet/views.py:1335-1341`). Et rien n'est affiché en local si `module_monnaie_locale` est faux.
- **M-c : récompenses et recharges cadeau de l'API.** Elles continuent de créditer l'asset legacy après l'import (`BaseBillet/tasks.py:2295`, `2366` ; `api_v2/views.py:1090`). De l'argent neuf apparaît du mauvais côté.
- **M-d : `IntegrityError` à la déclaration du portefeuille.** L'import crée la copie du portefeuille d'un usager pas encore lié en local. Si cette personne se connecte ensuite sur un autre lieu, `get_or_create(uuid, origin=autre lieu)` échoue sur la clé primaire (`fedow_api.py:623`).
- **M-e : cascade aveugle.** Avec deux TLF actives, ou une monnaie fédérée dont le nom passe avant, une partie du solde importé est invisible au paiement et au total (`views.py:6678-6680`).
- **M-f : cartes refusées.** Une carte émise par un autre lieu encore legacy, absente en local, qui porte la monnaie du lieu importé, est refusée au scan (`QrcodeCashless/services.py:455-460`). Les 31 places à `lespass_domain=None` (B7) donnent « introuvable ».
- **M-g : rejouer l'historique** (si choisi). Les codes d'action diffèrent, la sémantique aussi (B4), les cartes doivent exister en local, le FED ne peut pas être importé. Prérequis B5 : réconciliation de la production. Je n'ai pas trouvé `reconcile_tokens` dans le dépôt Fedow sur la branche `benchmark` ; `main` n'a pas été vérifiée.

### Mineurs

- **m-a :** les numéros `id` des Transactions importées s'entremêlent avec ceux de la production. Simple avertissement de trou dans `verify_transactions`.
- **m-b :** le signal de l'Asset crée des produits « Recharge … » et les attache à tous les points de vente cashless. Un produit du même nom serait réutilisé (`signals.py:110-160`).
- **m-c :** un commentaire périmé à `laboutik/views.py:11579` (« FED + TLF fédérés ») : le code ne débite que le FED.
- **m-d :** les mouvements V2 n'apparaissent pas dans l'historique « Mon compte », qui lit l'ancien Fedow seulement.
- **m-e :** le jeton que le portefeuille de la place détient sur sa propre monnaie dans l'ancien Fedow n'a pas de destination claire en V2.

## Fichiers clés

- `/home/jonas/TiBillet/dev/Lespass/fedow_core/models.py`
- `/home/jonas/TiBillet/dev/Lespass/fedow_core/services.py`
- `/home/jonas/TiBillet/dev/Lespass/fedow_core/management/commands/verify_transactions.py`
- `/home/jonas/TiBillet/dev/Lespass/fedow_core/signals.py`
- `/home/jonas/TiBillet/dev/Lespass/laboutik/views.py` (1622-1901, 2231-2760, 6629-6688, 11304-11546, 14841)
- `/home/jonas/TiBillet/dev/Lespass/kiosk/carte.py`
- `/home/jonas/TiBillet/dev/Lespass/BaseBillet/views.py` (1309-1491, 3150-3270)
- `/home/jonas/TiBillet/dev/Lespass/fedow_connect/fedow_api.py` (498-636)
- `/home/jonas/TiBillet/dev/Lespass/QrcodeCashless/services.py`
- `/home/jonas/TiBillet/dev/Lespass/Customers/bascule_vers_v2.py`
- `/home/jonas/TiBillet/dev/Lespass/BaseBillet/tasks.py` (2268-2370)
- `/home/jonas/TiBillet/dev/Lespass/api_v2/views.py` (890-1110)