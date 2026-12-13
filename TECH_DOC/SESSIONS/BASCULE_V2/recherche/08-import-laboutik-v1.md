# Exploration 8 : importer tout LaBoutik V1 dans la caisse V2 de Lespass, au centime près

Mission faite en lecture seule. Aucun fichier modifié, aucune commande git autre que `log`/`show`, aucune base ouverte, aucune donnée personnelle lue.

Notation des sources :
- `V1:` = `/home/jonas/TiBillet/dev/LaBoutik` (branche `main`, dernier commit `892dc61`) ;
- `L:` = `/home/jonas/TiBillet/dev/Lespass` ;
- `F:` = `/home/jonas/TiBillet/dev/Fedow`.

L'inventaire des modèles Lespass a été fait par un sous-agent. Ses références sont signalées « (agent) » et n'ont pas été relues ligne à ligne.

---

## 0. Ce qui bloque tout

**Le blocage.** On ne peut pas insérer des années de ventes V1 dans la chaîne V2 d'un lieu qui a déjà des ventes réglées et des clôtures scellées.

**Vérifié dans le code :**
- **Numérotation.** `encaisser_vente` numérote « plus grand numéro + 1 » (`L:BaseBillet/services_vente.py:1940-1948`). `Vente.numero` est unique dans le lieu (`L:BaseBillet/models_vente.py:85-88`).
- **Garde de la reprise.** Elle refuse tout lieu qui a déjà une vente réglée hors reprise (`L:BaseBillet/reprise_des_ventes_ecriture.py:153-168`). La raison : les numéros ne suivraient plus l'ordre du temps.
- **Plage d'une J.** Une J couvre `[fin de la J précédente, maintenant[` en `datetime_encaissement` (`L:comptabilite/tasks.py:321-331`, `:428-520`).
- **Continuité des J.** `verify_clotures` exige que la première vente d'une J suive la dernière vente de la J précédente (`L:comptabilite/integrite.py:160-165`).
- **Empreinte de la J.** Le `rapport_json` scellé entre dans l'empreinte de la J (`L:comptabilite/integrite.py:45-84`).
- **La production a déjà tout cela.** Depuis la bascule (fiche 05-R), elle a les ventes reprises, une J « reprise » qui couvre tout l'historique, puis des J quotidiennes (`L:TECH_DOC/SESSIONS/COMPTABILITE/CHANTIER-05-R-reprise-ventes.md` §11-12, §14 quater).
- **Chaque adhésion V1 crée déjà une vente Lespass réglée.** Le webhook `Membership_fwh` l'écrit (`L:fedow_connect/views.py:111-138`). Le tableau R-0 compte 410 lignes `UK LB` (fiche 05-R §14).

**Supposé, à vérifier par un comptage :** les ~42 lieux qui ont un `server_cashless` ont tous au moins une vente réglée. Le chiffre de 42 vient de la fiche 05-R §14, ligne 1.

**Scénario concret.** On ajoute 30 000 ventes V1 datées de 2023 à 2026 à la suite du numéro 812 du lieu :
- elles reçoivent les numéros 813 à 30 812 ;
- elles tombent dans la plage de la J reprise déjà scellée. Le rapport de cette période ne vaut plus le total scellé ;
- la J suivante commence au numéro 30 813. `verifier_continuite_des_journees` signale un trou.

**Il faut une décision du mainteneur (§9).**

---

## 1. Inventaire des tables V1 et leur destination

**Un serveur V1 = une base Postgres = un lieu.** Vérifié :
- `V1:docker-compose.yml:2-9` : `postgres:11.5-alpine`, un volume ;
- `Configuration` est un `SingletonModel` qui porte `fedow_place_uuid` (`V1:APIcashless/models.py:1879`, `:2320`).

Colonnes du tableau : méthode d'import, puis risque.

| Modèle V1 (fichier:ligne) | Destination V2 | Méthode | Risque |
|---|---|---|---|
| `Appareil` (`APIcashless/models.py:49`) | `laboutik.Terminal`, `discovery.PairingDevice` (agent) | Pas d'import : nouvel appairage | mineur |
| `Appairage` (:108) | aucun équivalent | — | mineur |
| `StatusMembre` (:131) | aucun équivalent | — | mineur |
| `Membre` (:138) | `TibilletUser` (Lespass fait foi pour les membres) | Pas d'import. Sinon il faut lire les mails | majeur (données personnelles) |
| `Couleur` (:301) | couleurs hexa sur `Product.couleur_*_pos` et `CategorieProduct.couleur_*` (agent) | convertir en hexa | mineur |
| `PointDeVente` (:316) | `laboutik.PointDeVente` (`L:laboutik/models.py:822`, `name` unique, agent) | `comportement` A→D, C→C ; K (kiosque) : aucun équivalent ; M2M `articles`→`products` ; M2M `categories` : rien (déduit de `categorie_pos`) | majeur (collisions de nom, PV cachés « Billetterie » et « Fedow ») |
| `Methode` (:387) | constante `Product.methode_caisse` | correspondance fixe | mineur |
| `TauxTVA` (:399) | `BaseBillet.Tva` (`tva_rate` unique, agent) | get_or_create par taux | mineur |
| `Categorie` (:418, `id` entier) | `BaseBillet.CategorieProduct` (agent) | nouvel uuid | **majeur** : en V1 la TVA vient de la catégorie (`V1:webview/views.py:898-901`) ; en V2 elle vient du produit (`L:laboutik/plan_comptable.py:975-991`, agent) |
| `GroupementCategorie` (:470) | seulement `CategorieProduct.printer` (agent) | filtre par PV, copies et compteur perdus | mineur |
| `Articles` (:508) | `Product` + `Price` | voir §7 | majeur |
| `Wallet` (:702), `Place` (:706) | Fedow / `Customers.Client` | pas par V1 : Fedow fait foi | — |
| `Origin` (:718) | `QrcodeCashless.Detail` (agent) | via Fedow | mineur |
| `MoyenPaiement` (:743) | code `PaymentMethod` + `Reglement.asset` (uuid de l'asset Fedow) ; plan comptable `MappingMoyenDePaiement` / `MappingMonnaie` (agent) | correspondance fixe (§2.4) | majeur |
| `CarteCashless` (:937) | `QrcodeCashless.CarteCashless` (SHARED, `tag_id` unique, agent) | par `tag_id`, déjà créée via Fedow (supposé) | mineur |
| `Assets` (:1104, soldes) | aucun (les jetons Fedow font foi) | pas d'import | — |
| `CarteMaitresse` (:1153) | `laboutik.ResponsableCaisse` (lié à un user, agent) | à refaire à la main | mineur |
| `CategorieTable` (:1196), `Table` (:1205) | `laboutik.CategorieTable`, `laboutik.Table` (agent) | copie | mineur |
| `CommandeSauvegarde` (:1264), `ArticleCommandeSauvegarde` (:1367) | équivalents `laboutik` (agent) | seulement les commandes ouvertes, le soir de la bascule. V1 `reste_a_payer` est une quantité Decimal, V2 est en centimes (agent) | majeur |
| `IpUser` (:1612) | aucun équivalent | — | mineur |
| **`ArticleVendu` (:1621)** | `Vente` + `LigneArticle` + `Reglement` | §2 | **bloquant (§0)** |
| `InformationGenerale` (:1761), `CreditExterieur` (:1770) | aucun équivalent | archive | mineur |
| `RapportArticlesVendu` (:1780), `ConfigurationsGraphique` (:1815), `BoissonCoutant` (:1825), `Odoologs` (:1842), `RapportTableauComptable` (:2451) | aucun équivalent (anciens rapports) | archive JSON | mineur |
| `ClotureCaisse` (:1847, `ticketZ` JSON) | **pas** `comptabilite.ClotureCaisse` (chaînée) | archive JSON hors chaîne + référence de contrôle (§5) | majeur |
| `Configuration` (:1879) | à répartir : `BaseBillet.Configuration` (identité du lieu) ; `LaboutikConfiguration` (`pied_ticket`, `fond_de_caisse` ← `cash_float` en centimes, clés Sunmi) ; `heure_de_fermeture` ← `cloture_de_caisse_auto` | à la main. Cashback, oceco, odoo et dokos n'ont aucun équivalent | majeur (cashback, fidélité) |
| `ConfigurationStripe` (:2525), `Location` (:2548), `Terminal` (:2607) | `laboutik.StripeLocation`, `laboutik.TPEBancaire` (agent) | refaire | mineur |
| `PaymentsIntent` (:2665) | `Reglement.reference_externe` (id du payment intent) | via `ArticleVendu.payment_intent` | mineur |
| `epsonprinter.Printer` (`epsonprinter/models.py:10`) | `laboutik.Printer` (types SC / SI / LN / MK, agent) | EP : aucun équivalent sûr | mineur |
| `tibiauth.TibiUser` (`tibiauth/models.py:11`) | aucun (comptes du personnel) | — | mineur |

**Ardoise.** Elle n'existe que dans les vieilles commandes d'import d'avant la V1 (`V1:APIcashless/management/commands/migrationv1_bisik.py:119-139`, `:208`). L'historique d'un lieu peut donc contenir des lignes d'ardoise d'avant la V1 (supposé).

---

## 2. Passer d'`ArticleVendu` à `Vente`, `LigneArticle` et `Reglement`

### 2.1 Les champs (vérifié, `V1:APIcashless/models.py:1621-1685`)

| `ArticleVendu` | V2 | Note |
|---|---|---|
| `uuid` (UUID, **pas unique**, :1623) | `LigneArticle.uuid` | Possible, sauf pour les lignes venues de Lespass : leur `uuid` est déjà celui d'une `LigneArticle` (§3) |
| `uuid_paiement` (:1622) | **clé du groupe** → une `Vente` ; `idempotency_key = "importv1-<lieu>-<uuid_paiement>"` | une valeur par encaissement (`V1:webview/views.py:689-690`) |
| `commande` (UUID) | lien vers la `CommandeSauvegarde` | Varie d'un article à l'autre dans un même paiement de table (`V1:webview/views.py:800-803`) : **on ne regroupe pas dessus** |
| `article`, `categorie` | `pricesold` (Price → PriceSold) ; catégorie figée à la vente, sans champ V2 | §7 |
| `prix` Decimal(10,2) € | `amount` en centimes = `prix × 100`, exact | |
| `qty` Decimal(12,6) | `qty` Decimal(12,6) (agent) | même précision |
| `tva` Decimal(5,2) | `vat` | le taux **écrit sur la ligne**, comme la reprise Q-R11 |
| `prix_achat` | `cout_achat = arrondi_demi_haut(qty × prix_achat_centimes)` ; vide si 0 | |
| `pos` | `Vente.point_de_vente` | |
| `date_time` (aware, UTC : `V1:Cashless/settings.py:259-263`) | `datetime_encaissement`, puis `datetime_creation` et `Reglement.datetime` par `.update()` | même méthode que la reprise §8 |
| `membre`, `responsable` | `Vente.client`, `Vente.operateur` | il faut faire correspondre des personnes : à laisser vide (QO-3 de la reprise) |
| `moyen_paiement` | `Reglement.moyen` + `asset` | §2.4 |
| `carte` | `Vente.carte`, `Reglement.carte` (par `tag_id`) | |
| `payment_intent` | `Reglement.reference_externe` | |
| `sync_fedow`, `hash_fedow` | `Reglement.fedow_transaction_uuid`, via le hash Fedow → uuid (§4) | |
| `depuis_fractionne` | règle de regroupement (§2.3) | |
| `metadata` | `LigneArticle.metadata` | sert à trouver les doublons de billets (§3) |
| `ip_user`, `lecteur_nfc`, `comptabilise`, `logs`, `comment`, `table` | aucun équivalent | archive |

### 2.2 Les montants

**L'arrondi des deux côtés (vérifié) :**
- **V1** calcule `Sum(F('qty')*F('prix'))` en SQL, **puis** arrondit le total (`V1:administration/ticketZ.py:206`, `:291-307`, `:411-424`). L'arrondi passe par `Decimal.quantize`, avec l'arrondi du contexte par défaut, `ROUND_HALF_EVEN` (`ticketZ.py:18-19`).
- **V2** arrondit **chaque ligne** à 0,5 vers le haut (`L:BaseBillet/services_vente.py:131-145`, `:148-325`).

**L'outil du projet n'est pas `int(round(x*100))`.** `dec_to_int` vaut `int(value * 100)` et **tronque** (`L:ApiBillet/serializers.py:26-29`). Il marche pour un `prix` V1 à deux décimales. Il est faux pour tout montant calculé : il faut `arrondir_au_centime_demi_haut`.

**Quantités fractionnaires (vérifié).** Un paiement NFC qui épuise un asset coupe la ligne en parts. La quantité de chaque part vaut `qty × asset.qty / reste`, stockée à 6 décimales (`V1:webview/views.py:1178-1190`).
- `prix × qty_part` n'est donc pas un nombre exact de centimes.
- L'argent réel de la part, `asset.qty`, **n'est stocké nulle part** sur la ligne.
- Écart par part inférieur à `prix × 5e-7`. L'arrondi au centime retrouve la bonne valeur tant que `prix < 10 000 €` (calcul, non vérifié sur des données).

**Les autres formes (vérifié) :**
- **Offert en mode gérant** : moyen `LG` (`V1:webview/views.py:1129-1131`). En V2, c'est `part_en_jetons` + règlement `LG` (D8 bis), comme la reprise §6.
- **Recharge cadeau `RC`** : moyen `None` (:1264-1276), TVA 0. En V2 : entièrement offerte (`part_offerte` = total, `OFFRIR`, règlement `FREE`, D10).
- **Fidélité `FD`** : moyen `None` (:1294-1308). Hors chiffre d'affaires.
- **Remise** : aucune notion de remise en V1. Rien à importer.
- **Annulation depuis la préparation** (mode gérant) :
  - ligne négative `qty=-abs`, **sans `tva`** (donc 0 par défaut, `models.py:1631-1632`), **avec un nouvel `uuid_paiement`** (valeur par défaut) (`V1:webview/views.py:493-504`) ;
  - en V2 : une vente `AVOIR` seule, dont il faut retrouver la vente liée par `commande` + `article`.
- **Retour de consigne `CR`** : `prix` négatif et `qty` positive (`V1:webview/views.py:1511-1558`, `L:TECH_DOC/SESSIONS/CONSIGNE/SPEC.md:80-100`). En V2 (D11) : vente `AVOIR`, `amount` positif, `qty` négative, règlement négatif. Le montant est le même.
- **Cashback `HB`** : deux lignes (`V1:webview/views.py:1565-1596`) :
  - CB `+prix × qty` ;
  - espèces `-prix_achat × qty`, avec un **prix négatif sur un article de vente**.
  - V1 compte les deux dans le chiffre d'affaires (`ticketZ.py:143-145`). Aucun équivalent V2 : il faut une règle.
- **Vider la carte `VC` / `VV`** (`V1:webview/views.py:1601-1676`) :
  - ligne `+FED` au moyen `STRIPE_FED` ;
  - ligne `-(LE+FED)` en espèces.
  - **La part `LE` n'a pas de ligne**, et les jetons `LG` effacés n'en laissent aucune trace.
  - V2 (D12) veut des règlements qui s'annulent. La part `LE` se déduit (`a_rembourser − FED`). Les jetons cadeau repris ne se trouvent que dans Fedow.
- **Adhésion `AD`** : `prix = total`, `qty = 1`, `hash_fedow` posé (:1380-1397).
- **Badge `BG`** : prix 0 obligatoire (:1082-1084). En V2 : vente à 0 sans règlement, ou pas d'import (le Z V1 l'exclut, `ticketZ.py:136`).
- **Virement `TR`** : compte dans le chiffre d'affaires V1, pour les corrections manuelles (`ticketZ.py:57-66`).

### 2.3 Regrouper les lignes en ventes

**Règle de base (vérifié) :** une `Vente` par `uuid_paiement`. Un seul objet `Commande` porte toutes les lignes d'un encaissement : plusieurs articles, plusieurs moyens, deux cartes (`V1:webview/views.py:645-860`).

**Paiement en plusieurs moyens.** Le complément en espèces ou CB est ajouté comme un faux `Assets` sur la carte (`V1:webview/validators.py:181-221`). La cascade le dépense ensuite. Résultat : des lignes de parts avec le **même `uuid_paiement`**, un `moyen_paiement` par part, et la `carte` posée même sur la part espèces.

**Exceptions à traiter :**
- **Lignes `depuis_fractionne`.** Elles sont créées **plus tard**, quand toute la table est payée, avec l'`uuid_paiement` de la ligne « Paiement fractionné » (`V1:APIcashless/models.py:1462-1602`).
  - L'argent est sur les lignes `FR`, que le Z exclut (`ticketZ.py:136`). Les articles sont sur les lignes `depuis_fractionne`.
  - Table jamais soldée : de l'argent sans article.
  - Le calcul de répartition (boucle `while`, :1532-1602) ne garantit pas Σ articles = Σ argent.
  - Conséquence : `encaisser_vente` refuse la vente (`EgaliteDeVenteRompue`, `L:BaseBillet/services_vente.py`, dans `encaisser_vente`). Voir R-B2.
- **Cashback asynchrone.** La tâche Celery crée une ligne `RC` avec le même `uuid_paiement`, quelques secondes plus tard (`V1:APIcashless/tasks.py:120-161`).
- **Lignes qui viennent de Lespass** (vente, remboursement, virement) : `uuid_paiement` = uuid Lespass. À exclure (§3).
- **Annulation depuis la préparation** : un groupe seul (voir §2.2).

**Parts.** On garde **une `LigneArticle` par part** et `total_catalogue = arrondi(prix × qty_part)`, comme la reprise des parts QR (fiche 05-R §6). On écrit un règlement par (moyen, asset, carte), égal à Σ des nets. Les égalités tiennent alors par construction. Fusionner les parts en une ligne peut casser l'égalité d'un centime, car Σ des quantités arrondies à 6 décimales ≠ quantité d'origine.

### 2.4 Correspondance des moyens V1 → V2

Codes V1 : `V1:APIcashless/models.py:759-831`. Codes V2 : `L:BaseBillet/models.py:92-109` (agent).

| V1 | V2 |
|---|---|
| CA, CC, CH, TR | CA, CC, CH, TR |
| SN, SP, QR | SN, SP, QR |
| SR | SR (V1 le range en SN dans `SaleFromLespass`, `V1:APIcashless/views.py:466-468`) |
| SF | SF, `asset` = uuid FED |
| NA | NA (FREE) |
| LE, XE | LE, `asset` = `MoyenPaiement.pk` = uuid de l'asset Fedow (`V1:fedow_connect/validators.py:100-101`, agent) |
| LG, XG | LG, `asset` |
| TP, XT, FI, XF | NM (non monétaire) |
| BG, XB | aucun règlement (montant 0) |
| OC (oceco) | **aucun équivalent** (le Z V1 le range dans « cadeau », `ticketZ.py:83-89`) |
| AR (ardoise), FR, CM, FD | aucun équivalent. Une ligne réelle avec ce moyen = anomalie |
| `None` (RC, FD) | RC → FREE ; FD → hors chiffre d'affaires, sans règlement d'argent |

---

## 3. Les doublons : lignes qui existent déjà dans Lespass

Tout est vérifié dans le code.

| Origine | Côté V1 | Comment la reconnaître |
|---|---|---|
| Vente en ligne Lespass (`send_sale_to_laboutik`, `L:BaseBillet/tasks.py:1342-1480`, charge `L:ApiBillet/serializers.py:1088-1146`) | `ArticleVendu.uuid` = `uuid` = `LigneArticle.uuid` ; PV « Billetterie » ; article `pk` = `Price.uuid` (`V1:APIcashless/views.py:436-541`) | `ArticleVendu.uuid` ∈ `LigneArticle.uuid` du lieu |
| Remboursement (`send_refund_to_laboutik`, `L:BaseBillet/tasks.py:1178-1304`) | `uuid` = ligne de remboursement ; `uuid_paiement` = ligne d'origine (`V1:APIcashless/views.py:384-433`) | idem |
| Virement reçu (`L:ApiBillet/views.py:1344-1440`) | article « Stripe TiBillet transfert » (méthode `TR`) ; `uuid` = uuid de la transaction Fedow ; PV « Fedow » (`V1:APIcashless/views.py:329-381`) | uuid ∈ `Paiement_stripe.fedow_transactions` (source `T`) ; Lespass en a déjà fait une vente « virement reçu » (`L:ApiBillet/views.py:1415-1440`) |
| **Adhésion vendue en V1** | `methode_AD`, `hash_fedow = adh['hash']` (`V1:webview/views.py:1338-1397`) ; Fedow appelle `Membership_fwh`, qui écrit une vente Lespass `LB`/`UK` (`L:fedow_connect/views.py:30-138`) | `ArticleVendu.hash_fedow` = hash de la transaction de `Membership.fedow_transactions`, ou `LigneArticle.metadata` (JSON de la transaction) |
| **Billet vendu en V1** (depuis 2026-06-18, `V1:webview/billet_lespass.py`, commit `776a7bd`) | `metadata.lespass_reservation` = identifiant de la réservation (`V1:webview/views.py:1487-1506`) ; Lespass écrit une vente `LB` réglée en CA/CC (`L:api_v2/serializers.py:2104-2140`) | `metadata.lespass_reservation` = `Reservation.uuid` |

**Supposé, à vérifier :**
- **Triple écriture de billets.** Un billet payé en caisse peut-il repartir vers V1 par `trigger_B` (`L:BaseBillet/triggers.py:389-397`) ? Il faudrait un 3ᵉ exemplaire en V1. Je n'ai pas vérifié si `TicketCreator` en mode « payé ailleurs » passe par ce déclencheur.
- **Anciennes versions de `SaleFromLespass`.** Elles ont pu stocker un autre uuid. Historique git non lu.

**Règle proposée :**
- exclure les quatre premières formes ;
- pour une adhésion V1 doublée, le vrai moyen (CA/CC) n'est connu que de V1, alors que Lespass a `UK`. Le corriger demanderait une vente `CORRECTION` (D14) datée d'aujourd'hui. **Décision du mainteneur.**

**Une ancienne spec est fausse.** Elle dit : « Les ArticleVendu sont DÉJÀ dans LigneArticle → ne PAS réimporter » (`L:TECH_DOC/SESSIONS/LABOUTIK/DONE/Session 01 - construction UX/phase6_migration.md:77`). C'est vrai seulement pour les formes ci-dessus. Les ventes de comptoir V1 n'existent **que** dans V1.

---

## 4. Le lien avec l'ancien Fedow

**Vérifié :**
- **Aucun uuid de transaction Fedow sur `ArticleVendu`.** Il n'y a que `hash_fedow` (CharField 64). Le hash Fedow est unique (`F:fedow_core/models.py:457-458`). Le lien passe donc par `Transaction.hash` → `uuid`, en lisant un dump de Fedow.
- **Une transaction `SAL` par (paiement, carte, asset).** Le hash est posé sur toutes les lignes de `uuid_paiement` + `carte` + `moyen` (`V1:webview/views.py:957-995`).
- **Le montant envoyé à Fedow est tronqué :** `int(amount * 100)` (`V1:webview/views.py:974`, `:1020`, `:1341`, `:1528`).
- **`sync_fedow=False`** quand l'asset n'est pas fédéré, ou quand le montant dépasse le jeton Fedow (`V1:webview/views.py:964-968`). Aussi pour tout l'historique d'avant Fedow, et pour les lignes espèces/CB.
- **Bug : le hash de la recharge écrase celui de la vente.** `_send_to_fedow_refill_token` met à jour **toutes** les lignes `uuid_paiement` + `carte` **sans filtre sur le moyen** (`V1:webview/views.py:1028-1034`). Il passe après le débit. Conséquence : un paiement qui mélange vente et recharge, ou deux recharges, porte un `hash_fedow` faux sur les lignes de vente.
- **`VC` et `CR` en NFC n'enregistrent pas leur hash** (`V1:webview/views.py:1527-1558`, `:1616-1627`).

**Supposé :** le cashback (`V1:APIcashless/tasks.py:120-161`) ne fait aucun appel Fedow visible. Les jetons cadeau du cashback seraient alors locaux, absents de Fedow.

**Ce que l'import doit faire :**
- **Paiement cashless avec `hash_fedow`.** `Reglement.fedow_transaction_uuid` = uuid trouvé par le hash. Contrôle : `Transaction.amount` = Σ des nets des lignes du couple. Un écart d'au plus 1 centime vient de la troncature. Au-delà, c'est une anomalie.
- **Hash absent ou faux** (recharge mêlée). Pas d'uuid. Anomalie d'information « vente cashless non rapprochée de Fedow ». On l'importe quand même : V1 est la source de la vente, Fedow celle du solde. Le moteur de monnaie n'est pas touché, comme pour la reprise (§10).
- **`sync_fedow=False` sur un moyen cashless.** On importe la vente telle que V1 l'a encaissée. On compte à part ces montants « jamais débités dans Fedow » : ils expliquent l'écart entre les soldes V1 et Fedow. On ne crée aucune transaction Fedow.

---

## 5. Chaînage HMAC, clôtures, NF525

**Vérifié :**
- **Ce que l'empreinte couvre.** L'empreinte d'une vente couvre `numero`, `datetime_encaissement`, nature, origine, PV, articles et règlements (`L:laboutik/integrity.py:174-276`).
- **Ce que la vérification contrôle.** La chaîne est vérifiée par `numero` : trous, maillons, empreintes, égalités. **Aucun contrôle de l'ordre des dates** (`L:laboutik/integrity.py:290-420`).
- **Le cas d'un lieu vide.** Pour un lieu sans vente V2, la reprise a déjà montré la voie : chronologique, `encaisser_vente(datetime_encaissement=…)`, J reprise, FEC refusé avant la mise en service (fiche 05-R §8, §11). **Aucun lieu V1 n'est dans ce cas** (§0).
- **Les clôtures V1 ne sont pas figées.** Elles sont recalculées depuis `ArticleVendu` et réécrites par :
  - « Reload » (`V1:administration/adminstaff.py:1683`) ;
  - `administration/views.py:286` ;
  - `arrange_categorie_zero_tva.py:23` ;
  - `GetOrCreateRapportFromDate` (`V1:APIcashless/tasks.py:497-527`).
- **Les ventes V1 ne sont pas figées non plus :**
  - le personnel peut changer `moyen_paiement` (CA/CC/CH) et `prix_achat` (`V1:administration/adminstaff.py:657-730`) ;
  - l'admin root n'a aucun champ en lecture seule (`adminroot.py:282`, commenté) ;
  - `remplacer_articles_vendus` réécrit l'`article` (`V1:administration/management/commands/remplacer_articles_vendus.py:1-60`, `:272`).

**Ce que j'en tire (non vérifié) :**
1. **Aucune clôture V1 ne devient une `comptabilite.ClotureCaisse`.** Les J/H/M/A sont chaînées et scellées.
2. **Les `ticketZ` V1 sont exportés en JSON hors base**, avec leur empreinte sha256 au moment de l'export. Ils servent seulement de **référence de contrôle** (§6).
3. **Pour l'historique, il faut un registre séparé de la chaîne fiscale V2.** Options au §9. Tant que la décision n'est pas prise, la conformité NF525 de ce registre reste ouverte. Le TODO NF525 traite déjà le perpétuel net (`L:TECH_DOC/SESSIONS/TODO/COMPTABILITE-certification-NF525.md:48-56`). Le perpétuel des J V2 ne doit pas absorber l'historique V1 en silence, contrairement à Q-R13.

---

## 6. Définition proposée de la « correspondance au centime »

**La référence.** Le **Z V1 recalculé**, à partir d'un dump V1 figé à une date. Pas le `ticketZ` stocké : V1 est modifiable (§5).

On recalcule chaque section du Z V1 :
- sur le même périmètre que `ticketZ.py` (exclusions `FR` et `BG`, `ticketZ.py:132-145`) ;
- **avec l'arrondi V2 par ligne**.

Deux nombres par case : **natif V1** (`round(Σ prix×qty)`) et **V2** (`Σ arrondi(prix×qty)`).

**Les niveaux et les égalités exigées (entiers exacts) :**

| Niveau | Comparaison |
|---|---|
| 0. Ligne | 1 `ArticleVendu` → 1 `LigneArticle`, ou exclusion avec une raison typée (doublon Lespass, badge, `FR`…). Nombre de lignes V1 = importées + exclues. |
| 1. Encaissement (`uuid_paiement`) | Σ règlements V2 par (moyen, asset, carte) = Σ des nets V1 du même couple ; = montant de la transaction Fedow quand le hash est fiable (écart de troncature affiché) |
| 2. Journée (pivot 4 h, `fuseau_horaire`, `ticketZ.py:41-52`) **et** chaque `ClotureCaisse` V1 `[start, end]` | chiffre d'affaires TTC par taux ; par catégorie figée à la vente ; par PV ; par moyen (euro / cadeau / cashless) ; recharges par moyen ; remboursements ; retours de consigne (espèces / NFC / CB) ; adhésions par moyen ; espèces (`_fond_caisse`) ; offerts |
| 3. Global | Σ de toutes les lignes par moyen et par asset = Σ V1. Cashless : Σ `LE`/`LG` par asset comparé aux `SAL` Fedow du wallet du lieu (hors lignes `sync_fedow=False`, comptées à part) |

**Les écarts d'arrondi possibles, et comment les traiter :**
- **Somme d'arrondis contre arrondi de la somme.** Seules les lignes au sous-centime en produisent : les parts NFC et `qty` × `prix` avec 4 décimales. L'écart est au plus `0,5 c × nombre de ces lignes`.
  - On l'élimine **par définition** : la référence est recalculée par ligne.
  - L'écart avec le natif V1 est publié, ligne par ligne, avec sa borne.
- **TVA.** V1 la calcule sur le TTC **agrégé** par taux (`ticketZ.py:278-316`) ; V2 la calcule **par ligne** (D6). L'écart est au plus `n/2 + 0,5` centime par taux.
  - **Il ne s'élimine pas** sans renoncer à D6. La TVA V2 fait foi ; l'écart est expliqué. Décision du mainteneur.
- **Demi-centime.** `ROUND_HALF_EVEN` (V1) contre `ROUND_HALF_UP` (V2), seulement sur un x,xx5 exact. Compris dans la borne ci-dessus.
- **Bornes du Z.** Le Z V1 est **inclusif aux deux bouts** (`gte`/`lte`, `ticketZ.py:132-134`). Une ligne pile sur une borne compte dans deux Z ; V2 utilise `[début, fin[`. À détecter et lister.
- **Troncature Fedow** (`int(×100)`). Écart d'au plus 1 centime par transaction, sur les montants à 4 décimales.
- **Lignes d'annulation à TVA 0** (§2.2). Reproduire 0 % garde l'égalité avec V1, mais c'est une TVA fausse. Prendre le taux de la vente liée change la TVA du Z V1. Décision.

**Ce que les rapports V2 doivent montrer ensuite :**
- un rapport « historique LaBoutik V1 » par journée et par clôture V1, avec les sections du niveau 2 ;
- la colonne « natif V1 » à côté de la colonne « V2 », et l'écart expliqué ;
- `RapportDesVentes` filtre `statut=REGLEE` + `datetime_encaissement` (`L:comptabilite/rapport.py:452-461`). Il faut un paramètre de périmètre (§9).
- **Supposé :** `_chiffre_affaires_par_categorie` (`L:comptabilite/rapport.py:1032`) lit la catégorie **actuelle** du produit, alors que V1 garde la catégorie au moment de la vente. Non lu en détail.

---

## 7. Garder les identifiants V1 ?

**Vérifié :**

**`Articles.id` (UUID)**
- Pour les produits venus de Lespass, l'id V1 **est déjà** `Price.uuid` (`V1:APIcashless/validator.py:207-222`, `APIcashless/views.py:512-513`, agent). Il faut faire correspondre au `Price` existant, sans rien créer : un nouvel objet avec le même uuid entrerait en collision de clé primaire.
- Pour les autres articles : une nouvelle `Price` peut prendre l'uuid V1. C'est sans collision, sauf si cet uuid existe déjà (contrôle à faire).

**`MoyenPaiement.pk`** = uuid de l'asset Fedow ; pour une adhésion, = `Product.uuid` Lespass (`L:fedow_connect/fedow_api.py:328-343`, agent).

**Produits de recharge.** Le signal crée un `Product` avec **uuid4** et le relie par `Product.asset` (`L:fedow_core/signals.py:121-139`, agent). Les articles V1 `RE`/`RC` se rattachent donc par **l'asset**, jamais par l'uuid.

**Problème : `fedow_core` est vide pour les lieux legacy.** Les tables `fedow_core_*` sont à 0 en production (fiche 05-R §14, ligne 21). `Product.asset` (FK vers `fedow_core.Asset`) ne se remplit donc pas sans le chantier d'import Fedow. `Reglement.asset` (UUID sans FK) est rempli quand même.

**`Categorie.id`** est un **entier** : nouvel uuid.

**`PointDeVente.id`** (UUID) est gardable. Mais `name` est unique dans les deux bases : « Billetterie » et « Fedow » V1 (créés automatiquement) ont-ils un PV de même nom côté Lespass ?

**`ArticleVendu.uuid`** peut devenir `LigneArticle.uuid`, après exclusion des doublons (§3). Il n'est **pas** unique en V1 (`models.py:1623`) : il faut contrôler les doublons dans le dump.

**`uuid_paiement` comme `Vente.uuid`.** C'est possible. Mais `idempotency_key` suffit, et un préfixe d'import évite toute collision.

**Unicité côté Lespass :**
- `Product` est unique sur (`categorie_article`, `name`) quand il n'est pas archivé (`L:BaseBillet/models.py:1722-1731`, agent). Le `name` d'`Articles` n'est pas unique (`V1:APIcashless/models.py:511`). Deux articles V1 de même nom, par exemple deux « Bière » à des prix différents, entrent en collision : il faut un seul `Product` avec plusieurs `Price`.
- `Price.prix` est en Decimal(6,2), soit 9 999,99 € au plus (agent). En V1 il est en Decimal(10,2).

---

## 8. Lire la base V1

**Vérifié :**
- une base Postgres 11.5 par serveur, donc par lieu (§1) ;
- 42 lieux Lespass ont `server_cashless` renseigné (fiche 05-R §14, ligne 1). Supposé : environ 42 serveurs V1 à importer.

**Proposé :**
- `pg_dump -Fc` de chaque base V1 ;
- restauration dans un Postgres jetable en local (même méthode que la copie de production, fiche 05-R) ;
- lecture par une deuxième connexion en lecture seule, ou un export JSON intermédiaire ;
- même chose pour le dump Fedow (hash → uuid, montants) ;
- **jamais** de connexion à une base V1 de production pendant l'import.

**Volumes.** Aucun nombre de lignes `ArticleVendu` dans le code ni dans les docs.
- Recherche : `grep -rln ArticleVendu L:TECH_DOC` (3 fichiers, aucun chiffre) ; docs `FEDOW_IMPORT`.
- Ordres de grandeur trouvés côté Fedow : 46 127 transactions pour l'asset FED (`L:TECH_DOC/SESSIONS/FEDOW_IMPORT/02-audit-profond.md:30`) ; 24 365 transactions liées à un CheckoutStripe (`10-contre-expertises-relance-s6.md:166`).
- À compter sur les dumps, en agrégats seulement, comme R-0.

**Données personnelles.** `Membre` contient nom, mail, téléphone et date de naissance (`V1:APIcashless/models.py:138-246`). `metadata` d'une ligne de billet contient le mail (`V1:webview/views.py:1502-1505`). Le passage à blanc ne doit ramener que des agrégats.

---

## 9. Modifications de code nécessaires

### 1. Décider du registre de l'historique (bloquant, voir §0)

| Option | Effet | Verdict |
|---|---|---|
| A. Insérer avant les ventes V2 existantes | renumérotation, empreintes et J réécrites | **impossible** |
| B. À la suite de la chaîne, aux dates d'origine | numéros hors de l'ordre du temps ; trou de continuité des J ; périodes déjà scellées qui changent | **déconseillé** |
| C. **Registre séparé** | voir ci-dessous | **recommandée** |
| D. Archive sans vente | les rapports V2 ne voient rien | ne répond pas à « importer absolument tout » |

**Contenu de l'option C :**
- nouveau statut de `Vente` (par exemple `HISTORIQUE_V1`) **ou** nouvelle table, avec sa propre numérotation et sa propre chaîne ;
- la clé HMAC du lieu, ordonnée par date V1 ;
- ignoré par construction par les filtres `statut=REGLEE` : J/H/M/A, FEC, perpétuel, `verify_*`.

**Code à toucher pour l'option C :**
- `L:BaseBillet/models_vente.py` (statut + migration) ;
- `L:BaseBillet/services_vente.py` : encaissement historique sans `Max(numero)` global ;
- `L:laboutik/integrity.py` : vérifier la chaîne de l'historique ;
- `L:comptabilite/rapport.py` : paramètre de périmètre ;
- l'admin, pour l'afficher ;
- la règle des avoirs postérieurs sur une vente historique (D27 : `vente_liee` vers l'historique).

### 2. Commande `importer_laboutik_v1`
- passage à blanc par défaut ; `--executer` pour écrire ;
- un lieu à la fois, une transaction par vente ;
- anomalies typées, en agrégats seulement ;
- marque d'idempotence `importv1-…` ;
- **aucune `LigneArticle.save()`**. Les déclencheurs sur le statut envoient à V1, Fedow et par mail (`L:BaseBillet/triggers.py:389-460` ; `CHANTIER-05-R-copie-prod.md:29`). On écrit par `create`/`bulk_create`/`.update()`, comme la reprise.
- **`ajouter_article` ne convient pas tel quel** : il crée la ligne par l'ORM normal et pose `hors_chiffre_affaires`. À réécrire dans la commande avec la même formule, comme la reprise (I-2).

### 3. Import du catalogue
- Price existante par uuid ; produits de recharge par asset ; `Product.tva` déduite de la TVA de la catégorie V1 ;
- un seul Product par nom avec plusieurs Price ;
- CategorieProduct, PV, tables, imprimantes ;
- commandes ouvertes converties en centimes.

### 4. Le reste
- **Lecture du dump Fedow** : table hash → (uuid, amount, action, wallets).
- **Commande `comparer_v1_v2`** : les niveaux 0 à 3 du §6, sortie fichier hors dépôt.
- **Bascule d'un lieu :**
  - vider `server_cashless` / `key_cashless` pour arrêter `send_sale_to_laboutik`, `send_refund_to_laboutik` et `trigger_product_update` ;
  - décider du sort de `Membership_fwh` ;
  - fixer l'ordre avec le chantier d'import Fedow (`fedow_core` vide pour les lieux legacy).

---

## 10. Risques classés

### Bloquants

**R-B1 : chaîne et clôtures V2 déjà en place (§0).**
Exemple : un lieu a 812 ventes et des J depuis le 2026-10-12. Il reçoit 30 000 ventes V1 → trou de continuité des J et périodes scellées faussées (`L:comptabilite/integrite.py:160-165`).

**R-B2 : paiements fractionnés.**
Exemple : une table de 6 personnes, 3 paiements `FR` de 20 €, puis 2 personnes partent sans payer et la table n'est jamais soldée. Aucune ligne `depuis_fractionne` n'est créée. Le groupe a 60 € de règlements et 0 article : `encaisser_vente` refuse (`V1:APIcashless/models.py:1462-1602`). Il faut une règle, par exemple un article d'écart comme D26.

### Majeurs

**R-M1 : doublons Lespass non exclus (§3).**
Exemple : une adhésion de 20 € payée en espèces au comptoir. Elle compte deux fois dans le chiffre d'affaires du lieu (V1 `AD` + vente Lespass `LB`/`UK`).

**R-M2 : `hash_fedow` écrasé (`V1:webview/views.py:1028-1034`).**
Exemple : une bière NFC + une recharge de 10 € sur le même ticket. La ligne bière pointe vers la transaction de recharge, et le rapprochement Fedow est faux.

**R-M3 : historique V1 modifiable (§5).**
Exemple : un trésorier change CA en CB sur une ligne après le Z. Le `ticketZ` stocké n'est plus égal à `ArticleVendu`, et « au centime » dépend de la date du dump.

**R-M4 : TVA.**
- V1 agrégée contre V2 par ligne : écart au plus n/2 centimes par taux.
- TVA de la catégorie (V1) contre TVA du produit (V2).
- Lignes d'annulation à 0 %.
Le Z V1 n'est pas reproductible au centime sur la TVA.

**R-M5 : `sync_fedow=False` et historique d'avant Fedow.** Des ventes cashless n'ont aucune transaction : la réconciliation V2 ↔ Fedow est impossible pour elles. Il faut les compter à part.

**R-M6 : vidage de carte.** La part `LE` n'a pas de ligne, et les jetons cadeau effacés ne sont pas tracés. Les règlements `VIDAGE_CARTE` doivent être déduits ou relus dans Fedow.

**R-M7 : `fedow_core` vide pour les lieux legacy.** `Product.asset` des recharges ne peut pas être posé. Le catalogue cashless dépend du chantier d'import Fedow.

**R-M8 : collisions du catalogue.** Unicité (`categorie_article`, `name`) de `Product` ; `Price.prix` limité à 9 999,99 € ; noms de PV uniques ; uuid d'`Articles` = `Price.uuid` déjà présent.

**R-M9 : signaux.** Une `LigneArticle` importée par `save()` peut déclencher un envoi à V1, un mail ou un appel Fedow.

**R-M10 : cashback `HB` et oceco.** Aucun équivalent V2. Il faut une règle avant import.

**R-M11 : billets.** Une triple écriture est possible (supposé, §3).

### Mineurs
- **Bornes du Z** inclusives en V1, semi-ouvertes en V2.
- **Journée** : pivot 4 h (V1) contre `heure_de_fermeture` + 2 h (V2).
- **Champs perdus** : `ip_user`, `lecteur_nfc`, `comptabilise`, `logs`, `comment`.
- **Matériel** : appareils, appairages et groupes d'impression à refaire.
- **Ardoise** : lignes d'avant la V1 (`migrationv1_bisik.py:208`).
- **Client / opérateur** : laissés vides (données personnelles).
- **Catégorie du rapport** : catégorie actuelle contre catégorie au moment de la vente (supposé).

---

## Questions au mainteneur
1. Quel registre pour l'historique : option C ou une autre (§9.1) ?
2. Quelle règle pour un paiement fractionné non rapproché (R-B2) ?
3. TVA : faut-il reproduire V1 (lignes d'annulation à 0 %, TVA agrégée) ou accepter un écart expliqué ?
4. Faut-il corriger `UK` → vrai moyen pour les adhésions V1 déjà dans Lespass, par une vente `CORRECTION` ?
5. Cashback `HB`, oceco, badges : faut-il importer, et sous quelle forme ?
6. Dans quel ordre faire cet import et celui de Fedow (`fedow_core`) ?