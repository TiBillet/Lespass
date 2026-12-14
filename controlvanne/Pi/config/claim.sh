#!/bin/bash
# Appairage TiBeer : récupère les credentials depuis le serveur et écrit le .env
# / TiBeer pairing: fetches credentials from server and writes .env
#
# Usage : bash claim.sh <pin> <server> [rfid_type] [insecure]
# <server> = adresse RACINE du serveur TiBillet (pas le sous-domaine tenant).
# <insecure> = 1 pour accepter un certificat TLS auto-signe (dev seulement).
# / <server> = TiBillet server ROOT address (not the tenant subdomain).
# / <insecure> = 1 to accept a self-signed TLS certificate (dev only).
#
# Le .env existant n'est PAS remplace : seules les cles d'appairage sont mises
# a jour. Les reglages faits a la main (VALVE_ACTIVE_HIGH, GPIO, SSL_VERIFY...)
# sont gardes. Une copie datee de l'ancien .env est faite avant.
# / The existing .env is NOT replaced: only the pairing keys are updated.
# Hand-made settings are kept. A dated copy of the old .env is made first.

set -e

# Tout fichier cree par ce script (.env, copie, fichier temporaire) n'est lisible
# que par son proprietaire : ils contiennent la cle d'API.
# / Every file created here is owner-only: they hold the API key.
umask 077

PIN_CODE="$1"
SERVER="$2"
RFID_TYPE="${3:-RC522}"
INSECURE="${4:-}"

# Dossier Pi/ = parent du dossier config/ où vit ce script.
# / Pi/ folder = parent of the config/ folder where this script lives.
TARGET_DIR="$(cd "$(dirname "$0")/.." && pwd)"
FICHIER_ENV="${TARGET_DIR}/.env"

[ -n "$PIN_CODE" ] || { echo "Usage: bash claim.sh <pin> <server> [rfid_type] [insecure]"; exit 1; }
[ -n "$SERVER"   ] || { echo "SERVER manquant."; exit 1; }
SERVER="${SERVER%/}"

# Par defaut, curl verifie le certificat TLS du serveur. C'est indispensable :
# la reponse contient la cle d'API du Pi et l'adresse du serveur a contacter.
# Sans verification, un faux serveur sur le reseau pourrait les fournir ou les voler.
# -k n'est ajoute que si on le demande (INSECURE=1), pour un serveur de dev.
# / curl checks the server TLS certificate by default: the response carries the
# Pi API key and server address. -k is only added on request (INSECURE=1, dev).
OPTIONS_CURL=(-s)
if [ "$INSECURE" = "1" ]; then
    echo "ATTENTION : certificat TLS non verifie (INSECURE=1). A n'utiliser qu'en dev."
    OPTIONS_CURL+=(-k)
fi

echo "Appairage en cours avec $SERVER..."

# On NE met PAS -f (--fail) : il ferait sortir curl sans nous laisser lire la reponse.
# Or c'est justement le corps de la reponse qui dit POURQUOI l'appairage echoue — et le
# cas le plus frequent est un code PIN expire (il ne vit qu'une heure).
# "|| true" : si curl echoue (reseau, certificat), set -e arreterait le script sans
# message. On laisse passer : le code HTTP vaut alors 000, traite plus bas.
# / We do NOT use -f (--fail): it would exit before we can read the body, and the body is
# exactly what tells us WHY it failed — most often an expired PIN (they live one hour).
# / "|| true": a curl failure would stop the script silently (set -e); code 000 is handled below.
HTTP_ET_CORPS=$(curl "${OPTIONS_CURL[@]}" -w "\n%{http_code}" -X POST "${SERVER}/api/discovery/claim/" \
    -H "Content-Type: application/json" \
    -d "{\"pin_code\": \"${PIN_CODE}\"}") || true

CODE_HTTP=$(echo "$HTTP_ET_CORPS" | tail -n 1)
RESPONSE=$(echo "$HTTP_ET_CORPS" | sed '$d')

if [ "$CODE_HTTP" != "200" ]; then
    echo
    echo "Appairage echoue (HTTP $CODE_HTTP)."
    echo "Reponse du serveur : $RESPONSE"
    echo
    case "$CODE_HTTP" in
        400)
            echo "Causes possibles :"
            echo "  - le code PIN a EXPIRE (il ne vit qu'une heure) ;"
            echo "  - le code PIN a deja ete utilise ;"
            echo "  - le code PIN est faux."
            echo
            echo "Regenerez-en un : Admin > Terminaux materiels > Terminaux"
            echo "                  > cocher la ligne > « Generer un nouveau code PIN »."
            ;;
        429)
            echo "Trop de tentatives. Attendez une minute avant de reessayer."
            ;;
        000)
            echo "Le serveur n'a pas repondu. Causes possibles :"
            echo "  - pas de reseau, ou adresse fausse : $SERVER ;"
            echo "  - certificat TLS refuse. En dev avec un certificat auto-signe :"
            echo "    make claim PIN=... SERVER=... INSECURE=1"
            ;;
        *)
            echo "Verifiez l'adresse du serveur : $SERVER"
            echo "(C'est l'adresse RACINE de TiBillet, PAS le sous-domaine du lieu.)"
            ;;
    esac
    exit 1
fi

SERVER_URL=$(echo "$RESPONSE" | python3 -c "import sys,json; print(json.load(sys.stdin)['server_url'])")
API_KEY=$(echo    "$RESPONSE" | python3 -c "import sys,json; print(json.load(sys.stdin)['api_key'])")
TIREUSE_UUID=$(echo "$RESPONSE" | python3 -c "import sys,json; print(json.load(sys.stdin).get('tireuse_uuid', ''))")

[ -n "$SERVER_URL" ] || { echo "Appairage echoue : reponse du serveur illisible."; exit 1; }
[ -n "$TIREUSE_UUID" ] || { echo "Appairage echoue : le serveur n'a renvoye aucune tireuse. Le code PIN correspond-il bien a une tireuse ?"; exit 1; }

# Ecrit CLE=VALEUR dans le .env : remplace la ligne si la cle existe, sinon
# l'ajoute a la fin. Les autres lignes (et les commentaires) ne bougent pas.
# awk plutot que sed : une valeur contenant "|" ou "&" casserait sed.
# / Writes KEY=VALUE in .env: replaces the line if the key exists, else appends.
# awk rather than sed: a value with "|" or "&" would break sed.
ecrire_valeur_env() {
    local cle="$1"
    local valeur="$2"
    if grep -q "^${cle}=" "$FICHIER_ENV"; then
        awk -v cle="$cle" -v valeur="$valeur" \
            'index($0, cle "=") == 1 { print cle "=" valeur; next } { print }' \
            "$FICHIER_ENV" > "${FICHIER_ENV}.tmp"
        # cat > plutot que mv : le .env garde ses droits (600) et son proprietaire.
        # / cat > rather than mv: .env keeps its mode (600) and owner.
        cat "${FICHIER_ENV}.tmp" > "$FICHIER_ENV"
        rm -f "${FICHIER_ENV}.tmp"
    else
        echo "${cle}=${valeur}" >> "$FICHIER_ENV"
    fi
}

# Premier appairage : le .env est cree depuis le modele.
# Reappairage : on garde le .env, apres en avoir fait une copie datee.
# / First pairing: .env is created from the template.
# / Re-pairing: .env is kept, after a dated copy.
if [ -f "$FICHIER_ENV" ]; then
    COPIE_ENV="${FICHIER_ENV}.bak-$(date +%Y%m%d-%H%M%S)"
    cp -p "$FICHIER_ENV" "$COPIE_ENV"
    chmod 600 "$COPIE_ENV"
    echo "Ancien .env copie dans : $COPIE_ENV"
else
    cp "${TARGET_DIR}/config/env_example" "$FICHIER_ENV"
fi

# chmod AVANT d'ecrire la cle d'API : elle ne doit jamais etre lisible par les autres.
# / chmod BEFORE writing the API key: it must never be readable by others.
chmod 600 "$FICHIER_ENV"

ecrire_valeur_env SERVER_URL       "$SERVER_URL"
ecrire_valeur_env CLAIM_SERVER_URL "$SERVER"
ecrire_valeur_env API_KEY          "$API_KEY"
ecrire_valeur_env TIREUSE_UUID     "$TIREUSE_UUID"
ecrire_valeur_env RFID_TYPE        "$RFID_TYPE"

echo "Appairage reussi. Tenant: ${SERVER_URL} — Tireuse: ${TIREUSE_UUID}"
