## Exploration 4 : ce qui change quand un lieu legacy avec des soldes passe en v2

Mission tenue en lecture seule : aucun fichier écrit, aucun test, aucune commande sur une base. J'ai aussi lu une partie de l'ancien Fedow (`/home/jonas/TiBillet/dev/Fedow`) pour vérifier quelles routes existent.

### Conclusion

**Après l'import, quatre chemins rendent le même argent dépensable ou remboursable deux fois, si le jeton legacy n'est pas mis à zéro :**
- le vidage de carte en caisse V2 ;
- le paiement par QR code ;
- LaBoutik V1 ;
- les lieux partenaires encore legacy.

Lespass n'a aujourd'hui aucune route pour mettre à zéro une seule monnaie dans un portefeuille de l'ancien Fedow. Il n'a pas non plus de route pour lister qui détient quoi.

**Une monnaie partagée (type CLAF) ne peut pas basculer lieu par lieu.** Une fédération `fedow_core` n'accepte que des lieux v2, et la cascade de paiement ne lit que le FED sur l'ancien Fedow.

---

## 1. Carte des lecteurs du moteur (vérifié dans le code)

Colonnes « après la bascule » :
- **0** = la bascule est faite, le script n'a pas tourné ;
- **½** = le script a tourné à moitié ;
- **I** = import fait, jeton legacy non remis à zéro ;
- **I+Z** = import fait, jeton legacy remis à zéro.

| Fichier:ligne | Comportement legacy | Comportement v2 | Risque après bascule |
|---|---|---|---|
| `Customers/models.py:90-139` `lieu_en_moteur_legacy()` | rend True | rend False | Lecture unique, sans état « gel » : le champ n'a que 2 valeurs (`:43`). |
| `Administration/admin_tenant.py:781-797` et `:837-866` `module_toggle` | refus si une raison existe | – | La bascule est une seule transaction de base, sans appel réseau. Le retour en arrière ne remet que la valeur en mémoire (`:859`, `:864`). Le retour v2 → legacy est interdit (décision 6 de la spec 15 §2). |
| `Customers/bascule_vers_v2.py:24-170` | 7 raisons ; les raisons 3 et 5 garantissent « aucune TLF legacy en v2 » | – | Le nouveau chantier casse cette garantie. Tout le code v2 la suppose (voir §5). |
| `BaseBillet/permissions.py:140`, `kiosk/views.py:78`, `controlvanne/permissions.py:47` | fermé | ouvert | Caisse, borne et tireuse s'ouvrent dès la bascule, même à l'étape 0. |
| `laboutik/views.py:1737-1756` `_jeton_fed_de_la_fiche` et `:1767-1812` `lire_depensable_fed_frais` | – | ne lit **que le FED** sur l'ancien Fedow | **0** : la TLF/TNF legacy est invisible et indépensable en caisse et à la tireuse (`controlvanne/billing.py:286-312`). **I** : pas de double paiement en caisse. |
| `laboutik/views.py:6629`, `:6677-6687` cascade | – | prend la **première** monnaie de chaque catégorie (TNF, TLF, FED) parmi les monnaies accessibles | Un lieu qui importe plusieurs TLF ou TNF (la sienne, des archivées, une partagée) n'en dépense qu'une. Les autres sont bloquées. |
| `laboutik/views.py:2644-2702` (aperçu) et `:2323-2420`, `:14848-14931` (vidage) | – | vide **la TLF/TNF du lieu sur l'ancien Fedow** (`card/refund`), PUIS les jetons locaux du lieu (`fedow_core/services.py:674-681`) | **0** : rembourse correctement le legacy. **I** : **double remboursement en espèces**. **I+Z** : correct. |
| `BaseBillet/views.py:2540-3380` `QrCodeScanPay` (`:2958`, `:3259`) avec `fedow_api.py:498-537` et `:1312-1354` | débit legacy « EURO » = FED + TLF du lieu + TLF fédérées | **aucun contrôle du moteur**, toujours legacy | **I** : double dépense (QR sur le legacy, caisse en local). **I+Z** : le QR ne peut plus jamais dépenser les jetons importés (perte de fonction). |
| `BaseBillet/views.py:1428-1491` `get_distant_fedow_tokens` (garde `:1477`) et `:1309-1361` `_agreger_tokens_locaux` | distant seul | distant + local, **dédoublonné par uuid d'asset en gardant le distant** (`:1335-1341`) ; exige `module_monnaie_locale` (`:1330`) | **I** avec un nouvel uuid : solde affiché deux fois dans « Mon compte » (somme `:1739-1752`). Même uuid : le local est masqué. Après la remise à zéro, le distant affiche 0 alors que le local en a (les jetons distants à 0 ne sont pas filtrés). |
| `BaseBillet/views.py:1877-1960` `admin_my_cards` (`:1904`) | idem | idem | Même piège d'affichage dans la fiche admin. |
| `BaseBillet/views.py:2376-2402` `transactions_table` | historique legacy | **historique legacy seul** | Les transactions v2 et l'import n'apparaissent pas dans « Mon compte ». |
| `BaseBillet/views.py:2293-2330` `refund_online`, `:2488-2537` `refill_wallet`, `ApiBillet/views.py:1131-1153` et `:1182` | FED legacy | inchangé | Aucun : le FED reste legacy. |
| `kiosk/carte.py:41-57` et `:141-145` | – | additionne **toutes** les TLF+FED distantes et la TLF+FED locale | **I** : solde affiché en double à la borne (affichage seulement). |
| `kiosk/credit.py:59-70` et `kiosk/models.py:236-243` | – | crédite la TLF locale dont `tenant_origin` est le lieu ; envoie aussi des métadonnées à l'ancien Fedow | L'asset importé doit être celui du produit « Recharge ». Double crédit latent (TODO kiosque, voir §4). |
| `QrcodeCashless/services.py:423-462` `_trouver_le_lieu_d_origine` | – | refuse une carte dont le lieu d'origine est legacy, sauf si sa copie locale existe déjà (`:106-108`) | Cartes CLAF émises par un partenaire encore legacy : refusées en caisse, borne et tireuse (`laboutik/views.py:3889`, `kiosk/views.py:459`, `controlvanne/viewsets.py:720`). |
| `QrcodeCashless/services.py:332` `relier_la_copie_locale_de_la_carte` | pas de copie locale | crée la copie | Aucun. |
| `BaseBillet/tasks.py:2269-2322` (récompense au scan) et `:2325-2380` (récompense d'adhésion) ; déclencheurs `triggers.py:251-256`, `signals.py:313-318` | crédit legacy | **inchangé, seule garde `can_fedow()`** (`:2293`, `:2344`) ; `can_fedow()` reste vrai après bascule | Après l'import, les récompenses recréent des soldes legacy sur l'asset migré : jamais importés, mais remboursables en espèces (vidage) et dépensables par QR. |
| `api_v2/views.py:891-1110` `WalletRefillViewSet` (`:938`, `:984`, `:1089`) | TNF legacy | **inchangé**, aucun contrôle du moteur | Même problème : recharges cadeau orphelines après l'import. |
| `BaseBillet/signals.py:541-570`, `tasks.py:1109-1470`, `triggers.py:397`, `:459` | envois à LaBoutik V1 si `server_cashless` | inchangé | Si `server_cashless` n'est pas vidé, les envois continuent. La carte caisse reste en `v1_active` (`dashboard.py:3026-3033`). |
| `ApiBillet/views.py:993-1003` `Onboard_laboutik` | autorisé | refusé (409) | Bien : un lieu v2 ne peut pas rebrancher une V1. |
| `fedow_connect/views.py:31-60` `Membership_fwh` | webhook V1 → Fedow → Lespass | inchangé | Vivant tant que la V1 tourne. |
| `Administration/admin_tenant.py:7586-7607` (`AssetAdmin` legacy), `:7795-7826` (`bank_deposit`), `:7754-7790` (`accept_invitation`), `:7568-7575` (`archive`) | ouvert | **aucun contrôle du moteur** ; l'adresse reste ouverte | – |
| `Administration/admin/dashboard.py:670-720` menu « Monnaies » | entrée « Assets » | **pas d'entrée legacy** | Le lieu v2 perd l'accès par le menu à la remise en banque et à la ventilation de son asset legacy (soldes du portefeuille du lieu encore à déposer). |
| `fedow_core/admin.py:97`, `:114`, `:443-451` ; `admin_tenant.py:6918` | admin `fedow_core` fermé | ouvert ; **seuls les lieux v2 sont invitables** | Une monnaie partagée `fedow_core` est impossible avec des partenaires legacy. |
| `laboutik/plan_comptable.py:387-409` et `:1232-1290` ; `laboutik/models.py:2507-2522` (`MappingMonnaie.asset_uuid` unique, sans clé étrangère) | – | liste les monnaies des deux moteurs | Nouvel uuid : la monnaie importée n'a pas de compte (règle 3 de `compte_pour_reglement`). Même uuid : monnaie listée deux fois tant que l'`AssetFedowPublic` n'est pas archivé. |
| `seo/observatoire.py:650-678` | – | compte les `Transaction` REFILL de `fedow_core` | Un import écrit en REFILL est compté une seconde fois dans les statistiques publiques. |

---

## 2. Double comptage et double dépense

### Vérifié dans le code

1. **Vidage en caisse V2.** Il rembourse en espèces la TLF du lieu sur l'ancien Fedow (`laboutik/views.py:2690-2700`, `:14886-14895`) ET la TLF locale du lieu (`fedow_core/services.py:674-681`). Après un import sans remise à zéro, la même somme est rendue deux fois.
2. **Paiement QR / NFC de « Mon compte ».** Le solde vient de `fedow_api.py:516-530` : la TLF dont le lieu d'origine est ce lieu, plus les TLF fédérées, plus le FED. Le débit part sur l'ancien Fedow, sans contrôle du moteur. Le même argent se dépense alors en local à la caisse et en legacy par QR.
3. **Affichage.** La borne additionne les deux (`kiosk/carte.py:141-145`). « Mon compte » additionne si les uuid diffèrent (`BaseBillet/views.py:1335-1341`, `:1739-1752`).
4. **Pas de double en caisse ni à la tireuse.** Le cran legacy ne lit que le FED (`laboutik/views.py:1753-1755`).

### Supposé (code de LaBoutik V1 et des partenaires non lu)

5. **LaBoutik V1 du lieu.** Elle parle directement à l'ancien Fedow. Lespass ne peut pas l'empêcher de débiter la TLF legacy tant qu'elle tourne.
6. **Lieux partenaires legacy** (`federated_with`). Leur caisse V1 ou leur QR débite toujours le jeton legacy de la monnaie partagée.
7. **Ordre du débit QR « EURO ».** L'ordre TLF/FED du débit côté ancien Fedow n'est pas vérifié.

---

## 3. Les assets legacy dans Lespass

**Comment `AssetFedowPublic` est rempli (vérifié) :**
- Créé à la volée par `AssetValidator` dès qu'une réponse de Fedow contient un asset (`fedow_connect/validators.py:60-102`), et synchronisé par `get_accepted_assets` à l'ouverture de l'admin (`admin_tenant.py:7595-7597`).
- `federated_with` et `pending_invitations` sont écrits seulement par l'admin (`admin_tenant.py:7779-7783`, `save_related`).
- Le validateur ne remplit pas ces deux listes à la création.
- **Ne jamais supprimer un `AssetFedowPublic` : il serait recréé à la lecture suivante. Il faut l'archiver.** L'action d'archivage appelle aussi `asset/{uuid}/archive_asset` sur l'ancien Fedow (`fedow_api.py:353`). Supposé : l'archivage bloque aussi la dépense chez les partenaires.

**Ce qui pointe vers l'asset legacy (vérifié) :**
- `Price.fedow_reward_asset` (`BaseBillet/models.py:2473`) ;
- `ExternalApiKey.gift_asset` (`:6584`) ;
- `crowds.Initiative.asset` (`crowds/models.py:110`, PROTECT).

**Aucun de ces trois champs n'a d'équivalent `fedow_core`.** On ne peut pas les rebrancher sur un asset v2 sans code ni migration.

**Ce qui pointe déjà vers `fedow_core` (vérifié) :**
- `Product.asset` (`:1664`) et `Price.asset` (`:2227`).
- Le produit de recharge est créé par le signal `fedow_core/signals.py:55` dès qu'un Asset TLF/TNF/TIM est créé : un import d'Asset le déclenche.

**Le choix de l'uuid de l'asset v2 est structurant :**
- **Même uuid** :
  - avantage : le compte comptable `MappingMonnaie` est conservé ;
  - inconvénient : « Mon compte » masque le jeton local, et la liste des monnaies acceptées a un doublon.
- **Nouvel uuid** :
  - avantage : affichage propre une fois le legacy remis à zéro ;
  - inconvénient : il faut remapper la comptabilité.

---

## 4. Adhésions, récompenses et borne

### Adhésions (vérifié)

- Les adhésions vivent dans `BaseBillet.Membership` et ne passent plus par Fedow (`triggers.py:438-445`).
- L'asset d'adhésion n'est envoyé à Fedow que si une V1 est branchée (`signals.py:552`).
- SUB et BDG sont exclus des raisons et de l'affichage.
- Donc aucun effet de la bascule sur les adhésions elles-mêmes.
- **Récompenses (jetons donnés à l'adhésion ou au scan d'un billet) : elles continuent sur l'ancien Fedow** (voir §1). Leur liste de choix n'offre que les assets legacy dont le lieu est l'origine (`Administration/admin/prices.py:223-232`, `products.py:609-620`).

### Borne (vérifié)

- Elle crédite déjà de la TLF locale. Le TODO `PRIORITE-KIOSK` (« le FED doit rester sur l'ancien Fedow ») n'est pas tranché.
- Avec l'import, la TLF locale du lieu devient la vraie monnaie du lieu : le crédit local devient cohérent pour une TLF propre.
- Mais les métadonnées partent toujours vers le webhook de l'ancien Fedow (`kiosk/models.py:236-243`). Si l'ancien Fedow reçoit son correctif de webhook, il y aura double crédit (FED + TLF).
- La borne affiche le solde des deux moteurs additionnés (voir §2).

---

## 5. Comment écrire le script

### Commandes existantes (vérifié)

- `QrcodeCashless/.../relier_les_cartes_rapatriees.py` : passage à blanc par défaut, `--executer` pour écrire.
- `laboutik/.../declarer_cartes_primaires_ancien_fedow.py` : `--a-blanc` / `--appliquer`, idempotente.
- `fedow_core/.../verify_transactions.py` : soldes contre transactions, option `--fix-tokens`.
- `bootstrap_fed_asset`.
- Aucune commande dans `Customers/`.

### Ce que le modèle `fedow_core` prévoit déjà pour un import (vérifié)

- `Transaction.uuid` unique, « conservé pour les imports » (`fedow_core/models.py:473-485`) : clé d'idempotence naturelle (uuid de la transaction legacy de remise à zéro).
- Champ `migrated` (`:492-515`).
- Contrainte : un seul `Token` par couple (portefeuille, asset).
- Portefeuilles : **même uuid que sur l'ancien Fedow** (`laboutik/views.py:1676-1683`, `QrcodeCashless/services.py:154-156`). Les portefeuilles éphémères doivent avoir une copie `AuthBillet.Wallet`, avec `carte.wallet_ephemere` renseigné.

### Comment Lespass parle à l'ancien Fedow (vérifié)

- `_post` : clé API du lieu, plus une signature RSA du corps avec la clé privée de la personne, que Lespass détient (`fedow_api.py:120-176`).
- `_get` : signe « wallet:date » (`:178-230`).
- `can_fedow()` = uuid de la place + clé API + portefeuille renseignés (`fedow_connect/models.py:131-136`). Il reste vrai après la bascule.

### Routes de lecture en masse

**Il n'y en a pas pour lister les portefeuilles d'un asset.**
- Vérifié côté Lespass : `QrcodeCashless/services.py:9` dit « aucune route qui liste les cartes d'un lieu ».
- Vérifié dans l'ancien Fedow : `views.py` n'a aucune route qui liste les jetons par portefeuille.
- Ce qui existe :
  - `asset/{uuid}/total_by_place_with_uuid` : portefeuilles des lieux seulement ;
  - `asset/{uuid}/retrieve_bank_deposits` ;
  - `transaction/list_by_asset` : par période, signé ;
  - `GET asset/{uuid}/` : donne `total_in_wallet_not_place` (`Fedow/fedow_core/serializers.py:360-378`, `models.py:204-211`), le **total de contrôle** idéal. **Le client Lespass ne l'appelle pas** : `AssetFedow.retrieve` vise `retrieve_membership_asset`, sans les totaux (`fedow_api.py:269-271`).

### Remise à zéro

**Aucune route ne convient.**
- `card/refund` reprend aussi le FED, exige une carte et une carte primaire.
- `to_place` (`:1356-1429`) débite un seul asset, mais seulement par carte : impossible pour un portefeuille sans carte (récompense, cadeau API).
- `to_place_from_qrcode` débite en cascade « EURO », FED compris.

Il faut donc une **nouvelle route dans l'ancien Fedow**, ou une lecture et écriture directe dans sa base (supposé : les commandes de `Fedow/fedow_core/management/commands/` sont un point d'appui). Effet de bord : une remise à zéro en SALE vers le portefeuille du lieu gonflerait son solde « à remettre en banque ».

### Ordre proposé pour étendre la bascule

1. **Gel** : débrancher LaBoutik V1 (`server_cashless` et `key_cashless` vidés), couper les récompenses, l'API cadeau et le QR pour ce lieu. Aujourd'hui aucun état « gel » n'existe (champ de 2 valeurs, `max_length=6`).
2. **Remise à zéro legacy**, portefeuille par portefeuille, avec l'uuid de chaque transaction.
3. **Crédit local** avec `Transaction(uuid = uuid legacy, migrated=True)`, en action CREATION ou FIRST, pas REFILL (à cause de l'observatoire).
4. **Vérification** : somme des jetons locaux = `total_in_wallet_not_place` relevé avant, puis `verify_transactions`.
5. **Bascule** du moteur, en passant par une commande superuser plutôt que par `module_toggle`, qui refuse un lieu retenu.
6. **Archivage** des `AssetFedowPublic`, puis remappage de la comptabilité.

**Ce que la bascule actuelle ne sait pas annuler :** le retour v2 → legacy est interdit par la spec ; toute écriture réseau déjà faite sur l'ancien Fedow ; les ouvertures de caisse, borne et tireuse (effet immédiat dès l'étape 0).

---

## 6. Risques classés

**Bloquants**
1. Vidage de carte : double remboursement en espèces si le legacy n'est pas remis à zéro. Scénario : 20 € de TLF legacy, import de 20 € → la caisse rend 40 €.
2. QR / NFC « Mon compte » : double dépense, et après remise à zéro, jetons importés inutilisables par QR.
3. LaBoutik V1 et partenaires legacy continuent de débiter le jeton legacy (supposé).
4. Aucune route pour lister ni pour remettre à zéro un seul asset sur l'ancien Fedow.
5. Monnaie partagée : la fédération v2 refuse les lieux legacy, et les cartes des partenaires sont refusées. Tout le réseau CLAF doit basculer ensemble.

**Majeurs**
6. Récompenses et API cadeau continuent sur le legacy, sans champ v2 pour les remplacer.
7. Piège d'affichage selon le choix de l'uuid (dédoublonnage de « Mon compte », somme de la borne).
8. La cascade ne dépense qu'un asset par catégorie.
9. Comptabilité : `MappingMonnaie` à refaire ou doublon de monnaie.
10. Accès admin legacy (remise en banque, ventilation) perdu par le menu.
11. Pas d'état « gel », pas de retour arrière.
12. Le double crédit latent de la borne.

**Mineurs**
13. Historique de « Mon compte » legacy seul.
14. Jetons locaux d'un autre lieu affichés comme « utilisables ici » (`BaseBillet/views.py:1353-1356`).
15. Cache du portefeuille de 10 s.
16. Solde importé invisible sur le site d'un lieu legacy.
17. Observatoire compté deux fois si l'import est écrit en REFILL.

---

## 7. À modifier ou tester obligatoirement

**Garanties écrites dans le code, fausses dès que des TLF legacy sont importées en v2 :**
- `fedow_core/services.py:414-425` (« les deux systèmes sont disjoints ») ;
- `kiosk/carte.py:7-16` ;
- `laboutik/views.py:1744-1748`.

**Endroits à modifier ou à couvrir par un test :**
- `laboutik/views.py:2644-2700` et `:14848-14931` (vidage) ;
- `BaseBillet/views.py:2872-3380`, `BaseBillet/validators.py:1668-1700`, `fedow_api.py:498-537` (QR) ;
- `BaseBillet/tasks.py:2269-2380` (récompenses) ;
- `api_v2/views.py:891-1110` (recharge cadeau) ;
- `BaseBillet/views.py:1309-1361` et `:1725-1752` ;
- `kiosk/carte.py:41-57` et `:141-145` ;
- `laboutik/views.py:6647-6688` (plusieurs assets par catégorie) ;
- `QrcodeCashless/services.py:423-462` ;
- `laboutik/plan_comptable.py` et `MappingMonnaie` ;
- `Administration/admin/dashboard.py:670-720` (accès à l'asset legacy depuis un lieu v2) ;
- `Administration/admin_tenant.py:837-866` (nouvelle bascule pour un lieu retenu) ;
- `Customers/bascule_vers_v2.py` ;
- `Configuration.server_cashless` à vider ;
- `Price.fedow_reward_asset`, `ExternalApiKey.gift_asset`, `Initiative.asset`.

**Tests de non-régression à écrire :**
- conservation de la monnaie : somme legacy avant = somme locale après ;
- import rejoué = aucun nouveau crédit (uuid unique) ;
- vidage d'une carte après l'import = un seul remboursement ;
- QR après l'import ;
- récompense après la bascule ;
- borne : solde affiché après l'import.
