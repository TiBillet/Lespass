# CHANTIER 09 — Remettre à zéro les ventes d'un lieu (fin du mode école)

> Rédigé le 2026-12-16. Statut : ✅ **CODÉ** le 2026-12-16 (non commité). Plan relu par
> Fable (§9), validé par le mainteneur avec la proposition du §3.8 pour le stock.
> Commande, 13 tests (chacun vu en échec sur une mutation) et CHANGELOG : voir §8.
>
> Prérequis : chantier 05 (Vente / Règlement / clôture unique), en production depuis le
> 2026-10-12.

## 0. La demande

Un lieu a utilisé TiBillet « pour de faux » avant d'ouvrir pour de vrai : ventes en
caisse, billets, adhésions, inscriptions de bénévoles, recharges de cartes, tireuses.
Tout ce qui a été fait avant le lancement de la commande est considéré comme du **mode
école**. Le mainteneur veut :

1. une commande `manage.py` qui prend le `schema_name` du lieu ;
2. qui affiche, **avant chaque suppression**, un décompte détaillé : combien, depuis
   quelle date, combien d'argent, et **les premiers e-mails concernés** ;
3. qui demande un **OUI explicite par catégorie**, puis une **confirmation globale** ;
4. qui remet à zéro : les ventes et la caisse, les billets et réservations, les
   adhésions, les réservations de ressources, les inscriptions de bénévoles, les jetons
   V2 du lieu, le stock, les consommations des tireuses ;
5. qui ne touche **jamais** au reste : responsables de caisse, produits, prix, points de
   vente, événements, comptes (e-mails), portefeuilles (uuid), cartes, configuration.

La commande est faite pour la **production**. C'est une exception, voulue par le
mainteneur le 2026-12-16, à la règle « un script destructif exige `DEBUG` et `TEST` » :
le garde-fou est remplacé par les confirmations (§5) et la transaction unique (§6).

## 1. Les chaînes d'empreintes : pourquoi tout ou rien

| Chaîne | Code | Après la remise à zéro |
|---|---|---|
| Ventes (`Vente.numero`, `hmac_hash`, `previous_hmac`) | `BaseBillet/services_vente.py` `encaisser_vente` (numéro = max + 1, empreinte précédente `""` si numéro 1) | repart au n° 1, `previous_hmac = ""` |
| Anciennes lignes chaînées (`LigneArticle.hmac_hash`) | `laboutik/integrity.py` `obtenir_previous_hmac` | toutes supprimées : repart de `""` |
| Clôtures J/H/M/A, une seule chaîne | `comptabilite/tasks.py` (n° = dernier + 1, ou 1) ; `comptabilite/integrite.py` | repart au n° 1 ; perpétuels relus sur la dernière J : repartent à 0 |
| J « reprise » (mise en service) | `comptabilite/tasks.py` `la_j_de_reprise_du_lieu` | supprimée : le lieu n'a plus de date de mise en service, ce qui est juste (plus d'historique) |
| `laboutik.JournalOperation` | `laboutik/archivage.py` | supprimé : sa chaîne repart de zéro |
| `fedow_core.Transaction` | `fedow_core/models.py` | pas de chaîne (hash individuel) ; un trou d'id = simple avertissement de `verify_transactions` |
| Clé HMAC du lieu | `LaboutikConfiguration` | **gardée** |

**Pas de filtre par date.** La numérotation des ventes est sans trou, et chaque clôture
scelle l'empreinte de sa dernière vente. Garder une partie obligerait à renuméroter et à
réécrire les empreintes. La commande prend **toutes** les ventes du lieu, et affiche la
première et la dernière date.

Après la remise à zéro, ces vérifications doivent passer : `verifier_chaine_ventes`
(`laboutik/integrity.py`), `verifier_chaine_clotures` et `verifier_continuite_des_journees`
(`comptabilite/integrite.py`), et le contrôle des soldes de `verify_transactions`.

## 2. Ce que la commande ne peut pas défaire

La commande l'**affiche** dans le décompte de la catégorie concernée, sans rien faire :

- **FED débité sur l'ancien Fedow** (caisse : `_debiter_legacy` dans `laboutik/views.py` ;
  tireuse : `controlvanne/billing.py`). C'est du vrai argent fédéré. Supprimer la vente
  ne le rend pas.
- **Virements reçus de la coopérative** (`Paiement_stripe` de source `TRANSFERT`, vente
  « virement reçu », `ApiBillet/views.py` webhook `transfer.created`) : c'est le retour en
  banque du FED dépensé dans le lieu, du vrai argent. Ils sont supprimés avec la
  catégorie 1. Un virement qui couvre du FED dépensé en mode école peut encore arriver
  après la remise à zéro : il crée alors une vente n° 1 « virement reçu ». C'est juste
  (l'argent arrive vraiment), mais il faut le savoir.
- **Paiements Stripe réels** (billets, adhésions, recharges en ligne), si
  `Configuration.stripe_mode_test` est faux. L'argent reste chez Stripe ; Lespass perd
  sa trace locale.
- **Abonnements Stripe actifs** (`Membership.stripe_id_subscription`). Stripe continue
  de prélever ; le webhook suivant ne trouvera plus l'adhésion. **À annuler dans Stripe
  avant** de lancer la commande.
- **Mails déjà partis** (rapports Z, récap du matin) et **archives fiscales déjà
  exportées** : ils décrivent la période du mode école.

## 3. Les catégories

Elles sont confirmées dans cet ordre, puis exécutées dans cet ordre (les clés `PROTECT`
l'imposent). Une catégorie refusée entraîne le refus de celles qui en dépendent : la
commande le dit, et ne pose pas leur question.

| # | Catégorie | Dépend de |
|---|---|---|
| 1 | Ventes et caisse | — |
| 2 | Billets et réservations | 1 |
| 3 | Adhésions | 1 |
| 4 | Réservations de ressources | 1 |
| 5 | Inscriptions de bénévoles | — |
| 6 | Consommations des tireuses | — |
| 7 | Jetons V2 du lieu | 1 |
| 8 | Stock | — |

### 3.1 Ventes et caisse

Une seule catégorie : les clôtures scellent les ventes, on ne peut pas garder les unes
sans les autres. Les étapes 1 à 4 et 7 reprennent l'ordre de
`reinitialiser_les_ventes_du_lieu`
(`Administration/management/commands/_demo_data_v2_ventes.py`), validé en dev. Les
étapes 5, 6 et 8 sont nouvelles : ce reset de démo ne supprime ni commandes, ni
paiements Stripe, ni tables, ni sorties de caisse, ni journal des opérations.

1. `laboutik.ImpressionLog` reliés à une clôture ou à une ligne d'article ;
   `laboutik.CorrectionPaiement` ;
2. toutes les `comptabilite.ClotureCaisse` (tous niveaux) et toutes les
   `laboutik.ClotureCaisse` (ancien modèle, encore lu) ;
3. tous les `Reglement` ;
4. toutes les `LigneArticle`, avec ou sans vente. D'abord `.update(vente=None)` : la
   garde `pre_delete` (`refuser_la_suppression_d_un_article_d_une_vente_reglee`,
   `BaseBillet/models.py`) refuse la suppression d'une ligne d'une vente réglée, et
   `.update()` ne passe pas par elle. Puis les avoirs (`credit_note_for` non vide), puis
   le reste ;
5. toutes les `Commande` (panier) ; les tables du mode restaurant repassent « libres »
   (leur addition est une `Vente` en attente, supprimée à l'étape 7 ; les `PartDesArticles`
   sont partis avec les règlements, en cascade) ;
6. tous les `Paiement_stripe`. **Avant les ventes** : `Paiement_stripe.vente` est en
   `PROTECT` (`related_name="paiements_stripe"`) ;
7. toutes les `Vente` : d'abord celles qui ont une `vente_liee`, puis les autres ;
8. toutes les `laboutik.SortieCaisse` ; tout le `laboutik.JournalOperation`.

Les liens `SET_NULL` vers ces objets se vident seuls (`inventaire.MouvementStock`,
`crowds.Contribution.ligne_article` et `.paiement_stripe`, `booking.Booking.commande`,
`Reservation.commande`, `Membership.commande`). Les `crowds.Contribution` ne sont pas
supprimées : elles gardent leur montant et leur statut, mais perdent leur lien vers la
ligne et le paiement. Le décompte les annonce.

**Blocage :** `crowds.GlobalFunding.ligne_article` est en `PROTECT`. S'il existe au moins
un `GlobalFunding`, la catégorie 1 est refusée, avec le nombre et un message : le
financement participatif n'entre pas dans cette remise à zéro.

**Décompte affiché :**
- nombre de ventes réglées, en attente, annulées ; première et dernière date ;
- total par moyen de paiement (`Reglement.moyen`) et par nature (vente, avoir, vidage,
  correction), en euros ;
- nombre de lignes sans vente ;
- nombre de clôtures par niveau, et si une J « reprise » existe ;
- nombre de paiements Stripe payés et leur total ; « mode test Stripe : oui/non » ;
- virements reçus de la coopérative : nombre et total (`Paiement_stripe.source ==
  TRANSFERT`) ;
- FED débité sur l'ancien Fedow : nombre de règlements et total. Critère :
  `Reglement.moyen == PaymentMethod.STRIPE_FED` et `fedow_transaction_uuid` vide
  (`_debiter_legacy`, `laboutik/views.py`). Ne pas filtrer sur `Reglement.asset` : il
  porte l'uuid de la monnaie de l'ancien Fedow, pas celui de `fedow_core.Asset` ;
- contributions du financement participatif qui perdront leur lien (nombre, total) ;
- nombre d'impressions, de corrections, de sorties de caisse (et leur total), de tables
  ouvertes, d'entrées du journal des opérations.

### 3.2 Billets et réservations

Toutes les `Reservation` ; leurs `Ticket` partent en cascade. Les événements restent :
leurs places redeviennent disponibles.

**Décompte affiché :** nombre de réservations et de billets ; première et dernière date ;
« X réservations par Y personnes : a@x, b@y, c@z, d@w, e@v… » (`user_commande.email`,
6 premiers, ordre alphabétique) ; nombre de billets pour des événements **à venir**.

### 3.3 Adhésions

Toutes les `Membership`.

**Décompte affiché :** nombre, première et dernière date (`date_added`), total des
cotisations (`contribution_value`) ; « X adhésions de Y personnes : … » (6 premiers
e-mails) ; nombre d'adhésions sans compte ; **nombre d'abonnements Stripe** (champ
`stripe_id_subscription` rempli), en avertissement.

### 3.4 Réservations de ressources

Tous les `booking.Booking`.

**Décompte affiché :** nombre, première et dernière date, nombre par statut ;
« X réservations de ressources par Y personnes : … » (6 premiers e-mails).

### 3.5 Inscriptions de bénévoles

Toutes les `booking.InscriptionBenevole`. Plannings, tâches et besoins restent.

**Décompte affiché :** nombre, première et dernière date (`created_at`) ; « X inscriptions
de Y personnes : … » (6 premiers e-mails).

Les reconnaissances (`openbadge`) déjà attribuées à partir de ces inscriptions restent.

### 3.6 Consommations des tireuses

Toutes les `controlvanne.RfidSession` (les modèles `HistoriqueTireuse` et
`HistoriqueCarte` sont des proxys de la même table). Les tireuses, leurs fûts et leur
réglage (`reservoir_ml`, calibration) restent.

**Décompte affiché :** nombre de sessions, première et dernière date (`started_at`),
volume total servi ; nombre de cartes distinctes.

### 3.7 Jetons V2 du lieu

**Dépend de la catégorie 1.** `Reglement.fedow_transaction_uuid` (sans clé étrangère)
entre dans l'empreinte des ventes et dans l'archive fiscale. Supprimer les transactions
en gardant les ventes laisserait des règlements pointer vers des transactions
disparues, sans qu'aucune vérification du §1 ne le voie.

**Périmètre :** les `fedow_core.Asset` dont `tenant_origin` est le lieu et dont la
catégorie n'est **pas** `FED` (TLF, TNF, TIM, FID). Jamais le FED (ni V2 ni ancien
Fedow), jamais un asset d'un autre lieu. La commande ne parle jamais à l'ancien Fedow :
aucune monnaie de l'ancien Fedow n'est importée dans `fedow_core` à ce jour.

**Ce qui est fait :** suppression de toutes les `fedow_core.Transaction` de ces assets,
puis `Token.value = 0` sur tous les `Token` de ces assets (portefeuilles des personnes,
portefeuilles éphémères des cartes, portefeuille du lieu). Les `Token`, les `Wallet`, les
`Asset` et les `CarteCashless` restent. Aucune clé étrangère ne pointe vers
`Transaction` ni vers `Token`.

**Blocage :** s'il existe une transaction d'un de ces assets faite dans un **autre lieu**
(`Transaction.tenant` différent, cas d'un asset fédéré), la catégorie est refusée : la
supprimer effacerait la trace d'argent de cet autre lieu.

**Décompte affiché :** pour chaque asset : nom, catégorie, nombre de transactions
(première et dernière date), nombre de jetons non nuls et leur total ; « X jetons non nuls
sur Y cartes (numéros imprimés : …) de Z personnes : … » (6 premiers numéros, 6 premiers
e-mails). Le porteur se lit par `Wallet.user` (compte) ou par
`CarteCashless.wallet_ephemere` (carte anonyme) ; le portefeuille du lieu est nommé à part.

Après la suppression, la commande vérifie que chaque `Token` touché vaut bien la somme
de ses transactions (règle de `verify_transactions._verifier_soldes`).

### 3.8 Stock

**Tranché par le mainteneur le 2026-12-16 : la proposition ci-dessous.** La ligne `Stock` porte l'unité de vente des articles
au poids ou au volume, lue **même quand le suivi est coupé**
(`laboutik/views.py` `_diviseur_de_la_quantite_saisie` : `stock_inventaire.unite == "CL"`,
sinon 1000 ; `inventaire/services.py` `desactiver_suivi` garde la ligne pour cette
raison). Supprimer la ligne `Stock` d'un article vendu au litre le fait passer au
kilo : son prix est calculé 10 fois trop bas, sans erreur visible.

Décision : supprimer **tous les `MouvementStock`**, et sur chaque `Stock` poser
`quantite = 0` et `actif = False` (suivi coupé, comme `desactiver_suivi`). L'unité et le
seuil d'alerte restent. Effet identique à « supprimer les suivis », sans le piège de
l'unité.

**Remettre le suivi en route** (vérifié par le test 8) : produit par produit, avec la
quantité comptée, par le bouton « Reprendre le suivi » de l'admin du stock
(`stock_reprendre_suivi_view`) ou par le clic long sur l'article en caisse
(`laboutik/views.py`). Les deux appellent `StockService.reprendre_suivi` : `actif = True`
et un ajustement « Reprise du suivi » de 0 à la quantité comptée.

**Décompte affiché :** nombre de stocks (actifs / inactifs, dont au poids / au volume),
nombre de mouvements
par type (vente, réception, ajustement, offert, perte, débitmètre), première et dernière
date.

## 4. Ce qui n'est jamais touché

Comptes (`TibilletUser`, e-mails), portefeuilles (`Wallet`, uuid), cartes
(`CarteCashless`, porteur, portefeuille éphémère), assets, fédérations, responsables de
caisse, produits, prix, `PriceSold` / `ProductSold`, points de vente, terminaux,
imprimantes, tireuses et fûts, événements, plannings et besoins de bénévoles,
reconnaissances, configurations (dont le fond de caisse et la clé HMAC).

La commande ne supprime que des objets « enfants ». Aucun `on_delete=CASCADE` ne part
d'eux vers un compte, un portefeuille ou une carte. Les tests le vérifient (§8).

## 5. Le déroulé de la commande

```
docker exec -it lespass_django poetry run python manage.py remettre_a_zero_les_ventes <schema_name>
```

1. **Le lieu.** `Client.objects.get(schema_name=...)` (refus si inconnu ou `public`),
   puis tout le reste dans `tenant_context(lieu)`. Affichage : nom du lieu, domaine,
   `schema_name`.
2. **Le décompte.** Pour chaque catégorie, dans l'ordre du §3 : son décompte (lecture
   seule), puis la question `Tapez OUI pour supprimer : <catégorie> (ou Entrée pour
   garder)`. Seul `OUI` exact (majuscules) vaut oui. Une catégorie vide est annoncée
   « rien à supprimer » et ne pose pas de question. Une catégorie bloquée (§3.1, §3.7)
   ou dépendante d'une catégorie refusée ne pose pas de question.
3. **La confirmation globale.** Récapitulatif des catégories acceptées, avec leurs
   nombres, puis : `Pour tout supprimer, retapez le nom du schéma : `. Une autre réponse
   arrête tout, rien n'est supprimé.
4. **L'exécution** (§6).
5. **Le compte rendu.** Les nombres supprimés par catégorie, le résultat des
   vérifications, et le même résumé dans le logger (logs + Sentry).

Pas d'option `--yes` : la commande est toujours interactive.

## 6. L'exécution

- **Une seule transaction** (`transaction.atomic()`) pour toutes les catégories acceptées.
  Une erreur, même à la dernière étape, annule tout.
- **Les deux verrous du lieu**, pris en tête de la transaction :
  `pg_advisory_xact_lock(hashtext('vente-<schema>'))` puis
  `pg_advisory_xact_lock(hashtext('cloture-<schema>'))` (mêmes noms que
  `comptabilite/tasks.py` et `encaisser_vente`). Un encaissement ou une clôture en cours
  attend la fin de la remise à zéro.
- **Le décompte est refait sous les verrous.** S'il a changé depuis l'affichage (une vente
  passée entre-temps), tout est annulé et la commande demande de relancer.
- **Les vérifications** (§1) tournent dans la transaction, avant sa fin : une anomalie
  annule tout.
- Après la transaction : `connection.set_tenant(connection.tenant)` n'est utile qu'après
  un rollback (piège `tests/PIEGES.md` 15.1) ; la commande le fait si elle annule.

## 7. Avant de lancer, en production

1. Annuler dans Stripe les abonnements listés par le décompte (§3.3).
2. Sauvegarder le schéma : `pg_dump -n <schema_name>`.
3. Lancer la nuit, caisses fermées, tireuses à l'arrêt.
4. Les tâches Celery ou webhooks Stripe en attente sur un objet supprimé planteront dans
   Sentry : c'est attendu, rien à corriger.

## 8. Livrables

| Fichier | Contenu |
|---|---|
| `laboutik/management/commands/remettre_a_zero_les_ventes.py` | La commande (FALC, commentaires bilingues). Une fonction de décompte et une fonction de suppression par catégorie, appelées dans l'ordre. |
| `tests/pytest/test_remettre_a_zero_les_ventes.py` | Tests, dans une transaction annulée à la fin (jamais sur toutes les ventes du tenant partagé : d'autres agents utilisent la même base). `input` est remplacé par une liste de réponses. |
| `CHANGELOG/2026-12-16-remise-a-zero-mode-ecole.md` | Documentation : aucune page (commande interne). |

**Tests :**
1. un refus à chaque question : rien n'est supprimé ;
2. catégorie 1 refusée : les catégories 2, 3, 4 et 7 ne sont pas proposées ;
2 bis. catégorie 1 avec un paiement Stripe lié à une vente : la suppression aboutit
   (ordre `Paiement_stripe` avant `Vente`) ;
3. confirmation globale fausse : rien n'est supprimé ;
4. tout accepté : 0 objet restant dans chaque catégorie ;
5. après la remise à zéro : une vente encaissée porte le n° 1 et `previous_hmac == ""` ;
   la clôture suivante porte le n° 1 et `previous_hmac == ""` ;
6. jetons : les `Token` des assets du lieu valent 0 ; le `Token` FED d'une même carte ne
   bouge pas ; un `Token` d'un asset d'un autre lieu ne bouge pas ;
7. jamais touchés : nombres de `TibilletUser`, `Wallet`, `CarteCashless`, `Product`,
   `ResponsableCaisse`, `PointDeVente`, `Event` identiques avant et après ; uuid des
   portefeuilles inchangés ;
8. stock : les mouvements sont supprimés, chaque `Stock` reste avec `quantite = 0`,
   `actif = False` et son unité (si la proposition du §3.8 est retenue) ;
8 bis. blocages : un `GlobalFunding` refuse la catégorie 1 ; une transaction d'un asset du lieu
   dans un autre lieu refuse la catégorie 7 ;
9. décompte : les 6 premiers e-mails apparaissent dans la sortie.

Chaque test est vu en échec sur une mutation volontaire avant d'être livré.

**Livré le 2026-12-16 :** 13 tests, dans le lieu `lespass` et une transaction annulée. En
plus de la liste ci-dessus : une vente passée entre le décompte et la confirmation
annule tout (décompte refait sous verrou, §6) ; le FED est exclu par sa catégorie même
quand son `tenant_origin` est le lieu ; le stock reprend son suivi après la remise à zéro.
15 mutations de la commande, chacune détectée par le test visé.

**Écart avec le plan :** les liens `credit_note_for` (entre lignes) et `vente_liee`
(entre ventes) sont vidés par `.update()` avant la suppression, au lieu de supprimer les
avoirs d'abord : l'ordre ne dépend plus de la profondeur des avoirs.

## 9. Relecture

**Fable, 2026-12-16** (lecture seule, relations vérifiées par `_meta.related_objects`).
Six findings, tous vérifiés dans le code et intégrés :

1. `Paiement_stripe.vente` est en `PROTECT` : les paiements Stripe sont supprimés avant
   les ventes (§3.1 étapes 6 et 7 inversées). L'ancienne phrase « ordre validé en dev »
   couvrait des étapes que le reset de démo ne fait pas.
2. Supprimer `Stock` casse le prix des articles au volume (unité lue sur `Stock`) :
   §3.8 réécrit, à trancher.
3. Virements reçus de la coopérative (`source=TRANSFERT`) : annoncés au §2 et au
   décompte.
4. Critère du FED de l'ancien Fedow précisé : `moyen == STRIPE_FED` et
   `fedow_transaction_uuid` vide.
5. Catégorie 7 (jetons) dépend désormais de la catégorie 1.
6. `crowds.Contribution` : non supprimées, liens vidés, annoncées au décompte.

Confirmé juste : redémarrage des chaînes ventes et clôtures à 1 avec `previous_hmac ""` ;
noms des verrous ; aucune clé étrangère vers `Transaction` ni `Token` ; cohérence des
soldes après suppression ; aucun `CASCADE` vers un compte, un portefeuille, une carte, un
produit ou un événement ; pas d'autre signal de suppression que la garde de
`LigneArticle`.

Écartés : curseur de l'API comptable (aucun logiciel branché à un lieu en mode école),
`LaboutikConfiguration.total_perpetuel` / `compteur_tickets` (plus écrits),
`HistoriqueFondDeCaisse` (journal), jauge des événements (calculée à la volée),
données déjà poussées vers Brevo / Ghost / ancien Fedow, `reservoir_ml` des tireuses.
