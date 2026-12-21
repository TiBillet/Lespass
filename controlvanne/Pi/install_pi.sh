#!/bin/bash
set -e

# ==========================================
#  BOOTSTRAP TIBEER — clone sparse : seul
#  controlvanne/Pi/ est téléchargé, puis
#  délègue à make.
# ==========================================

if [ "$EUID" -eq 0 ]; then
    echo "Ne lance pas ce script en root/sudo."
    echo "Lance-le avec : bash install_pi.sh"
    exit 1
fi

SYSUSER="sysop"
REPO_DIR="/home/$SYSUSER/tibeer"
TARGET_DIR="$REPO_DIR/controlvanne/Pi"

DEFAULT_REPO="https://github.com/TiBillet/Lespass.git"
DEFAULT_BRANCH="main"
DEFAULT_SERVER="https://tibillet.coop/"

echo "=== INSTALLATION TIBEER ==="
echo ""

# ── Questions ──────────────────────────────────────────────
# L'adresse RACINE du serveur TiBillet (pas le sous-domaine tenant).
# Elle sera conservée dans le .env (CLAIM_SERVER_URL) et modifiable ensuite.
# / The TiBillet server ROOT address (not the tenant subdomain).
# Stored in .env (CLAIM_SERVER_URL), editable afterwards.
# Réponse vide : on prend le serveur de la coopérative (DEFAULT_SERVER).
# / Empty answer: use the cooperative's server (DEFAULT_SERVER).
# Le rôle du Pi : une tireuse (le cas habituel), ou une borne de reprise de solde
# des anciennes cartes (voir controlvanne/Pi/reprise_solde/README.md). Une borne
# lit son RC522 et un lecteur USB 125 kHz : pas de question sur le lecteur.
# / Pi role: a tap (usual case) or an old cards balance takeover kiosk.
echo "Ce Pi est :"
echo "  1) une tireuse (défaut)"
echo "  2) une borne de reprise de solde des anciennes cartes"
read -p "Choix [1/2, Défaut: 1] : " ROLE_CHOICE
case "$ROLE_CHOICE" in
    2) ROLE_DU_PI="borne"   ;;
    *) ROLE_DU_PI="tireuse" ;;
esac
echo ""

read -p "URL publique TiBillet [Défaut: ${DEFAULT_SERVER}] (ex: https://tibillet.coop/ ou https://tibillet.mondomaine.tld) : " SERVER
SERVER="${SERVER:-$DEFAULT_SERVER}"
SERVER="${SERVER%/}"

read -p "Code PIN à 6 chiffres (affiché dans l'admin) : " PIN_CODE
while [ -z "$PIN_CODE" ]; do
    echo "Le PIN ne peut pas être vide."
    read -p "Code PIN : " PIN_CODE
done

if [ "$ROLE_DU_PI" = "borne" ]; then
    RFID_TYPE="RC522"
else
    echo ""
    echo "Type de lecteur RFID :"
    echo "  1) RC522   (SPI — défaut)"
    echo "  2) VMA405  (UART/Série USB)"
    echo "  3) ACR122U (USB PC/SC)"
    read -p "Choix [1/2/3, Défaut: 1] : " RFID_CHOICE
    case "$RFID_CHOICE" in
        2) RFID_TYPE="VMA405"  ;;
        3) RFID_TYPE="ACR122U" ;;
        *) RFID_TYPE="RC522"   ;;
    esac
fi

read -p "Dépôt Git [Défaut: $DEFAULT_REPO] : " GIT_REPO
GIT_REPO="${GIT_REPO:-$DEFAULT_REPO}"

read -p "Branche Git [Défaut: $DEFAULT_BRANCH] : " GIT_BRANCH
GIT_BRANCH="${GIT_BRANCH:-$DEFAULT_BRANCH}"

# ── Prérequis minimaux ─────────────────────────────────────
echo ""
echo "[1/3] Prérequis (git, make, python3)..."
sudo apt-get update -qq
sudo apt-get install -y --no-install-recommends git make python3 curl ca-certificates

# ── Clone sparse directement dans REPO_DIR ─────────────────
# Seuls les blobs de controlvanne/Pi/ sont téléchargés (--filter=blob:none
# + sparse-checkout). --depth=1 : pas d'historique, inutile sur le Pi.
# / Only controlvanne/Pi/ blobs are downloaded (--filter=blob:none
# + sparse-checkout). --depth=1: no history, useless on the Pi.

echo ""
echo "[2/3] Clonage sparse de controlvanne/Pi/ ($GIT_BRANCH)..."

REPO_DIR="/home/$SYSUSER/tibeer"

if [ -d "$REPO_DIR/.git" ]; then
    echo "Dépôt existant — mise à jour..."
    git -C "$REPO_DIR" pull
else
    if [ "$(ls -A $REPO_DIR 2>/dev/null)" ]; then
        echo "Dossier $REPO_DIR non vide — sauvegarde..."
        mv "$REPO_DIR" "${REPO_DIR}_bak_$(date +%s)"
    fi
    git clone \
        --no-checkout \
        --depth=1 \
        --filter=blob:none \
        -b "$GIT_BRANCH" \
        "$GIT_REPO" \
        "$REPO_DIR"
    git -C "$REPO_DIR" sparse-checkout init --cone
    git -C "$REPO_DIR" sparse-checkout set controlvanne/Pi
    git -C "$REPO_DIR" checkout "$GIT_BRANCH"
fi

TARGET_DIR="$REPO_DIR/controlvanne/Pi"
chmod +x "$TARGET_DIR/git-update.sh" 2>/dev/null || true

# ── Délégation à make ──────────────────────────────────────
echo ""
echo "[3/3] Lancement de l'installation via make..."
cd "$TARGET_DIR"

# INSECURE=1 bash install_pi.sh : accepte un certificat TLS auto-signe (dev seulement).
# / INSECURE=1 bash install_pi.sh: accept a self-signed TLS certificate (dev only).
if [ "$ROLE_DU_PI" = "borne" ]; then
    # Borne : l'appairage d'abord (le PIN ne vit qu'une heure), avec le python3 du
    # système ; puis les dépendances, l'écran et le service borne-reprise. Ni
    # tibeer ni kiosk.
    # / Kiosk: pairing first (PIN lives one hour), then deps, screen and service.
    make claim-borne PIN="$PIN_CODE" SERVER="$SERVER" INSECURE="${INSECURE:-}"
    make install RFID="$RFID_TYPE"
    make deploy-borne
    make start-borne
else
    make claim PIN="$PIN_CODE" SERVER="$SERVER" RFID="$RFID_TYPE" INSECURE="${INSECURE:-}"
    make install RFID="$RFID_TYPE"
    make deploy
    make start
fi

# ── Fin ────────────────────────────────────────────────────
echo ""
echo "=== INSTALLATION TERMINÉE ==="
if [ "$ROLE_DU_PI" = "borne" ]; then
    echo "Borne de reprise de solde : $(grep SERVER_URL $TARGET_DIR/reprise_solde/.env | cut -d= -f2)"
    echo "Journaux : journalctl -f -o cat SYSLOG_IDENTIFIER=xinit  (ou make logs-borne)"
else
    echo "Kiosk URL : $(grep SERVER_URL $TARGET_DIR/.env | cut -d= -f2)/controlvanne/kiosk/$(grep TIREUSE_UUID $TARGET_DIR/.env | cut -d= -f2)/"
fi
echo ""
read -p "Redémarrer maintenant ? (o/n) : " REBOOT_NOW
if [[ "$REBOOT_NOW" =~ ^[oO]$ ]]; then
    sudo reboot
fi
