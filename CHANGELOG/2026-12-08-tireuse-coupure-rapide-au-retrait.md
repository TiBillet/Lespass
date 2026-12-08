# Tireuse : la vanne se coupe ~0,6 s après le retrait de la carte / Tap: valve closes ~0.6 s after card removal

**Date :** 2026-12-08
**Migration :** Non

## Resume / Summary
**Quoi / What :**
- **Lecteur RC522 : double lecture.** Si la demande échoue, une seconde part tout de suite. Une carte posée est lue à chaque tour (181/181 mesurées) au lieu d'une fois sur deux (112/224).
- **Retrait de carte compté en tours, plus en secondes.** La carte est retirée après 3 tours de boucle sans lecture, à la suite (`NOMBRE_DE_TOURS_SANS_CARTE_AVANT_RETRAIT`, ~0,6 s : un tour sans carte dure ~0,22 s), au lieu de 3 s. Un appel réseau lent ne compte plus : il ne peut plus faire croire au retrait. `CARD_GRACE_PERIOD_S` et `last_seen_ts` disparaissent.
- **Relecture de la carte avant d'ouvrir la vanne.** Après un `authorize` accepté, la carte est relue. Si elle est partie pendant l'appel, la vanne ne s'ouvre pas.
- **`pour_start` a le délai court de `pour_update` (1 s)** : il ne bloque plus la boucle 6 s juste après l'ouverture.

/ RC522 double read (card read on every turn). Removal counted in turns (3, ~0.6 s) instead of 3 s, immune to slow network calls. Card re-read before opening the valve. Short timeout for pour_start.

**Pourquoi / Why :** la grâce de 3 s couvrait deux problèmes : le RC522 qui ratait une lecture sur deux (mesuré : c'est le protocole, pas l'électronique), et la boucle bloquée par les appels réseau. La vanne restait ouverte 3 s après le retrait, et l'écran « Santé » arrivait d'autant plus tard. Une carte retirée pendant `authorize` ouvrait quand même la vanne. Détail : `TECH_DOC/SESSIONS/CONTROLVANNE/CHANTIER-07-latence-ecran-et-lecteur-nfc.md`.
/ The 3 s grace covered the RC522 missing one read out of two and the loop blocked by network calls.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `controlvanne/Pi/hardware/rfid_reader.py` | `_read_rc522` : deux demandes au plus (`_une_demande_rc522`) ; commentaire réécrit avec la cause mesurée |
| `controlvanne/Pi/controllers/tibeer_controller.py` | Compteur `tours_sans_carte` ; relecture avant `valve.open()` ; suppression de `last_seen_ts` et de sa remise à l'heure |
| `controlvanne/Pi/network/backend_client.py` | Délai de 1 s pour `pour_start` |
| `controlvanne/Pi/tests/mesure_lecteur_nfc.py` | Nouveau : mesure du lecteur, comme le contrôleur (mode `une` : ancienne lecture, pour comparer) |
| `controlvanne/static/controlvanne/js/simu_pi.js`, `kiosk_detail.html` | Simulateur DEMO : délai de retrait 0,6 s (comme le Pi), `simu_pi.js?v=3` |
| `controlvanne/Pi/README.md`, `controlvanne/README.md` | Description du retrait de carte |
| `tests/pytest/test_controlvanne_pi_controleur.py` | Faux lecteur à scénario ; tests du retrait, du `pour_update` lent, du retrait pendant `authorize`, du délai de `pour_start`, de la double lecture |

---

## Comment tester (a la main) / Manual test

Le Pi récupère le code au redémarrage du service (`git pull`). Sur le Pi : `sudo systemctl restart tibeer`, puis `tail -f ~/tibeer/logs/tibeer.log`.

### Test 1 — coupure rapide
1. Badger, faire couler, retirer la carte.
2. Attendu : « Badge … retire. » environ 0,6 s après le retrait, vanne fermée, puis `pour_end` et `card_removed`. L'écran « Santé » arrive ~2,5 s plus tôt qu'avant.

### Test 2 — pas de faux retrait
1. Carte posée sur son support, tirer plusieurs bières de suite (20 tirages).
2. Attendu : aucune ligne « Badge … retire. » tant que la carte reste posée.

### Test 3 — retrait pendant l'autorisation
1. Poser la carte et la retirer aussitôt.
2. Attendu : « Badge … absent apres l'autorisation : vanne non ouverte. » (si le retrait tombe pendant `authorize`), aucune ouverture de vanne, puis `card_removed`.

### Test 4 — mesure du lecteur
`sudo systemctl stop tibeer`, puis `.venv/bin/python tests/mesure_lecteur_nfc.py 600` pendant un vrai tirage, puis `sudo systemctl start tibeer`. Attendu : 100 % de lectures réussies.

### Verifs automatiques
`pytest tests/pytest/test_controlvanne_pi_controleur.py` : 15 tests. Vérifiés par mutation : seuil de 3 tours (un seuil de 2 ou de 30 est vu), relecture avant ouverture (supprimée, ou réduite à « carte absente » sans voir une autre carte), nouvel `authorize` après une relecture ratée, double lecture, délai de `pour_start`.
