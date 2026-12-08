# CHARGE — hub des mesures de montée en charge

Point d'entrée pour tout agent qui travaille sur la tenue en charge de Lespass : caisse
LaBoutik en festival, billetterie à l'ouverture des ventes, entrées scannées, et le
dimensionnement du serveur (vCPU, RAM, workers).

> **EN PAUSE depuis le 2026-12-02**, jusqu'à la fin du chantier qui débranche l'ancien Fedow.
> **Toutes les mesures faites jusqu'ici passent par l'ancien Fedow (Fedow V1, SQLite)** : le
> moteur V2 de Lespass n'a pas encore été mesuré seul. Voir
> [CONSTATS-2026-12-02-distant.md](CONSTATS-2026-12-02-distant.md) §7.

**Principe :** d'abord mesurer, ensuite corriger seulement ce que les mesures montrent. Les
chantiers de ce hub **mesurent** ; une correction ouvre son propre chantier, dans le hub de
l'app concernée.

## Documents

| Document | Contenu |
|---|---|
| [SPEC.md](SPEC.md) | La spec du banc de mesure : cas de référence (festival de 30 000 personnes), hypothèses H1-H17 relevées dans le code (relues par Fable), chiffres cibles, banc sur la machine hôte, fixtures, scénarios Locust, contrôles, campagnes, décisions à prendre |
| [CONSTATS-2026-12-01.md](CONSTATS-2026-12-01.md) | Première passe : chiffres, lecture, bugs trouvés, pistes d'amélioration (logiciel et matériel), profil `py-spy` des workers (§7) et décision sur `SESSION_SAVE_EVERY_REQUEST` (§7.4) |
| [CONSTATS-2026-12-02-distant.md](CONSTATS-2026-12-02-distant.md) | Banc distant (VPS 4 vCPU, Traefik + CrowdSec, générateur hors du serveur) : CrowdSec ne bannit pas un festival, plafonds par IP (bridge, codes), production contre nouveau code, workers et cœurs, plafond (l'ancien Fedow), course d'horodatage dans l'ancien Fedow, variante sans ancien Fedow en attente |
| [CONSTATS-2026-12-08.md](CONSTATS-2026-12-08.md) | Machine du mainteneur, turbo actif, avec les écrans des tireuses : gabarit « production » (OOM de Celery), Lespass sans plafond (10 vCPU, 21 workers : plafond ~11 ventes/s, l'ancien Fedow sature à 2 vCPU dès C2), ancien Fedow sans plafond (`BANC_CPUSET_FEDOW`, `BANC_FEDOW_WORKERS`) : C3 presque tenu avec Lespass 6 vCPU et l'ancien Fedow ~3 vCPU |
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
| 08 | Premier passage complet et rapport | **Premières mesures faites** le 2026-12-01 (échelle moyenne, gabarits production et 4 vCPU, turbo actif) : voir [CONSTATS-2026-12-01.md](CONSTATS-2026-12-01.md). Mesure profilée à 10 h 40 (§7) : 12 % du CPU dans les poignées de main TLS vers l'ancien Fedow. Banc distant fait dans la nuit du 2026-12-01 au 2026-12-02 (image de production, Traefik + CrowdSec, plafond) : voir [CONSTATS-2026-12-02-distant.md](CONSTATS-2026-12-02-distant.md). Reste : turbo coupé, campagnes K0-K9, **mesure du moteur V2 sans l'ancien Fedow** (variante codée, bloquée par l'ouverture de la caisse) | `benchmark/comptes-rendus/`, `benchmark/distant/` |
| 09 | Deux `get_or_create` concurrents (portefeuille du lieu, `ProductSold`) : verrou `pg_advisory_xact_lock`, une fonction par modèle, sans migration | **Codé et testé** le 2026-12-01, non commité. Reste : relancer le banc sans le contournement, puis les contraintes d'unicité (fiche §7) | [CHANTIER-09-get-or-create-concurrents.md](CHANTIER-09-get-or-create-concurrents.md) |
| 10 | Garder la connexion à l'ancien Fedow ouverte (une session HTTP par processus, cookies refusés, aucun POST renvoyé) | **Fait** le 2026-12-01 (commit b886212d, sauf `fedow_api.py` à ajouter) ; mesuré : −17 % de CPU par requête, vente complète p95 3,5 s → 1,6 s (fiche §5.2) | [CHANTIER-10-connexion-fedow-gardee-ouverte.md](CHANTIER-10-connexion-fedow-gardee-ouverte.md) |
| 11 | La caisse ne charge que les produits du panier (`_extraire_articles_du_panier`, filtre `uuid__in`) | **Fait** le 2026-12-01, non commité ; mesuré : −7 % de CPU par requête, p99 −10 à −15 % (fiche §5.1) | [CHANTIER-11-panier-charge-ses-produits.md](CHANTIER-11-panier-charge-ses-produits.md) |

## Pour la prochaine passe

- Faites le 2026-12-02 : image de production, Traefik + CrowdSec (personne n'est banni).
- **À la reprise** (après le chantier qui débranche l'ancien Fedow) : mesurer le moteur V2 seul,
  `BANC_SANS_ANCIEN_FEDOW=1 banc.sh preparer moyenne`, puis
  `mesurer.py --recharges-par-minute 2` en montant les ventes par minute jusqu'au plafond.

## Bugs trouvés par le banc

Deux `get_or_create` concurrents sans contrainte d'unicité (portefeuille du lieu,
`ProductSold`) donnent des 500 permanents. Détail et contournement :
[CONSTATS-2026-12-01.md §4](CONSTATS-2026-12-01.md). Correction : chantier 09.

## Ce qui est déjà fait ailleurs

- Micro-cache nginx de `/robots.txt` et `/sitemap.xml` (24 h) : `CHANGELOG/2026-11-30-cache-nginx-robots.md`.
  C'est la première marche du cache des pages publiques ; la suite dépend de la campagne K5.

## Ajouter un chantier

1. Créer `CHANTIER-NN-<slug>.md` dans ce dossier (slug court en kebab-case).
2. Mettre à jour le tableau ci-dessus.
3. Le CHANGELOG du chantier va dans `CHANGELOG/AAAA-MM-JJ-<slug>.md`, comme d'habitude.
