# Tireuse : Wi-Fi du Pi sans économie d'énergie / Tap: Pi Wi-Fi without power saving

**Date :** 2026-12-08
**Migration :** Non

## Resume / Summary
**Quoi / What :** `make deploy` (appelé par `install_pi.sh`) coupe l'économie d'énergie du Wi-Fi du Pi : un fichier NetworkManager (`config/wifi-powersave-off.conf` → `/etc/NetworkManager/conf.d/tibeer-wifi-powersave-off.conf`, `wifi.powersave = 2`) pour toutes les connexions Wi-Fi, et `iw dev wlan0 set power_save off` pour l'effet immédiat.
/ `make deploy` disables Wi-Fi power saving: a NetworkManager drop-in for every Wi-Fi connection, plus `iw` for immediate effect.

**Pourquoi / Why :** sur la tireuse de test, le noyau annonçait `power save enabled`. Le serveur traitait chaque `pour_update` en ~100 ms, mais certaines réponses arrivaient au Pi après plus d'1 s, environ toutes les 30 s : le Pi abandonnait l'appel (`ReadTimeout`) et l'écran sautait une mise à jour.
/ The server answered in ~100 ms but some answers reached the Pi over 1 s late, about every 30 s.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `controlvanne/Pi/config/wifi-powersave-off.conf` | Nouveau : réglage NetworkManager |
| `controlvanne/Pi/Makefile` | `deploy` copie ce fichier et lance `iw … power_save off` (ignoré sans Wi-Fi) |
| `controlvanne/Pi/README.md` | Ce que `deploy` installe, et comment vérifier |

---

## Comment tester (a la main) / Manual test
1. Sur un Pi en Wi-Fi : `cd ~/tibeer/controlvanne/Pi && git pull && make deploy`.
2. `iw dev wlan0 get power_save` → `Power save: off`.
3. `sudo reboot`, puis de nouveau `iw dev wlan0 get power_save` → `off` (le réglage tient au redémarrage).
4. Pendant un tirage, `journalctl -u tibeer -f` : plus de `ReadTimeout` toutes les ~30 s sur `pour_update`.
- Pi déjà installés : `git pull` ne suffit pas, il faut `make deploy` (fichier copié hors du dépôt).
