# CHANTIER 08 — Boucle locale et fil réseau sur le Pi de la tireuse

**Statut :** ✅ CODÉ le 2026-12-08, non commité. Spec relue par Fable (section 8). Voir
`CHANGELOG/2026-12-08-tireuse-boucle-locale-et-fil-reseau.md`.
**Suite de :** [CHANTIER-07](./CHANTIER-07-latence-ecran-et-lecteur-nfc.md), section 11.
**Périmètre :** le client Pi seulement (`controlvanne/Pi/`). **Aucun changement du serveur ni du
protocole.**

---

## 1. Le problème

La boucle du Pi (`controllers/tibeer_controller.py`, `run()`) fait tout dans un seul fil : lire la
carte, piloter la vanne, **et attendre le serveur**. Pendant un appel réseau, elle ne lit plus la
carte, ne vérifie plus le plafond, et ne peut pas fermer la vanne.

Mesuré le 2026-12-08 (CHANTIER-07 §11) : après un décrochage du Wi-Fi, un `pour_update` a bloqué la
boucle **10,5 s** (connexion neuve + DNS que les délais de `requests` ne bornent pas). Une carte
retirée pendant ce temps n'est vue qu'à la fin : **la vanne reste ouverte ~9 s après le retrait**, le
plafond n'est pas surveillé, l'écran est figé. On ne choisit pas le réseau des lieux (4G, Wi-Fi
partagé) : il faut que la vanne n'en dépende plus.

## 2. Le principe

**Deux fils :**
- **La boucle (fil principal)** : lit la carte, compte le retrait, vérifie le plafond, ouvre et
  ferme la vanne. **Elle n'attend jamais un événement réseau.** Elle les dépose dans une file.
- **L'envoyeur (un fil à part)** : prend les événements de la file **un par un, dans l'ordre**, et
  les envoie au serveur (`client.send_event`). Il est seul à les envoyer.

**Une seule attente réseau reste dans la boucle : `authorize`.** On ne peut pas ouvrir la vanne sans
la réponse. Pendant `authorize`, la vanne est fermée : attendre est sans danger. La relecture de la
carte avant l'ouverture (CHANTIER-07) reste.

## 3. Les règles (ceinture et bretelles)

**R1 — L'ordre des messages ne change pas.** Une seule file, un seul envoyeur, dans l'ordre d'arrivée.
`pour_start`, `pour_update`, `pour_end`, `card_removed` partent dans l'ordre où la boucle les a
décidés, comme aujourd'hui.

**R2 — `authorize` attend que la file soit vide.** Avant chaque `authorize`, la boucle attend que tous
les événements déjà déposés soient partis (ou abandonnés). Sans cette attente, un `pour_end` en retard
de la carte A pourrait arriver **après** le nouvel `authorize` de A, tomber sur la NOUVELLE session
et la clore avec l'ancien volume (plancher D1) : facture fausse. C'est le piège noté au
CHANTIER-05 §6. Pendant cette attente, la vanne est fermée.

**R3 — Pas d'accumulation de `pour_update`.** La boucle ne dépose un `pour_update` que si la file est
vide. Sur un réseau lent, les mises à jour de l'écran sont sautées au lieu de s'empiler. `pour_start`,
`pour_end` et `card_removed` sont toujours déposés.

**R4 — La vanne d'abord, le réseau ensuite.** Comme aujourd'hui : la boucle ferme la vanne, PUIS dépose
`pour_end`. Plus aucun appel réseau entre une décision de fermeture et la fermeture.

**R5 — L'envoyeur ne meurt pas en silence.** Une erreur réseau (`BackendError`) est déjà attrapée et
journalisée. Toute autre erreur pendant un envoi est journalisée avec sa trace (`logger.exception`),
et l'envoyeur passe à l'événement suivant. Un envoyeur mort ne casserait pas la vanne (elle est dans
la boucle), mais l'écran et la facture ne recevraient plus rien. Le fil est `daemon` : il ne bloque
jamais l'arrêt du programme.

**R6 — Arrêt propre, borné.** À l'arrêt (`cleanup()`, SIGTERM) : fermer la vanne **d'abord**, déposer
`pour_end` / `card_removed`, puis attendre que la file se vide **au plus 10 s**. Au-delà, on quitte :
le serveur clôt la session orpheline au badge suivant avec le dernier volume reçu (plancher D1),
comme aujourd'hui quand le réseau manque.

**R7 — Pas de nouvel essai d'envoi.** Un événement en erreur est perdu, comme aujourd'hui. Le serveur
couvre déjà ces pertes (plancher D1 au `card_removed`, clôture des sessions orphelines au badge
suivant). Ajouter des essais compliquerait l'ordre (R1, R2) pour un gain faible.

## 4. Ce qui change dans le code

### 4.1 Nouveau : `network/envoyeur_d_evenements.py` (~70 lignes)

Classe `EnvoyeurDEvenements(client)` :
- `demarrer()` : lance le fil (`threading.Thread(daemon=True)`).
- `envoyer(event_type, uid, volume_ml)` : dépose l'événement, rend la main tout de suite.
- `est_libre()` : vrai si plus rien n'est en attente ni en cours d'envoi (sert à R3).
- `attendre_que_tout_soit_parti(delai_max_s=None)` : attend que la file soit vide (R2, R6) ;
  renvoie faux si le délai est dépassé.
- Le fil : prend un événement, appelle `client.send_event`, journalise. Après un `pour_end`, journalise
  le montant facturé (comme `_end_session_actions` aujourd'hui).
- Compteur « en attente ou en cours » protégé par un `threading.Condition` (bibliothèque standard).
  On n'utilise pas `Queue.join()` : il n'a pas de délai maximal.

### 4.2 `controllers/tibeer_controller.py`

- Constructeur : `TibeerController(rfid, valve, flow_meter, client, envoyeur=None)`. Sans envoyeur
  fourni, il crée un `EnvoyeurDEvenements(client)`. Les tests en passent un faux, synchrone.
- `run()` démarre l'envoyeur au début.
- Tous les `self.client.send_event(...)` deviennent `self.envoyeur.envoyer(...)`, sans `try` (les
  erreurs sont gérées par l'envoyeur).
- `_handle_pouring_loop` : `pour_update` seulement si `self.envoyeur.est_libre()` (R3).
- `_handle_new_session` : `self.envoyeur.attendre_que_tout_soit_parti()` juste avant
  `self.client.authorize(uid)` (R2). `authorize` reste un appel direct.
- `_end_session_actions` : vanne fermée, puis `pour_end` déposé. Le journal du montant facturé passe
  dans l'envoyeur.
- `cleanup()` : R6.
- Le reste ne change pas : compteur de tours, relecture avant ouverture, plafond à chaque tour,
  pause de 2,5 s après un `authorize` en erreur réseau (vanne fermée).

### 4.3 `requests.Session` partagée entre deux fils

`authorize` (fil principal) et `send_event` (envoyeur) utilisent la même `requests.Session`. Elles ne
sont **jamais simultanées** : `authorize` part seulement quand la file est vide (R2), et la boucle ne
dépose rien pendant `authorize`. Pas de verrou ajouté.

### 4.4 `main.py`

Rien à changer : `TibeerController(rfid, valve, flow_meter, client)` crée son envoyeur.

## 5. Tests (`tests/pytest/test_controlvanne_pi_controleur.py`)

- Les tests existants passent un **faux envoyeur synchrone** (même interface, envoie tout de suite) :
  leurs scénarios restent déterministes avec la fausse horloge.
- **Nouveaux tests de l'envoyeur réel (fil) :**
  1. les événements partent dans l'ordre de dépôt ;
  2. `attendre_que_tout_soit_parti` attend la fin des envois, et respecte son délai maximal ;
  3. une exception autre que `BackendError` n'arrête pas l'envoyeur : l'événement suivant part ;
  4. `est_libre()` est faux pendant un envoi.
- **Nouveau test de la propriété clé :** un faux client bloqué sur un `pour_update` (verrou
  `threading.Event`) ; la carte est retirée pendant ce temps ; **la vanne se ferme** alors que
  l'appel réseau n'est pas fini.
- **R2 :** un `authorize` n'est appelé qu'une fois la file vide (faux client qui note l'ordre des
  appels, `pour_end` lent puis `authorize`).
- **R3 :** client lent, plusieurs tours : un seul `pour_update` en attente à la fois.
- Chaque test vu échouer sur une mutation volontaire.

## 6. Hors chantier

- Serveur, protocole, `session_id` dans les messages. R2 ne couvre que les événements encore dans
  la file du Pi ; `session_id` serait la seule vraie parade au risque du §7 (requête abandonnée par
  le Pi mais traitée tard par le serveur). Hors chantier.
- Nouvel essai des événements en erreur (R7).
- Un délai global des appels HTTP (DNS compris) : avec ce chantier, un appel lent ne touche plus la
  vanne ; il retarde seulement l'écran et le badge suivant (vanne fermée).
- L'écouteur de mesure, la sonde, le simulateur DEMO.

## 7. Risques restants

- **Badge suivant retardé** si la file met du temps à se vider (réseau coupé) : jusqu'à la somme des
  délais des événements en attente (`pour_update` 2 s + `pour_end` 6 s + `card_removed` 6 s, plus le
  DNS non borné). Vanne fermée pendant ce temps ; une alerte part dans le journal toutes les 5 s.
- **Requête abandonnée par le Pi mais traitée tard par le serveur** (paquets retardés) : existe déjà
  aujourd'hui, inchangé par ce chantier.
- **Tests de fils :** ils utilisent des `threading.Event` avec des délais courts (pas de `sleep`
  arbitraire) pour rester stables.

## 8. Relecture Fable de la spec (2026-12-08) et ce qui a été codé

Rien de bloquant. Corrections intégrées au code :
- **I1 :** `session_id` n'est pas « inutile » (voir §6) : R2 ne protège pas d'une requête abandonnée
  par le Pi mais traitée tard par le serveur. Risque inchangé par rapport à avant ce chantier.
- **I2 :** aucune erreur ne sort de `_envoyer_maintenant` (`except Exception`, journal « Facture »
  compris). L'indicateur « envoi en cours » est en plus remis à faux dans un `finally` (bretelle : on
  ne peut pas le tester, aucune erreur n'y arrive). Sans ça, un fil d'envoi mort bloquerait la
  tireuse. Avant
  `authorize`, la boucle attend sans fin, mais journalise une alerte toutes les 5 s
  (`DELAI_ENTRE_DEUX_ALERTES_D_ATTENTE_S`).
- **I3 :** quand un `pour_update` est sauté (envoyeur occupé), `last_update_ts` n'est pas touché : il
  part au premier tour où l'envoyeur est libre.
- **I4 :** `cleanup()` est appelé deux fois à l'arrêt (fin de `run()`, puis `main.py`) : drapeau
  `nettoyage_fait`, une seule attente de 10 s (`DELAI_MAX_ATTENTE_A_L_ARRET_S`).
- **I5, I6 :** tests sans hasard de fils : le blocage porte sur `pour_start` (toujours déposé), le
  faux lecteur libère l'envoi à sa dernière lecture ; R2 et R3 testés avec un faux envoyeur
  synchrone qui note l'ordre ; le faux envoyeur partage la gestion d'erreur du vrai
  (`_envoyer_maintenant`).
- **M1 :** un seul verrou (`threading.Condition`) pour la liste d'attente et l'indicateur.

Fichiers : `network/envoyeur_d_evenements.py` (nouveau), `controllers/tibeer_controller.py`,
`network/backend_client.py` (commentaire), `controlvanne/README.md` (schéma de boucle),
`tests/pytest/test_controlvanne_pi_controleur.py` et `tests/pytest/test_controlvanne_pi_lenteurs_reseau.py`
(36 tests, voir §10 pour les mutations).

**À faire sur le Pi :** vérifier qu'aucune ligne « Evenements encore en attente » n'apparaît en usage
normal, et refaire un retrait de carte pendant un décrochage (ou en coupant le réseau) : la vanne doit
se fermer en ~0,6 s.

## 9. Banc de charge : dix tireuses et leurs écrans (2026-12-08)

Le banc de charge (`benchmark/`, scénario S5) faisait déjà tourner les tireuses de l'échelle
`moyenne` (10) en HTTP, avec le reste de la charge (caisses, web). Ajouté :
- **les écrans** : chaque tireuse ouvre le WebSocket de son kiosk (`benchmark/locust/ecran_tireuse.py`)
  et le compte rendu mesure le temps entre l'envoi d'un `pour_update` et l'arrivée du message
  (ligne « S5 tireuses — écran (WebSocket) »), avec les messages perdus ;
- **le Pi d'aujourd'hui** : `card_removed` part toujours juste après `pour_end`
  (`VERSION_DES_SCENARIOS = "3"`).
Essai du module écran contre le serveur de dev (image Locust) : 5 messages reçus en 67 à 71 ms,
un envoi sans message compté perdu au bout de 3 s.

**Banc complet lancé le 2026-12-08** (`2026-12-08-2011-e51db5e1`, échelle `moyenne` : 108 caisses,
10 tireuses avec leurs écrans, 20 visiteurs, 600 s, gabarit production, **turbo actif** comme toutes
les relances du 2026-12-01) :

| Tireuses (p95 / erreurs) | 2026-12-01 (3 relances festival) | 2026-12-08 |
|---|---|---|
| `authorize` | 4 000 ms / 41 à 76 | 1 200 ms / 2 |
| `pour_update` | 1 000 ms (délai du Pi) / 614 à 859 | 780 ms / 134 sur 3 069 (4 %) |
| `pour_end` | 3 000 ms / 92 à 121 | 1 300 ms / 17 sur 468 (délai de 3 s) |
| Écran (WebSocket) | non mesuré | 760 ms (p99 3,9 s) / 1 message perdu sur 3 069 |

Le mieux vient du code serveur changé entre-temps (caisse allégée), pas du Pi : le banc n'a pas de
vrai Pi. La caisse ne tient toujours pas sous la charge complète (vente complète p95 8,4 s). Celery a
été tué une fois par manque de mémoire (`charge_django` à sa limite de 2 300 Mo) : jamais vu le
2026-12-01, où la RAM touchait déjà 2 200 à 2 300 Mo.

## 10. Relecture du code par Fable (effort xhigh) et Opus (effort max), Pi simulés (2026-12-08)

Les deux relectures, menées sans se voir, concluent pareil : aucun bug de logique sur la vanne,
l'ordre des événements ou la facture. Elles ont relevé, et c'est corrigé :
- **un test instable** (`test_la_vanne_se_ferme_au_retrait_pendant_qu_un_envoi_est_bloque`, 1 à 5
  échecs sur 20) : il supposait le fil d'envoi déjà entré dans l'envoi bloqué. Le faux lecteur attend
  maintenant `envoi_bloque_commence`. 20 passages de suite verts ;
- **le fil d'envoi pouvait mourir** sur une réponse JSON qui n'est pas un objet (`resultat.get` hors du
  `try`) : le journal « Facture » est dans le `try` (test F) ;
- **un second signal pendant l'attente d'arrêt** sautait `valve.cleanup()` et `flow_meter.cleanup()` :
  ils sont dans un `finally` ;
- **la `requests.Session` partagée** : commentaire dans `BackendClient.authorize` (sûre seulement parce
  que la boucle appelle `authorize` file vide) ;
- **les règles R2 et R6 n'étaient gardées par aucun test** : les prototypes d'Opus sont versés dans
  `tests/pytest/test_controlvanne_pi_lenteurs_reseau.py` (13 tests, sans sleep arbitraire : rendez-vous
  par `threading.Event`), plus un test du plafond pendant un envoi bloqué.

Mutations vues échouer (36 tests) : file inversée, `pour_start`/`pour_update`/`pour_end` dans la
boucle, pas d'attente avant `authorize`, attente bornée (`while` → `if`), arrêt sans borne,
`last_update_ts` touché quand le `pour_update` est sauté, pas de pause ni de nouvel essai après un
`authorize` en erreur, plafond contrôlé seulement envoyeur libre, pas de `notify_all` après un envoi.
Non testables : le `finally` de l'envoyeur (aucune erreur n'y arrive), la fermeture de la vanne en
tête de `cleanup()` (`_handle_card_removal` la ferme aussi).

**Pi simulés** (`benchmark/pi_simule/`) : le vrai contrôleur, le vrai envoyeur et le vrai client HTTP,
du faux matériel (lecture 60 ms), contre le serveur de dev à travers un relais TCP dégradé. 3 Pi,
90 s, 50 ms de latence, décrochage de 3 s toutes les 15 s :

| | Code d'avant (e51db5e1) | Code de ce chantier |
|---|---|---|
| Retrait → fermeture (médiane / max) | 0,43 / 1,45 s | 0,44 / 0,48 s |
| Plus long trou de lecture, vanne ouverte | 3,78 s | 0,16 s |

Les bancs des deux relecteurs (faux serveur local, DNS qui pend, 10 tireuses) disent la même chose :
jusqu'à 10,18 s de vanne ouverte après le retrait avec l'ancien code, 0,71 s au plus avec le nouveau.
Coût connu de R2 (§7) : quand les événements pendent, le badge suivant attend que la file se vide
(médiane 2,8 s, vanne fermée).

**Corrigé côté serveur (même jour) :** un `pour_update` abandonné par le Pi mais traité tard, après
le `pour_end`, réécrivait `volume_end_ml` / `volume_delta_ml` d'une session close et poussait
« Tirage en cours » sur l'écran de fin. Il passe maintenant par
`filter(pk=…, ended_at__isnull=True).update(…)` : session close, rien n'est écrit ni poussé
(test `TestPourUpdateEnRetard`, mutation vue). La facture n'était pas touchée.

**Restent ouverts :**
- **banc serveur :** `make bench` (S5 + écrans) pas encore lancé. Mesure du 2026-12-01 sous charge de
  festival (108 caisses) : `pour_update` p95 à 1 s, soit le délai du Pi ;
- **sur le vrai Pi :** CHANGELOG, test 2 (règle `nft` qui jette les paquets, pas `blackhole`).

