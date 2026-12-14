# Contre-expertise B — rapports 03, 04, 08, 09 (lecture seule, rien écrit, aucun test lancé)

Chemins : `F:` = `/home/jonas/TiBillet/dev/Fedow` (branche `benchmark`), `V1:` = `/home/jonas/TiBillet/dev/LaBoutik` (`main`, 892dc61), `L:` = `/home/jonas/TiBillet/dev/Lespass`. Les numéros de ligne Lespass sont ceux du working tree du 2026-12-13 (d'autres agents y écrivent).

Les décisions du mainteneur reçues en cours de route (CLAF en une nuit par QR, isolement des monnaies partagées, chaîne cassée et renumérotée, fractionnés non importés, doublons réécrits, HB importé, question TVA) sont traitées en §2.

## 0. Les six points qui changent le plan

1. **Le paiement QR n'a aucune branche V2.** Après la nuit CLAF, il débite toujours l'ancien Fedow : les jetons migrés ne se dépensent plus par QR. C'est le seul moyen de paiement de CLAF.
2. **Bug V1 nouveau : l'adhésion part chez Fedow au montant cumulé du panier.** Les ventes Lespass `LB`/`UK` déjà en chaîne peuvent donc être fausses.
3. **Renumérotation : les numéros de clôture repartent à 1.** Un logiciel comptable branché sur l'API garde son curseur et saute les nouvelles J en silence.
4. **Renumérotation : les J entre la mise en service (2026-10-12) et la bascule contiendront les ventes de comptoir V1.** Si leur FEC est permis, ces ventes sont comptées deux fois en comptabilité.
5. **`expiry_date` ne coupe pas tout** : quatre groupes de routes Fedow ne lisent pas l'expiration.
6. **L'isolement d'une monnaie partagée doit se faire des deux côtés** (Fedow et Lespass), et les créances des partenaires se soldent avant la migration : `fedow_core` n'a pas de remise en banque.

---

## 1. Tableau des verdicts

| # | Affirmation | Rapport | Verdict | Preuve |
|---|---|---|---|---|
| 1 | `POST transaction/` accepte une monnaie partagée pour un lieu V2 resté dans `Federation.places` | 09 Q2 | CONFIRMÉ (sans objet depuis la décision d'isolement) | `F:fedow_core/serializers.py:1288-1300` ; `F:fedow_core/models.py:1053-1075` |
| 2 | Un lieu ex-V1 est rejeté tant que `cashless_rsa_pub_key` est posée ; Lespass ne signe jamais au nom du lieu | 09 | CONFIRMÉ | `F:fedow_core/permissions.py:268` puis signature exigée `:271-296` ; `L:fedow_connect/fedow_api.py:120-160` ; clé écrite au handshake `F:fedow_core/views.py:1020` |
| 3 | Vider `cashless_rsa_pub_key` sans révoquer la clé LaBoutik ouvre l'API à cette clé seule | 03 | CONFIRMÉ | `F:fedow_core/permissions.py:246-269` : toute `OrganizationAPIKey` de la place passe |
| 4 | WisePOS : exception si la clé RSA est vidée et `lespass_domain` vide | 03 | CONFIRMÉ | `F:fedow_core/views.py:1142-1150` |
| 5 | D1 : la carte d'un lieu legacy est refusée au scan | 09, 04 | NUANCÉ : seulement si la carte n'a pas déjà sa copie locale | refus `L:QrcodeCashless/services.py:411-462` ; copie locale renvoyée avant `:106-108` |
| 6 | Débit partiel multi-monnaies (état 5), route F2 | 09 | NUANCÉ, abandonné. Le même risque existe déjà pour le FED seul | débit legacy hors transaction, avant le débit local : `L:laboutik/views.py:11641-11672` ; SALE Fedow non atomique : `F:fedow_core/serializers.py:1405-1420` |
| 7 | Socle : réécrire les raisons 2, 3, 5, 6 du verrou | 09 | INCOMPLET : la raison 7 est oubliée | `L:Customers/bascule_vers_v2.py:142-165` |
| 8 | `fedow_core` n'a pas de remise en banque inter-lieux | 09 (supposé) | CONFIRMÉ | action seule `L:fedow_core/models.py:445` ; aucun service (recherche `DEPOSIT` dans `fedow_core`, `laboutik`, `Administration`, `comptabilite`) |
| 9 | Numérotation `Max+1`, garde de la reprise, plage et continuité des J | 08 §0 | CONFIRMÉ | `L:BaseBillet/services_vente.py:1940-1948` ; `L:BaseBillet/reprise_des_ventes_ecriture.py:153-168` ; `L:comptabilite/tasks.py:321-331` ; `L:comptabilite/integrite.py:136-165` |
| 10 | Option C « ignorée par construction par les filtres `statut=REGLEE` » | 08 §9 | RÉFUTÉ en partie (option abandonnée) | lecteurs directs de `LigneArticle` par date : `L:api_v2/views.py:1347-1356`, `L:laboutik/reports.py:134-138`, `L:comptabilite/services.py:50-58` |
| 11 | Doublons : vente en ligne, remboursement, virement, reconnus par uuid | 08 §3 | CONFIRMÉ | `V1:APIcashless/views.py:329-381`, `:384-433`, `:436-541` |
| 12 | Adhésion V1 : vente Lespass `LB`/`UK` réglée, écrite par `Membership_fwh` | 08 | CONFIRMÉ, mais montant parfois faux (§3-B1) | `L:fedow_connect/views.py:36-138` |
| 13 | Billet vendu en V1 : vente Lespass `LB` en CA/CC | 08 | CONFIRMÉ | `L:BaseBillet/validators.py:512-533` ; `L:api_v2/serializers.py:2127-2139` |
| 14 | Triple écriture de billets | 08 (supposé) | RÉFUTÉ | la ligne naît `VALID` ; les déclencheurs ne tournent que sur une modification : `L:BaseBillet/signals.py:498` ; `trigger_B` (`L:BaseBillet/triggers.py:389-397`) n'est donc pas appelé |
| 15 | Arrondi V1 `ROUND_HALF_EVEN` sur le total ; V2 demi-haut par ligne ; `dec_to_int` tronque | 08 §2.2 | CONFIRMÉ | `V1:administration/ticketZ.py:18-19`, `:206`, `:291-307` ; `L:BaseBillet/services_vente.py:131-145` ; `L:ApiBillet/serializers.py:26-29` |
| 16 | Parts NFC à 6 décimales : l'arrondi retrouve le centime réel | 08 | CONFIRMÉ par le calcul (pas sur données) | `V1:webview/views.py:1150-1190` ; écart < prix × 5e-7 |
| 17 | R-B2 : `encaisser_vente` refuse un groupe fractionné | 08 | NUANCÉ : vrai seulement si on écrit les règlements depuis les lignes `FR`. Le Z V1 exclut ces lignes | `V1:administration/ticketZ.py:132-136` ; `V1:APIcashless/models.py:1462-1602` |
| 18 | `hash_fedow` écrasé par la recharge | 08 | CONFIRMÉ, et plus large (§2 Q6) | `V1:webview/views.py:1028-1034` ; ordre des appels `:846-847` |
| 19 | Vidage sans ligne `LE` ; annulation à TVA 0 avec nouvel `uuid_paiement` ; `HB` en deux lignes | 08 | CONFIRMÉ | `V1:webview/views.py:1601-1676` ; `:485-504` ; `:1565-1596` |
| 20 | Le QR débite toujours le legacy, sans contrôle du moteur | 04 | CONFIRMÉ | aucun test du moteur entre `L:BaseBillet/views.py:2540` et `:3400` ; débits `:2958`, `:3259` |
| 21 | Récompenses et API cadeau restent sur le legacy | 04 | CONFIRMÉ | `L:BaseBillet/tasks.py:2295`, `:2366` ; `L:api_v2/views.py:1089` |
| 22 | La cascade ne prend qu'une monnaie par catégorie | 04 | CONFIRMÉ | `L:laboutik/views.py:6678-6683` ; `L:controlvanne/billing.py:88-93` |
| 23 | Une carte lue avec clé révoquée ne retombe pas sur le cache local V1 | 03 (implicite) | CONFIRMÉ : 403 → `PermissionError`, vente carte bloquée | `V1:fedow_connect/fedow_api.py:343-362` ; `V1:webview/validators.py:169-176` |
| 24 | `Price.prix` limité à 9 999,99 € | 08 | CONFIRMÉ | `L:BaseBillet/models.py:2169` |

---

## 2. Réponses tranchées

### Q1 — Lieu par lieu, isolement, QR

**Segment legacy généralisé (L1-L5, F2) : abandonné, vérifié brièvement.** La route accepte bien la monnaie partagée. Le chiffrage de 6 à 8 sessions n'a plus d'objet.

**Clé RSA (b) : confirmé, et reste dans le socle.** Tout lieu ex-V1 doit voir sa `cashless_rsa_pub_key` vidée ET sa clé LaBoutik révoquée, dans cet ordre inverse : révoquer d'abord, vider ensuite (voir Q7).

**Raison 7 oubliée par le rapport 09.** Elle retient tout lieu dont un paiement Stripe est relié à une transaction Fedow hors adhésion, c'est-à-dire une recharge en ligne (`L:Customers/bascule_vers_v2.py:142-165`). Supposé : presque tous les lieux V1 sont concernés. À compter en prod.

**D1 (e) : reste bloquant après l'isolement.** Exemple : une carte émise par un partenaire encore legacy porte 12 € de la monnaie du lieu A. A bascule. La carte est refusée à la caisse V2 de A si elle n'a pas de copie locale : les 12 € migrés sont inaccessibles.

**Isolement d'une monnaie partagée (hors CLAF) — coût et risques :**

- **Côté ancien Fedow : l'outil existe.** `manage.py federations --remove_place` et `--remove_asset` (`F:fedow_core/management/commands/federations.py:89`, `:119`). Le cache des monnaies acceptées (120 s, `F:fedow_core/models.py:1072`) n'est pas vidé par cette commande : mineur.
- **Côté Lespass : aucun outil.** La raison 3 lit `AssetFedowPublic.federated_with` en base locale, archivées comprises (`L:Customers/bascule_vers_v2.py:99-112`). Ce champ n'est écrit que par l'admin et le client n'a que `create_fed`. Sans retrait à la main, le partenaire reste retenu pour toujours.
- **Risque si un seul côté est fait.** Le QR du partenaire calcule le solde avec `federated_with` local (`L:fedow_connect/fedow_api.py:510-530`), mais Fedow refuse le débit. Résultat : erreur après la réservation de la demande, ligne en échec définitif.
- **Créances des partenaires.** Chaque vente chez un partenaire a crédité son portefeuille de lieu. La remise en banque (`local_asset_bank_deposit`) ne contrôle pas la fédération : elle marche avant comme après l'isolement (`F:fedow_core/validators.py:120-142` ; `F:fedow_core/models.py:783-799`). Elle vide tout le jeton d'un coup.
- **Elle doit être faite avant la migration.** `fedow_core` n'a pas de remise en banque, et le lieu V2 perd l'entrée de menu des actifs legacy. Garde à mettre dans l'outil : somme des jetons des portefeuilles de lieux = 0 avant de migrer.
- **Jetons des usagers.** Ils restent dans leur portefeuille, dépensables chez l'origine seulement. Seule l'origine recharge (`F:fedow_core/models.py:690-701`) et rembourse (`F:fedow_core/serializers.py:235-239`) : rien n'est perdu. Chez le partenaire V1, le jeton disparaît de l'écran à la lecture suivante.
- **Raison 4** (invitation en attente) : à vider aussi côté Lespass.

**TNF partagées exclues de toute cascade : du code à écrire.** `obtenir_assets_accessibles` rend les monnaies fédérées sans filtre de catégorie, triées par nom (`L:fedow_core/services.py:101-123`). La cascade prend la première TNF : une TNF partagée peut passer devant celle du lieu. Quelques lignes : TNF seulement si `tenant_origin` est le lieu.

**QR pour CLAF : une branche V2 est obligatoire.**

- `QrCodeScanPay` est entièrement legacy (docstring `L:BaseBillet/views.py:2540-2560`).
- Le solde est lu sur l'ancien Fedow (`L:BaseBillet/validators.py:1700` ; `L:BaseBillet/views.py:3160`, `:3218`).
- Le débit part sur `transaction/qrcodescanpay`, qui ne prend que TLF fédérées non archivées et FED (`F:fedow_core/models.py:1093-1099`), dans l'ordre d'un `set`.
- Après la nuit CLAF : jetons legacy à zéro ou archivés, donc le QR ne voit plus que le FED.

À écrire :
- lecture du solde : `fedow_core` (monnaie CLAF) + FED legacy ;
- débit local atomique + reste en FED legacy ;
- écriture de la vente (la fonction existante prend déjà une liste de transactions) ;
- deux entrées (`valid_payment`, `process_with_nfc`) et le validateur.

Coût estimé (supposé) : 150 à 250 lignes + tests, 1,5 à 2 sessions. La tireuse a déjà ce schéma (`L:controlvanne/billing.py`).

Pièges de la branche QR :
- une seule TLF par catégorie : un lieu CLAF qui a aussi sa propre TLF n'en dépense qu'une ;
- la fédération `fedow_core` n'accepte que des lieux V2 : cohérent avec « tous la même nuit » ;
- le débit legacy ne s'annule pas : même schéma d'incident que la caisse.

### Q2 — Chaîne cassée, renumérotation chronologique

Les trois verrous cités par le rapport 08 sont réels. Ce que la renumérotation doit toucher :

| Objet | Ce qu'il faut faire | Preuve |
|---|---|---|
| `Vente.numero` (unique, vide permis) | vider tous les numéros, puis réattribuer | `L:BaseBillet/models_vente.py:81-88` |
| Garde d'immutabilité de `Vente.save()` | passer par `.update()` | `L:BaseBillet/models_vente.py:256-284` |
| `hmac_hash`, `previous_hmac` de chaque vente | tout recalculer : l'empreinte couvre le numéro et la date | `L:laboutik/integrity.py:174-276` |
| Garde de la reprise | à lever ou à contourner par une commande dédiée | `L:BaseBillet/reprise_des_ventes_ecriture.py:153-168` |
| Toutes les `ClotureCaisse` J/H/M/A, J reprise comprise | supprimer puis recréer (plages de numéros, `rapport_json`, empreintes, perpétuel) | `L:comptabilite/tasks.py:334-395` |
| `verify_clotures`, `verify_integrity` | doivent repasser au vert après | `L:comptabilite/integrite.py:136-165` |

**Risques vérifiés :**

- **Numéros de clôture.** Ils valent « dernière + 1 » (`L:comptabilite/tasks.py:370-375`) : tout supprimer les fait repartir à 1. L'API comptable rend les J « de numéro plus grand que le curseur » (`L:comptabilite/tasks.py:762-800` ; `L:api_v2/views.py:1742-1760`). Un logiciel resté au curseur 63 ne reçoit jamais les nouvelles J 2 à 63. Parade : ne pas réutiliser les numéros.
- **FEC déjà exportés.** `EcritureNum` et `PieceRef` portent le numéro de la J, le nom du fichier aussi (`L:comptabilite/fec.py:24-28`, `:148`). Tout FEC déjà sorti devient orphelin.
- **Double comptabilité.** Les J recréées entre le 2026-10-12 et la bascule contiendront le comptoir V1, déjà comptabilisé par les Z V1. Si la mise en service ne bouge pas, leur FEC est permis. La mise en service est la fin de la J reprise (`L:comptabilite/tasks.py:689-760`). Parade la plus simple : une seule J reprise jusqu'à la nuit de bascule. Les FEC déjà sortis pour la période intermédiaire restent à traiter à la main.
- **Ventes en ligne pendant l'opération.** Elles encaissent jour et nuit. La renumérotation doit tenir le verrou des ventes du lieu (`L:comptabilite/tasks.py:290-304`) dans une seule transaction, ou se faire lieu fermé.
- **Ordre.** La vérification ne contrôle pas l'ordre des dates. Il faut une clé de tri stable pour les ventes de même date, et un avoir après sa vente liée.
- **Numéros déjà diffusés.** API v2 (`L:api_v2/serializers.py`, 2 usages), admin, exports, mails de clôture.
- **Tickets imprimés « Vente n° »** (`L:laboutik/printing/formatters.py:155-160`) : sans objet pour un lieu V1. La raison 2 lui interdit la caisse V2, il n'a donc aucun ticket V2.

### Q3 — Doublons, rapprochement par clé

| Forme | Clé | Faisable | Limite |
|---|---|---|---|
| Vente en ligne, remboursement | `ArticleVendu.uuid` = `LigneArticle.uuid` | oui | l'idempotence V1 est récente (commit `ed8bd15`) : des doubles internes à V1 sont possibles, `uuid` n'y est pas unique (`V1:APIcashless/models.py:1623`) |
| Virement reçu | `uuid` = uuid de la transaction Fedow | oui | — |
| Billet vendu en V1 | `metadata.lespass_reservation` = `Reservation.uuid` | oui | `metadata` est un texte JSON qui contient aussi l'email (`V1:webview/views.py:1502-1505`). Montant et moyen sont déjà justes côté Lespass : rien à réécrire, juste exclure la ligne V1 |
| Adhésion vendue en V1 | `ArticleVendu.hash_fedow` = `FedowTransaction.hash` (unique, `L:BaseBillet/models.py:5168`), puis `Membership.fedow_transactions` | oui, sans dump Fedow | deux limites ci-dessous |

Limites pour les adhésions :
1. **Hash écrasé.** Adhésion + recharge sur le même ticket et la même carte : la ligne `AD` porte le hash de la recharge (Q6). Cas courant dans une association. Repli : carte + produit + date à quelques secondes, ou dump Fedow.
2. **Montant faux côté Lespass** (§3-B1).

Triple écriture de billets : réfutée (tableau, ligne 14).

Le Z V1 compte aussi les lignes venues de Lespass (PV « Billetterie »). La comparaison doit donc poser : Z V1 = lignes importées + lignes rapprochées, valorisées.

### Q4 — Centime, et pourquoi la TVA diffère

**Cause unique : V1 calcule la TVA sur le total par taux, V2 la calcule ligne par ligne.**

- V1 : `HT = arrondi(TTC du taux / (1 + taux))`, `TVA = TTC − HT` (`V1:administration/ticketZ.py:16-19`, `:291-307`).
- V2 : même formule, mais par article, puis somme (`L:BaseBillet/services_vente.py:148-325`).

Exemple à 20 % : trois bières à 3,50 € vendues en trois lignes.

| | TTC | HT | TVA |
|---|---|---|---|
| V1 (sur le total) | 10,50 | 8,75 | **1,75** |
| V2 (par ligne) | 3 × 3,50 = 10,50 | 3 × 2,92 = 8,76 | 3 × 0,58 = **1,74** |

Le TTC est identique. Seule la répartition HT / TVA bouge, d'au plus un demi-centime par ligne.

Causes secondaires :
- demi-centime exact : V1 arrondit au pair, V2 vers le haut (0,63 € TTC à 20 % → HT 0,525 → 0,52 en V1, 0,53 en V2) ;
- le Z V1 a deux TVA : par taux écrit sur la ligne, et par catégorie avec le taux actuel de la catégorie (`V1:administration/ticketZ.py:211-213`). Elles diffèrent déjà entre elles ;
- les lignes d'annulation, `HB` et `VC` sont à TVA 0 par défaut.

**Égales au centime exact :**
- tout le TTC : par taux, par PV, par moyen, recharges, remboursements, consignes, espèces ;
- par journée et par clôture V1.

Condition : importer une ligne par `ArticleVendu`, avec le taux écrit sur la ligne. Les parts NFC et les lignes `depuis_fractionne` retombent sur le centime réel (écart < prix × 5e-7).

**Pas égales :**
- HT et TVA stockés en V2 ;
- le TTC cumulé sur plusieurs années peut différer d'un centime du Z natif V1 : V1 additionne les sous-centimes avant d'arrondir.

**Proposition :** la comparaison recalcule la TVA « méthode V1 » (total par taux, arrondi au pair) sur les lignes importées. Cette case-là est égale au centime et prouve que la base est la même. La TVA par ligne de V2 reste la valeur du registre.

### Q5 — Règles d'import

- **Fractionnés.** Suivre le Z V1 : exclure les lignes `FR`, importer les lignes `depuis_fractionne` (articles, moyen et date portés par la ligne). L'égalité tient par construction. Lister par `uuid_paiement` le reste « Σ FR − Σ `depuis_fractionne` » : c'est l'argent des tables jamais soldées, déjà absent du Z V1.
- **Cashback `HB`.** Le mainteneur a raison. Deux lignes sur le même article :
  - CB : `+prix × qty` ;
  - espèces : `−prix_achat × qty`.
  - `prix_achat` de l'article est le montant d'espèces sorti du tiroir. Il est figé dans le `prix` de la 2ᵉ ligne. Aucune des deux ne porte de TVA ni de carte (`V1:webview/views.py:1565-1596`).
  - Chiffre d'affaires net : `(prix − prix_achat) × qty`, zéro si les deux sont égaux.
  - Import : une vente, deux articles (le second en quantité négative), règlements CB + et espèces −.
- **Vidage `VC`.** Deux lignes V1 : `+FED` au moyen FED, `−(LE + FED)` en espèces. Import en `VIDAGE_CARTE` : règlement FED +, espèces −, et règlement `LE` déduit (`total rendu − FED`), marqué « déduit ». Les jetons cadeau effacés ne laissent aucune trace : rien à écrire.
- **Annulation.** Ligne négative à TVA 0, groupe seul. Fidèle = égal à V1, mais fiscalement faux des deux côtés. Je recommande fidèle, avec la liste publiée.
- **Oceco → cadeau, badge ignoré** : rien à vérifier de plus.

### Q6 — Bug `hash_fedow`

Confirmé. La mise à jour vise toutes les lignes du paiement et de la carte, sans filtre de moyen ni d'article (`V1:webview/views.py:1028-1034`), et passe après le débit (`:846-847`).

Plus large que le rapport :
- deux recharges d'assets différents (payante + cadeau) : la 2ᵉ écrase la 1ʳᵉ ;
- une bière payée en espèces sur le ticket d'une recharge reçoit un hash et `sync_fedow=True` ;
- la ligne d'adhésion est écrasée aussi.

Règle : le hash n'est fiable que si le groupe n'a aucune ligne `RE`, `RC` ou `FD`. Sinon, contrôler action, asset et montant dans Fedow.

### Q7 — Coupure de V1 chez Fedow

**Distinguer les deux clés.**
- Par le nom : Lespass = `lespass_{lieu}:{email}` (`F:fedow_core/validators.py:67`) ; LaBoutik = `{lieu}:{email}` (`F:fedow_core/views.py:1031`) ; temporaire = `temp_…` (`:995` ; `F:fedow_core/management/commands/places.py:129`).
- Plus sûr : par le préfixe. La clé que Lespass détient commence par le `prefix` de son `OrganizationAPIKey`.
- Supposé : un lieu créé par l'ancienne commande `places create` peut ne pas avoir de clé `lespass_`. À vérifier en prod.

**`revoked` ou `expiry_date`.**
- `revoked` coupe partout (`get_usable_keys`) et ne s'annule pas par `save()`.
- `expiry_date` est réversible, mais lu seulement par `is_valid`. Les quatre groupes de routes sous `HasOrganizationAPIKeyOnly` l'ignorent (`F:fedow_core/views.py:245`, `:418`, `:900`, `:1381`) : `archive_asset`, `create_token_asset`, lectures de carte, création de portefeuille, checkout de recharge.
- Tous les flux d'argent de LaBoutik passent par `HasKeyAndPlaceSignature`, qui lit l'expiration.

Recommandation : `expiry_date` le jour J (réversible), `revoked` après validation.

**Révoquer la clé n'arrête pas les ventes en espèces et CB de V1.** Il faut éteindre le serveur V1.

### Q8 — Chemins Lespass à brancher

La liste du rapport 04 est complète pour l'argent. Recherche faite sur tous les appels `FedowAPI` hors tests. `controlvanne` passe par `lire_depensable_fed_frais`. `crowds` ne lit que `Initiative.asset`. `seo` lit `fedow_core` et une route de statistiques.

Manquent, sans risque d'argent direct :
- liaison et perte de carte : `L:BaseBillet/views.py:1021`, `:1553` ; `L:laboutik/views.py:8822` ; `L:Administration/admin_tenant.py:1678` ;
- badgeuse : `L:BaseBillet/views.py:5190` ;
- pages publiques d'une monnaie : `L:fedow_public/views.py:41-94`.

---

## 3. Risques nouveaux

### Bloquants

**B1 — Adhésion V1 au montant cumulé du panier.**
`methode_AD` envoie à Fedow `int(self.total_vente_article * 100)`, le total cumulé du panier à ce moment, alors que la ligne V1 garde le vrai prix (`V1:webview/views.py:1312-1397`).
Exemple : recharge 10 € traitée avant une adhésion à 20 € → Fedow reçoit 30 €. `Membership.contribution_value` et la vente Lespass `LB`/`UK` valent 30 € (`L:fedow_connect/views.py:47`, `:120`).
Conséquences : le rapprochement par montant échoue, et des ventes déjà en chaîne sont fausses. La réécriture décidée les corrige, mais il faut aussi décider du sort de `contribution_value`. Fréquence à compter : prix de la ligne `AD` contre montant de la transaction SUB.

**B2 — QR sans branche V2 pour CLAF** (Q1).

**B3 — Numéros de clôture et FEC après renumérotation** (Q2) : J sautées par le logiciel comptable, ou comptoir V1 compté deux fois.

### Majeurs

- **M1 — Isolement fait d'un seul côté** : QR du partenaire en erreur, partenaire retenu par la raison 3 (Q1).
- **M2 — Créances des partenaires non soldées avant migration** : plus aucun outil après.
- **M3 — Serveur V1 resté allumé** : ses ventes en espèces postérieures au dump final ne sont ni importées ni dans un Z V2. Son `cron_morning` continue d'envoyer des Z au comptable.
- **M4 — Renumérotation sans verrou** pendant qu'une vente en ligne s'encaisse : chaîne cassée dès la première nuit.
- **M5 — `expiry_date` seul** laisse ouvertes les routes en clé seule (Q7).
- **M6 — Raison 7** : la bascule reste refusée si elle n'est pas réécrite.
- **M7 — Dumps de ~42 bases V1 restaurés sur un poste de dev** : noms, mails, téléphones, dates de naissance (`V1:APIcashless/models.py:138-246`). À faire sur une machine prévue pour cela, ou en retirant ces colonnes à la restauration.

### Mineurs

- Cache Fedow de 120 s non vidé par `federations --remove_*`.
- Carte liée chez Fedow par un chemin hors Lespass après la migration : le solde est coupé entre deux portefeuilles, sans perte. Non creusé.
- Réservation Lespass créée puis vente V1 annulée dans le même panier : vente Lespass orpheline.

### Durée d'arrêt le jour J

Avec la renumérotation, l'import de l'historique est sur le chemin critique : il doit finir avant la première vente V2 de comptoir, sinon il faut renuméroter une seconde fois. À répéter sur une copie pour mesurer.

---

## 4. Non vérifié

- Rien en production : `lespass_domain` de chaque place, clés par place, fréquence de B1, nombre de lieux touchés par la raison 7, volumes d'`ArticleVendu`, FEC déjà exportés ou importés par un logiciel.
- Aucun test lancé : tous les verdicts viennent de la lecture du code.
- L'état 7 du rapport 09 (ordre de la nuit de migration d'une monnaie).
- Les modèles du catalogue V2 (unicité de `Product`, PV, imprimantes), repris du rapport 08 sans relecture, sauf `Price.prix`.
- Le détail de `CarteService.lier_a_user` (fusion locale des jetons).
- Les rapports 01, 02, 05, 06, 07 : non lus.
- Les estimations de coût (QR, renumérotation) sont des ordres de grandeur.