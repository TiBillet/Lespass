# Contre-expertise A — migration des monnaies locales vers `fedow_core` : l'argent

Lecture seule : aucun fichier modifié, aucune base touchée, aucun test lancé. Aucun chiffre de prod mesuré.
Préfixes : `F/` = `/home/jonas/TiBillet/dev/Fedow/` (branche `benchmark`), `L/` = `/home/jonas/TiBillet/dev/Lespass/`, `B/` = `/home/jonas/TiBillet/dev/LaBoutik/`.

## Verdict court

- **Ordre des opérations : celui du rapport 07** (gel → MIG → instantané → import), avec un passage à blanc complet AVANT la MIG. Les ordres 05 et 09 laissent l'argent dans deux registres.
- **COR : le rapport 07 a raison, le 06 a tort.** COR est exclue de la formule.
- **Sémantique : option (b)**. L'hypothèse ΣCRE = ΣREF n'est pas garantie par le code.
- **MIG casse Lespass : confirmé, et plus large que décrit** (paiement en ligne FED, remboursement FED déjà exécuté mais affiché en erreur). Nuance : la lecture de carte en caisse est épargnée si l'asset est archivé d'abord.
- **Trois bloquants que personne n'a posés** : pas de paiement QR en V2 (CLAF devient inutilisable), tokens importés sur wallets éphémères bloqués à la liaison de carte, créances entre lieux sans convention ni outil en V2.

---

## 1. Tableau des affirmations

| # | Affirmation | Rapport | Verdict | Preuve |
|---|---|---|---|---|
| 1 | `archive=True` ne bloque pas `card/refund` | 01, 05, 07, 09 | CONFIRMÉ | `F/fedow_core/serializers.py:235-241` (filtre sans `archive`) |
| 2 | `archive` bloque W2W (vente, recharge locale) tout de suite | 05, 07 | CONFIRMÉ | `F/fedow_core/serializers.py:1159` |
| 3 | `archive` bloque la recharge Lespass tout de suite | 05 | CONFIRMÉ | `F/fedow_core/serializers.py:865`, `:906-907` |
| 4 | QRS bloqué avec retard ≤ 120 s | 05 | CONFIRMÉ | `F/fedow_core/serializers.py:1061` ; cache `F/fedow_core/models.py:1073` |
| 5 | FUS permise sur asset archivé, tokens > 0 seulement | 05, 07 | CONFIRMÉ | `F/fedow_core/serializers.py:1192-1194`, `:655` |
| 6 | BNK local ignore l'archivage | 01, 05 | CONFIRMÉ | `F/fedow_core/validators.py:127`, `:142`, `:149` |
| 7 | `archive_asset` ne vide pas le cache | 05 | CONFIRMÉ | `F/fedow_core/views.py:200-209` ; seul `Federation.save()` vide (`models.py:929-932`) |
| 8 | Double remboursement en caisse V2 | 02, 05, 09 | CONFIRMÉ | `L/laboutik/views.py:2324-2345`, `:2378`, `:14966` + `L/fedow_core/services.py:671-684` |
| 9 | Sortie par REFUND par porteur, sans nouveau code d'action | 05 | RÉFUTÉ par la décision MIG. De plus 05 ne vide pas les wallets de lieux : voir N-6 | `F/fedow_core/validators.py:142` |
| 10 | Nouveau `choices` = reconstruction de la table SQLite | 05 | RÉFUTÉ | Django 4.2.30 (`F/poetry.lock:683-684`) ; `sqlite3/schema.py:124-126` sort si `_field_should_be_altered` est faux ; `base/schema.py:1517-1523` retire `non_db_attrs` |
| 11 | Migration `AlterField` sans SQL | 07 | CONFIRMÉ | idem ; précédent : `F/fedow_core/migrations/0024_alter_transaction_action.py` (ajout de COR) |
| 12 | MIG inconnu de Lespass = exception | 07 B-1 | CONFIRMÉ, portée NUANCÉE (voir Q4) | `L/fedow_connect/validators.py:143`, `:170` ; `fedow_api.py:588-595` |
| 13 | LaBoutik V1 non touché par MIG | 07 | CONFIRMÉ | `B/fedow_connect/validators.py:120-132` (pas de `last_transaction`) ; `:257-270` ne valide que ses propres transactions |
| 14 | COR exclue de la formule d'attendu | 01, 07 | CONFIRMÉ | `git show fbe0c47:…/reconcile_tokens.py:9-16, 64, 70, 93-111` ; `F/TECH_DEV/DRIFT/README.md` §9 point 1 |
| 15 | §10.1 « oublie » COR et donne une fausse dérive | 06 | RÉFUTÉ | même preuve : compter COR compte l'écart deux fois |
| 16 | Équation `Σtokens = ΣCRE − ΣRFD − ΣBNK ± ΣCOR` | 06 §6 | RÉFUTÉ | après réconciliation, Σtokens = ΣCRE − ΣRFD − ΣBNK, sans COR |
| 17 | REF→RFL : V2 ne débite pas le lieu, écart le plus gros | 07 | CONFIRMÉ | `L/fedow_core/services.py:843-848` contre `F/fedow_core/models.py:682-704` |
| 18 | L'audit B4 a raté cet écart | 07 | CONFIRMÉ | `L/TECH_DOC/SESSIONS/FEDOW_IMPORT/02-audit-profond.md`, B4 : ne cite que REFUND local et DEPOSIT |
| 19 | « 50 000 € payés à tort » par reprise du BNK | 07 B-2 | NUANCÉ : solde du lieu faux, oui ; paiement, non. Aucun DEPOSIT dans `L/fedow_core/services.py` ; les rapports ne lisent que les tokens des porteurs (`L/laboutik/reports.py:885-896`, `L/comptabilite/rapport.py:2347-2356`) | — |
| 20 | ΣCRE = ΣREF par asset | 07 (hypothèse de l'option a) | NON GARANTI | `F/fedow_core/models.py:551-561` et `serializers.py` docstring de `_ecrire_la_paire` : CRE orphelines avant l'atomicité ; « ex methode » `serializers.py:1277-1280` |
| 21 | `verify_transactions` désynchronisé (B1) | 02, 06, 07 | CONFIRMÉ | `L/fedow_core/management/commands/verify_transactions.py:204`, `:212-228` contre `services.py:843-848`, `:867` |
| 22 | Code de sortie toujours 0 | 06 | CONFIRMÉ | `verify_transactions.py:100-114` : aucun `CommandError` ni `sys.exit` |
| 23 | `--fix-tokens` sans verrou ni atomic | 02, 06, 07 | CONFIRMÉ | `verify_transactions.py:351-357` |
| 24 | HANDOFF : « B1 déjà dans le code porté » | — | RÉFUTÉ pour ce fichier | `L/TECH_DOC/SESSIONS/FEDOW_IMPORT/HANDOFF.md:65` ; un seul commit `e41954a5` |
| 25 | `--tenant` fausse les monnaies fédérées | 06, 07 | CONFIRMÉ | `verify_transactions.py:187-197` |
| 26 | Raison 5 compte les assets archivés | 07 | CONFIRMÉ, correctif INSUFFISANT (voir Q9) | `L/Customers/bascule_vers_v2.py:128-134` |
| 27 | Deux wallets pour un lieu | 01, 02, 07 | CONFIRMÉ | `L/fedow_core/services.py:299-335` (uuid aléatoire) ; `L/fedow_connect/fedow_api.py:770` (miroir à l'uuid legacy) |
| 28 | `get_or_create_wallet` : `IntegrityError` si le wallet existe avec une autre origine | 02 M-d | CONFIRMÉ | `L/fedow_connect/fedow_api.py:623-626` |
| 29 | « Mon compte » : token local masqué par le distant à 0 | 02, 07 | CONFIRMÉ | `L/BaseBillet/views.py:1335-1342` |
| 30 | Récompenses et recharge cadeau créditent le legacy | 02 M-c | CONFIRMÉ ; après archivage elles échouent en silence | `L/BaseBillet/tasks.py:2284-2370` (`except` + `logger.error`) ; `L/BaseBillet/models.py:2473` |
| 31 | Signal `post_save` Fedow sans effet sur MIG | 07 | CONFIRMÉ | `F/fedow_core/signals.py` : FIRST et SUB seulement |
| 32 | Seul signal `fedow_core` Lespass : `post_save` Asset, inactif en schéma public | 02, 07 | CONFIRMÉ | `L/fedow_core/signals.py:55-75` ; `grep @receiver` : aucun autre sur Wallet, Token, Transaction |
| 33 | « Deux instances .coop / .re » | 01, 05, 07 | FAUX (décision du mainteneur) | les mentions « déployer sur .coop ET .re » et le risque 07 B-5 « origine .re » tombent |
| 34 | Mémoire cache partagée Lespass / Fedow | question | RÉFUTÉ | Fedow a son propre `fedow_memcached` (`F/docker-compose.yml:2-5`, `settings.py:160-163`) |
| 35 | `reconcile_tokens` passé en prod | 07 (oui), 06 (pas de trace) | NUANCÉ : une trace écrite existe, pas une preuve en base | `L/…/FEDOW_IMPORT/HANDOFF.md:136` |

---

## 2. Réponses aux questions

### Q1 — Ordre des opérations

**Ce que bloque `archive=True`** (vérifié) :

| Chemin | Bloqué ? | Délai |
|---|---|---|
| W2W : vente, recharge locale | oui | immédiat |
| Recharge Lespass (récompenses, cadeau API) | oui | immédiat |
| QRS | oui | ≤ 120 s |
| Contrôle « asset accepté » du modèle (SALE, QRS) | oui | ≤ 120 s (`models.py:714`, `:740`) |
| FUS | **non** | — |
| RFD (`card/refund`) | **non** | — |
| BNK local | **non** | — |
| `Transaction.save()` en shell ou commande | **non** | — |

**Comparaison des trois ordres :**

- **07 (gel → MIG → instantané → import) : sûr.** L'argent n'est jamais dans deux registres. Tout ce qui passe entre le gel et la MIG (FUS, RFD, BNK) est pris dans l'instantané. Après la MIG, tout est à 0 : FUS, RFD et BNK ne prennent que `value > 0`. Faiblesse : entre MIG et import, l'argent n'est nulle part, et aucune action d'annulation n'existe.
- **05 (gel → instantané → import → sortie) : sûr seulement grâce à la comparaison qui s'arrête au premier écart.** Fenêtre de double existence. La sortie ne vide pas les wallets de lieux.
- **09 (archiver → remettre en banque → copier → mettre à zéro) : insuffisant.** Pas de coupure de LaBoutik, pas de preuve du gel, copie avant zéro sans comparaison.

**Procédure recommandée pour une monnaie propre** (ordre 07, passage à blanc ajouté) :

0. **Prérequis de code, déployés et prouvés avant toute nuit.**
   - Lespass connaît `MIG` (`L/fedow_connect/validators.py:128-142`).
   - `fedow_core` connaît `COR` et `MIG`.
   - `verify_transactions` corrigé, avec la branche `migrated`.
   - `get_or_create_wallet` corrigé (N-4).
   - Rattachement des wallets éphémères (N-2).
   - Chemin de bascule dédié (Q9).
   - Contrôle : une MIG sur le Fedow de dev, puis « Mon compte », remboursement FED et paiement QR répondent.
1. **Inventaire en lecture sur une copie SQLite.** Assets du lieu, fédérations, tokens par type de wallet (usager, éphémère, orphelin, lieu, primaire).
   - Contrôle : pour chaque token, `attendu` (formule Q2) = `token.value`. Tout écart est arbitré avant de continuer.
2. **Isoler** la monnaie si elle est partagée (procédure plus bas). Solder les wallets des lieux partenaires.
3. **Geler.**
   - Arrêter LaBoutik V1 du lieu.
   - Mettre `expiry_date` sur sa clé (réversible).
   - Archiver l'asset.
   - Vider le cache APRÈS l'archivage, ou attendre plus de 120 s.
   - Contrôle : un `POST transaction/` sur l'asset est refusé ; l'asset est absent de `federated_with()` recalculé.
4. **Attendre 3 min, puis instantané S0.** Noter le nombre de lignes de l'asset, `max(datetime)`, Σ tokens par type de wallet.
   - Contrôle : `max(datetime)` antérieur à l'archivage + 2 min.
5. **Passage à blanc de l'import sur S0**, dans une transaction PostgreSQL annulée ou sur une pile de répétition.
   - Barrière : solde rejoué (règles V1) = `token.value` de S0, wallet par wallet. Σ égales. 0 anomalie. Sinon STOP : rien n'a encore été écrit, le retour arrière est simple (désarchiver, rendre la clé).
6. **MIG** dans l'ancien Fedow, une transaction à la fois : usagers, éphémères, orphelins, lieux, primaire.
   - Relancer jusqu'à ce qu'aucun token de l'asset ne soit > 0 (une FUS peut déplacer un solde pendant la boucle).
   - Contrôle : Σ MIG = Σ tokens de S0 moins les RFD et BNK survenus depuis S0, listés un par un.
7. **Instantané S1.**
   - Contrôle : S1 − S0 sur l'asset = les MIG, plus les FUS, RFD, BNK listés. Rien d'autre.
8. **Import réel depuis S1**, une transaction PostgreSQL par asset, idempotent par `Transaction.uuid`.
   - Barrière : solde rejoué hors MIG = montant de la MIG du wallet. Σ V2 = Σ MIG. `verify_transactions` corrigé à 0.
9. **Bascule du lieu**, première vente de test, vidage de test.
   - Contrôle : `card/refund` sur une carte migrée ne rend que du FED.
10. **Surveillance.** Toute transaction sur l'asset archivé après la MIG est une alerte. Ne jamais désarchiver.

**Isoler une monnaie partagée hors CLAF** (décision 2) :

1. Retirer **l'asset** de `Federation.assets` (`federations --remove_asset`, `F/fedow_core/management/commands/federations.py`), pas les lieux. Une fédération peut porter d'autres choses.
2. **Piège du cache.** La commande appelle `cache.clear()` à l'import du module et au début de `handle`, donc AVANT le retrait M2M. Une requête entre les deux remet l'ancienne liste en cache pour 120 s. L'admin fait pareil (`Federation.save()` avant l'écriture du M2M). Il faut vider le cache APRÈS, ou attendre plus de 120 s.
   - Contrôle : pour chaque ex-partenaire, l'asset est absent de `federated_with()` recalculé.
3. **Miroir Lespass, à la main.** Retirer les partenaires de `AssetFedowPublic.federated_with` et vider `pending_invitations`. Aucune route ne le fait : l'API n'a que l'ajout (`L/Administration/admin_tenant.py:7777-7785`). Sinon :
   - les raisons 3 et 4 retiennent les partenaires à vie (`bascule_vers_v2.py:101-120`) ;
   - le solde QR des partenaires compte encore cette monnaie (`L/fedow_connect/fedow_api.py:519-528`), et Fedow refuse le paiement ;
   - une invitation en attente pourrait être acceptée et refédérer la monnaie.
4. **Jetons des wallets des lieux partenaires** : ce sont des créances sur l'origine. Les solder par BNK local après le vrai virement. Le BNK ne dépend pas de la fédération (`F/fedow_core/validators.py:142`).
   - À faire APRÈS l'attente de 120 s : une vente tardive recrée une créance.
   - Contrôle : Σ tokens de l'asset sur les wallets de lieux autres que l'origine = 0.
5. **Jetons des usagers** : rien à solder. Ils restent dépensables et remboursables chez l'origine, et migrent avec elle. Les partenaires ne les acceptent plus : à annoncer.

**Nuit CLAF** (décision 1 : ~36 lieux, QR seulement) :

- **Bloquant préalable : N-1.** Sans paiement QR en V2, CLAF est inutilisable le lendemain.
- **Bloquant préalable : N-3.** CLAF repose sur les créances par lieu. Il faut la convention et l'outil en V2.
- Écrivains à geler :
  - QRS depuis chaque lieu ;
  - recharge Lespass par l'origine ;
  - FUS ;
  - BNK depuis l'admin de chaque lieu.
  Pas de LaBoutik à couper. L'archivage suffit, avec le cache vidé après.
- Étapes : celles ci-dessus, pour chaque asset de la fédération CLAF, **un asset après l'autre** (MIG séquentielles, sinon nouveaux forks).
- Wallets des 36 lieux : chaque wallet de Place est mappé vers le wallet V2 de son tenant (Q7). Contrôle : 36 correspondances `FedowConfig.fedow_place_uuid` ↔ tenant, 0 manquante, avant S0.
- Créer en V2 `Federation` (36 tenants, assets) ET `Asset.federated_with` : la cascade lit la première (`L/fedow_core/services.py:105-123`), `verify_transactions` lit le second (`:300-306`).
- Basculer les 36 lieux la même nuit. Un lieu oublié ne voit plus CLAF.
- Contrôles de fin : Σ V2 par type de wallet = Σ MIG ; 36 tokens de lieu égaux à leurs MIG ; un paiement QR de test dans deux lieux.

### Q2 — COR

Le rapport 07 a raison. `reconcile_tokens` calcule l'attendu sans COR, puis écrit une COR de l'écart : après son passage, `token.value` = attendu hors COR.

```
attendu(w,a) = Σ amount [receiver=w, action ∈ {SAL,QRS,REF,FUS,CRE,SUB}]
             − Σ amount [sender=w,   action ∈ {SAL,QRS,REF,FUS,RFD,BNK}]
             + [a=FED et w lieu et w≠primaire] · Σ amount [receiver=w, RFD]
```

- Exclus : FST, TRF, VID, BDG, COR. Après la migration : MIG s'ajoute aux débits.
- Deux exceptions à connaître :
  - un wallet passé en `--exclure` garde son écart (FED seulement, d'après le DRIFT) ;
  - pour un écart positif sur le primaire, la commande débite au lieu de créditer (`reconcile_tokens.py:94-96` + `F/fedow_core/models.py:808-811`). FED seulement.
- Une dérive née après le 11/06 reste possible : hors REFILL, le solde est écrit avant l'INSERT. D'où le contrôle de l'étape 1.

### Q3 — Sémantique de l'import

- **Écart REF→RFL : confirmé.** Avec CRE gardé et REF→RFL aux règles V2, le wallet du lieu vaut son solde V1 + Σ de ses recharges.
- **ΣCRE = ΣREF : non garanti.** Le code documente lui-même des CRE sans REF avant l'atomicité de la paire. Le résidu reste dans le token du lieu.
- **Option (b) recommandée.** Elle est exacte par construction : la barrière « rejoué = `token.value` » utilise la formule que le DRIFT a validée. L'option (a) est fausse du résidu ΣCRE − ΣREF dès qu'il est non nul.
- Coût de (b) : une branche `migrated` dans `verify_transactions`. Les seuls autres lecteurs de `Transaction` sont `seo/observatoire.py:532`, `:662` et `BankTransferService` (FED, `services.py:1037-1050`).
- Le sens du token du lieu est le même dans les deux moteurs : encaissé non remis en banque (V1 : CRE et REF s'annulent ; V2 : RFL ne débite pas).

### Q4 — MIG casse Lespass

Chemin : l'ancien Fedow envoie `last_transaction` pour chaque token (`F/fedow_core/serializers.py:555-557`, `models.py:424-431`). Lespass le valide par `ChoiceField` et lève une exception.

| Chemin | Effet d'une MIG inconnue | Preuve |
|---|---|---|
| « Mon compte » | pas d'erreur 500 : l'exception est avalée, **tous** les tokens disparaissent de la page, FED compris | `L/BaseBillet/views.py:1431-1436` |
| Paiement en ligne avec le wallet (QR, FED) | exception pour chaque porteur de l'asset migré, dans **tous** les lieux | `L/fedow_connect/fedow_api.py:513-535` |
| Remboursement FED en ligne | **Fedow exécute (202), Lespass rend 500** : remboursé mais affiché en échec | `fedow_api.py:597-611` |
| Mes cartes, historique | exception | `fedow_api.py:806-813`, `:1303-1310` |
| Lecture de carte en caisse | **épargnée** si l'asset est archivé et le cache expiré : avec une clé de lieu, les tokens sont filtrés sur les assets acceptés | `F/fedow_core/serializers.py:159-166`, `models.py:1059`, `:1066` |

LaBoutik V1 : non touché (ligne 13 du tableau).

### Q5 — Migration Django

Le rapport 07 a raison : `AlterField` sur `choices` ne produit aucun SQL en Django 4.2.30, donc aucune reconstruction de table. Même chose côté PostgreSQL.

### Q6 — Double remboursement

Confirmé. La caisse V2 envoie toujours la carte à `card/refund`, qui rend les TLF/TNF du lieu sans regarder l'archivage, puis `rembourser_en_especes` rend les tokens locaux, et les deux totaux s'additionnent.

La MIG le ferme, à trois conditions :
- elle couvre tous les wallets (éphémères et orphelins compris) ;
- l'asset reste archivé : aucune voie ne recrédite un asset archivé (W2W et recharge Lespass refusés) ;
- personne ne le désarchive (possible seulement par l'admin ou le shell Fedow).

Défense en plus, à arbitrer : `card/refund` ignore les assets archivés.

### Q7 — Wallets des lieux

- **Mapping.** Le wallet de la Place existe déjà en local avec l'uuid legacy (`fedow_api.py:770`, `validators.py:78-83`), sans nom. `get_or_create_wallet_tenant` cherche `origin=tenant` et `name="Lieu {schema}"`.
  - Si aucun wallet « Lieu {schema} » n'existe : **nommer le miroir** « Lieu {schema} ». Un seul wallet, même uuid dans les deux moteurs, aucune réécriture de sender ou receiver.
  - S'il existe déjà : réécrire le wallet legacy vers celui-ci à l'import, uuid legacy gardé en `metadata`. Ne jamais laisser deux wallets nommés pareil : `get()` lève `MultipleObjectsReturned` (voulu).
  - `Asset.wallet_origin` = ce wallet.
  - Contrôle avant import : un seul wallet par lieu concerné.
- **Créances entre lieux.** En V1, la vente crédite le wallet du lieu qui encaisse. En V2 :
  - la caisse crédite `asset.wallet_origin` (`L/laboutik/views.py:11869`) ;
  - la tireuse crédite le wallet du lieu (`L/controlvanne/billing.py:538-547`) ;
  - aucun service DEPOSIT n'existe dans `L/fedow_core/services.py`.
- **DEPOSIT avant migration ?**
  - Monnaie isolée (décision 2) : **oui**, solder les partenaires par BNK avant le gel. C'est simple et l'outil existe.
  - CLAF : les créances sont le cœur du système. Les importer telles quelles (option b), mais seulement une fois N-3 traité. Les solder toutes avant la nuit est l'alternative, si les virements sont réellement faits.
  - Token du lieu d'origine sur sa propre monnaie : l'importer tel quel, pas de DEPOSIT.
- **La MIG doit vider aussi les wallets de lieux** (N-6).

### Q8 — `verify_transactions`

Confirmé sur les trois points (lignes 21 à 25 du tableau). Le HANDOFF est faux pour ce fichier. `--fix-tokens` ne doit pas exister tant que B1 n'est pas corrigé.

### Q9 — Raison 5

Confirmé : `AssetFedowPublic.objects.filter(origin=lieu)` sans filtre d'archivage. Mais le correctif du rapport 07 ne suffit pas. Un lieu migré est aussi retenu par :
- la raison 2, LaBoutik V1 (`:87-88`) ;
- la raison 6, les cartes du lieu (`:138-140`) : tout lieu qui a une monnaie a des cartes ;
- la raison 7, les recharges Stripe passées (`:148-164`) ;
- les raisons 3 et 4 pour les ex-partenaires, tant que le miroir Lespass n'est pas nettoyé.

Il faut un chemin de bascule dédié à la migration, pas une retouche de la raison 5.

---

## 3. Risques nouveaux (Q10)

### Bloquants

- **N-1 — Aucun paiement QR en V2.** `to_place_from_qrcode` ne va que vers l'ancien Fedow (`L/BaseBillet/views.py:2958`, `:3259`). Aucun code n'écrit une `QRS` dans `fedow_core`.
  - Scénario : nuit CLAF réussie, 36 lieux en V2. Le lendemain, personne ne peut payer en CLAF : le QR est leur seul moyen. Argent gelé, pas perdu.
  - Vaut aussi pour toute TLF migrée payée en ligne.
- **N-2 — Tokens importés sur un wallet éphémère, bloqués à la liaison de carte.**
  - La fusion locale n'agit que si `carte.wallet_ephemere` est posé (`L/fedow_core/services.py:432-441`).
  - Le rapatriement ne le pose pas (`L/QrcodeCashless/services.py:206-216`).
  - Le rattachement paresseux ne joue que si Fedow dit encore « éphémère » (`L/laboutik/views.py:1692-1695`).
  - Scénario : carte anonyme de festival, 10 € de TLF migrés sur le wallet E. Le porteur lie sa carte depuis « Mon compte ». L'ancien Fedow fusionne (le FED seul, la TLF est à 0) et détache E. En V2 la carte pointe désormais le wallet de la personne, les 10 € restent sur E. Solde 0 en caisse. Dette réelle, argent inatteignable.
  - Parade : l'import pose `wallet_ephemere` sur les cartes locales, le rapatriement le pose d'après la fiche, et un outil rattrape les wallets E déjà détachés.
- **N-3 — Créances entre lieux sans convention ni outil en V2** (Q7).
  - Scénario CLAF : après la nuit, une vente chez le lieu B crédite le wallet de l'origine. B n'a plus de solde qui dise ce qu'on lui doit, et aucun DEPOSIT ne permet de solder. La caisse et la tireuse ne créditent pas le même wallet.

### Majeurs

- **N-4 — `IntegrityError` à la première connexion** (02 M-d confirmé). L'import crée les wallets des porteurs. Un porteur sans `user.wallet` local se connecte depuis un autre lieu : `get_or_create(uuid, origin=lieu courant)` tente une clé primaire en double. Compte bloqué. Correctif : `defaults={"origin": …}`.
- **N-5 — Remboursement FED exécuté mais affiché en erreur** si une MIG précède le déploiement Lespass (Q4). Réclamations, écriture comptable locale manquante.
- **N-6 — Wallets de lieux non vidés.** Si la mise à zéro oublie les lieux (conception du rapport 05), la créance existe dans les deux registres. Un BNK legacy reste possible sur un asset archivé : créance soldée deux fois.
- **N-7 — Récompenses muettes.** Après archivage, les récompenses d'adhésion et de scan de billet échouent sans bruit. `Price.fedow_reward_asset` et `Initiative.asset` (`L/crowds/models.py:110`) pointent toujours `AssetFedowPublic`. Il faut les brancher sur V2, ou les éteindre en le disant.
- **N-8 — Cache et isolation.** La commande `federations` vide le cache avant le changement. Une vente chez un partenaire reste possible 120 s et recrée une créance après le solde.

### Mineurs

- **N-9 — Fuseau.** L'ancien Fedow est en `TIME_ZONE='UTC'`, `USE_TZ=True` (`F/fedowallet_django/settings.py:196-200`). SQLite stocke des dates naïves en UTC. L'import doit poser UTC, pas l'heure de Paris ni de La Réunion.
- **N-10 — Uuid SQLite sans tirets** : à convertir avant toute jointure.
- **N-11 — `Token.value` signé en V2.** Un rejeu négatif passerait sans erreur de base. La barrière doit refuser tout solde rejoué < 0.
- **N-12 — « Vider et délier » chez un autre lieu legacy.** La carte est détachée dans l'ancien Fedow, pas en local : le porteur suivant hérite de la TLF migrée restée sur le wallet local. Déplacement entre personnes, pas de création.
- **N-13 — `Wallet.origin` est en `CASCADE`** (`L/AuthBillet/models.py:108`). Sans effet tant que les tokens protègent, à garder en tête pour le choix d'origine des wallets importés.

L'uuid V2 = uuid legacy garde intacts `MappingMonnaie.asset_uuid` et les ventes passées (`L/laboutik/plan_comptable.py:398-409`, `:1146-1150`) : c'est un bon choix.

---

## 4. Non vérifié

- Aucun chiffre de prod : nombre de COR, TRF, VID sur les assets locaux, résidu ΣCRE − ΣREF, dérive depuis le 11/06, nombre de tokens sur wallets orphelins ou de lieux.
- Le passage réel de `reconcile_tokens --apply` en prod (trace écrite seulement).
- Que la prod Fedow tourne bien le code de `benchmark`.
- Rapports 03, 04, 08 non lus ; 09 parcouru pour l'ordre des étapes seulement.
- La cascade V2 avec deux TLF actives (02 M-e) et l'exclusion des TNF partagées (décision 3) : non relues.
- La composition exacte de la fédération CLAF (nombre d'assets, présence de TNF).
- La création de `Paiement_stripe` et les webhooks : non relus, sans objet attendu pour le local.
- Le comportement de DRF sur le queryset `archive=False` relu à chaque requête : admis, non testé.
- Les numéros de ligne de `L/fedow_connect/validators.py` (128-143, 170) viennent du rapport 07 ; le contenu a été relu, pas le numéro exact.