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
```

Si le Pi servait de tireuse, arrêter ses services : ils utilisent le RC522 et l'écran.

```bash
sudo systemctl stop tibeer.service kiosk.service
```

## Appairage

Dans l'admin du lieu, créer un **Terminal** de rôle **LaBoutik** : l'admin donne un code
PIN (valable une heure). Puis, sur le Pi :

```bash
cd controlvanne/Pi
.venv/bin/python -m reprise_solde.appairage <PIN> https://<domaine-du-lieu>
```

La clé est écrite dans `reprise_solde/.env` (droits 600). `make claim` ne convient pas :
il attend une tireuse et consommerait le PIN pour rien.

## Lancement

```bash
cd controlvanne/Pi
DISPLAY=:0 .venv/bin/python -m reprise_solde.borne
```

Échap quitte. Les journaux s'affichent dans le terminal.

## Côté serveur (avant la mise en service)

1. Déposer l'export « Solde des comptes » de l'ancien système dans
   `reprise_solde/<schema_du_lieu>.csv`, à la racine du projet Lespass (hors git).
   Colonnes lues : `N° Carte`, `Solde actuel`. Seul le compte au numéro EXACT de la
   carte est repris (les comptes « numéro + lettres » sont ceux de cartes rendues).
2. Dans l'admin, plan comptable : créer la correspondance du moyen
   **« Reprise de solde »** vers le compte **471000** (ou celui du comptable).
3. Le lieu doit avoir une seule monnaie locale (TLF) active, avec son produit de recharge.
