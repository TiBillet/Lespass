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

## Installation

Le code s'utilise depuis `controlvanne/Pi/`, avec l'environnement Python de la tireuse
(`.venv`, qui a déjà `pyserial`, `mfrc522`, `requests`).

```bash
sudo apt install python3-tk           # l'écran (tkinter)
sudo usermod -aG dialout,spi $USER    # lecteur USB et RC522 (se reconnecter ensuite)

# Les polices de la DA (Unbounded, Luciole), converties en TTF dans polices/ :
# tkinter ne lit que les polices installées.
mkdir -p ~/.local/share/fonts
cp controlvanne/Pi/reprise_solde/polices/*.ttf ~/.local/share/fonts/
fc-cache -f
```

L'habillage suit la DA V2 (`TECH_DOC/DESIGN/design-V2/`) : fond Sable avec les
volutes, carte centrée dont la couleur dit l'étape. Les images de `images/` sont faites
pour un écran 1920 × 1080 et restent centrées sur un autre écran.

Si le Pi servait de tireuse, arrêter ses services : ils utilisent le RC522 et l'écran.

```bash
sudo systemctl stop tibeer.service kiosk.service
```

## Appairage

Dans l'admin du lieu, créer un **Terminal** de rôle **LaBoutik** : l'admin donne un code
PIN (valable une heure). Puis, sur le Pi :

```bash
cd controlvanne/Pi
.venv/bin/python -m reprise_solde.appairage <PIN> https://tibillet.coop
```

L'appairage se fait sur le **domaine public** (`https://tibillet.coop`, comme
`CLAIM_SERVER_URL` de la tireuse), pas sur celui du lieu (404) : le serveur répond
avec l'adresse du lieu.

La clé est écrite dans `reprise_solde/.env` (droits 600). `make claim` ne convient pas :
il attend une tireuse et consommerait le PIN pour rien.

## Lancement

Depuis SSH, Xorg n'a pas le droit d'ouvrir l'écran (`vt1`). On lance donc la borne
dans une unité systemd **temporaire**, avec les réglages de `kiosk.service`. Elle
n'est pas activée au démarrage : un redémarrage remet le Pi en tireuse.

```bash
sudo systemctl stop tibeer.service kiosk.service
sudo chvt 1
sudo systemd-run --unit=borne-reprise -p User=sysop \
  -p WorkingDirectory=/home/sysop/tibeer/controlvanne/Pi \
  -p StandardInput=tty -p TTYPath=/dev/tty1 -p TTYReset=yes -p TTYVHangup=yes \
  -p PAMName=login -p Environment=DISPLAY=:0 \
  -p Environment=XAUTHORITY=/home/sysop/.Xauthority \
  -p Environment=XDG_RUNTIME_DIR=/run/user/1000 \
  /usr/bin/xinit /home/sysop/tibeer/controlvanne/Pi/.venv/bin/python -m reprise_solde.borne \
  -- /usr/lib/xorg/Xorg :0 -nolisten tcp vt1 -keeptty
```

Revenir en tireuse :

```bash
sudo systemctl stop borne-reprise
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
