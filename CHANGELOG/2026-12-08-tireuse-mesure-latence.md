# Tireuse : mesurer la latence de l'écran / Tap: measure screen latency

**Date :** 2026-12-08
**Migration :** Non

## Resume / Summary
**Quoi / What :**
- **Journal du Pi** : chaque événement envoyé au serveur (`pour_start`, `pour_update`, `pour_end`, `card_removed`) écrit sa durée et son issue. Succès : `Event pour_update : HTTP 200 en 87 ms (volume 123.4 ml)`. Échec : `Event pour_update impossible apres 1003 ms (ReadTimeout, delai 1.0 s) : …`. Le journal sort sur la console, donc dans journald (`journalctl -u tibeer -f`), donc dans la supervision.
- **Journal du serveur** : une ligne par événement, avec la durée de la vue et la part de l'envoi WebSocket. `Event pour_update tireuse=… traite en 38 ms (dont envoi WebSocket 7 ms)`.
- **Sonde** `controlvanne/Pi/tests/sonde_latence_ecran.py` : mesure le temps entre l'envoi d'un événement et l'arrivée du message sur le WebSocket de l'écran, sans aucun effet en base (`card_removed` avec un UID inventé).

/ Pi log: each event logs its duration and outcome (error type on failure). Server log: one line per event with view time and WebSocket send time. Probe script measuring event → WebSocket latency, with no DB effect.

**Pourquoi / Why :** en test réel (prod coop, Pi 4 en filaire), l'écran mettait très longtemps à se mettre à jour, et parfois jamais. Ces trois mesures disent où le temps se perd, en les croisant avec le journal d'accès de Traefik.
/ In a real test the screen updated very slowly, sometimes never. These measures locate the delay, cross-checked with Traefik's access log.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `controlvanne/Pi/network/backend_client.py` | `send_event` : durée, statut HTTP, type d'erreur dans le journal |
| `controlvanne/viewsets.py` | `_push_ws_kiosk` renvoie sa durée ; `_journaliser_la_duree_de_l_event` ; une ligne de journal par événement |
| `controlvanne/Pi/tests/sonde_latence_ecran.py` | Nouveau : sonde de latence (bibliothèque standard + requests) |

---

## Comment lire les mesures / How to read the measures

| Ce qu'on voit | Ce que ça veut dire |
|---|---|
| Pi : `ReadTimeout` ou durée longue ; serveur : « traite en » court ; Traefik : durée longue | La requête a attendu avant d'être traitée (file d'attente des workers) |
| Pi : `ConnectTimeout` / `ConnectionError` ; Traefik : rien | Réseau entre le Pi et le serveur |
| Serveur : « dont envoi WebSocket » long | Redis ou channels_redis bloque |
| Tout est rapide, mais l'écran est en retard | Daphne, le WebSocket, ou le Chromium du Pi |

## Comment tester (a la main) / Manual test

### Test 1 — journal du Pi
1. Sur le Pi : `journalctl -u tibeer -f`.
2. Badger une carte et tirer.
3. Attendu : une ligne `Event pour_update : HTTP 200 en N ms` par seconde.

### Test 2 — sonde (tireuse au repos !)
1. Sur le Pi : `cd ~/tibeer/controlvanne/Pi && .venv/bin/python tests/sonde_latence_ecran.py 30`
2. Attendu : une ligne par essai (durée HTTP, délai jusqu'à l'écran), puis médiane, 95 % et maximum.
3. En dev le 2026-12-08 : médiane 83 ms, maximum 86 ms, 0 perdu ; serveur 38 ms dont 7 ms d'envoi WebSocket.
- Chaque essai remet l'écran en attente : ne pas lancer pendant un service.
- Ailleurs que sur le Pi : passer `SERVER_URL`, `API_KEY`, `TIREUSE_UUID` (et `SSL_VERIFY=false` en dev) en variables d'environnement.

### Test 3 — journal du serveur
- En prod, dans la supervision (flux `conteneurs`, conteneur Lespass) : chercher `traite en`.
