# Borne de reprise de solde

Une borne pour reprendre le solde des anciennes cartes d'un autre système cashless
(puces 125 kHz) sur des cartes TiBillet (Mifare Classic 1K). Le solde est crédité en
monnaie locale (TLF) avec une vente réglée en « Reprise de solde ».

Spec : `TECH_DOC/SESSIONS/REPRISE_SOLDE/SPEC.md`.

## Matériel

- Raspberry Pi 3 avec un écran.
- Lecteur des anciennes cartes : carte « uRFID-USB » (module « P1D μrfid »), vue comme
  un adaptateur série FTDI (`0403:6001`) → `/dev/ttyUSB0`, 9600 bauds. Il envoie seul
  `0119107C37\r` à chaque lecture. Rien n'est jamais écrit sur ce port.
- Lecteur des cartes TiBillet : RC522 en SPI (le même que la tireuse).

## Installation sur un Pi vierge

1. Graver **Raspberry Pi OS (Legacy, 32-bit) Lite** avec Raspberry Pi Imager. Dans les
   options avancées : **SSH** activé, utilisateur **`sysop`**, Wi-Fi, nom de machine.
2. Brancher l'écran (HDMI), le lecteur USB 125 kHz et le RC522 (SPI, câblé comme sur
   une tireuse).
3. Dans l'admin du lieu : créer un **Terminal** de rôle **LaBoutik** et noter son
   **code PIN**. Il ne vit qu'une heure : le créer au moment de l'installation.
4. Sur le Pi, en SSH :

```bash
wget https://raw.githubusercontent.com/TiBillet/Lespass/main/controlvanne/Pi/install_pi.sh && chmod +x install_pi.sh && ./install_pi.sh
```

Répondre **2** à « Ce Pi est : », garder l'URL publique proposée
(`https://tibillet.coop`), puis donner le PIN. Le script enchaîne :

| Étape | Ce qu'elle fait |
|---|---|
| `make claim-borne PIN=…` | Appairage sur le domaine **public** (le domaine du lieu répond 404). Écrit `reprise_solde/.env` (droits 600). En premier, avec le `python3` du système : le PIN ne vit qu'une heure. |
| `make install` | Paquets système (dont `python3-tk`), SPI, groupes `dialout` et `spi`, virtualenv. Le même que pour une tireuse. |
| `make deploy-borne` | Service `borne-reprise`, réglages de l'écran (Xorg sans root, pas de veille, HDMI forcé), polices de la DA. |
| `make start-borne` | Active la borne au démarrage. |

5. Redémarrer : `sudo reboot`. La borne s'affiche au démarrage. Le code est mis à jour
   par `git-update.sh` avant chaque lancement, comme une tireuse.

Une borne n'a **ni `tibeer` ni `kiosk`** : son seul service est `borne-reprise`
(`config/borne-reprise.service`).

## Écran

L'habillage suit la DA V2 (`TECH_DOC/DESIGN/design-V2/`) : fond Sable avec les
volutes, carte centrée dont la couleur dit l'étape (Loséyan attente, Violet en cours,
Zanana « posez la carte TiBillet », Chouchou succès, Letchi refus). Titres en
Unbounded, messages en Luciole (`polices/`, installées par `make deploy-borne`).
Les images de `images/` sont faites pour un écran 1920 × 1080 et restent centrées sur
un autre écran.

## Exploitation

```bash
make logs-borne                         # journaux en direct (cartes lues, réponses)
# = journalctl -f -o cat SYSLOG_IDENTIFIER=xinit : PAMName=login place le programme
#   dans la session de sysop, `journalctl -u borne-reprise` ne montre que le service
sudo systemctl restart borne-reprise    # relancer la borne
```

Ré-appairer (nouveau PIN) : `make claim-borne PIN=<PIN>`, puis
`sudo systemctl restart borne-reprise`.

## Essayer la borne sur un Pi de tireuse

Pour un essai ponctuel, sans toucher à l'installation de la tireuse : appairer
(`make claim-borne PIN=…`, écrit seulement `reprise_solde/.env`), installer les
polices (`make deploy-borne` n'est PAS à lancer : il installe le service de la borne),
puis lancer une unité **temporaire** avec les réglages de `kiosk.service` (depuis SSH,
Xorg n'a pas le droit d'ouvrir `vt1` autrement) :

```bash
mkdir -p ~/.local/share/fonts && cp reprise_solde/polices/*.ttf ~/.local/share/fonts/ && fc-cache -f
sudo systemctl stop tibeer.service kiosk.service
sudo chvt 1
sudo systemd-run --unit=borne-reprise -p User=sysop \
  -p WorkingDirectory=/home/sysop/tibeer/controlvanne/Pi \
  -p StandardInput=tty -p StandardOutput=journal -p StandardError=journal \
  -p TTYPath=/dev/tty1 -p TTYReset=yes -p TTYVHangup=yes \
  -p PAMName=login -p Environment=DISPLAY=:0 \
  -p Environment=XAUTHORITY=/home/sysop/.Xauthority \
  -p Environment=XDG_RUNTIME_DIR=/run/user/1000 \
  /usr/bin/xinit /home/sysop/tibeer/controlvanne/Pi/.venv/bin/python -m reprise_solde.borne \
  -- /usr/lib/xorg/Xorg :0 -nolisten tcp vt1 -keeptty
```

Revenir en tireuse (un redémarrage suffit aussi) :

```bash
sudo systemctl stop borne-reprise && sudo systemctl reset-failed borne-reprise
sudo systemctl start tibeer.service kiosk.service
```

## Côté serveur (avant la mise en service)

1. Déposer l'export « Solde des comptes » de l'ancien système dans
   `reprise_solde/<schema_du_lieu>.csv`, à la racine du projet Lespass (hors git).
   Colonnes lues : `N° Carte`, `Solde actuel`. Seul le compte au numéro EXACT de la
   carte est repris (les comptes « numéro + lettres » sont ceux de cartes rendues).
2. Dans l'admin, plan comptable : créer la correspondance du moyen
   **« Reprise de solde »** vers le compte **471000** (ou celui du comptable).
3. Le lieu doit avoir une seule monnaie locale (TLF) active, avec son produit de recharge.
