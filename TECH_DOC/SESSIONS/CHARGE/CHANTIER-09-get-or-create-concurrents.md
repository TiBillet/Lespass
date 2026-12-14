# CHANTIER 09 — Deux `get_or_create` concurrents qui créent des doublons

**Date :** 2026-12-01
**Statut :** codé et testé, non commité. Pas de migration.
**Origine :** banc de charge, [CONSTATS-2026-12-01.md §4](CONSTATS-2026-12-01.md) (bugs 1 et 2).

## 1. Constat

Deux tables n'ont aucune contrainte d'unicité sur leur clé naturelle. Le code les remplit
avec `get_or_create`. Sous charge, deux requêtes lisent « rien » au même moment, puis
créent chacune leur ligne. Ensuite, chaque `get()` sur cette clé lève
`MultipleObjectsReturned` : erreur 500 permanente, jusqu'à une réparation à la main.

| Table | Clé naturelle | Mesuré par le banc |
|---|---|---|
| `AuthBillet_wallet` (schéma `public`) | `(origin, name)` avec `name = "Lieu <schéma>"` | 10 tireuses au démarrage → 3 portefeuilles « Lieu festival-01 » → 4 074 réponses 500 sur `/controlvanne/api/tireuse/authorize/` en 10 min |
| `BaseBillet_productsold` (schéma du lieu) | `(product, event)` | première vente d'un article sur deux caisses → 2 lignes → 253 ventes refusées en 10 min |

Le doublon naît surtout quand la création a lieu **au milieu d'une transaction qui dure
encore** (une vente en caisse) : la ligne de la première caisse n'est pas validée, la
seconde ne la voit pas. Le test de ce chantier le reproduit : avec l'ancien code, 10 fils
simultanés créent **10** `ProductSold` et **10** portefeuilles.

## 2. Ce que dit Sentry (production)

Recherche faite le 2026-12-01 sur l'organisation `tibillet`, 90 jours (la durée de
rétention), lecture seule :

- `error.type:MultipleObjectsReturned` et le texte « returned more than one » : **aucun
  événement sur `Wallet` ni sur `ProductSold`**.
- Un seul `MultipleObjectsReturned` sur ce motif : `PriceSold` (`BILLETTERIE-COOP-V6`,
  2026-10-18, `/laboutik/paiement/payer/`, résolu). La caisse lit depuis `PriceSold` avec
  `filter().first()`.

Limite : Sentry ne voit un doublon que s'il est **lu** par un `get()`. Un doublon de
`ProductSold` lu seulement par des `filter()` ne laisse aucune trace. Avant la contrainte
d'unicité (§7), il faut donc compter les doublons en base (requêtes au §7).

## 3. Appels touchés

### `ProductSold` — tous passent par `obtenir_ou_creer_produit_vendu`

| Appel | Dans une transaction ? |
|---|---|
| `laboutik/views.py` `_creer_lignes_articles` (vente sans cascade) | oui, `atomic()` des fonctions de paiement |
| `laboutik/views.py` `_creer_lignes_articles_cascade` (vente NFC) | oui |
| `laboutik/views.py` `_creer_billets_depuis_panier` (billet vendu en caisse, `event` renseigné) | oui |
| `controlvanne/billing.py` `facturer_tirage` | oui, bloc atomique après les débits de jetons |
| `BaseBillet/services_vente.py` `tarif_vendu_d_un_produit_systeme` (écarts, jetons cadeau) | oui, souvent **sous le verrou des ventes** (`encaisser_vente_stripe`) |
| `BaseBillet/services_refund.py` `get_or_create_pricesold_refund` (vidage, virement reçu) | selon l'appelant (virement : oui) |
| `api_v2/views.py` recharge de portefeuille | non |
| `ApiBillet/serializers.py` `get_or_create_price_sold` (billetterie en ligne) | selon l'appelant |
| `BaseBillet/validators.py` `method_F` (réservation gratuite) | selon l'appelant |
| `BaseBillet/views.py` QR code de paiement (`QRCODE_MA`) | non |
| `Administration/admin_tenant.py` formulaire de réservation admin | non (`ATOMIC_REQUESTS` est coupé) |
| Commandes `launch_payment` et `_demo_data_v2_ventes` | non |

Non modifiés : `preparer_banc_de_charge.py` (contournement du banc, à garder),
`create_test_pos_data.py` (données de démo, un seul processus, `filter()` puis
`create()`), et `BaseBillet/models.py` ~l.3250 (code mort dans une chaîne de caractères).

### Portefeuille du lieu — `WalletService.get_or_create_wallet_tenant`

| Appel | Dans une transaction ? |
|---|---|
| `controlvanne/billing.py` `facturer_tirage` | non (avant le bloc atomique) |
| `laboutik/views.py` vidage de carte | non |
| `fedow_core/services.py` `BankTransferService` (virement reçu) | oui |
| `fedow_core/admin.py` création d'un asset | non |

Les autres `Wallet.objects.get_or_create` ne sont pas concernés : `laboutik/views.py`
`obtenir_wallet_carte_depuis_fedow` cherche par `uuid` (clé primaire, unique) ;
`create_test_pos_data.py` et `bootstrap_fed_asset.py` sont des commandes lancées seules.

## 4. Approche retenue

Une fonction par modèle, appelée par tous les sites :

- `BaseBillet/services_vente.py` `obtenir_ou_creer_produit_vendu(produit, evenement)` ;
- `fedow_core/services.py` `WalletService.get_or_create_wallet_tenant(tenant)` (même nom,
  corps réécrit).

Le même déroulé dans les deux :

1. **Lecture sans verrou.** La ligne existe (tous les appels sauf le premier) : elle est
   rendue tout de suite. Le cas courant ne prend aucun verrou et n'attend personne.
2. **Verrou** `pg_advisory_xact_lock(hashtext(<clé>))` dans un `transaction.atomic()`,
   même calcul de clé que le verrou des ventes (`vente-{schéma}`) :
   - `produit-vendu-{schéma}-{produit.pk}-{event.pk ou "sans-evenement"}` ;
   - `portefeuille-du-lieu-{tenant.pk}-Lieu {schéma}` (table du schéma `public` : la clé
     porte l'identifiant du lieu).
3. **Relecture sous verrou**, puis création si la ligne est toujours absente.

Le verrou dure jusqu'à la fin de la transaction **la plus extérieure**. Appelée dans la
vente, la fonction garde donc le verrou jusqu'au commit de la vente : une seconde caisse
qui vend le même article neuf attend ce commit, puis relit la ligne. C'est exactement ce
que ferait une contrainte d'unicité.

### Doublons déjà en base

- **Portefeuille du lieu : on laisse planter.** La lecture se fait avec `get()`, qui lève
  `Wallet.MultipleObjectsReturned`. Ce portefeuille porte de l'argent : choisir l'un des
  doublons en silence enverrait des crédits sur l'un et des débits sur l'autre. Un humain
  répare (Fedow fait foi, on ne déplace jamais d'argent pour réparer un écart).
- **`ProductSold` : on tolère.** La lecture prend celui au plus petit `uuid`, toujours le
  même. Raison : aucun lecteur ne regroupe par `ProductSold`. Les rapports
  (`laboutik/reports.py`, `comptabilite/rapport.py`, `laboutik/plan_comptable.py`,
  `Administration/recap_quotidien.py`, `BaseBillet/reprise_des_ventes.py`) regroupent par
  `pricesold__productsold__product` ou par ses champs. Les clôtures et l'empreinte lisent
  les `LigneArticle`, qui gardent leur `PriceSold`. Un doublon ne change aucun chiffre.
  Seul effet : un second produit Stripe (`id_product_stripe`) pour la billetterie en
  ligne, sans conséquence sur l'argent. Le seul `ProductSold.objects.get()` du code
  (`ApiBillet/serializers.py`) passe maintenant par la fonction.

## 5. Approches écartées

| Approche | Pourquoi elle est écartée |
|---|---|
| Contrainte d'unicité + migration | Interdit dans ce chantier : la migration échouerait sur ~500 schémas si la production a déjà des doublons. Elle reste l'étape suivante (§7). |
| `INSERT … ON CONFLICT DO NOTHING` | Exige un index unique : même obstacle. |
| `select_for_update()` sur la ligne | On ne peut pas verrouiller une ligne qui n'existe pas encore. |
| Verrou de session `pg_advisory_lock` + `pg_advisory_unlock` | Relâché avant le commit de la vente : la seconde caisse relirait avant que la ligne soit visible, et créerait le doublon. |
| Réessayer après `IntegrityError` | Sans contrainte, aucune erreur n'est levée : le doublon passe. |
| `filter().first()` puis `create()`, sans verrou | Plus de 500, mais les doublons continuent de naître : la future contrainte d'unicité ne pourrait jamais être posée. |
| Prendre le verrou des ventes `vente-{schéma}` | Bloquerait toute la caisse du lieu pendant chaque vente, et ne couvre pas le portefeuille (schéma `public`). |
| Copier le verrou dans chaque site | Interdit par la consigne : une seule fonction par modèle. |

## 6. Risques

- **Interblocage à la toute première création (rare, sans dégât durable).** Le verrou
  n'est pris que si la ligne n'existe pas. Deux cas croisés restent possibles :
  - le produit système « Écart d'encaissement » : `encaisser_vente_stripe` prend le verrou
    des ventes PUIS celui du produit vendu ; `facturer_tirage` prend celui du produit
    vendu PUIS celui des ventes. Si ces deux chemins créent cet écart **pour la première
    fois dans le lieu** au même instant, ils s'attendent mutuellement ;
  - deux paniers qui contiennent les mêmes articles neufs, dans l'ordre inverse ;
  - **hypothèses de la relecture, non vérifiées** (l'ordre exact des verrous côté caisse
    NFC et billetterie en ligne n'a pas été relu) : une tireuse (`select_for_update` des
    jetons, puis verrou du produit vendu) face à une caisse qui ferait l'inverse sur le même
    fût neuf ; un billet (`event_locked`, puis verrou du produit vendu) face à la
    billetterie en ligne.

  PostgreSQL détecte l'interblocage (`deadlock_timeout`, 1 s) et annule l'une des deux
  transactions : une requête en erreur, une seule fois, puis la ligne existe et le verrou
  n'est plus jamais pris. L'ancien code donnait au contraire des 500 permanents.
- **Attente sur un article neuf.** La seconde caisse attend la fin de la vente de la
  première (quelques dizaines de millisecondes), une seule fois par article.
- **Collision de `hashtext`** (32 bits) entre deux clés : deux créations sans rapport
  s'attendent. Probabilité négligeable, aucun dégât.
- **`PriceSold` garde le même motif ailleurs.** `controlvanne/billing.py`,
  `services_refund.py`, `services_vente.py`, `api_v2/views.py` et `admin_tenant.py` font
  encore `PriceSold.objects.get_or_create`. Quand le `ProductSold` est neuf, le nouveau
  verrou sérialise aussi la création du `PriceSold` (même transaction). Le risque reste
  pour un **nouveau tarif** sur un produit déjà vendu. Hors de ce chantier : à traiter de
  la même façon (`obtenir_ou_creer_tarif_vendu`) si le banc le montre.

## 7. Étape suivante (non écrite) : les contraintes d'unicité

Une fois ce code déployé, plus aucun doublon ne naît. On peut alors poser les contraintes,
en deux temps :

1. **Compter les doublons en production** (lecture seule).
   - Portefeuille du lieu (schéma `public`) :
     ```sql
     SELECT origin_id, name, count(*) FROM "AuthBillet_wallet"
     WHERE name LIKE 'Lieu %' GROUP BY origin_id, name HAVING count(*) > 1;
     ```
   - `ProductSold`, dans chaque schéma (boucle sur `Customers_client`) :
     ```sql
     SELECT product_id, event_id, count(*) FROM "<schéma>"."BaseBillet_productsold"
     GROUP BY product_id, event_id HAVING count(*) > 1;
     ```
2. **Traiter les doublons.**
   - Portefeuille : à la main, lieu par lieu, avec Fedow comme référence. Jamais de
     fusion automatique d'argent.
   - `ProductSold` : migration de données qui garde celui au plus petit `uuid`, rattache
     les `PriceSold` des autres à celui-là, puis supprime les autres (aucun argent dessus).
3. **Poser les contraintes.**
   - `ProductSold` : `UniqueConstraint(fields=["product", "event"])` **et**
     `UniqueConstraint(fields=["product"], condition=Q(event__isnull=True))` : en SQL,
     deux `NULL` ne sont jamais égaux, une contrainte simple laisserait passer les
     doublons sans événement.
   - `Wallet` : `UniqueConstraint(fields=["origin", "name"], condition=Q(name__startswith="Lieu "))`
     (les autres portefeuilles partagent le même `origin` et parfois le même nom).
   - Le verrou peut alors rester (il évite l'`IntegrityError`) ou laisser place à
     `get_or_create` + reprise sur `IntegrityError`.

## 8. Plan de test

Fichier : `tests/pytest/test_get_or_create_concurrents.py` (4 tests).

| Test | Vérifie |
|---|---|
| `test_dix_caisses_qui_vendent_un_produit_neuf_creent_un_seul_produit_vendu` | 10 fils, vraies transactions ouvertes 0,3 s → 1 seul `ProductSold` |
| `test_un_produit_vendu_deja_en_double_est_relu_sans_erreur` | 2 doublons existants → pas d'erreur, toujours le plus petit `uuid` |
| `test_dix_tireuses_qui_demarrent_ensemble_creent_un_seul_portefeuille_du_lieu` | 10 fils → 1 seul portefeuille « Lieu … » |
| `test_un_portefeuille_du_lieu_deja_en_double_fait_planter_l_appel` | 2 doublons existants → `MultipleObjectsReturned` (voulu) |

Les tests n'ont pas la marque `django_db` : chaque fil a sa propre connexion et ne voit
que les lignes validées. `transaction=True` est interdit (il viderait la base de dev).
Les données sont donc écrites pour de vrai, avec des noms uniques. Les `ProductSold` sont
supprimés et le produit archivé à la fin ; les portefeuilles de test (schéma `public`,
nom « Lieu test-concurrence-… ») restent en base de dev, car supprimer un portefeuille
fait vérifier les clés de tous les schémas (PIEGES 13.24).

**Vérification par mutation (faite le 2026-12-01)** : avec l'ancien `get_or_create` remis
en tête des deux fonctions, 3 tests échouent (`assert 10 == 1` deux fois,
`ProductSold.MultipleObjectsReturned` une fois) ; seul le test « doublon de portefeuille
qui plante » passe, ce qui est attendu (l'ancien code plantait aussi). Avec le
correctif : 4 tests passent.

Tests existants relancés : voir le CHANGELOG
`CHANGELOG/2026-12-01-get-or-create-concurrents.md`.

**Reste à faire après le commit :** relancer le banc sans le contournement de
`preparer_banc_de_charge.py` (portefeuille et `ProductSold` créés d'avance), pour voir
disparaître les 500 sur `authorize` et sur le paiement en caisse.
