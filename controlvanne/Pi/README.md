# TiBeer Pi — Client Raspberry Pi

Client pour tireuse à bière connectée au système cashless TiBillet.  
Gère la lecture NFC, le contrôle de vanne et la communication avec le serveur Lespass.
Aide-mémoire « où régler quoi » : [tireuses-FAQ.md](tireuses-FAQ.md)
## Prérequis matériels

- Raspberry Pi (testé sur Pi3B +)
- Lecteur RFID : RC522 (SPI), VMA405 (UART) ou ACR122U (USB)
- Électrovanne (GPIO 18 par défaut)
- Débitmètre (GPIO 17 par défaut : IO17 de la carte Freenove, broche physique 11)
- Écran HDMI pour le kiosk Chromium

## Installation sur Pi vierge
1. Graver **Raspberry Pi OS (Legacy,32-bit) Lite** avec Raspberry Pi Imager.
2. Dans les options avancées de l'Imager : activer **SSH**, définir l'utilisateur **`sysop`**, renseigner le Wi-Fi et le nom de machine.
3. Démarrer le Pi, s'y connecter en SSH.

Un seul prérequis côté serveur : créer une tireuse dans **Admin → Tireuses**, puis **l'ouvrir** — son code PIN à 6 chiffres s'affiche dans la fiche.

Le code appartient au **Terminal** de la tireuse (son Raspberry Pi), pas à la tireuse elle-même : la tireuse porte le métier (fût, prix, historique), le terminal porte le matériel — et le matériel est jetable.

> ⏱️ **Le code PIN ne vit qu'une heure.** Créez la tireuse *au moment* où vous installez le Pi.
> S'il a expiré, régénérez-en un : **Admin → Terminaux matériels → Terminaux** → cocher la ligne
> → action « **Générer un nouveau code PIN** ».
>
> Une fois le Pi appairé, la fiche affiche « **✓ Raspberry Pi appairé** », et la tireuse apparaît
> dans **Admin → Terminaux** — au même titre qu'une caisse. C'est de là qu'on la **révoque**
> (action « Révoquer le terminal »), ce qui coupe d'un coup son compte et sa clé d'API.
>
> **Le Pi crame ?** Même écran, action « **Générer un nouveau code PIN** » : l'ancien appareil est
> coupé, le terminal repasse en attente, et **la tireuse garde sa configuration et son historique**.

```bash
wget https://raw.githubusercontent.com/TiBillet/Lespass/main/controlvanne/Pi/install_pi.sh && chmod +x install_pi.sh && ./install_pi.sh
```

Le script pose quelques questions puis délègue à `make`. À la fin, redémarrer le Pi.

La première question demande le rôle du Pi : **tireuse** (défaut) ou **borne de reprise de solde** des anciennes cartes. Pour une borne, voir `reprise_solde/README.md`.

### Ce que fait `install_pi.sh`

1. Installe les prérequis minimaux (`git`, `make`, `python3`)
2. Clone **sparse** du dépôt Lespass dans `/home/sysop/tibeer/` : seul `controlvanne/Pi/`
   est téléchargé (`--filter=blob:none` + `sparse-checkout`), sans historique git (`--depth=1`).
   Le `git pull` au démarrage fonctionne normalement sur ce dépôt.
3. Lance `make all` (claim → install → deploy → start)

### Structure sur le Pi après installation

```
/home/sysop/tibeer/          ← dépôt git Lespass (clone sparse : controlvanne/Pi/ seul, --depth=1)
  .git/
  logs/                      ← logs de tibeer, créé au premier démarrage (non versionné)
  manage.py, README.md…      ← fichiers de la racine du dépôt (toujours présents en sparse, sans effet)
  controlvanne/
    Pi/                      ← répertoire de travail des services
      main.py
      .env                   ← généré par make claim (non versionné)
      .venv/                 ← virtualenv Python
      config/                ← fichiers de configuration source
      ...
```

## Utilisation de make

```
make help
```

| Commande | Description |
|----------|-------------|
| `make all PIN=123456 [SERVER=...] [RFID=RC522]` | Installation complète |
| `make claim PIN=123456 [SERVER=...] [RFID=...] [INSECURE=1]` | Appairage : écrit le `.env` (un `.env` existant est gardé, voir plus bas). `SERVER` repris du `.env` (`CLAIM_SERVER_URL`) s'il existe. `INSECURE=1` : certificat auto-signé accepté, **dev seulement** |
| `make install [RFID=RC522]` | Dépendances système + virtualenv |
| `make deploy` | Copie les services systemd et fichiers de config |
`make deploy` pose aussi une policy Chromium (`config/chromium-kiosk-policy.json` → `/etc/chromium/policies/managed/`) qui coupe les bandeaux inutiles sur un kiosk : traduction automatique (la bulle « French | English »), proposition « navigateur par défaut », ajout de profil. L'ancienne option `--disable-translate` est sans effet sur les Chromium récents.

`make deploy` coupe aussi l'économie d'énergie du Wi-Fi (`config/wifi-powersave-off.conf` → `/etc/NetworkManager/conf.d/`). Avec elle, la puce Wi-Fi s'endort entre deux paquets : des réponses du serveur arrivaient au Pi avec plus d'1 s de retard, et le Pi abandonnait ses `pour_update`. Vérifier : `iw dev wlan0 get power_save` doit répondre `off`.
| `make start` | Active et démarre `tibeer` + `kiosk` |
| `make update` | `git pull` + `pip install` + redémarrage de `tibeer`. Ne redéploie **pas** les fichiers système (voir « Mise à jour du code ») |
| `make logs` | Logs en direct (`journalctl -u tibeer -f`) |
| `make status` | État des services `tibeer` et `kiosk` |
| `make test-rfid` | Test du lecteur défini dans `.env` (RC522/VMA405/ACR122U) |
| `make test-hardware` | Diagnostic global du matériel |
| `make clean` | Désactive les services et supprime le virtualenv |

Lecteurs RFID supportés : `RC522` (défaut), `VMA405`, `ACR122U`.

> `make test-rfid` et `make test-hardware` utilisent directement le virtualenv — pas besoin de l'activer manuellement. Pour lancer les scripts à la main, voir `tests/README.md`.

## Services systemd

| Service | Rôle |
|---------|------|
| `tibeer` | Boucle principale RFID + vanne + API. Démarre avec le Pi. |
| `kiosk` | Lance Chromium en mode kiosk sur l'URL de la tireuse. |
| `pigpiod` | Daemon GPIO (requis par tibeer). |

```bash
sudo systemctl status tibeer
sudo systemctl status kiosk
journalctl -u tibeer -f
```

## Page d'état au démarrage

Après le boot, l'écran affiche une page d'état pendant 10 secondes, puis la tireuse s'ouvre :

```
Mise à jour du code : OK — version a1b2c3d du 08/12/2026 12:00
Serveur : OK — tireuse « Bec 1 »
Écran : authentifié
IP locale : 192.168.1.42
IP publique : 81.x.x.x
```

| Ligne | Écrite par | Si ça ne va pas |
|---|---|---|
| Mise à jour du code | `git-update.sh` | `ÉCHEC (…)` : le Pi tourne avec l'ancien code, affiché à côté (`version …`) |
| Serveur | `main.py` (ping) | `injoignable` : voir la ligne « IP publique » |
| Écran | `main.py` (auth kiosk) | `NON authentifié` : l'écran s'ouvre quand même, sans session |
| Appairage | `main.py` | `Pi NON appairé` : `make claim PIN=<code>` en SSH |
| Programme de la tireuse | `~/.xinitrc` | `pas prêt après 30 s` : `journalctl -u tibeer` |
| IP locale | `~/.xinitrc` (`hostname -I`) | `aucune` : le Pi n'est sur aucun réseau |
| IP publique | `~/.xinitrc` (`api.ipify.org`) | `introuvable` : le Pi n'a pas Internet |

**Lire le diagnostic :** si l'IP publique est trouvée mais que le serveur est injoignable, le réseau
du Pi marche : le problème est côté serveur (serveur arrêté, DNS, certificat). Si l'IP publique est
introuvable, c'est le réseau du Pi (wifi, câble, 4G, box).

L'IP publique est demandée à un service extérieur, `https://api.ipify.org`, à chaque démarrage.

Les lignes passent par `/tmp/tibeer_demarrage.txt`, et la page est `/tmp/tibeer_demarrage.html`.
On peut les relire en SSH après le démarrage.

## Mise à jour du code

### Automatique, à chaque démarrage de `tibeer`

Avant de lancer `main.py`, le service `tibeer` exécute `git-update.sh`, qui fait un `git pull`.
Ce `pull` a lieu à **chaque** démarrage du service : au boot, mais aussi après chaque plantage
(`Restart=always`). S'il échoue (pas de réseau, fichier modifié sur le Pi), le service démarre
quand même avec l'ancien code. La seule trace est dans `journalctl -u tibeer`.

La branche suivie est celle du clone, choisie par `install_pi.sh`.

### À la main

```bash
make update
```

Fait un `git pull`, réinstalle les dépendances Python (`requirements.txt`) et redémarre `tibeer`.

### Ce que le `git pull` met à jour, et ce qu'il ne met PAS à jour

| Après un `git pull`… | Fichiers | Ce qu'il faut faire |
|---|---|---|
| **Pris en compte** au redémarrage de `tibeer` | `main.py`, `controllers/`, `hardware/`, `network/`, `utils/`, `config/settings.py`, `git-update.sh` | Rien : ils sont lus directement dans le dépôt |
| **Pas pris en compte** si une dépendance Python change | `requirements.txt` | `make update`. Sans ça, `main.py` plante en boucle au démarrage |
| **Pas pris en compte** : ils sont COPIÉS ailleurs par `make deploy` | `config/tibeer.service`, `config/kiosk.service`, `config/xinitrc.bash` (→ `~/.xinitrc`), `config/chromium-kiosk-policy.json`, `config/wifi-powersave-off.conf` (→ `/etc/NetworkManager/conf.d/`), `config/dpms.conf`, `config/xwrapper.conf`, `config/pigpiod-override.conf`, réglages de `/boot/.../config.txt` | `make deploy` puis `sudo reboot`, sur chaque Pi |
| **Jamais touché** | `.env` | Voir ci-dessous |

L'écran de la tireuse (HTML, JS, CSS) n'est pas sur le Pi : il est servi par le serveur Lespass.
Il change quand on déploie le serveur. Chromium ne recharge la page qu'à son redémarrage, ou
quand le fût de la tireuse change dans l'admin.

## Variables d'environnement (`.env`)

Écrit par `make claim`. Les adresses (`SERVER_URL`, `CLAIM_SERVER_URL`) sont modifiables à la main si le serveur change de domaine — puis `sudo systemctl restart tibeer kiosk`.

**Qui écrit le `.env` ?** Seulement `make claim` (appelé aussi par `make all` et `install_pi.sh`).
`make update`, `make install`, `make deploy` et le `git pull` n'y touchent jamais : il est ignoré par git.

- **Premier appairage :** le `.env` est créé depuis `config/env_example`.
- **Réappairage :** le `.env` est **gardé**. `make claim` en fait d'abord une copie datée
  (`.env.bak-AAAAMMJJ-HHMMSS`), puis ne remplace que `SERVER_URL`, `CLAIM_SERVER_URL`, `API_KEY`,
  `TIREUSE_UUID` et `RFID_TYPE`. Les réglages faits à la main (`VALVE_ACTIVE_HIGH`, GPIO,
  `SSL_VERIFY`…) restent.
- Le `.env` et ses copies sont en `chmod 600` : ils contiennent la clé d'API.
  Les copies ne sont pas effacées automatiquement : les supprimer quand elles ne servent plus.
- Aucun script ne charge le `.env` en entier : le `Makefile` et `~/.xinitrc` lisent seulement
  les lignes dont ils ont besoin.

Variables principales :

| Variable | Rôle |
|----------|------|
| `SERVER_URL` | URL du tenant Lespass (API + kiosk au quotidien) |
| `CLAIM_SERVER_URL` | URL racine du serveur — utilisée par `make claim` pour (re)appairer |
| `API_KEY` | Clé d'API `TireuseAPIKey` |
| `TIREUSE_UUID` | UUID de la `TireuseBec` |
| `RFID_TYPE` | `RC522`, `VMA405` ou `ACR122U` |
| `GPIO_VANNE` | Pin GPIO de l'électrovanne (défaut : 18) |
| `GPIO_FLOW_SENSOR` | Pin GPIO du débitmètre (défaut : 17) |
| `VALVE_ACTIVE_HIGH` | `True` si GPIO HIGH = vanne ouverte (défaut : `False`, relais actif-bas) |
| `SSL_VERIFY` | `True` pour vérifier le certificat TLS (défaut : `True`, mettre `False` en dev local) |

La branche git n'est pas dans le `.env` : c'est celle du clone, choisie à l'installation par `install_pi.sh`.

## Vanne fermée après 5 minutes sans débit

Une vanne ouverte chauffe. Si rien ne coule pendant 5 minutes, carte posée, le Pi ferme
la vanne (`DELAI_SANS_DEBIT_AVANT_FERMETURE_S`, `controllers/tibeer_controller.py`) et
envoie `pour_end` avec `carte_a_retirer`. L'écran affiche « Vanne fermée — Retirez la
carte ». La vanne ne rouvre pas tant que la carte n'a pas été retirée puis reposée.
Cela vaut pour tous les services : client, carte gérant, rinçage, étalonnage.

## Dépannage

**Aucune lecture de carte :**
```bash
# IMPORTANT : arrêter le service tibeer avant le test (deux processus ne peuvent pas
# accéder simultanément au bus SPI — cela corrompt les lectures et fausse les résultats)
sudo systemctl stop tibeer
make test-rfid
# Vérifier que SPI est activé
ls /dev/spidev0.0
```

**Pi non appairé (tibeer s'arrête au démarrage) :**
```bash
journalctl -u tibeer -n 20
# Si le message est "Pi non appaire", relancer depuis le Pi en SSH :
# Le code PIN est visible en OUVRANT la tireuse : Admin → Tireuses → cliquer dessus.
# Il expire au bout d'une heure. Pour en regenerer un :
#   Admin → Terminaux materiels → Terminaux → cocher → « Generer un nouveau code PIN ».
make claim PIN=<code> SERVER=https://votre-domaine.tld
```

**Le `make claim` échoue :** le script affiche désormais le code HTTP et la réponse du serveur.
- **HTTP 400** → le code PIN est faux, déjà utilisé, ou **expiré** (1 h). Régénérez-le.
- **HTTP 429** → trop de tentatives, attendez une minute.
- **HTTP 000** → le serveur n'a pas répondu : pas de réseau, adresse fausse, ou **certificat TLS
  refusé**. `make claim` vérifie toujours le certificat, car la réponse contient la clé d'API.
  Seulement en dev, avec un certificat auto-signé : ajouter `INSECURE=1`
  (`INSECURE=1 bash install_pi.sh` pour l'installation complète).
- **Autre** → vérifiez `SERVER` : c'est l'adresse **racine** de TiBillet (`https://tibillet.org`),
  **pas** le sous-domaine du lieu. Le Pi ne connaît pas encore son lieu au moment de l'appairage :
  c'est le serveur qui le lui apprend, dans sa réponse (`server_url`).

**Kiosk non authentifié :**
```bash
journalctl -u tibeer | grep "Auth kiosk"
```

**Kiosk en erreur 403 après 12h de fonctionnement :**

La session côté serveur expire après 12h (sécurité — alignement `LaBoutikAuthBridgeView`).
Solutions :
- Restart manuel : `sudo systemctl restart tibeer.service kiosk.service`
- Timer systemd quotidien à mettre en place (voir `V2 Pi.md` → Action 1)

**Erreur 429 sur `/auth-kiosk/` au démarrage :**

Limite 10 requêtes/min par IP (`KioskBridgeThrottle`). Si le service `tibeer` crash en
boucle (`Restart=always` + `RestartSec=2`), il peut dépasser cette limite et tomber en
429 silencieux. Diagnostic :
```bash
journalctl -u tibeer -n 50 | grep "Auth kiosk"
```
Attendre 1 minute avant le boot suivant, ou stabiliser la cause du crash.

**Vanne qui se ferme alors que la carte est posée :**

La carte est considérée comme retirée après `NOMBRE_DE_TOURS_SANS_CARTE_AVANT_RETRAIT` tours de boucle sans lecture, à la suite (3 par défaut, environ 0,6 s, dans `controllers/tibeer_controller.py`). On compte des tours et pas des secondes : un appel réseau lent ne peut donc pas faire croire au retrait. Le lecteur RC522 lit la carte à chaque tour grâce à la double lecture (`hardware/rfid_reader.py`). Si la vanne se coupe quand même, mesurer le lecteur : `sudo systemctl stop tibeer`, puis `.venv/bin/python tests/mesure_lecteur_nfc.py 60` (carte posée), puis `sudo systemctl start tibeer`. Le résultat attendu est 100 % de lectures réussies.

**Réinstaller sans re-cloner :**
```bash
make deploy
make start
sudo reboot
```
