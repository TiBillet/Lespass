# Tireuse : défauts alignés sur le câblage Freenove (vanne actif-bas, débitmètre sur GPIO 17) / Tap: defaults match the Freenove wiring (active-low valve, flow meter on GPIO 17)

**Date :** 2026-12-15
**Migration :** Non

## Resume / Summary
**Quoi / What :** `VALVE_ACTIVE_HIGH` vaut désormais `False` par défaut : dans le code du Pi,
dans le modèle de `.env` écrit par le premier `make claim` (`config/env_example`) et dans la doc.
/ `VALVE_ACTIVE_HIGH` now defaults to `False` in the Pi code, in the `.env` template written by
the first `make claim`, and in the docs.

`GPIO_FLOW_SENSOR` vaut désormais `17` par défaut, aux mêmes endroits.
/ `GPIO_FLOW_SENSOR` now defaults to `17` in the same places.

**Pourquoi / Why :** une réinstallation (`install_pi.sh` sur un Pi sans `.env`) crée le `.env`
depuis `config/env_example`. Les réglages faits à la main sur l'ancienne installation sont perdus,
et les valeurs du modèle doivent donc coller au câblage réel. Constaté le 2026-12-15 : deux Pi
réinstallés le 14/12 avaient la vanne inversée et un débitmètre muet (écouté sur GPIO 23, câblé sur
IO17 de la carte Freenove).
/ A reinstall creates `.env` from the template, losing hand-made settings: the template must match
the real wiring. Two Pis reinstalled on 12/14 had an inverted valve and a silent flow meter.

Les modules relais courants pour Pi sont actifs à l'état bas. Avec `True`,
la vanne était ouverte au repos et se fermait quand on posait la carte.
/ Common Pi relay modules are active-low. With `True`, the valve was open at rest and closed
when a card was placed.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `controlvanne/Pi/hardware/valve.py` | Défaut `False` + commentaire |
| `controlvanne/Pi/config/settings.py` | Défaut `False` |
| `controlvanne/Pi/tests/test_vanne.py` | Défaut `False` |
| `controlvanne/Pi/config/env_example` | `VALVE_ACTIVE_HIGH=False` (modèle du premier appairage) |
| `controlvanne/Pi/.env.example` | Valeur et commentaire alignés |
| `controlvanne/Pi/README.md`, `controlvanne/README.md` | Défauts documentés (`False`, GPIO 17) |
| `controlvanne/Pi/hardware/flow_meter.py`, `config/settings.py` | `GPIO_FLOW_SENSOR` : défaut 17 + commentaire |
| `controlvanne/Pi/tests/check_hardware.py`, `tests/test_debimetre.py`, `tests/README.md` | Défaut et exemples à 17 |
| `controlvanne/Pi/config/env_example`, `.env.example`, `install.sh.old` | `GPIO_FLOW_SENSOR=17` |

**Les Pi déjà appairés ne changent pas.** Leur `.env` contient déjà la ligne
`VALVE_ACTIVE_HIGH=...`, et un réappairage la garde. Il faut la corriger à la main sur chaque Pi.
/ Already-paired Pis are unchanged: their `.env` already holds the value. Fix it by hand.

---

## Comment tester (a la main) / Manual test

### Test 1 — mesurer la polarité (vanne sans pression)
1. `sudo systemctl stop tibeer`
2. `pigs w 18 0` puis `pigs w 18 1` : noter quel niveau ouvre la vanne.
3. La vanne s'ouvre à `0` : `VALVE_ACTIVE_HIGH=False` dans `/home/sysop/tibeer/controlvanne/Pi/.env`.
   La vanne s'ouvre à `1` : `True`.
4. Laisser la vanne fermée, puis `sudo systemctl start tibeer`.

### Test 2 — comportement en service
1. Au repos, sans carte : la vanne est fermée.
2. Poser une carte autorisée : la vanne s'ouvre.
3. Retirer la carte : la vanne se ferme.

### Test 3 — débitmètre (sans pression, ou un verre sous le bec)
1. `sudo systemctl stop tibeer`
2. `.venv/bin/python tests/test_debimetre.py` (lit `GPIO_FLOW_SENSOR` dans le `.env`)
3. Souffler dans le capteur ou faire couler : la colonne « Impulsions » monte.
4. `sudo systemctl start tibeer`, poser une carte, servir : le volume en cl monte à l'écran.

### Test 4 — premier appairage
1. Sur un Pi sans `.env`, lancer `make claim`.
2. Vérifier que `.env` contient `VALVE_ACTIVE_HIGH=False` et `GPIO_FLOW_SENSOR=17`.
