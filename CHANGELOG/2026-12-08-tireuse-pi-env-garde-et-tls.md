# Tireuse : le .env du Pi est gardé au réappairage, et le certificat TLS est vérifié / Tap: Pi .env kept on re-pairing, TLS certificate checked

**Date :** 2026-12-08
**Migration :** Non

## Resume / Summary
**Quoi / What :**
- `make claim` ne réécrit plus tout le `.env`. Il en fait une copie datée (`.env.bak-AAAAMMJJ-HHMMSS`, `chmod 600`),
  puis ne remplace que `SERVER_URL`, `CLAIM_SERVER_URL`, `API_KEY`, `TIREUSE_UUID` et `RFID_TYPE`.
- `make claim` vérifie le certificat TLS du serveur. `curl -k` n'est utilisé que sur demande : `INSECURE=1` (dev).
- Le `Makefile` et `~/.xinitrc` ne chargent plus le `.env` en entier : ils lisent seulement les lignes utiles avec `grep`.
- La doc explique ce que le `git pull` met à jour, et ce qu'il ne met pas à jour (fichiers copiés par `make deploy`).
/ `make claim` keeps the existing `.env` (dated backup, only pairing keys replaced), checks the
server TLS certificate (`-k` only with `INSECURE=1`), and `.env` is no longer sourced by the
Makefile nor `~/.xinitrc`. Docs explain what `git pull` does and does not update.

**Pourquoi / Why :**
- Un réappairage remettait à zéro les réglages faits à la main, dont `VALVE_ACTIVE_HIGH`.
  Une valeur fausse inverse la vanne : elle s'ouvre au démarrage.
- `curl -k` acceptait n'importe quel certificat, en production aussi. La réponse de l'appairage
  contient la clé d'API : un faux serveur sur le réseau pouvait la voler, ou envoyer le Pi ailleurs.
- `~/.xinitrc` chargeait le `.env` sous `set -x` : la clé d'API était recopiée dans `~/.xinitrc.log`.
/ Re-pairing reset hand-made settings (a wrong `VALVE_ACTIVE_HIGH` inverts the valve); `curl -k`
accepted any certificate in production; `~/.xinitrc` copied the API key into `~/.xinitrc.log`.

### Fichiers modifies / Modified files
| Fichier / File | Changement / Change |
|---|---|
| `controlvanne/Pi/config/claim.sh` | `.env` gardé + copie datée, `umask 077`, `curl` sans `-k` sauf 4ᵉ argument `1`, message pour HTTP 000 |
| `controlvanne/Pi/Makefile` | Lecture de `CLAIM_SERVER_URL` / `RFID_TYPE` par `grep` (plus de `-include .env`), option `INSECURE=1`, aide |
| `controlvanne/Pi/install_pi.sh` | Transmet `INSECURE` à `make claim` |
| `controlvanne/Pi/config/xinitrc.bash` | Lecture de `SERVER_URL` / `TIREUSE_UUID` par `grep` (plus de `. .env`) |
| `.gitignore` | `.env.bak-*` |
| `controlvanne/Pi/README.md`, `controlvanne/README.md`, `controlvanne/Pi/tireuses-FAQ.md` | Mise à jour du code, gestion du `.env`, `INSECURE=1` |

### Sur les Pi déjà installés / On already installed Pis
- `claim.sh` et le `Makefile` sont lus dans le dépôt : ils arrivent avec le `git pull`.
- `xinitrc.bash` est **copié** dans `~/.xinitrc` : il arrive au prochain `make deploy`.
  Rien d'urgent, l'ancien continue de marcher.

---

## Comment tester (a la main) / Manual test

### Test 1 — premier appairage
1. Pi sans `.env`, PIN généré dans l'admin.
2. `make claim PIN=<code> SERVER=https://<racine>`
3. `ls -l .env` → `-rw-------`. `grep "__" .env` ne renvoie rien.

### Test 2 — réappairage, les réglages restent
1. Dans `.env` : `VALVE_ACTIVE_HIGH=False`, ajouter `SSL_VERIFY=False`.
2. Nouveau PIN, `make claim PIN=<code>`.
3. Le script affiche « Ancien .env copie dans : … ». `.env` a la nouvelle `API_KEY`,
   et garde `VALVE_ACTIVE_HIGH=False` et `SSL_VERIFY=False`. La copie est en `-rw-------`.

### Test 3 — certificat
1. Serveur de dev avec un certificat auto-signé : `make claim PIN=<code> SERVER=https://…` →
   « Appairage echoue (HTTP 000) » avec la piste `INSECURE=1`.
2. Même commande avec `INSECURE=1` → avertissement « certificat TLS non verifie », puis succès.

### Test 4 — kiosk
1. `make deploy && sudo reboot`.
2. Le kiosk s'ouvre sur la tireuse. `grep API_KEY ~/.xinitrc.log` ne renvoie rien.

### Vérifié en session (sans Pi)
`claim.sh` contre un faux serveur local (HTTP et HTTPS auto-signé) : création du `.env`, réappairage
avec réglages gardés et copie en 600, valeur contenant `|` et `&`, HTTP 000, refus puis acceptation
du certificat avec `INSECURE=1`. `make -n claim` avec un `.env` contenant `$`.
