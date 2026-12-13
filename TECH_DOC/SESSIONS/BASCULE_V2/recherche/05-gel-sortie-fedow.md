# Exploration 5 : geler et sortir les tokens migrés de l'ancien Fedow

Lecture seule, aucun fichier modifié. Fedow lu sur la branche `benchmark`. D'après `git diff main benchmark`, elle ne diffère de `main` que par `settings.py` (STRIPE_API_BASE). Chemins relatifs à `/home/jonas/TiBillet/dev/Fedow` sauf mention `Lespass/` ou `LaBoutik/`.

## Réponse courte

- **Archiver un asset ne suffit pas.**
  - L'archivage bloque les ventes, les recharges et les récompenses.
  - Il ne bloque **pas** le vidage de carte (`card/refund`), ni la fusion, ni le modèle.
  - Pour un lieu basculé, le vidage de carte de la caisse V2 rendrait donc en espèces **deux fois** la monnaie locale : une fois depuis l'ancien Fedow, une fois depuis la copie V2.
  - **Il faut remettre les tokens à zéro avant d'activer la caisse V2.**
- **Aucune route ne vide les tokens d'un asset en masse.** Le plus petit patch est une commande de gestion qui écrit une transaction `REFUND` par porteur. Aucune migration, aucun changement de modèle.
- **Un ancien lieu LaBoutik V1 ne pourra pas utiliser le FED depuis la caisse V2** tant que `Place.cashless_rsa_pub_key` reste rempli. Aucun code ne vide ce champ.

---

## 1. Geler un asset (`Asset.archive`)

**Vérifié dans le code**
- Le champ existe : `Asset.archive` (`fedow_core/models.py:144`).
- **Pour archiver** :
  - Route `GET asset/{uuid}/archive_asset/` (`views.py:200-209`), permission `HasOrganizationAPIKeyOnly` (`views.py:233-248`). Seul le lieu d'origine peut l'appeler, sinon 403 (`views.py:204`).
  - Lespass l'appelle depuis l'action admin « Archive » (`Lespass/Administration/admin_tenant.py:7561-7574`). Cette action passe aussi `archive=True` sur la copie Lespass (`:7572-7573`).
- **Pour désarchiver** : aucune route. Seul le champ `archive`, modifiable dans l'admin Django de Fedow (`admin.py:31-47`), ou le shell. Recherche de `archive` sur tout le dépôt : le seul écrivain est `views.py:207`.
- **Le cache n'est pas vidé à l'archivage** :
  - Le signal sur `Asset` n'agit qu'à la création (`signals.py:57-63`).
  - `federated_with()` met le résultat en cache 120 s (`models.py:1073`), dans Memcached partagé (`settings.py:160-163`).
  - Seul `Federation.save()` vide le cache (`models.py:929-932`).

**Ce que l'archivage bloque**

| Chemin | Où | Délai |
|---|---|---|
| `POST transaction/` (TransactionW2W) : vente, recharge locale, adhésion, badge. Utilisé par LaBoutik V1 et par `to_place` de la caisse V2 | champ `asset` limité à `archive=False` (`serializers.py:1159`) | immédiat (supposé : DRF relit le queryset à chaque requête) |
| `refill_from_lespass_to_user_wallet` (récompenses, `Lespass/api_v2/views.py:1089`) | `serializers.py:867` et `906-907` | immédiat |
| Contrôle « asset accepté » dans le modèle, pour SALE et QRS | `models.py:714`, `740` via `accepted_assets()` | jusqu'à 120 s |
| `qrcodescanpay` en `EURO` : la cascade parcourt les TLF acceptés et le FED | `serializers.py:1061`, `models.py:1093-1099` | jusqu'à 120 s |
| Soldes de carte vus par un lieu (`card/{tag}/`, consultation LaBoutik V1) | `serializers.py:164-166` | jusqu'à 120 s |
| Liste des assets acceptés | `views.py:120-129` | jusqu'à 120 s |

**Ce que l'archivage ignore**

| Chemin | Preuve |
|---|---|
| `Transaction.save()` : aucun contrôle d'archivage (shell, commandes, REFUND, DEPOSIT, CORRECTION, CREATION) | `models.py:610-840` |
| **`card/refund` (REFUND et VOID)** : vide les TLF/TNF du lieu d'origine **et le FED** de la carte | `serializers.py:235-257` (aucun filtre `archive`) |
| **FUSION** (liaison de carte) : autorise explicitement un asset archivé | `serializers.py:1180-1194`, `645-683` |
| `local_asset_bank_deposit` (DEPOSIT depuis un wallet de lieu) | `validators.py:127` (queryset `all()`) |
| « Mon compte » Lespass (`retrieve_by_signature`, permission `HasWalletSignature` sans lieu) : renvoie tous les tokens, archivés compris | `serializers.py:168-170`, `views.py:901-907` |
| Lectures : retrieve, totaux, `list_by_asset` | `views.py:131-191`, `1647-1680` |
| Tableau de bord : il **exclut** les assets archivés, donc les tokens restants deviennent invisibles | `fedow_dashboard/views.py:441-457`, `616` |

**Ce que fait LaBoutik V1 face à un asset archivé (vérifié)**
- À chaque lecture de carte, il efface ses soldes locaux et les reconstruit depuis la fiche Fedow (`LaBoutik/fedow_connect/validators.py:135-160`). Un asset archivé disparaît donc de sa caisse après 120 s au plus.
- La vente est atomique (`LaBoutik/webview/views.py:750`). Un refus de Fedow lève `NotAcceptable` (`:999`) et annule la vente locale.

## 2. Sortir les tokens (remise à zéro tracée)

**Vérifié dans le code.** Aucune action existante ne convient à une sortie en masse :

| Action | Qui, comment | Effet sur `Token.value` | Trace | En masse ? |
|---|---|---|---|---|
| `card/refund` (REFUND/VOID) | `POST`, `HasKeyAndPlaceSignature` (`views.py:253-265`, `415-423`). Il faut la carte du client et une carte primaire du lieu (`serializers.py:220-221`) | local : seul le porteur est débité, le lieu n'est pas crédité (`models.py:762-781`). FED : le wallet du lieu est crédité | une `RFD` par token | non : carte par carte, **et vide aussi le FED** (`serializers.py:239-241`). Inutilisable pour migrer |
| `local_asset_bank_deposit` (BNK) | `HasPlaceKeyAndWalletSignature` (`views.py:440-476`, `908-915`) | vide le token d'un **wallet de lieu** (`validators.py:146`) | `BNK` | non : wallets de lieu seulement |
| `global_asset_bank_stripe_deposit`, `refund_fed_by_signature` | — | FED seulement (`views.py:478-688`) | — | — |
| CORRECTION | aucune route. Seulement dans le modèle (`models.py:802-811`) | receiver = primaire : débite le sender | `COR` | la commande `reconcile_tokens` qui la créait a été **supprimée** (commit b70431c, « Remove obsolete reconcile_tokens command ») |
| Admin Django | `Token` n'est pas enregistré (`admin.py:8`). `TransactionAdmin` interdit l'ajout (`admin.py:322-323`) | — | — | non |

**Conclusion : il faut un patch.** Le modèle accepte déjà une sortie propre sans aucune modification : `Transaction(action=REFUND, sender=wallet du porteur, receiver=asset.wallet_origin)`.
- Le modèle n'exige pas de carte pour un REFUND.
- Pour un asset local, il exige seulement que le receiver soit le lieu d'origine (`models.py:766-768`).
- Il débite le porteur sans créditer le lieu (`models.py:771-781`).

**Pourquoi REFUND et pas CORRECTION**
- `RFD` compte comme un débit dans la règle de solde du DRIFT §8.1. L'audit B4 utilise cette règle pour normaliser l'import, donc le résultat reste cohérent.
- `COR` n'y figure pas. Toute personne qui rejoue l'historique verrait les tokens toujours présents.
- Lespass sait déjà lire `RFD` et `COR` (`Lespass/fedow_connect/validators.py:123-143`). Un nouveau code d'action demanderait une migration de `choices` (reconstruction de la table SQLite, environ 200 000 lignes) et une mise à jour des validateurs Lespass.

## 3. Lecture en masse

**Vérifié dans le code**
- **Routes existantes** :
  - `GET asset/{uuid}/` donne les totaux (`views.py:131-135`).
  - `total_by_place_with_uuid` ne couvre que les wallets de lieu (`views.py:168-191`, `models.py:234-256`).
  - `POST transaction/list_by_asset/` exige une signature d'utilisateur. Le lieu d'origine y voit toutes les transactions de l'asset sauf les CREATION, entre deux dates (`views.py:1647-1680`).
- **Aucune route ne liste les tokens d'un asset par porteur.**
  - `TokenSerializer` ne sert que wallet par wallet (`serializers.py:166`, `170`).
  - Le tableau de bord ne donne que des agrégats anonymes, réservés au staff (`fedow_dashboard/views.py:134-170`, `353`).
- **`GET transaction/` (`views.py:1723-1725`, permission `HasKeyAndPlaceSignature`) renvoie TOUTES les transactions de tout Fedow, sans pagination, avec la carte imbriquée.** C'est inutilisable, et c'est aussi une fuite de données accessible avec n'importe quelle clé de lieu (antérieure à ce chantier).
- **Base de prod** : SQLite `database/db.sqlite3` (`settings.py:132-135`), dans le volume Docker `fedow_database` (`docker-compose.yml`), en mode WAL (`start.sh`).
- **Copie cohérente** : utiliser l'API de sauvegarde sqlite3, comme le fait déjà `backup/save.sh:105-120`, ou le snapshot vérifié `backup/snapshot/db.sqlite3` (`save.sh:17`). Les UUID sont stockés sans tirets (DRIFT §10.2).

**Recommandation** : SQL ou shell en lecture sur une copie. Reconstruire les soldes depuis `list_by_asset` donnerait Σ des transactions et non `Token.value`, donc des écarts là où il y a de la dérive.

## 4. Écritures possibles pendant la fenêtre de migration

**Vérifié dans le code**

| Écrivain | Ce qu'il fait sur l'asset local | Comment le couper |
|---|---|---|
| LaBoutik V1 du lieu | vente, recharge locale (crée de la monnaie), vidage | arrêter le serveur, et couper sa clé dans Fedow (voir ci-dessous). L'archivage bloque aussi la vente et la recharge, mais **pas le vidage** |
| LaBoutik V1 des lieux fédérés | vente seulement. Seul le lieu d'origine peut recharger ou vider ce local (`models.py:701`, `serializers.py:237`) | l'archivage est global : `federation.assets.filter(archive=False)` (`models.py:1059`) |
| Lespass, récompenses | `refill_from_lespass` | archivage (immédiat) |
| Lespass, paiement QR (`to_place_from_qrcode`) | la cascade EURO prend **aussi le TLF du lieu** | archivage (120 s) |
| Liaison de carte (FUSION), depuis **n'importe quel** Lespass (.coop ou .re) | déplace le solde d'un wallet éphémère vers un wallet utilisateur. Le lieu est déduit de la carte (`serializers.py:651-652`) | **rien ne la coupe** : ni l'archivage, ni les clés du lieu (permission `HasWalletSignature`, `views.py:901-907`) |
| Webhook Stripe, TPE Stripe | FED seulement (`views.py:1159`, `1307`, `serializers.py:1260-1266`) | sans objet |
| Borne (kiosk) | lecture seule sur l'ancien Fedow (`Lespass/kiosk/carte.py:129`) | sans objet |
| Tireuse V2 | FED seulement (`_debiter_legacy`) | sans objet |
| Caisse V2 du lieu | `card/refund` vide aussi le TLF/TNF legacy du lieu | **ne pas activer la caisse V2 avant la sortie** |

**Couper une clé API (vérifié dans `rest_framework_api_key` 3.1.0)**
- **`revoked=True`** :
  - `get_from_key` filtre `revoked=False` (lib `models.py:40-55`), donc les 4 permissions de Fedow refusent la clé.
  - C'est **irréversible** (lib `models.py:152-156`).
  - Pas d'admin pour `OrganizationAPIKey` : shell obligatoire.
- **`expiry_date` dépassée** : **réversible**. Elle n'est contrôlée que par `is_valid` (lib `models.py:58-66`, `permissions.py:53-61`), donc par `HasKeyAndPlaceSignature` et `HasAPIKey`. Elle coupe toutes les routes d'écriture de LaBoutik V1 (`transaction/`, `card/refund`). Elle ne coupe pas `HasOrganizationAPIKeyOnly` ni `HasPlaceKeyAndWalletSignature`, qui n'écrivent pas de tokens.
- **Identifier la bonne clé** :
  - Clé Lespass : `lespass_{lieu}:{email}` (`validators.py:67-68`).
  - Clé LaBoutik : `{lieu}:{email}` (`views.py:1031-1035`).
  - Clé temporaire : `temp_…` (`views.py:995-999`).

**Requêtes en vol**
- **Vérifié** : une vente validée avant l'archivage va jusqu'au bout. Le champ a déjà été validé, et le contrôle du modèle lit le cache.
- **Vérifié** : hors REFILL, le solde est écrit en autocommit **avant** l'INSERT (`serializers.py:1416-1425`). Un worker tué entre les deux laisse un débit sans transaction.
- **Vérifié** : LaBoutik ne rejoue rien plus tard. `sync_fedow` est seulement mis à `True`, aucun traitement ne reprend les `False` (recherche : `APIcashless/models.py:1679` et 5 endroits qui le mettent à `True`).
- **Supposé** : délai maximal d'une requête = 30 s, valeur par défaut de gunicorn (`start.sh` lance `-w 5` sans `--timeout`).
- **Contrôle** : plus aucune ligne `evenement=transaction … asset='<nom>'` dans les logs (`views.py:1617-1622`). En SQL : `max(datetime)` des transactions de l'asset antérieur à l'heure d'archivage + 2 min.

## 5. Instance .re

**Vérifié dans le code**
- L'archivage porte sur la ligne `Asset`, qui est unique dans Fedow. Tout lieu `.re` fédéré à cet asset perd l'acceptation en même temps (`models.py:1057-1066`).
- La fusion peut venir du Lespass `.re`, avec la signature de l'utilisateur seulement.
- Le domaine Lespass d'un lieu se lit dans `Place.lespass_domain` (`models.py:1033`).

**Supposé (chiffres de l'audit B7, non revérifiés dans le code)**
- 54 wallets actifs sur les deux instances, 31 lieux en `xxx.None`.
- Le `fedow_core` cible est celui de la base Lespass qui héberge le lieu. Un porteur connu seulement sur `.re`, ou un wallet éphémère, doit être créé dans la base `.coop` par son UUID Fedow.
- **À faire** : lister, pour chaque asset, les fédérations et leurs lieux avec leur domaine **avant** d'archiver.

## 6. Le FED pour un lieu basculé

**Vérifié dans le code. Le gel du local ne casse pas le FED.**
- `federated_with()` ajoute toujours le FED (`models.py:1063`). L'archivage ne retire que les assets archivés du lieu (`:1066`).
- La caisse V2 ne débite que le FED (`Lespass/laboutik/views.py:1737-1756` et `2231-2297`, via `POST transaction/`).

**Ce qui doit rester actif dans l'ancien Fedow**
- La `Place` et son wallet.
- La clé `lespass_…`.
- Les cartes primaires du lieu : une vente exige que la carte primaire soit déclarée pour le lieu (`models.py:725-727`, `serializers.py:1289-1292`).

**Piège bloquant (vérifié dans le code)**
- `HasKeyAndPlaceSignature` n'accepte la clé seule que si le lieu a un `lespass_domain` **et aucun** `cashless_rsa_pub_key` (extension S6, `permissions.py`, branche `if place.lespass_domain and not place.cashless_rsa_pub_key`).
- Lespass n'envoie aucune signature de lieu (`Lespass/fedow_connect/fedow_api.py:120-176`).
- Pour un ancien lieu LaBoutik V1, ce champ a été rempli au handshake (`views.py:1020`). Il n'est ni modifiable dans l'admin (`editable=False`, `models.py:1028`) ni vidé par aucun code. Résultat : lecture de carte, débit FED et vidage depuis la caisse V2 sont refusés (403).
- Le vider (shell) **et** révoquer la clé LaBoutik doivent aller ensemble. Sinon la clé LaBoutik passerait sans signature grâce à la même extension S6.

## 7. Retour arrière

- **Avant la sortie, réversible** :
  - Repasser `archive=False` dans l'admin Fedow **et** sur la copie Lespass (`AssetFedowPublic`).
  - Appeler `Federation.save()` (vide le cache) ou attendre 120 s.
  - Remettre `expiry_date=None` sur la clé LaBoutik.
  - Relancer LaBoutik.
- **Après la sortie** : on recrédite avec une CORRECTION par transaction de sortie (`sender`=wallet primaire, `receiver`=porteur). Le modèle crédite alors le receiver (`models.py:808-809`). C'est tracé, mais il faut du shell. Les outils d'audit de dérive devront compter ces `COR`.
- **Irréversible** :
  - Les REFUND de sortie (chaîne de hash, `PROTECT`, admin en lecture seule).
  - Une clé révoquée (il faut créer une nouvelle clé et reconfigurer LaBoutik).
  - L'ancien `cashless_rsa_pub_key` s'il n'a pas été noté avant.
  - Tout argent déjà rendu en espèces.

---

## Procédure proposée

1. **Préparation, sans écriture en prod. Contrôle : aucune ligne divergente.**
   - Faire l'inventaire, en lecture : assets TLF/TNF du lieu ; fédérations et lieux membres (`.coop`/`.re`) ; clés `OrganizationAPIKey` du lieu (nom, `revoked`, `expiry_date`) ; `cashless_rsa_pub_key` ; cartes primaires.
   - Mesurer la dérive de chaque token de l'asset avec la requête DRIFT §10.1, restreinte à l'asset. Prérequis B5 : dérive = 0. `reconcile_tokens` est supprimée, la régulariser d'abord si besoin.
   - Vérifier les forks de chaîne de l'asset (DRIFT §10.3).
   - Faire une répétition complète sur une copie Borg.
2. **Couper LaBoutik V1. Contrôle : un appel test avec la clé renvoie 403, et LaBoutik ne journalise plus rien sur l'asset.**
   - Arrêter le serveur du lieu.
   - Mettre `expiry_date=now` sur la clé `{lieu}:{email}`.
   - Garder la clé `lespass_…` active.
3. **Archiver chaque asset local/cadeau, puis `Federation.save()` ou 120 s d'attente. Contrôle :** `Asset.archive=True` ; l'asset est absent de `accepted_assets()` (relu sans cache) pour le lieu et chaque lieu fédéré ; un `POST transaction/` sur cet asset est refusé.
4. **Attendre au moins 3 min. Contrôle :** `max(datetime)` des transactions de l'asset antérieur à l'archivage, et aucun log d'acceptation après.
5. **Snapshot SQLite par l'API de sauvegarde. Contrôle : cette empreinte servira aux contrôles des étapes 6 et 7.** On note : nombre de tokens > 0, Σ `value` des wallets hors lieu, Σ des wallets de lieu, dernier hash de l'asset.
6. **Import dans `fedow_core` V2, caisse V2 encore inactive. Contrôle : Σ V2 = Σ snapshot, wallet par wallet.**
7. **Sortie avec la commande ci-dessous en `--apply`. Contrôle :** `Asset.total_in_wallet_not_place() == 0` ; N REFUND portant `metadata.migration_v2=<lot>` pour une somme égale au snapshot ; dérive = 0 ; `verify_hash` passe sur les nouvelles transactions.
8. **Ancien lieu V1 seulement : réactiver le FED. Contrôle :** une vente FED test depuis la caisse V2 renvoie 201 ; `card/refund` sur une carte migrée ne renvoie que du FED.
   - Noter puis vider `cashless_rsa_pub_key`.
   - Révoquer définitivement la clé LaBoutik.
9. **Activer la caisse V2 et ouvrir la bascule Lespass. Surveillance : toute transaction sur l'asset archivé après la sortie est une anomalie (alerte).**

## Patch minimal côté Fedow

C'est une seule commande de gestion, par exemple `fedow_core/management/commands/sortir_asset_vers_v2.py`. Aucun changement de modèle, aucune migration.

- Elle refuse de tourner si l'asset n'est pas archivé, ou s'il est en catégorie FED.
- Par défaut, elle fait un essai à blanc. Elle n'écrit qu'avec `--apply`.
- Pour chaque `Token(asset, value>0)` dont le wallet n'est ni un lieu ni le wallet primaire, elle compare la valeur avec un CSV issu du snapshot. Au premier écart, elle s'arrête (cas d'une fusion intervenue entre-temps).
- Elle écrit les transactions **une par une**, ce qui évite de forker la chaîne. Elle est rejouable : elle ne traite que ce qui reste à zéro non atteint.
- Elle produit en sortie un CSV : wallet, montant, uuid et hash de la transaction.

```python
Transaction.objects.create(
    ip="127.0.0.1", checkout_stripe=None,
    sender=token.wallet, receiver=asset.wallet_origin,
    asset=asset, amount=token.value, action=Transaction.REFUND,
    card=None, primary_card=None,
    comment="Migration vers TiBillet V2 (fedow_core)",
    metadata={"migration_v2": lot_uuid},
)
```

**Option de défense en profondeur, à arbitrer.** Exclure les assets archivés du vidage de carte en ajoutant `asset__archive=False` au filtre local (`serializers.py:235-238`). Cela ferme la double dépense même si la sortie est oubliée. Mais cela empêche aussi de rembourser une ancienne monnaie archivée légitimement : à arbitrer.

## Risques classés

**Bloquants**
1. **Double remboursement en espèces.**
   - Scénario : lieu basculé, asset archivé mais pas sorti. La caisse V2 appelle `card/refund` sur l'ancien Fedow, qui rend le TLF legacy (`serializers.py:235-257`, archivage ignoré).
   - La caisse V2 l'additionne à l'argent rendu (`Lespass/laboutik/views.py:2531`, `2553`) et vide en plus la copie V2. Le client reçoit le double.
   - Parade : sortie (étape 7) avant d'activer la caisse V2.
2. **Ancien lieu V1 : FED inutilisable dans la caisse V2.** Tant que `cashless_rsa_pub_key` est rempli, les appels sont refusés (`permissions.py`). Le vider sans révoquer la clé LaBoutik ouvre au contraire la porte à cette clé sans signature.
3. **Dérive non réconciliée (B5).** On copierait un `Token.value` faux. L'outil de réconciliation a été supprimé (b70431c).
4. **Mauvaise clé révoquée.** Révoquer `lespass_…` coupe le FED et les rapports du lieu, et c'est irréversible.

**Majeurs**
5. **Cache de 120 s et requêtes en vol.** Des ventes ou paiements QR passent encore après l'archivage. Un snapshot pris trop tôt donne un écart entre V2 et l'ancien Fedow.
6. **Fusion depuis n'importe quel Lespass (.coop ou .re).** Rien ne la coupe. Elle déplace un solde entre le snapshot et la sortie. Parade : la commande compare et s'arrête au premier écart.
7. **Sortie non atomique.** Le solde est écrit avant l'INSERT (`serializers.py:1416-1425`). Un plantage au milieu laisse un débit sans transaction. Parade : commande rejouable, puis contrôle de dérive.
8. **Lieux V1 fédérés.**
   - Ils perdent l'acceptation de l'asset, et leurs créances (tokens sur leurs wallets de lieu) restent dans l'ancien Fedow.
   - Il faut les solder par `local_asset_bank_deposit`, qui reste utilisable car il ignore l'archivage.
   - Cela vaut aussi pour les lieux `.re`.
9. **`GET transaction/`** permet de télécharger toutes les transactions de Fedow avec n'importe quelle clé de lieu (`views.py:1723-1725`). Ne pas l'utiliser. Fuite antérieure à ce chantier.

**Mineurs**
10. Les sorties apparaissent comme « Remboursement » dans l'historique Lespass et dans `fedow_public/views.py:94`. Le `comment` et les `metadata` aident à les reconnaître.
11. Le tableau de bord Fedow masque les assets archivés : plus de suivi des soldes restants.
12. Un retour arrière de l'archivage doit aussi remettre la copie Lespass `AssetFedowPublic.archive` à `False`.
13. Un nouvel asset peut reprendre le nom d'un asset archivé (`serializers.py:391`), d'où une confusion possible.

## Ce qui reste supposé
- Prod = `main` lancé par `start.sh`.
- Délai gunicorn de 30 s (valeur par défaut).
- DRF relit le queryset du champ à chaque requête.
- Chiffres `.re` de l'audit B7.
- Tireuse V1 passant par LaBoutik V1.
- L'ordre import V2 puis sortie : c'est une recommandation, pas une contrainte du code.
