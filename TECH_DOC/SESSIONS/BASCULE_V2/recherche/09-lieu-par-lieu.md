# Exploration 9 : migrer lieu par lieu et garder les monnaies partagées sur l'ancien Fedow, comme le FED

## Verdict

**C'est faisable, sous cinq conditions.** Le mécanisme existe déjà. L'ancien Fedow sait déjà présenter et débiter les monnaies partagées d'un lieu V2. Le code Lespass est écrit pour plusieurs transactions, mais il ne retient que le FED (un filtre de quelques lignes). Ce qui manque n'est pas le débit lui-même, mais cinq points :

1. Un **lieu ex-V1 est rejeté par l'ancien Fedow** tant que sa place garde la clé RSA de LaBoutik.
2. **Les cartes d'un lieu resté legacy sont refusées au scan** (décision D1).
3. **Débiter plusieurs monnaies demande plusieurs POST, sans tout-ou-rien.**
4. **Le lieu d'origine d'une monnaie partagée** ne sait, en V2, ni recharger ni remettre en banque cette monnaie.
5. **La nuit où la monnaie partagée migre**, l'ancien Fedow rembourse encore les jetons archivés.

Les points 1 et 5 se posent aussi dans « groupe entier la même nuit ».

---

## Q1. Lecture du solde d'une TLF/TNF partagée legacy

**Vérifié dans le code :**
- `GET card/<tag>/` passe par `HasKeyAndPlaceSignature` (`Fedow/fedow_core/views.py:416-423`). La permission pose `request.place` (`permissions.py:253-256`).
- Ensuite, `WalletSerializer.get_tokens` ne rend que les jetons des monnaies acceptées par le lieu demandeur, `place.accepted_assets()` (`serializers.py:154-165`).
- `accepted_assets()` regroupe (`models.py:1053-1075`) :
  - les monnaies non archivées de toutes les `Federation` où la place figure ;
  - le FED ;
  - les monnaies créées par le lieu.
- **Conséquence :** si le lieu V2 reste dans la fédération legacy, sa fiche contient déjà les TLF/TNF partagées, carte liée ou anonyme.
- `retrieve_by_signature` (`HasWalletSignature`, `views.py:901-907`) ne pose pas de lieu. Il rend tous les jetons sans filtre (`serializers.py:167-169`). Il ne faut donc pas l'utiliser ; la route `card/<tag>/` est la bonne.
- Lespass jette tout sauf le FED dans `_jeton_fed_de_la_fiche` (`laboutik/views.py:1738-1759`). Le docstring donne la raison : la bascule interdit à un lieu V2 toute monnaie legacy propre ou acceptée (`Customers/bascule_vers_v2.py:99-134`, raisons 3 et 5).
- `lire_depensable_fed_frais` (`views.py:1768-1815`) rend un seul entier.
- La borne additionne déjà TLF et FED de la fiche, pour l'affichage seulement (`kiosk/carte.py:35-57`).
- La tireuse passe par `lire_depensable_fed_frais` (`controlvanne/billing.py:298`).

**À faire :** généraliser `_jeton_fed_de_la_fiche` en une liste ordonnée des jetons dépensables (TLF partagées, puis FED). Il faut aussi adapter le format de retour pour 7 appelants (`views.py:1894, 2141, 11542, 13035, 13591, 13657` ; `billing.py:298`).

## Q2. Débit d'une seule monnaie locale partagée

**Vérifié dans le code :**
- `POST transaction/` (`TransactionAPI.create`, `views.py:1738-1748`) est exactement la route de `_debiter_legacy` / `to_place` (`fedow_api.py:1356-1429`). Elle prend un champ `asset` libre : on peut y passer l'uuid d'une TLF partagée au lieu du FED.
- C'est déjà ainsi que LaBoutik V1 procède : un `to_place` par monnaie (`LaBoutik/webview/views.py:950-985`).
- Contrôles de l'ancien Fedow pour une vente (SALE) :
  - carte primaire du lieu (`serializers.py:1288-1292`) ;
  - carte client présente ;
  - `self.asset in self.place.accepted_assets()`, sinon « Asset not accepted » (`serializers.py:1299-1300` ; aussi `models.py:705-724`) ;
  - solde suffisant (`serializers.py:1363-1368`) ;
  - monnaie non archivée (queryset, `serializers.py:1159`).
- Permission :
  - l'extension S6 ne dispense de signature que si `place.lespass_domain and not place.cashless_rsa_pub_key` (`permissions.py:268`) ;
  - le handshake LaBoutik écrit `cashless_rsa_pub_key` sur **la même Place** (`views.py:1017-1022`) ;
  - Lespass n'envoie jamais de signature de lieu (`fedow_api.py:120-160`, signature personne seulement).
  - **Conséquence, bloquante :** un lieu ex-V1 qui bascule voit tous ses appels refusés (fiche, vente, `card/refund`). La lecture se dégrade alors en silence à 0 (`views.py:1806-1810`).
  - Le champ est `editable=False` (`models.py:1028`). Il faut une commande côté ancien Fedow pour le vider. Elle est nécessaire **dans les deux scénarios**.
- `qrcodescanpay` (`to_place_from_qrcode`) :
  - c'est la cascade EURO côté serveur, atomique (`serializers.py:1031-1152`) ;
  - mais il exige la signature d'une personne (`views.py:1806-1811`), donc ne sert pas aux cartes anonymes ;
  - il exclut les TNF (`accepted_assets_fiat`, `models.py:1093-1099`) ;
  - l'ordre de ses monnaies est celui d'un `set` Python, donc non maîtrisé.
  - À écarter.
- Fédération : la bascule ne fait aucun appel réseau (`bascule_vers_v2.py:39-40`). Le client Lespass n'a pas de route de retrait de fédération (`fedow_api.py:1224-1248`, `create_fed` seul). Le lieu V2 reste donc membre de `Federation.places` et accepteur de la monnaie. Vérifié pour le code ; l'état de la prod n'est pas vérifié.

## Q3. Les autres opérations

| Opération | Lieu V2 non-origine | Lieu V2 origine de la monnaie partagée |
|---|---|---|
| Lecture et débit (vente) | **Oui**, via `to_place`, une monnaie par POST | Oui |
| Recharge | **Non**, et c'est normal : seule l'origine recharge (`models.py:690-701`, `asset.wallet_origin == sender`) | **Possible côté Fedow** (`POST transaction/` REFILL, avec carte primaire et carte client, `serializers.py:1267-1286`). **Aucun client Lespass** (seul `refill_from_lespass_to_user_wallet`, signé par la personne, `fedow_api.py:1460`) : code neuf |
| Vidage (`card/refund`) | Rembourse seulement les monnaies **dont il est l'origine** + le FED (`serializers.py:235-239`). Même comportement qu'en V1 | **Déjà géré** : `_vider_la_carte_sur_l_ancien_fedow` traduit TLF, TNF et FED en règlements (`views.py:2299-2420`, `2529-2540`) |
| Consigne | Crédite une TLF `fedow_core` (`views.py:3343-3390`, `Product.asset`), jamais legacy. Acceptable | Créditer la TLF partagée legacy = une recharge legacy : code neuf |
| Fusion (carte anonyme liée à une personne) | **Oui** : `linkwallet_*` (`HasWalletSignature`) prend `card.origin.place` (`serializers.py:650-652`). La FUSION accepte les monnaies archivées (`serializers.py:1180-1191`) | Pareil |
| Remise en banque inter-lieux | Faite par l'origine (ou par le lieu dont le portefeuille est vidé) via `local_asset_bank_deposit` (`validators.py:142`) | **Pas d'accès dans le menu** : un lieu V2 ne voit pas l'admin des actifs legacy (`Administration/admin/dashboard.py:663-690`). La route existe (`admin_tenant.py:7795-7830`) |

**Si l'origine bascule en premier :**
- ses recharges, sa consigne et sa remise en banque de la monnaie partagée cassent ;
- pire, sa caisse V2 rechargerait une TLF `fedow_core` que les autres lieux n'acceptent pas.

**Recommandation : l'origine d'une monnaie partagée bascule en dernier dans son groupe.** Cette règle est à ajouter au verrou. Sinon, il faut coder la recharge legacy et ouvrir l'accès admin aux actifs legacy (~250 lignes).

## Q4. Ordre de la cascade

**Vérifié :**
- `ORDRE_CASCADE_FIDUCIAIRE = [TNF, TLF, FED]` (`views.py:6630`).
- **Une seule monnaie par catégorie** est prise : `.first()` (`views.py:6678-6683`), sur un queryset trié par nom (`fedow_core/services.py:115-123`).
- Le cran legacy vient ensuite sur le reste (`views.py:11541-11555`).
- `_repartir_legacy_sur_articles` (`views.py:1933-1994`), les règlements (`11896-11908`, `14128-14145`) et la tireuse (`billing.py:612-614`) bouclent déjà sur **une liste** de transactions.

**Ordre proposé :** TNF V2 → TLF V2 propre → TLF legacy partagées (plusieurs possibles, triées par nom) → FED.
- Raison : la monnaie propre est déjà encaissée ; la partagée crée une créance sur l'origine ; le FED coûte des frais Stripe.
- **Je recommande d'exclure les TNF partagées legacy** (un cadeau offert par un autre lieu dont personne ne porte le coût). C'est une supposition à valider. La borne fait déjà ce choix (`kiosk/carte.py:35-38`).
- La limite « une seule monnaie par catégorie » de `fedow_core` reste vraie, mais ne concerne pas le segment legacy.

## Q5. Cartes

**Vérifié :**
- `_trouver_le_lieu_d_origine` refuse une carte dont le lieu d'origine est legacy ou introuvable (`QrcodeCashless/services.py:411-462`).
- En V2, une carte sans copie locale ne peut ni être lue ni payer, même en FED.
- La raison : ne pas déclencher la raison 6 (`CHANTIER-02-rapatriement-cartes-fedow.md:211-214`).

**Conséquence :** dans un réseau partagé où les cartes circulent (festival CLAF), c'est **bloquant pour l'hypothèse**.

**À changer :**
- accepter une origine legacy, en créant la copie locale sous le `Detail` du lieu B ;
- et réécrire la raison 6. De toute façon, elle doit changer pour que des lieux V1 (qui ont des cartes) basculent.

Autre point : `CarteCashless.detail` peut être vide (`QrcodeCashless/models.py:70`), mais je n'ai pas vérifié tout le code qui lit `detail.origine`. L'info « un seul Lespass multi-tenant » confirme que la résolution `lespass_domain` → `Domain` (`services.py:439-445`) couvre tous les lieux.

## Q6. Cartes anonymes

**Ce n'est pas bloquant.** La limite « cartes liées seulement » de la spec 11 et de la ROADMAP §8 est caduque depuis le 2026-10-14 (spec 11, l.205-244) :
- la lecture part de la carte (`views.py:1774-1782`) ;
- le débit se fait avec la carte client et la carte primaire, sans signature de personne (`views.py:2239-2244`, `fedow_api.py:1373-1380`) ;
- la fiche de l'ancien Fedow est filtrée par lieu, quel que soit le portefeuille.

Le seul vrai blocage pour une carte anonyme de festival, c'est D1 (Q5).

## Q7. Comptabilité

**Vérifié :**
- Un débit legacy écrit un `Reglement` par transaction distante : `moyen`, `asset` = uuid legacy, `reference_externe` = uuid de la transaction Fedow (`views.py:11896-11908`).
- Le moyen serait `LOCAL_EURO` pour une TLF (`MAPPING_ASSET_CATEGORY_PAYMENT_METHOD`, `views.py:6639-6645`).
- `compte_pour_reglement` :
  - cherche d'abord un `MappingMonnaie` sur l'uuid (`plan_comptable.py:455-458`) ;
  - sinon, pour une monnaie d'un autre lieu, lève `CompteComptableManquant` (`plan_comptable.py:466-471`).
  - **Conséquence : l'export FEC échoue** (`comptabilite/ventilation.py:181`) tant qu'il n'existe pas un `MappingMonnaie` par monnaie partagée dans chaque lieu V2 (par exemple un compte de liaison 467). `MappingMonnaie` accepte un uuid legacy (`laboutik/models.py:2494-2510`).
- Côté legacy, la vente SALE crédite le portefeuille de la place V2 (`models.py:717-719`). L'origine voit ce solde dans « total par lieu » et le solde par `local_asset_bank_deposit` (une transaction DEPOSIT, `views.py:441-476`), depuis son admin legacy. Rien ne change tant que l'origine est legacy.
- **Supposé :** `fedow_core` n'a pas d'équivalent pour la remise en banque inter-lieux (action DEPOSIT dans `fedow_core/models.py:445`, aucun service trouvé dans `services.py`). Après la migration, ce règlement inter-lieux n'a plus d'outil.

## Q8. Coût en complexité (complété selon la précision du mainteneur)

### Socle commun aux deux scénarios (non compté dans l'écart)

Ces travaux sont nécessaires quel que soit le scénario :
- l'outil de migration d'une monnaie : copie des jetons, solde des portefeuilles des lieux, archivage, mise à zéro des jetons legacy ;
- la commande Fedow qui vide `cashless_rsa_pub_key` ;
- le correctif de `card/refund` sur les monnaies archivées ;
- l'import des cartes V1 ;
- la réécriture des raisons 2, 3, 5 et 6 du verrou.

### (a) Fichiers à modifier ou créer, avec estimation en lignes

**Côté Lespass**

| # | Fichier / fonction | Changement | Lignes |
|---|---|---|---|
| L1 | `laboutik/views.py` `_jeton_fed_de_la_fiche` | devient une liste ordonnée de jetons dépensables (TLF partagées puis FED, TNF exclues) | 40 |
| L2 | `lire_depensable_fed_frais` + 7 appelants (views ×6, `billing.py:298`) | rend le total et le détail par monnaie | 60–80 |
| L3 | `_debiter_legacy` (`views.py:2232`) | un POST par monnaie dans l'ordre, ou un seul POST vers une route atomique (F2) | 40 (avec F2) / 120 (sans) |
| L4 | 5 endroits qui débitent (`views.py:11655, 13071, 13675, 13850`, `billing.py:597`) | gérer le débit partiel : règlements pour ce qui est passé, complément pour le reste, incident | 20 (avec F2) / 150 (sans) |
| L5 | écrans identification / complément / succès (libellé « TiBillet » à `views.py:11590`, templates) | une ligne par monnaie partagée, avec son nom | 60 |
| L6 | `QrcodeCashless/services.py` `_trouver_le_lieu_d_origine` | accepter une origine legacy (D1) | 30 |
| L7 | `Customers/bascule_vers_v2.py` | raison 3 : acceptée si la monnaie partagée passe par le segment ; nouvelle raison « origine d'une monnaie partagée dont des lieux sont encore legacy » | 50 |
| L8 | plan comptable | chargeur de `MappingMonnaie` pour les monnaies partagées legacy acceptées | 40 |
| L9 (si l'origine peut basculer avant son groupe) | `fedow_api.py` recharge REFILL avec carte primaire, branche recharge/consigne de la caisse, accès admin aux actifs legacy (`dashboard.py:663`) | | 200–250 |

**Côté ancien Fedow**

| # | Changement | Lignes |
|---|---|---|
| F2 (recommandé) | route `transaction/to_place_multi` : `HasKeyAndPlaceSignature`, carte primaire et carte client, liste de (monnaie, montant), en `@atomic` comme `TransactionQrCodeSerializer` | 100–150 |
| F1, F3 | socle commun (pas d'écart) | — |

**Total de l'écart :**
- ~350–450 lignes Lespass + ~120 Fedow avec F2 ;
- ~600 lignes Lespass sans F2 ;
- +250 lignes si on n'impose pas « l'origine bascule en dernier ».

### (b) Tests

**pytest Lespass, à étendre :**
- `test_fedow_solde_depensable.py` : fiche FED + TLF partagée + TNF, filtre et ordre ;
- `test_c2_legacy_repartition.py` : déjà prêt pour une liste ; ajouter TLF + FED → deux moyens distincts ;
- `test_paiement_complementaire.py`, `test_identification_solde_reseau.py`, `test_ecran_succes_solde_total.py` ;
- `test_tireuse_ancien_fedow.py` (19 occurrences à revoir) ;
- `test_caisse_vider_carte_deux_fedow.py` : la TLF partagée d'un autre lieu n'est pas reprise, celle dont on est l'origine l'est ;
- `test_rapatriement_carte_fedow.py` : cas 13 et 16 à inverser ;
- `test_bascule_vers_v2.py`, `test_verrou_moteur_legacy.py`, tests du plan comptable / FEC.

**pytest Lespass, à écrire :**
- débit partiel (2ᵉ monnaie refusée) ;
- conservation de la masse lors de la migration d'une monnaie partagée.

**Intégration avec le vrai Fedow en docker** (infra de la spec 14, `festival` = profil CLAF) :
- un lieu V2 membre de la fédération legacy débite la TLF de `festival` ;
- un lieu ex-V1 dont la clé a été vidée passe la permission ;
- `card/refund` ne reprend plus une monnaie archivée ;
- la route F2.

**Tests côté ancien Fedow :** F2 (tout-ou-rien, contrôles), F3.

**E2E :**
- caisse V2 avec une carte anonyme de festival portant TLF CLAF + FED ;
- tireuse ;
- borne (affichage).

Volume : ~1 500–2 500 lignes de tests.

### (c) États intermédiaires

Les combinaisons théoriques sont nombreuses : monnaie (legacy / en migration / migrée) × origine (legacy / V2) × carte (copie locale ou non, liée ou anonyme) × clé RSA (vidée ou non) × Fedow (joignable ou non), soit ~96. Les états métier distincts sont 9 :

1. Lieu V2, monnaie partagée legacy, carte d'origine V2 liée. Sans danger.
2. Même chose, carte anonyme. Sans danger.
3. Lieu V2, carte d'un lieu legacy sans copie locale. **Bloque la vente** tant que D1 n'est pas changé. Pas de perte d'argent.
4. Lieu ex-V1 dont la clé RSA n'est pas vidée. Le segment se dégrade en silence à 0. Pas de perte, mais ventes en complément et soldes affichés faux.
5. **DANGEREUX — débit multi-monnaies sans F2.** Le POST 1 (TLF) passe, le POST 2 (FED) est refusé : le solde a baissé entre-temps, par exemple parce qu'un LaBoutik V1 d'un lieu legacy du groupe a débité. L'argent est pris sans vente. Il ne se rembourse pas : la reprise ne vise que les monnaies du lieu d'origine (`serializers.py:235-239`).
6. **DANGEREUX — origine V2 et monnaie partagée encore legacy.** La recharge part dans une TLF `fedow_core` que les autres n'acceptent pas. Sans accès à la remise en banque, la créance inter-lieux reste non soldée.
7. **DANGEREUX — nuit de migration.** Si la copie `fedow_core` est écrite avant l'archivage legacy, le jeton est dépensable deux fois : cascade locale + segment legacy.
8. **DANGEREUX — après migration, jetons legacy non mis à zéro.** `card/refund` ne filtre pas l'archivage (`serializers.py:235-239`). Un « vider la carte » chez l'origine rend en espèces le jeton legacy ET la copie locale : **double remboursement**. Le même risque existe dans les deux scénarios et pour toute monnaie propre migrée.
9. Après migration, la remise en banque des jetons détenus par les lieux n'a pas d'outil dans `fedow_core` (supposé) : risque de perdre le suivi de la créance.

**Procédure sûre pour la migration d'une monnaie, dans cet ordre :**
1. Archiver la monnaie sur l'ancien Fedow. Cela coupe la fiche et les ventes : `models.py:1059`, `serializers.py:1159`.
2. Remettre en banque les portefeuilles des lieux.
3. Copier les jetons dans `fedow_core`.
4. Mettre à zéro les jetons legacy, ou appliquer F3.

Point mineur (supposé) : le cache des fédérations (`models.py:1072`, 120 s) n'est peut-être pas vidé à l'archivage. L'affichage peut alors rester périmé jusqu'à 2 min, mais la vente est refusée de toute façon.

### (d) Ce qui disparaît quand la monnaie partagée migre

- **Code permanent jusqu'à la migration du FED**, puisque le FED migre en dernier : L1–L5, la généralisation du segment. Une fois le FED migré, tout le segment legacy disparaît d'un bloc (lecture, débit, F2). Le surcoût du « multi-monnaies » est donc jetable, mais seulement à la toute fin.
- **Permanent, ou très long :**
  - L6 (D1), tant qu'un lieu legacy émet des cartes ;
  - L8 : les ventes passées gardent l'uuid legacy, le FEC des périodes anciennes en a besoin.
- **Jetable par groupe :** aucun code. Seules les données changent (archivage, `MappingMonnaie`, composition de la `Federation fedow_core`). L'outil de migration se rejoue groupe par groupe.

### (e) Sessions

**Lieu par lieu, écart par rapport au socle :**

| Lot | Sessions |
|---|---|
| L1–L5 + tests | 2–3 |
| F2 + tests Fedow | 1 |
| D1 + verrou (L6, L7) | 1 |
| Compta (L8) | 0,5 |
| Intégration docker + E2E | 1–2 |
| **Total** | **≈ 6–8** (+2 si L9) |

**Groupe entier la même nuit :**
- écart de code ≈ 0–1 session : D1 reste utile pour les cartes FED venant de hors du groupe ;
- mais il faut une procédure de nuit et une répétition sur copie de prod : 1–2 sessions ;
- et un coût d'exploitation fort : ~36 lieux CLAF passent ensemble, avec le remplacement des caisses LaBoutik V1 la même nuit et la formation qui va avec.

## Modifications nécessaires (résumé)

- **Ancien Fedow :**
  - F1 : vider `cashless_rsa_pub_key` à la bascule (commande) ;
  - F2 : route de débit multi-monnaies atomique ;
  - F3 : `card/refund` ignore les monnaies archivées, ou bien la migration met les jetons à zéro.
- **Lespass :** L1–L8, plus la règle « l'origine d'une monnaie partagée bascule en dernier ».

## Risques classés

- **Bloquants :**
  - (4) clé RSA des lieux ex-V1 ;
  - (3) D1 ;
  - (8) double remboursement après migration ;
  - (7) ordre des étapes de la nuit de migration.
- **Majeurs :**
  - (5) débit partiel sans F2 ;
  - (6) l'origine bascule en premier ;
  - FEC en échec sans `MappingMonnaie` ;
  - (9) créance inter-lieux non soldée à la migration.
- **Mineurs :**
  - cache Fedow de 120 s ;
  - TNF partagées laissées hors de la cascade ;
  - concurrence SQLite entre la vérification du solde et l'écriture (risque déjà présent pour le FED).

## Recommandation

**Lieu par lieu, avec les monnaies partagées dans le segment legacy.** L'écart est modeste (≈ 6–8 sessions, ~500 lignes de code) et il réutilise un chemin déjà prouvé pour le FED. Les structures en aval acceptent déjà une liste de transactions. Les risques d'argent les plus graves (7, 8) existent aussi dans la migration de groupe : ils se règlent dans l'outil commun.

En face, la nuit commune à ~36 lieux concentre un risque d'exploitation qui ne se teste pas en code (caisses V1 à remplacer, aucun retour arrière possible).

**Conditions de la recommandation :**
1. Coder F2 (débit atomique), sinon le cas 5 reste ouvert.
2. Imposer que l'origine d'une monnaie partagée bascule en dernier (cela évite L9).
3. Changer D1 avant le premier lieu du réseau.
4. Faire la migration de la monnaie dans l'ordre « archiver → remettre en banque → copier → mettre à zéro ».

**Ce qui reste à vérifier sur la prod :**
- que chaque place ait bien un `lespass_domain` ;
- que les lieux V2 restent dans `Federation.places`.

Aucun fichier n'a été modifié et aucune commande n'a écrit, ni en base ni sur disque.
