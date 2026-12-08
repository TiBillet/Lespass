# Banc de charge : écrans des tireuses mesurés / Load bench: tap screens measured

**Date :** 2026-12-08
**Migration :** Non

## Resume / Summary
**Quoi / What :** dans le banc de charge (`benchmark/`), chaque tireuse du scénario S5 ouvre le WebSocket de son écran, comme le Chromium du Pi, et mesure le temps entre l'envoi d'un `pour_update` et l'arrivée du message sur l'écran. Le compte rendu a une nouvelle ligne « S5 tireuses — ecran (WebSocket) » ; un message qui n'arrive pas compte comme une erreur. Le scénario S5 suit aussi le Pi d'aujourd'hui : `card_removed` part toujours juste après `pour_end` (version 3 des scénarios).
/ Each S5 bench tap opens its screen WebSocket and measures pour_update → screen message latency; missing messages are errors. S5 now always sends card_removed after pour_end (scenario version 3).

**Pourquoi / Why :** mesurer, avec dix tireuses et le reste de la charge d'un festival, si les écrans suivent les tirages, et en combien de temps (enquête de `TECH_DOC/SESSIONS/CONTROLVANNE/CHANTIER-07` et `CHANTIER-08`).
/ Measure whether tap screens keep up under festival load.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `benchmark/locust/ecran_tireuse.py` | Nouveau : session kiosk, client WebSocket minimal (bibliothèque standard, gevent), latence et messages perdus |
| `benchmark/locust/locustfile.py` | S5 : ouverture de l'écran (`BANC_ECRANS_TIREUSES`, 1 par défaut), mesure de chaque `pour_update`, `card_removed` toujours |
| `benchmark/scripts/mesurer.py` | Ligne « S5 tireuses — ecran (WebSocket) » ; `VERSION_DES_SCENARIOS = "3"` |
| `benchmark/README.md` | Sections « Les ecrans des tireuses (S5) » et « Les Pi simules » ; variables `BANC_CPUSET_FEDOW` et `BANC_FEDOW_WORKERS` |
| `benchmark/docker-compose.charge.yml`, `benchmark/fedow/start_banc_fedow.sh` | Cœurs (`BANC_CPUSET_FEDOW`, `10-11` par défaut) et workers Gunicorn (`BANC_FEDOW_WORKERS`, 5 par défaut) de l'ancien Fedow réglables, pour le mesurer sans plafond |
| `TECH_DOC/SESSIONS/CHARGE/CONSTATS-2026-12-08.md` | Nouveau : mesures du 2026-12-08 (gabarit production, Lespass et ancien Fedow sans plafond) |
| `benchmark/pi_simule/preparer.py` | Nouveau : tireuses « Pi simule N », clés API et cartes approvisionnées, **dans la base de dev** (refuse si `DEBUG` est faux) |
| `benchmark/pi_simule/pi_simule.py` | Nouveau : le vrai code du Pi avec du faux matériel, à travers un relais TCP qui ajoute latence et décrochages ; `--code-du-pi` pour comparer deux versions |

---

## Comment tester (a la main) / Manual test
1. `make bench ARGS="--duree 300"` (banc préparé à l'échelle `moyenne` : 10 tireuses).
2. Ouvrir le compte rendu `benchmark/comptes-rendus/<identifiant>.html`.
3. Attendu : ligne « S5 tireuses — ecran (WebSocket) » avec un p95 sous 1 s, et aucune issue « ecran : … » ni erreur « message de l'ecran perdu ».
4. `BANC_ECRANS_TIREUSES=0` : la ligne disparaît, les tireuses servent comme avant.
- Essai unitaire fait le 2026-12-08 : module écran contre le serveur de dev, 5 messages en 67-71 ms, perte détectée.
- Pi simulés, 2026-12-08 (3 Pi, 90 s, 50 ms, décrochage de 3 s toutes les 15 s) : trou de lecture vanne ouverte 0,16 s (3,78 s avec le code d'avant CHANTIER-08), retrait → fermeture au plus 0,48 s (1,45 s avant).
