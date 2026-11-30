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
| — | Spec du banc (version 3) | Écrite le 2026-11-30, relue deux fois par Fable (dont une sur toute la stack) ; décisions prises sauf **D12** | [SPEC.md](SPEC.md) |
| 01 | Pile du banc (compose `charge`, limites par conteneur, TLS, relevés, instantané) | À faire | _à créer_ |
| 02 | Ancien Fedow du banc (Fedow V1 réel sur SQLite, `tc netem`) | À faire | _à créer_ |
| 03 | Faux Stripe à état (webhooks signés, `STRIPE_API_BASE`) | À faire | _à créer_ |
| 04 | Fixtures (`preparer_banc_de_charge` + argent par les vrais parcours) | À faire | _à créer_ |
| 05 | Scénarios Locust (caisse, tireuses, billetterie, recharges, entrées, WebSockets) | À faire | _à créer_ |
| 06 | Outils de contrôle manquants | À faire | _à créer_ |
| 07 | Dossier `benchmark/`, `make bench*`, historique JSON et comptes rendus HTML | À faire | _à créer_ |
| 08 | Premier passage complet et rapport | À faire | _à créer_ |

## Ce qui est déjà fait ailleurs

- Micro-cache nginx de `/robots.txt` et `/sitemap.xml` (24 h) : `CHANGELOG/2026-11-30-cache-nginx-robots.md`.
  C'est la première marche du cache des pages publiques ; la suite dépend de la campagne K5.

## Ajouter un chantier

1. Créer `CHANTIER-NN-<slug>.md` dans ce dossier (slug court en kebab-case).
2. Mettre à jour le tableau ci-dessus.
3. Le CHANGELOG du chantier va dans `CHANGELOG/AAAA-MM-JJ-<slug>.md`, comme d'habitude.
