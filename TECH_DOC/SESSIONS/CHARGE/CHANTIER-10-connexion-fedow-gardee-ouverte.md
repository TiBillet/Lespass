# Chantier 10 — Garder la connexion à l'ancien Fedow ouverte

**Date :** 2026-12-01
**Statut :** codé, testé et mesuré (§5.2) : −17 % de CPU par requête, p95 de la vente complète de 3,5 s à 1,6 s.

## 1. Le problème

Le profil `py-spy` du banc (CONSTATS-2026-12-01 §7) montre que **12,4 % du processeur** des
workers Gunicorn part dans `ssl_wrap_socket`, c'est-à-dire dans la poignée de main TLS.

Cause : `_get` et `_post` (`fedow_connect/fedow_api.py`) créaient un `requests.Session()` neuf
à chaque appel, puis le fermaient. Chaque appel à l'ancien Fedow ouvrait donc une connexion
TCP et refaisait une poignée de main TLS complète. Une vente FED fait 3 appels, donc 3
poignées de main. En production, l'ancien Fedow est sur un autre serveur : chaque poignée de
main coûte aussi plusieurs allers-retours réseau.

## 2. Le changement

Une seule session HTTP par processus, `SESSION_HTTP_VERS_FEDOW`, au niveau du module.
`_get` et `_post` passent par elle. `timeout` et `verify` restent passés à chaque appel.

| Point | Choix | Raison |
|---|---|---|
| Portée | Une session par processus (worker Gunicorn, enfant Celery, Daphne) | Gunicorn tourne sans `--preload` : la première connexion s'ouvre dans l'enfant, jamais partagée entre processus |
| Lieux | Une session pour tous les lieux | Un seul domaine Fedow. L'Api-Key, le portefeuille et la signature passent dans les en-têtes de chaque appel : rien d'un lieu n'est rangé dans la session |
| Cookies | Tous refusés (`DefaultCookiePolicy(allowed_domains=[])`) | Une session renvoie les cookies reçus : le cookie reçu pendant l'appel d'un lieu repartirait avec l'appel d'un autre |
| Nouvel essai | Une fois. Connexion impossible à ouvrir : toutes méthodes. Connexion coupée après l'envoi : **GET seulement** | Voir §3 |

## 3. Pas de double débit

Une connexion gardée ouverte peut être fermée par le proxy (Traefik) au moment où on la
réutilise. urllib3 vérifie la connexion avant de la réutiliser, donc la fenêtre est très
courte, mais elle existe.

urllib3 range les erreurs en deux familles (`Retry._is_connection_error`,
`Retry._is_read_error`) :

- **Connexion impossible à ouvrir** (`ConnectTimeoutError`, `NewConnectionError`) : la demande
  n'est jamais partie. Un nouvel essai est sans risque, même pour un POST.
- **Erreur après l'envoi** (`ProtocolError`, `ReadTimeoutError`) : Fedow a peut-être traité la
  demande. Nouvel essai pour **GET seulement**. Un POST (débit, recharge, création) n'est
  **jamais** renvoyé : `requests.exceptions.ConnectionError` remonte, comme pour une coupure
  réseau. C'est le comportement d'avant, inchangé.
- Toute autre erreur (TLS refusé, etc.) : pas de nouvel essai.

**Pas de `try/except` autour de l'appel.** Un `except` qui renverrait un POST est
exactement le double débit à éviter. Un `except` qui avalerait l'erreur cacherait une vente
non confirmée. L'erreur remonte, et l'appelant la traite comme aujourd'hui.

**Effet de bord accepté :** un GET qui dépasse son délai est essayé une deuxième fois. Quand
Fedow est très lent, l'attente d'une lecture peut donc doubler.

## 4. Tests

`tests/pytest/test_fedow_connexion_gardee_ouverte.py` : 5 tests, sans base de données ni
vrai Fedow. Un petit serveur HTTP local joue l'ancien Fedow et note chaque requête.

| Test | Mutation qui le fait échouer |
|---|---|
| `_get` et `_post` passent par la session partagée | `requests.Session().get(` dans `_get` |
| Deux appels réutilisent la même connexion TCP | — (vérifie le keep-alive de la session) |
| Les cookies sont refusés | retrait de `set_policy` |
| Un GET coupé après l'envoi est renvoyé une fois | `read=0` |
| Un POST coupé après l'envoi n'est **jamais** renvoyé (Fedow le reçoit une seule fois) | `allowed_methods` avec `POST` |

Chaque mutation a été vérifiée : seul le test attendu échoue. Tests existants qui passent par
`fedow_api` : 194 passés (9 fichiers caisse et ancien Fedow). `manage.py check` : OK.

## 5. Mesure avant / après

Charge ciblée sur la caisse, donc sur les appels à l'ancien Fedow : gabarit « production »,
3 ventes par minute et par terminal (324 ventes/min), sans tireuses ni visiteurs web, 10 min,
turbo actif, sans profileur.

`make bench ARGS="--accepter-turbo --sans-tireuses --visiteurs 0 --ventes-par-minute 3"`

- Avant : `benchmark/resultats/2026-12-01-1228-f60cc57a.json` (ancien code : mêmes PID de
  workers du début à la fin de la mesure, le changement a été écrit après leur démarrage).
- Après : `benchmark/resultats/2026-12-01-1241-f60cc57a.json`.

### 5.1 Résultats

**Le processeur : −18 % par requête, à débit égal.** C'est la mesure fiable.

| Régime établi (90 s à 540 s) | Avant | Après |
|---|---|---|
| CPU moyen de la pile Lespass (plafond 200 %) | 177 % | **142 %** |
| Requêtes HTTP servies par seconde | 26,9 | 26,5 |
| CPU par requête | 66 ms | **54 ms (−18 %)** |
| Relevés où la pile a du CPU libre (< 100 %) | 2 / 91 | **23 / 91** |
| Ventes servies par seconde (visé 5,4) | 5,31 | 5,37 |
| Erreurs, processus tués | 0, 0 | 0, 0 |

**L'ancien Fedow ne voit pas de différence** (son journal d'accès, même fenêtre) : 5 811 contre
5 664 requêtes, même part de GET (69 %), aucun 5xx, temps de réponse p50 60 / 62 ms, p95
141 / 164 ms. Aucun GET n'a donc été renvoyé en masse. Son CPU **max** monte (123 % → 167 %)
à cause des vagues décrites ci-dessous, pas de la charge totale.

**Les temps de réponse ne sont pas comparables entre ces deux mesures.**

| Vente complète | Avant | Après |
|---|---|---|
| p50 | 1,7 s | 5,7 s |
| p95 | 14 s | 9,1 s |
| p99 | 15 s | 13 s |

Dans la mesure « après », les 108 terminaux se sont calés **en vagues** : toutes les 20 s
(le rythme de 3 ventes par minute), la pile tombe à environ 40 % de CPU pendant 5 s, puis
reçoit une rafale. Une rafale fait attendre tout le monde en même temps : la médiane monte,
la queue de distribution (p95, p99) baisse. La mesure « avant » n'a pas eu ces vagues. Le
générateur (`constant_pacing` dans `benchmark/locust/locustfile.py`) garde la phase de chaque
terminal d'une vente à l'autre : l'ordre d'arrivée au démarrage décide donc des vagues pour
toute la mesure. C'est un défaut du générateur, pas du code mesuré.

Décision du mainteneur : ajouter un aléa au rythme des terminaux, puis refaire la paire (§5.2).

### 5.2 Paire avec aléa : la mesure de référence

Le générateur tire chaque intervalle entre deux ventes entre 16 et 24 s (±20 % autour de
20 s, `rythme_fixe_avec_alea` dans `benchmark/locust/locustfile.py`) : aucune vague ne se forme.
Version des scénarios : 2 (les deux mesures sont notées « 1 » : la version a été changée
juste après elles). Mêmes réglages qu'au §5.

- Avant : `benchmark/resultats/2026-12-01-1530-b886212d.json`. L'ancien `fedow_api.py` a été
  remis le temps du démarrage des workers, puis le nouveau restauré ; mêmes PID de workers du
  début à la fin.
- Après : `benchmark/resultats/2026-12-01-1542-b886212d.json`.

| p50 / p95 / p99 | Avant | Après |
|---|---|---|
| Vente complète (3 requêtes) | 960 ms / 3,5 s / 8,2 s | **560 ms / 1,6 s / 5,4 s** |
| `payer` NFC (appelle l'ancien Fedow) | 730 ms / 1,8 s / 3,3 s | **440 ms / 950 ms / 2,2 s** |
| `payer` espèces | 270 ms / 1,1 s / 2,7 s | **150 ms / 410 ms / 1,7 s** |
| `moyens_paiement` | 160 ms / 1,1 s / 2,7 s | **84 ms / 480 ms / 1,7 s** |
| `lire_nfc` | 98 ms / 1,0 s / 2,6 s | **42 ms / 420 ms / 1,7 s** |

| Régime établi (90 s à 540 s) | Avant | Après |
|---|---|---|
| CPU moyen de la pile Lespass | 159 % | **130 %** |
| CPU par requête | 60 ms | **50 ms (−17 %)** |
| Ventes servies par seconde (visé 5,4) | 5,26 | 5,30 |
| Erreurs, processus tués | 0, 0 | 0, 0 |
| Ancien Fedow (journal d'accès) : requêtes, 5xx, p50 / p95 | 5 647, 0, 58 / 133 ms | 5 596, 0, 55 / 124 ms |

Contrôles : `verify_integrity` passe sur les 3 festivals, dans les deux mesures.
`verify_transactions` montre l'écart connu des recharges en espèces (218 500, 17 800 et
17 100 centimes, CONSTATS §4 point 3), identique avant et après.

**Lecture :**
- Le gain dépasse le CPU économisé : **toutes** les requêtes vont plus vite, même celles qui
  n'appellent pas l'ancien Fedow (espèces, `moyens_paiement`, `lire_nfc` : p95 divisé par 2,4).
  Le CPU libéré raccourcit la file d'attente des 5 workers, pour tout le monde.
- `payer` NFC passe sous le seuil D1 au p95 (1 s), à 3 ventes par minute et par terminal, avec
  le gabarit production. Pas la vente complète (1,6 s).
- L'ancien Fedow reçoit le même trafic et répond aussi vite : aucun GET renvoyé en masse.
- Turbo actif : chiffres optimistes, comme toutes les mesures du 2026-12-01.

**Les vagues pesaient aussi sur les mesures précédentes.** Avec l'ancien code, la même charge
donne une vente complète à 3,5 s au p95 avec l'aléa (15 h 30), contre 14 s sans aléa
(12 h 28). Les mesures sans aléa (CONSTATS §2 et §7) surestiment donc les temps de réponse.

## 6. Reste à faire

- Vérifier en production que Traefik garde bien les connexions ouvertes (délai d'inactivité
  par défaut : 180 s).
- `tc netem` (K4) : la latence réseau vers l'ancien Fedow rendra le gain plus visible.
