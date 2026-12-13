# Exploration 3 — Passer un lieu de LaBoutik V1 à la caisse intégrée V2

Mission en lecture seule : aucun fichier écrit, aucune commande git d'écriture.

Chemins : `LB/` = `/home/jonas/TiBillet/dev/LaBoutik` (branche `main`), `FW/` = `/home/jonas/TiBillet/dev/Fedow`, `LP/` = `/home/jonas/TiBillet/dev/Lespass`.

Deux sous-agents ont exploré, l'un Lespass V2, l'autre les terminaux V1. J'ai revérifié moi-même leurs affirmations clés avant de les reprendre.

**En bref :** la caisse V2 sait vendre, mais aucun outil ne fait passer un lieu V1 vers elle aujourd'hui :
- aucun import de catalogue ;
- aucune migration de soldes ;
- l'interrupteur de passage refuse par construction tout lieu V1.

---

## 1. Où vit l'argent d'un lieu V1

### Vérifié dans le code

**Lieu relié à Fedow (`can_fedow()` vrai) : l'ancien Fedow fait foi.**
- La condition `Configuration.can_fedow()` est à `LB/APIcashless/models.py:2374-2388`. Elle exige notamment `fedow_synced`.
- À chaque lecture de carte, LaBoutik efface les soldes locaux de la carte puis les recopie depuis Fedow :
  - `card.assets.all().delete()` puis `qty = token['value']/100`, commentaires « Fedow est fait foi » et « Fedow a toujours raison » (`LB/fedow_connect/validators.py:135-160`) ;
  - appelé depuis `CardValidator` (`validators.py:236`), lui-même lancé par `NFCcard.retrieve` (`LB/fedow_connect/fedow_api.py:343-376`) ;
  - au début de chaque vente (`LB/webview/validators.py:170-188`).
- La table locale `Assets` (`LB/APIcashless/models.py:1104-1150`) n'est donc qu'un **cache**. Il n'est juste que pour les cartes lues récemment.

**Une vente cashless écrit en double, de façon synchrone.**
- LaBoutik met à jour l'`Assets` local, puis appelle Fedow dans le même `@transaction.atomic` (`LB/webview/views.py:752`, `840-848`) :
  - `to_place`, une transaction SALE (`views.py:951-1011`) ;
  - `refill_wallet`, une transaction REFILL (`views.py:1013-1035`).
- Si Fedow échoue, LaBoutik annule sa propre transaction (`NotAcceptable`, `views.py:1001-1003`).

**Cas où LaBoutik et Fedow divergent :**

1. **Débit sauté sans bruit.** Le débit n'est poussé à Fedow que si `asset.monnaie.is_federated and tokens.get(...)` et `amount <= tokens[...]` (`views.py:964-968`). Sinon, la vente est enregistrée en local avec `sync_fedow=False` et rien n'est débité chez Fedow.
   - Requête d'audit utile avant la bascule : les `ArticleVendu` payés en cashless avec `sync_fedow=False`.
2. **Fedow a déjà écrit, LaBoutik annule.** Si une erreur survient après l'appel Fedow (vérification de signature `views.py:1006-1010`, timeout de 5 s), l'écriture Fedow reste et la vente locale disparaît. Le cas est documenté côté Fedow : `FW/fedow_core/signals.py:26-31` et `FW/fedow_core/serializers.py:1410-1420`.
   - Dans `methode_CR` (retour de consigne), le REFILL Fedow part **avant** la création de l'`ArticleVendu` (`views.py:1521-1532`).
3. **Le cashback n'écrit qu'en local.** La tâche `cashback` crédite l'asset cadeau local par `.update()` et n'appelle jamais Fedow (`LB/APIcashless/tasks.py:120-158`, déclenchée par `signals.py:52-62`). La lecture suivante de la carte efface ce crédit.
   - Supposé : `get_or_create(monnaie=MoyenPaiement.LOCAL_GIFT)` passe la chaîne `'LG'` au lieu d'une instance (l.136). La tâche plante probablement.
4. **La commande `zeroCadeau` n'écrit qu'en local.** Elle remet à zéro les assets cadeau locaux (`LB/administration/management/commands/zeroCadeau.py:8-11`). L'effet est annulé à la lecture suivante.
5. **Deux cartes sur le même wallet** : la carte qui n'est pas lue est mise à 0 en local (`validators.py:162-169`).

**Lieu jamais relié à Fedow (`can_fedow()` faux) : la table locale est la seule source de vérité.**
- Aucun appel Fedow n'a lieu dans ce cas (`webview/validators.py:172`, `186` ; `fedow_connect/tasks.py:142`, `154` ; `APIcashless/signals.py:139`).

**Les soldes d'avant Fedow ne sont plus poussés.**
- `send_assets`, `create_cards_and_pre_token` et `send_existing_tokens` (`LB/fedow_connect/tasks.py:51-110`) n'ont **aucun appelant** dans le code actuel.
- `after_handshake` (l.162-174) se contente de lire les assets acceptés par Fedow.
- L'historique git commence à `e3fe6aa` (« Add Django file from cashless ») : le chemin de reprise d'origine n'est pas visible.
- Le pré-envoi des membres est lui aussi désactivé : `send_existing_members` est entièrement dans une chaîne `"""` (`fedow_connect/tasks.py:112-136`).

**Monnaies V1 qui n'existent pas chez Fedow** (`MoyenPaiement.fedow_category`, `models.py:916-923`) :
- seuls LE, LG, FI et BG ont une correspondance Fedow ;
- `ARDOISE` est déclarée mais n'est utilisée dans aucun flux de vente ;
- les assets `CA` et `CC` sont des jetons temporaires de complément (`webview/validators.py:199-221`).

### Supposé

- La part des ~92 lieux qui ont un LaBoutik sans handshake (`fedow_synced=False`) est inconnue. Il faut l'interroger en prod.
- Des cartes d'avant le handshake, jamais relues depuis, peuvent garder dans LaBoutik un solde inconnu de Fedow. Tout dépend de la reprise historique, invisible ici.

**Règle à retenir :** pour un lieu relié à Fedow, migrer les soldes **depuis Fedow** (après `reconcile_tokens` et drift = 0), jamais depuis `Assets`. Pour un lieu non relié, depuis `Assets`. Et comparer les deux par carte avant la bascule.

---

## 2. Inventaire des données V1 et équivalents V2

Vérifié pour les modèles V1 (`LB/APIcashless/models.py`) et V2 (rapport Lespass, points clés recontrôlés).

**Aucun code d'import V1 → V2 n'existe :**
- `ArticleVendu` n'apparaît dans aucun `.py` de Lespass, sauf `BaseBillet/tasks.py` (envoi vers V1) et un test ;
- `LP/fedow_core/management/commands/` ne contient que `bootstrap_fed_asset.py` et `verify_transactions.py`.

Le tableau complet par donnée est en fin de rapport. Les écarts notables :
- **Imprimantes** : la V2 ne connaît que les Sunmi Cloud, Inner et LAN, plus un Mock (`LP/laboutik/models.py:361-366`). Les Epson V1, qui passent par un serveur d'impression Pi (`LB/epsonprinter/models.py`), ne sont pas reprises.
- **`GroupementCategorie`** (routage des tickets vers une imprimante, `models.py:470-500`) : je n'ai pas trouvé d'équivalent direct en V2.
- **Cartes primaires** : en V2, le modèle `ResponsableCaisse` remplace la carte primaire. D'après la mémoire projet, ce changement n'est pas encore commité.

---

## 3. Historique : ventes, clôtures, comptabilité

### Vérifié

- **Lespass ne lit rien de LaBoutik V1.** La reprise des ventes `LP/comptabilite/management/commands/reprendre_les_ventes_existantes.py` ne travaille que sur les `LigneArticle` déjà en base Lespass. Sa docstring dit « Aucune requête réseau (ni Stripe, ni Fedow, ni ancien LaBoutik) » (`LP/BaseBillet/reprise_des_ventes.py`, ~l.29-33 ; doc `CHANTIER-05-R-reprise-ventes.md`).
- **Les ventes Lespass sont déjà dans la V1.** Lespass pousse ses ventes vers V1 via `salefromlespass`, `refundfromlespass` et `stripebankdepositfromlespass` (`LP/BaseBillet/tasks.py:1109`, `1178`, `1342`). Une même vente existe donc dans les deux bases : piège de double comptage si on fusionne les historiques.
- **Clôtures V1** : `ClotureCaisse.ticketZ` est un JSON sans chaînage ni hash (`LB/APIcashless/models.py:1847-1870`).
  - Elles sont créées par `cron_morning`, chaque jour à 7 h, et envoyées par e-mail à `compta_email` (`LB/Cashless/celery.py:61-62` ; `cron_morning.py`).
  - Sauvegarde : `pg_dumpall` + borg à 6 h, 14 h et 18 h (`LB/cron/cron_task`).
- **Clôtures V2** : `comptabilite.ClotureCaisse` avec chaînage HMAC.

### Supposé (juridique, pas dans le code)

- Il faut conserver la base V1 en lecture seule, ses tickets Z et ses rapports. Durée : 6 ans selon le Livre des procédures fiscales (art. L102 B), 10 ans pour les pièces comptables (Code de commerce).
- Recommandation :
  - une clôture V1 finale à l'instant de la bascule ;
  - un dump figé et archivé ;
  - une clôture V2 d'ouverture, sur le modèle de la J « reprise » de `creer_la_cloture_de_reprise.py`.
- Le futur chantier `TODO/CAISSE-migration-caisse-v1-nouveau-modele.md` n'est encore qu'une idée.

---

## 4. Flux sortants et ce qu'il faut couper

### Vérifié

**LaBoutik V1 → ancien Fedow** (`LB/fedow_connect/fedow_api.py`), signé RSA avec la clé API du lieu :

| Écriture | Appel | Déclenché par |
|---|---|---|
| Vente (SALE) | `to_place` (l.538) | `views.py:985` |
| Recharge (REFILL) | `refill_wallet` (l.499) | RE, RC, FD (l.1013-1035) ; retour de consigne par carte (l.1527) |
| Adhésion (SUB) | `create_sub` (l.156) | `views.py:1338` |
| Vider ou annuler une carte | `refund` / `void` (l.389, 443) | `views.py:1619-1627` |
| Badgeuse | `badge` (l.232) | `signals.py:67` |
| Création de carte | `create` (l.308) | `signals.py:131` |
| Carte primaire | `set_primary` (l.291) | `signals.py:122-130` |
| Création d'asset | `get_or_create_asset` | `signals.py:141` |
| Time bomb | `time_bomb` | `cron_morning` si `TIME_BOMB=1` |

- **Vider la carte rembourse aussi le FED en espèces** (`views.py:1631-1660`).

**LaBoutik V1 → Lespass**, avec `lespass_api_key` :
- `GET api/v2/memberships/by-wallet/` (`LB/webview/adhesion.py:84`) ;
- `POST api/v2/reservations/` : vente de billets en caisse (`LB/webview/billet_lespass.py:91`) ;
- `GET /api/products/` (`APIcashless/views.py`, `signals.py:157`).

**Lespass → LaBoutik V1**, quand `server_cashless` est renseigné :
- `salefromlespass`, `refundfromlespass`, `stripebankdepositfromlespass`, `trigger_product_update`, `checkcarteqruuid`, `check_apikey` (`LB/APIcashless/urls.py`).
- Ces envois partent de tâches Celery avec relances (`LP/BaseBillet/tasks.py:1109-1377`).

**Ancien Fedow → Lespass** : le webhook d'adhésion `fwh/membership` (`FW/fedow_core/signals.py:11-50`). Il ne dépend pas de la caisse.

**Hors ligne : rien à rejouer.**
- Le terminal n'a ni file d'attente, ni service worker, ni IndexedDB. La vente part en un seul POST, sans relance (`LB/webview/static/.../points_ventes.js:1686-1705`).
- Le serveur n'accepte pas d'horodatage client (`ArticleVendu.date_time = timezone.now`, `models.py:1649`).
- Côté V2, pas de mode hors ligne non plus (rapport Lespass).
- Le vrai risque n'est donc pas un rejeu : c'est **un serveur V1 resté allumé et encore autorisé chez Fedow**. Seul garde-fou ensuite : `ArticleVendu.uuid` n'est pas unique (`models.py:1622-1623`).

**Piège pour couper l'accès V1 chez Fedow (vérifié).**
- `HasKeyAndPlaceSignature` laisse passer **la seule clé API** si la place a un `lespass_domain` et **pas** de `cashless_rsa_pub_key` (`FW/fedow_core/permissions.py:257-267`). Même chose pour le webhook WisePOS (`FW/fedow_core/views.py:1139-1142`).
- Effacer la clé RSA de la place **ne coupe donc pas** LaBoutik : cela supprime seulement l'exigence de signature.
- Il faut **révoquer l'`OrganizationAPIKey` propre à LaBoutik** (nommée `"{place.name}:{user.email}"`, créée au handshake, `views.py:1029-1033`) sans toucher à celle de Lespass. Je n'ai pas vérifié s'il existe un outil pour distinguer les deux clés.

---

## 5. Terminaux

### Vérifié

**V1**
- L'admin crée un `Appareil` (`LB/APIcashless/models.py:49`). Le serveur s'enregistre auprès de `discovery.tibillet.coop` (`/new_server/`, `/new_client/`, `LB/APIcashless/custom_utils.py:110-196`).
- Le terminal saisit le PIN, reçoit l'URL du serveur, génère une paire RSA, puis appelle `wv/new_hardware/` et `wv/login_hardware/` (`LB/webview/views.py:87-183`).
- Lecture NFC : daemon Pi en socket.io, pont Android Sunmi ou plugin Cordova (`LB/webview/static/webview/js/lecteur_nfc.js`).
- Le modèle `Terminal` V1 ne sert qu'aux TPE Stripe WisePOS (`models.py:2607`).

**V2**
- Un `Terminal` créé dans l'admin génère un `PairingDevice` : PIN à 6 chiffres, valable 1 h (`LP/discovery/models.py:10`).
- L'appareil appelle `POST /api/discovery/claim/`, qui renvoie `server_url` et une `LaBoutikAPIKey` (`LP/discovery/views.py:22-243`). La clé est échangée contre un cookie via `auth/bridge/` (`LP/laboutik/views.py:17729`).
- Garde d'accès `HasLaBoutikTerminalAccess` : refus si le lieu est en moteur legacy ou si `module_caisse` est faux (`LP/BaseBillet/permissions.py:139-151`).

**Ce que le lieu refait physiquement :**
- installer la **nouvelle app** sur chaque appareil : APK V2 Cordova sur Sunmi et Android, client `laboutik_client_pi_desktop_v2` sur Pi avec lecteur RC522 ou USB ;
- saisir un nouveau PIN par appareil ;
- réenregistrer les WisePOS en `TPEBancaire` ;
- reconfigurer les imprimantes (Sunmi seulement) ;
- recréer les cartes ou responsables de caisse ;
- désactiver les `Appareil` V1.

Le passage de la V1 à la V2 n'est pas progressif : la V2 refuse un lieu legacy, et la V1 doit être coupée de Fedow au moment de la bascule. La bascule de tous les terminaux se fait donc le même jour.

---

## 6. Opérations en cours au moment de la bascule

### Vérifié

- **Recharge en ligne** : LaBoutik V1 ne fait pas de Stripe Checkout (`get_checkout` n'a aucun appelant ; `chargecard` est commenté, `urls.py`). Les recharges passent par Lespass et Fedow, et les recharges de la borne créditent le **FED** sur l'ancien Fedow (`FW/fedow_core/views.py:1155-1190`, `Asset.STRIPE_FED_FIAT`).
- **Borne WisePOS** : le paiement en cours est suivi 120 s, puis rattrapé jusqu'à 20 × 30 s, soit environ 10 min (`LB/htmxview/tasks.py:36-37`, `424-472`).
  - Il faut attendre que tous les `PaymentsIntent` soient au statut S ou C avant de couper.
  - Si `cashless_rsa_pub_key` est effacée alors que `lespass_domain` est vide, le webhook Fedow lèvera une exception (vérification de signature) : le paiement sera encaissé sans être crédité.
- **Commandes de table non payées** : elles restent indéfiniment. `cron_morning` n'archive que les statuts SP et CA (`LB/administration/management/commands/cron_morning.py:16-28`).
- **Ventes Lespass en file vers la V1** : les tâches abandonnent quand `check_serveur_cashless()` devient faux (`LP/BaseBillet/tasks.py:1122`, `1201`, `1373`). Les ventes restent dans Lespass, mais la compta V1 sera incomplète si la file n'est pas vidée avant.
- **Consignes** :
  - retour V1 par carte = REFILL en euro local (`views.py:1511-1562`) ;
  - retour V1 en espèces ou CB = ligne négative ;
  - la V2 gère `methode_caisse=CR` (`LP/BaseBillet/models.py:1567`, `1686`).
- **Remboursements (vider carte)** : la part FED reste sur l'ancien Fedow quelle que soit la caisse.

### Supposé

- Les gobelets vendus sous V1 et rendus sous V2 créent un décalage comptable : la caution est encaissée en V1 et remboursée en V2. Il faut un article consigne V2 au même prix.

---

## Tableau : donnée V1 → destination V2 → méthode → risque

| Donnée V1 | Destination V2 | Méthode | Risque |
|---|---|---|---|
| Soldes TLF/TNF/TIM/FID d'un lieu relié (Fedow `Token`) | `fedow_core.Token` | Script à écrire, **lu dans Fedow** après drift = 0 ; tokens legacy vidés ou asset archivé | Bloquant |
| `Assets` locaux d'un lieu non relié | `fedow_core.Token` | Script depuis LaBoutik | Bloquant |
| Soldes FED | restent sur l'ancien Fedow (cascade C-C) | Aucune action | Faible |
| `MoyenPaiement` LE, LG et autres catégories locales | `fedow_core.Asset` | Script, en gardant l'UUID si possible | Majeur |
| `Articles` (+ `fedow_asset`, `methode_choices`) | `Product` + `Price` (+ `asset`, `methode_caisse`) | Script | Majeur : TVA, prix, liens d'asset |
| `Categorie`, `TauxTVA`, `Couleur` | `CategorieProduct`, `Tva` | Script | Mineur |
| `PointDeVente` | `laboutik.PointDeVente` | Script ou manuel | Mineur |
| `GroupementCategorie` (routage imprimante) | pas d'équivalent trouvé | Manuel ou abandon | Mineur |
| `CarteMaitresse` | `ResponsableCaisse` / `CartePrimaire` + `declarer_cartes_primaires_ancien_fedow` | Manuel | Majeur : sans carte primaire chez Fedow, pas de débit FED |
| `CarteCashless` | `QrcodeCashless.CarteCashless` | Copie créée automatiquement au premier scan (`fabriquer_le_miroir_de_la_carte`) **une fois le lieu en v2**, sans import de solde | Majeur |
| `Membre` relié à Fedow | `Membership` (déjà reçue par webhook) | Contrôle de cohérence | Mineur |
| `Membre` d'avant Fedow ou sans email | `TibilletUser` + `Membership` | Script ou abandon (décision) | Majeur |
| `Table`, `CategorieTable` | `laboutik.Table`, `CategorieTable` | Script ou manuel | Mineur |
| `CommandeSauvegarde` ouvertes | — | Les solder avant bascule | Majeur |
| `Printer` Sunmi | `laboutik.Printer` | Manuel | Mineur |
| `Printer` Epson (Pi) | — | Abandon : changer de matériel | Majeur (matériel) |
| `Appareil` | `Terminal` + `PairingDevice` | Manuel, sur place | Majeur (logistique) |
| `Terminal` WisePOS | `TPEBancaire` | Manuel | Mineur |
| `Configuration` (SIRET, adresse, pied de ticket, fond de caisse, Sunmi) | `BaseBillet.Configuration` + `LaboutikConfiguration` | Manuel | Mineur |
| Cashback, fidélité, Odoo, Dokos, Oceco, ardoise | non vérifié côté V2 | Abandon ou à vérifier | Mineur |
| `ArticleVendu`, `ClotureCaisse`, `RapportTableauComptable` | aucun | Archive V1 en lecture seule + dump | Majeur (légal) |
| `PaymentsIntent` en cours | — | Attendre S ou C | Majeur |

---

## Risques classés

**Bloquants**

1. **Aucun chemin de bascule.** `raisons_qui_empechent_le_passage_en_v2` retient tout lieu V1 :
   - raison 2, `server_cashless` renseigné (`LP/Customers/bascule_vers_v2.py:84-88`) ;
   - et presque toujours les raisons 5 (monnaie propre) et 6 (cartes NFC du lieu).
   Il n'existe ni commande de migration des jetons, ni retour de v2 vers legacy. Scénario : on vide `server_cashless`, le lieu bascule, ses soldes locaux restent chez Fedow et sont invisibles en V2.
2. **Double dépense.** Si les jetons sont copiés en V2 sans être vidés chez Fedow et sans révoquer la clé LaBoutik, une caisse V1 restée allumée débite l'ancien Fedow pendant que la V2 débite `fedow_core`.
3. **Mauvaise source pour les soldes.** Migrer depuis `Assets` donne des soldes périmés. Migrer depuis Fedow pour un lieu non relié efface son argent.

**Majeurs**

4. Effacer la clé RSA de la place ouvre l'API Fedow à la clé seule (`FW/fedow_core/permissions.py:266-267`). La coupure doit passer par la révocation de la clé API.
5. Les divergences listées au §1 (débits sautés, écritures Fedow orphelines, cashback local) rendent la réconciliation par carte nécessaire avant la bascule.
6. Une recharge WisePOS en cours pendant la coupure : client débité, carte non créditée si la vérification de signature échoue.
7. Des commandes de table ouvertes perdues.
8. Les membres d'avant Fedow perdus.
9. Une monnaie locale fédérée entre plusieurs lieux : l'unité de migration est toute la fédération (doc `03-scenarios-coexistence.md`), ce qui retient aussi par la raison 3.
10. Double comptage V1/V2 des ventes Lespass si les historiques sont agrégés.
11. Les imprimantes Epson ne sont pas reprises.

**Mineurs**

12. Le cache des fiches carte V1 (60 s et 10 s, `fedow_api.py:353`, `378-387`) affiche des soldes faux juste après la bascule si le serveur V1 tourne encore.
13. Cashback, fidélité et badgeuse sans équivalent vérifié en V2.

---

## À geler, dans l'ordre

1. **J-7** : mesures préalables.
   - Lister en prod `can_fedow`, `fedow_synced`, les `ArticleVendu` cashless avec `sync_fedow=False`, et les écarts `Assets` / Fedow par carte.
   - Lancer `reconcile_tokens` et viser drift = 0.
   - Vérifier que la fédération du lieu ne compte que lui.
2. **J-0, avant l'ouverture**, désactiver `TIME_BOMB` et `cashback_active`.
3. Solder ou annuler toutes les `CommandeSauvegarde`. Attendre que tous les `PaymentsIntent` soient au statut S ou C (environ 10 min de marge).
4. Clôture V1 finale (`ClotureCaisse` de type C), `pg_dumpall` et archive borg.
5. **Couper la V1 :**
   - révoquer l'`OrganizationAPIKey` LaBoutik chez Fedow ;
   - révoquer la `lespass_api_key` côté Lespass ;
   - éteindre ou mettre en maintenance le serveur V1 ;
   - désactiver les `Appareil`.
6. Laisser se vider les tâches Lespass vers V1, puis lancer `reset_cashless_handshake` (vide `server_cashless`, `LP/Administration/management/commands/reset_cashless_handshake.py`).
7. Migrer les jetons :
   - lire les soldes chez Fedow (ou dans `Assets` si le lieu n'est pas relié) ;
   - les créer dans `fedow_core`, avec `Transaction.migrated=True` (champ prévu, non utilisé, `LP/fedow_core/models.py:514`) ;
   - les vider ou archiver chez Fedow (le FED reste) ;
   - vérifier que la somme avant égale la somme après.
8. Passer le lieu en `moteur_monnaie = v2`. Activer `module_caisse` et `module_monnaie_locale`.
9. Importer ou recréer le catalogue, les points de vente, les tables et la TVA. Déclarer les cartes primaires chez l'ancien Fedow.
10. Appairer les terminaux V2 et faire une clôture V2 d'ouverture.
11. Tester sur place : vente cashless TLF, vente FED en cascade, recharge, retour de consigne, vider carte.

L'ordre des étapes 5, 7 et 8 est critique. Couper la V1 avant de migrer, sinon double dépense. Migrer avant d'ouvrir la V2, sinon cartes vides.

Ce qui reste supposé : la durée légale de conservation, le nombre de lieux sans handshake, les équivalents V2 de cashback, fidélité et badgeuse, et l'outil pour distinguer les deux clés API d'une même place Fedow.