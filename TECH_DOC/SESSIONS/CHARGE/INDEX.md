# CHARGE — hub des mesures de montée en charge

Point d'entrée pour tout agent qui travaille sur la tenue en charge de Lespass : caisse
LaBoutik en festival, billetterie à l'ouverture des ventes, entrées scannées, et le
dimensionnement du serveur (vCPU, RAM, workers).

**Principe :** d'abord mesurer, ensuite corriger seulement ce que les mesures montrent. Les
chantiers de ce hub **mesurent** ; une correction ouvre son propre chantier, dans le hub de
l'app concernée.

## Documents

| Document | Contenu |
|---|---|
| [SPEC.md](SPEC.md) | La spec du banc de mesure : cas de référence (festival de 30 000 personnes), hypothèses H1-H17 relevées dans le code (relues par Fable), chiffres cibles, banc sur la machine hôte, fixtures, scénarios Locust, contrôles, campagnes, décisions à prendre |
| [ORIGINE-fiche-todo-2026-09-30.md](ORIGINE-fiche-todo-2026-09-30.md) | La fiche d'idée d'origine (`TODO/`), gardée telle quelle |

## Chantiers

| # | Chantier | Statut | Fiche |
|---|---|---|---|
| — | Spec du banc (version 3) | Écrite le 2026-11-30, relue deux fois par Fable (dont une sur toute la stack) ; toutes les décisions prises (D12 accordée le 2026-12-01) | [SPEC.md](SPEC.md) |
| 01 | Pile du banc (compose `charge`, limites par conteneur, TLS, relevés, instantané) | **Fait** (2026-12-01) : pile, TLS, IP fixe de Django, instantané SQL et rechargement depuis zéro | `benchmark/docker-compose.charge.yml`, `benchmark/scripts/banc.sh` |
| 02 | Ancien Fedow du banc (Fedow V1 réel sur SQLite, `tc netem`) | **Fait en partie** : instance dédiée réelle sur SQLite (2 vCPU, 2 Go). Reste : `tc netem` (K4), mesure du `fsync` | `benchmark/fedow/` |
| 03 | Faux Stripe à état (webhooks signés, `STRIPE_API_BASE`) | **Fait** : sessions payées, montants calculés, webhooks aux deux serveurs (Fedow : signé) ; `STRIPE_API_BASE` dans Lespass et l'ancien Fedow (branche `benchmark`) | `benchmark/faux_stripe/` |
| 04 | Fixtures (`preparer_banc_de_charge` + argent par les vrais parcours) | **Fait** : échelles petite / moyenne / complète ; argent par recharge en ligne (FED) et en caisse (TLF). Reste : événements et billets (S4, S7) | `Administration/management/commands/preparer_banc_de_charge.py`, `benchmark/locust/construire_argent.py` |
| 05 | Scénarios Locust (caisse, tireuses, billetterie, recharges, entrées, WebSockets) | **Fait en partie** : S1 caisse, S5 tireuses, S6 web anonyme. Reste : S2, S3, S4, S7, S8 pendant la mesure | `benchmark/locust/` |
| 06 | Outils de contrôle manquants | **Fait en partie** : `verify_integrity`, `verify_transactions` (lecture du nombre d'erreurs), processus tués. Reste : chaîne `LigneArticle`, rapprochement des soldes et de l'ancien Fedow | `benchmark/scripts/mesurer.py` |
| 07 | Dossier `benchmark/`, `make bench*`, historique JSON et comptes rendus HTML | **Fait** : `make turbo-off/on`, `bench-preparer`, `bench`, `bench-recharger`, `bench-rendre`, `bench-arreter` ; comparaison automatique avec la relance précédente | `benchmark/README.md` |
| 08 | Premier passage complet et rapport | **Premières mesures faites** le 2026-12-01 (échelle moyenne, gabarits production et 4 vCPU, turbo actif) : chiffres dans `CHANGELOG/2026-12-01-banc-de-charge.md`. Reste : turbo coupé, image de production, Traefik + CrowdSec, campagnes K0-K9 | `benchmark/comptes-rendus/` |

## Pour la prochaine passe (demandes du mainteneur, 2026-12-01)

- Mesurer avec l'**image de production** `tibillet/lespass:latest` (`BANC_IMAGE_LESPASS`), pas
  l'image de dev.
- Mettre **Traefik + CrowdSec** devant, comme en production : vérifier que personne n'est banni
  par erreur (100 terminaux d'un même lieu, souvent derrière une seule IP), et ajouter des
  scénarios si besoin.

## Bugs trouvés par le banc (à corriger dans l'application, hors de ce hub)

Ces bugs ne se voient qu'avec plusieurs requêtes en même temps. Le banc les contourne dans
ses fixtures, pour mesurer le reste ; il ne les corrige pas.

1. **Portefeuille du lieu en double.** `WalletService.get_or_create_wallet_tenant`
   (`fedow_core/services.py`) fait un `get_or_create` sur `Wallet(origin, name)`, sans
   contrainte d'unicité en base. Dix tireuses qui démarrent en même temps ont créé **3**
   portefeuilles « Lieu festival-01 ». Ensuite, **chaque** appel d'une tireuse du lieu répond
   500 (`MultipleObjectsReturned`), jusqu'à une réparation à la main. Contournement du banc :
   les fixtures créent le portefeuille du lieu.
2. **Photo d'article vendu en double.** `_creer_lignes_articles_cascade`
   (`laboutik/views.py`) fait un `get_or_create` sur `ProductSold(product, event=None)`, sans
   contrainte d'unicité. La première vente d'un article sur deux terminaux à la fois en crée
   deux. Ensuite, **chaque** paiement de cet article répond 500 (253 ventes refusées en 10 min,
   mesure du 2026-12-01 à 06 h 36, retirée de l'historique).
   En production, un article ajouté pendant un festival y est exposé. Le même motif existe
   dans `controlvanne/billing.py`, `api_v2/views.py`, `BaseBillet/services_refund.py`, etc.
   Contournement du banc : les fixtures créent un `ProductSold` par article.
3. **Écart connu de `verify_transactions`** (pas un effet de la charge) : sur le jeton
   « Monnaie locale » du portefeuille du lieu, l'écart vaut exactement la somme des recharges
   en espèces du festival. `creer_recharge` ne débite pas l'émetteur, et le contrôleur
   s'attend à ce débit.

## Ce qui est déjà fait ailleurs

- Micro-cache nginx de `/robots.txt` et `/sitemap.xml` (24 h) : `CHANGELOG/2026-11-30-cache-nginx-robots.md`.
  C'est la première marche du cache des pages publiques ; la suite dépend de la campagne K5.

## Ajouter un chantier

1. Créer `CHANTIER-NN-<slug>.md` dans ce dossier (slug court en kebab-case).
2. Mettre à jour le tableau ci-dessus.
3. Le CHANGELOG du chantier va dans `CHANGELOG/AAAA-MM-JJ-<slug>.md`, comme d'habitude.
