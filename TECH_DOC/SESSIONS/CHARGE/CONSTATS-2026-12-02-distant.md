# Constats du banc de charge — banc distant (nuit du 2026-12-01 au 2026-12-02)

Deuxième passe, sur un **vrai serveur**, derrière **Traefik + CrowdSec**, comme en production.
Les JSON sont dans `benchmark/distant/resultats/`, les données brutes de Locust dans
`benchmark/distant/bruts/`, les comptes rendus HTML sur le serveur
(`~/banc/Lespass/benchmark/comptes-rendus/`).

> **À LIRE AVANT TOUT CHIFFRE : toutes ces mesures passent par l'ancien Fedow (Fedow V1,
> SQLite).** 80 % des cartes sont en FED : chaque vente FED fait des appels HTTP à l'ancien
> Fedow, et chaque lecture de carte lui demande le solde FED. Le moteur V2 de Lespass
> (`fedow_core`) n'a **pas encore** été mesuré seul : voir §7.

## 1. Le banc

| | Valeur |
|---|---|
| Serveur | VPS 4 vCPU (Intel Haswell), 8 Go de RAM, sans swap |
| Domaine | `futur.devtib.fr` (racine et sous-domaines), certificats Let's Encrypt |
| Devant Lespass | Traefik v3 + CrowdSec (middleware `crowdsec@file` sur tout HTTPS), comme en production |
| Ancien Fedow | Fedow V1 réel (SQLite), commit `52500a1`, sur le même serveur, appelé par son domaine public (donc à travers Traefik) |
| Générateur | Locust **hors du serveur**, sur la machine du mainteneur : tout le trafic arrive d'**une seule IP publique**, comme un festival derrière une box |
| Échelle | « moyenne » : 3 festivals, 108 terminaux de vente, 2 400 cartes (80 % FED) |
| Scénario | S1 caisse seule (ni tireuses, ni web), aléa ±20 % sur le rythme, 10 min de mesure après la montée des terminaux (9 par minute, ~13 min) |
| Turbo | non pilotable sur un VPS : toutes les mesures sont marquées « turbo actif » |
| Images | « prod » = `tibillet/lespass:latest` ; « nouveau » = image du code courant (`lespass-banc:nouveau`, chantiers 09, 10, 11 compris) |

Outils écrits pour cette passe : `benchmark/docker-compose.distant.yml` (`BANC_DISTANT=1`),
`benchmark/scripts/generateur_externe.sh`. L'identifiant d'une mesure finit par le commit du
dépôt **sur le serveur** (`2e54dd8b`), pas par l'image mesurée : l'image est dans
`configuration.gabarit` et `comparabilite.images` du JSON.

## 2. Traefik + CrowdSec : personne n'est banni

Pendant toute la passe « festival » (108 terminaux à 3 ventes par minute, une seule IP),
CrowdSec n'a pris **aucune décision** et levé **aucune alerte** sur l'IP du générateur. Dans le
même temps, il bannissait des scanners d'internet. Il ne gêne donc pas un festival.

Deux limites de Lespass, elles, concernent un festival derrière une seule IP :

- **Bridge des caisses : 10 connexions par minute et par IP** (`BridgeThrottle`). La montée des
  terminaux doit rester sous ce rythme (le générateur en connecte 9 par minute) ; malgré cela,
  10 à 20 terminaux reçoivent un `429` à chaque passe (l'aléa de démarrage les groupe). En vrai
  festival : un caissier qui ouvre sa caisse en même temps que 10 autres doit réessayer.
- **Demandes de code de connexion : 500 par 10 minutes et par IP**
  (`CONNEXION_CODE_PLAFOND_IP_10_MIN`), soit **50 par minute**. La préparation du banc (des
  milliers de cartes FED connectées depuis une IP) a dû lever ce plafond
  (`BANC_PLAFOND_CODES_PAR_IP`, seulement pendant `banc.sh preparer`). En vrai festival : un
  point d'accueil qui connecte beaucoup de personnes à leur compte peut l'atteindre.

## 3. Production actuelle contre nouveau code (2 cœurs, 5 workers)

Gabarit « production » : Lespass sur les cœurs 0-1 (comme le VPS de production à 2 vCPU),
l'ancien Fedow et les services simulés sur les cœurs 2-3. 3 ventes par minute et par
terminal (5,4 ventes par seconde). Deux passes de chaque, en alternance.

Temps en ms, médiane / p95.

| | prod 1 (23 h 56) | prod 2 (01 h 20) | nouveau 1 (00 h 34) | nouveau 2 (02 h 04) |
|---|---|---|---|---|
| vente complète (seuil p95 : 1 000) | 1 400 / 2 700 | 1 100 / 2 300 | **690 / 1 200** | **720 / 1 400** |
| payer NFC | — / 1 600 | 850 / 1 300 | 540 / 810 | 560 / 870 |
| moyens de paiement | — / 850 | 200 / 680 | 110 / 300 | 110 / 360 |
| écran de lecture NFC | — / 730 | 130 / 520 | 64 / 210 | 67 / 250 |
| RAM Django max (limite 2 300 Mo) | — | 2 298 Mo | 2 028 Mo | 2 147 Mo |
| erreurs | 0 | 0 | 0 | 2 (ancien Fedow, §5) |

- Le nouveau code fait la vente complète **environ deux fois plus vite** que la production
  (chantiers 10 et 11 surtout). Il frôle le seuil de 1 s au p95 sans le tenir.
- La production touche la limite de RAM de 2,3 Go (aucun processus tué).
- Le JSON de « prod 1 » est perdu (`resultats/` manquait sur le serveur) : ses chiffres
  viennent du journal de la mesure.

## 4. Nombre de workers et nombre de cœurs (nouveau code)

| Temps en ms (médiane / p95 / p99) | 2 cœurs, 5 workers | 2 cœurs, 10 workers | 4 cœurs, 10 workers | 4 cœurs, 14 workers |
|---|---|---|---|---|
| vente complète | ~700 / 1 300 / 1 600 | 710 / 1 400 / 1 700 | **580 / 900 / 1 100** | **580 / 920 / 1 100** |
| payer NFC | ~550 / 840 / 1 000 | 560 / 1 100 / 1 300 | 450 / 720 / 890 | 450 / 750 / 920 |
| moyens de paiement | 110 / 330 / 560 | 110 / 260 / 360 | 92 / 140 / 180 | 93 / 140 / 180 |
| écran de lecture NFC | 65 / 230 / 400 | 64 / 140 / 240 | 55 / 83 / 100 | 56 / 85 / 110 |
| CPU de la pile Lespass, max | ~180 % / 200 | 189 % / 200 | 204 % / 400 | 226 % / 400 |
| RAM Django, max | ~2,1 Go | 3,0 Go | 3,0 Go | 3,8 Go |

- **Sur 2 cœurs, 10 workers n'apportent rien** : le processeur est plein. Chaque worker coûte
  ~220 Mo de RAM.
- **Sur 4 cœurs, tout passe sous les seuils** dès 10 workers. 14 workers n'apportent rien de
  plus (0,8 Go de RAM en plus) : la passe à 18 n'a pas été faite.
- Réglage conseillé pour un serveur de 4 cœurs et 8 Go : **10 workers**.
- Pour ces passes, tout le banc (Traefik, CrowdSec, ancien Fedow compris) partageait les
  4 cœurs (`BANC_CPUSET=0-3`, `BANC_CPUSET_FEDOW=0-3`).

## 5. Le plafond (4 cœurs, 10 workers)

| | 3 ventes/min/terminal | 4,5 ventes/min/terminal | 6 ventes/min/terminal |
|---|---|---|---|
| débit visé | 5,4 ventes/s | 8,1 ventes/s | 10,8 ventes/s |
| débit atteint | 5,98 ventes/s | 8,98 ventes/s | 11,17 ventes/s |
| vente complète (médiane / p95) | 580 / 900 ms | 720 / **1 700** ms | **11 000 / 12 000 ms** |
| moyens de paiement (médiane / p95) | 92 / 140 ms | 110 / 350 ms | 3 300 / 4 200 ms |
| CPU pile Lespass, max (sur 400 %) | 204 % | 277 % | 295 % |
| CPU ancien Fedow, max | 155 % | 175 % | **203 %** |
| erreurs | 1 | 1 | 2 (+ 2 `409`) |
| JSON | `2026-12-02-0336-2e54dd8b` | `2026-12-02-0928-2e54dd8b` | `2026-12-02-0748-2e54dd8b` |

À 6 ventes par minute, **tout s'effondre** : même les requêtes sans appel à l'ancien Fedow
(moyens de paiement, écran de lecture NFC) attendent 3 à 4 s. Les 10 workers sont tous
occupés, la plupart à **attendre l'ancien Fedow** (≈ 200 % de CPU, écritures SQLite en file),
et les requêtes font la queue devant Gunicorn. Il reste du processeur à Lespass. Le plafond
est donc celui de **l'ancien Fedow**, pas celui de Lespass.

À 4,5 ventes par minute, la pile tient encore (aucune file d'attente), mais la vente complète
dépasse le seuil de 1 s au p95 (1,7 s). **Plafond retenu : environ 8 à 9 ventes par seconde**
pour 3 festivals, soit ~500 ventes par minute, avec ce réglage (4 cœurs, 10 workers) et
l'ancien Fedow sur le même serveur. Au-delà, la file se forme d'un coup.

Pendant la montée des terminaux, 8 à 20 d'entre eux reçoivent un `429` du bridge (§2) : le
débit atteint reste pourtant au-dessus du débit visé, l'aléa ±20 % et les terminaux qui
vendent compensent.

## 6. Bug trouvé dans l'ancien Fedow : course sur l'horodatage

Sous charge, ~1 à 2 ventes FED sur 3 000 (≈ 0,05 %) échouent : l'ancien Fedow répond 500.

```
fedow_core/models.py:641  assert self.previous_transaction.datetime <= self.datetime
AssertionError: Datetime must be after previous transaction.
```

- **Cause** (Fedow `52500a1`, `Transaction.save()`) : l'heure de la transaction est prise
  d'abord (`models.py:615`), puis la dernière transaction de **toute la monnaie** est lue, sans
  verrou. Une transaction partie après mais enregistrée avant fait échouer l'assertion. Les
  requêtes en échec ont toutes pris ~4 s : elles attendaient le verrou d'écriture SQLite, et
  leur heure était déjà dépassée.
- **Côté Lespass** : la vente est refusée proprement, la caisse demande de rescanner la carte
  (réponse `409`). Pas d'argent perdu.
- **Pas vérifié** : que le Fedow de production ait le même code que le commit du banc.

## 7. Pas encore mesuré : le moteur V2 sans l'ancien Fedow

La variante « Lespass seul » (cartes toutes locales, rechargées en CB et en espèces, terminaux
de recharge actifs pendant la mesure) est **codée** (commit `76d29bf0` :
`BANC_SANS_ANCIEN_FEDOW=1 banc.sh preparer`, `mesurer.py --recharges-par-minute`), mais ne
**tourne pas** : la caisse refuse de s'ouvrir dans un lieu non relié à l'ancien Fedow. À
l'ouverture, `CaisseViewSet.carte_primaire` demande toujours à l'ancien Fedow de confirmer la
carte primaire (`_verifier_carte_primaire_aupres_de_l_ancien_fedow`, `laboutik/views.py`).
Le reste du parcours de vente fonctionne déjà sans lui (chaque appel est gardé par
`FedowConfig.can_fedow()`).

Décision du mainteneur (2026-12-02) : **débrancher l'ancien Fedow est un chantier à part**. Le
banc est en pause jusqu'à sa fin ; la variante sans ancien Fedow sera alors la mesure de
référence du moteur V2.

## 8. Écart connu de `verify_transactions`

Sur toutes les passes, `verify_transactions` signale le même écart sur le jeton « Monnaie
locale » du portefeuille de chaque lieu (214 100 / 29 100 / 20 900 centimes), identique d'une
passe à l'autre et entre les deux images : c'est la somme des recharges en espèces de la
préparation (`creer_recharge` ne débite pas l'émetteur). Ce n'est pas un effet de la charge
(voir `CONSTATS-2026-12-01.md` §4.3). `verify_integrity` passe partout.

## 9. Incidents de la passe

- Passe 4,5 ventes/min de 08 h 49 : Locust arrêté par un `SIGTERM` venu de l'extérieur après
  4 min de mesure (origine non retrouvée), et 20 terminaux refusés par le bridge (`429`) :
  passe écartée, relancée à 09 h 28 (`2026-12-02-0928-2e54dd8b`, complète).
- Passe 6 ventes/min : `generateur_externe.sh` modifié pendant qu'il tournait (bash lit un
  script au fil de l'eau) ; les résultats de Locust, complets, ont été copiés à la main.

## 10. État du serveur à la pause

- Pile du banc arrêtée (`banc.sh arreter`, volumes gardés : pas besoin de repréparer) ; Traefik et CrowdSec laissés sur les cœurs 0-3
  (`docker update --cpuset-cpus 0-1 traefik crowdsec` pour revenir au gabarit production).
- Dernier instantané : `instantanes/2026-12-01-2201-moyenne` (avec l'ancien Fedow).
