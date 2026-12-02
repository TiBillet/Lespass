#!/usr/bin/env bash
# Generateur EXTERNE du banc distant : Locust tourne sur CETTE machine, le banc sur le serveur.
# / EXTERNAL generator for the remote bench: Locust runs here, the bench on the server.
#
# LOCALISATION : benchmark/scripts/generateur_externe.sh
#
# POURQUOI : sur un serveur distant, le trafic doit arriver d'une vraie IP publique, comme
# celui d'un festival (tous les terminaux derriere la meme box). Traefik et CrowdSec voient
# alors ce qu'ils verraient en production. Un generateur sur le serveur lui-meme passerait
# par une IP privee de Docker, que CrowdSec ne regarde pas, et prendrait du processeur a
# la pile mesuree.
# / Real public IP, like a festival behind one box; no CPU taken from the measured stack.
#
# DEROULE (avec `make bench ARGS="--generateur-externe ..."` lance sur le serveur) :
# 1. Le serveur recharge l'instantane, puis affiche la commande a lancer ici, avec
#    l'identifiant de la mesure.
# 2. Ce script recupere la description du banc (banc.json, argent.json) sur le serveur.
# 3. Locust tourne ici. Les terminaux se connectent PROGRESSIVEMENT
#    (BANC_TERMINAUX_PAR_MINUTE, 9 par defaut) : le pont des caisses accepte 10 connexions
#    par minute et par IP, et tous les terminaux partagent la meme IP. En vrai festival,
#    les terminaux se connectent un par un avant l'ouverture, et restent connectes.
#    Les statistiques repartent de zero quand tous sont connectes (--reset-stats) : la
#    mesure ne compte pas la montee.
# 4. Les resultats sont copies dans bruts/<identifiant>/ sur le serveur, puis le fichier
#    « generateur_termine » (code de sortie de Locust) debloque la mesure.
# / Fetch banc.json, run Locust with a slow terminal ramp-up, copy results back, unblock.
#
# Usage :
#   BANC_SERVEUR=ubuntu@51.254.132.247 BANC_PORT_SSH=25422 BANC_DOMAINE=futur.devtib.fr \
#     bash benchmark/scripts/generateur_externe.sh <identifiant> <ventes_par_minute> <duree_s> \
#     <tireuses 0|1> <visiteurs> <pages_par_minute>
#
# Variables :
#   BANC_SERVEUR, BANC_PORT_SSH, BANC_DOMAINE    obligatoires (BANC_PORT_SSH : 22 par defaut)
#   BANC_DOSSIER_DISTANT       dossier du banc sur le serveur (banc/Lespass/benchmark)
#   BANC_TERMINAUX_PAR_MINUTE  connexions de terminaux par minute pendant la montee (9)
#   BANC_RECHARGES_PAR_MINUTE  recharges par minute et par terminal de recharge (0 : aucune)
#   BANC_COEURS_DU_GENERATEUR  coeurs de Locust sur cette machine (12-19)

set -euo pipefail

if [ "$#" -ne 6 ]; then
    echo "Usage : generateur_externe.sh <identifiant> <ventes_par_minute> <duree_s> <tireuses 0|1> <visiteurs> <pages_par_minute>" >&2
    exit 1
fi
IDENTIFIANT="$1"
VENTES_PAR_MINUTE="$2"
DUREE_S="$3"
TIREUSES="$4"
VISITEURS="$5"
PAGES_PAR_MINUTE="$6"

SERVEUR="${BANC_SERVEUR:?BANC_SERVEUR manquant (ex. ubuntu@51.254.132.247)}"
PORT_SSH="${BANC_PORT_SSH:-22}"
DOMAINE="${BANC_DOMAINE:?BANC_DOMAINE manquant (ex. futur.devtib.fr)}"
DOSSIER_DISTANT="${BANC_DOSSIER_DISTANT:-banc/Lespass/benchmark}"
TERMINAUX_PAR_MINUTE="${BANC_TERMINAUX_PAR_MINUTE:-9}"
RECHARGES_PAR_MINUTE="${BANC_RECHARGES_PAR_MINUTE:-0}"
COEURS_DU_GENERATEUR="${BANC_COEURS_DU_GENERATEUR:-12-19}"
IMAGE_LOCUST="${BANC_IMAGE_LOCUST:-locustio/locust:2.43.1}"

DOSSIER_DU_BANC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# Dossier de travail a part : ne touche jamais l'etat du banc local (instantanes/en_cours).
# / Separate work folder: never touches the local bench state.
DOSSIER_DE_TRAVAIL="$DOSSIER_DU_BANC/distant"
mkdir -p "$DOSSIER_DE_TRAVAIL/instantanes/en_cours" "$DOSSIER_DE_TRAVAIL/bruts/$IDENTIFIANT"

# 1. Description du banc, depuis le serveur. / 1. Bench description, from the server.
scp -q -P "$PORT_SSH" \
    "$SERVEUR:$DOSSIER_DISTANT/instantanes/en_cours/banc.json" \
    "$SERVEUR:$DOSSIER_DISTANT/instantanes/en_cours/argent.json" \
    "$DOSSIER_DE_TRAVAIL/instantanes/en_cours/"

# 2. Nombre d'appareils : meme calcul que mesurer.py (nombre_d_appareils).
# / 2. Number of devices: same rule as mesurer.py.
NOMBRE_D_APPAREILS=$(python3 - "$DOSSIER_DE_TRAVAIL/instantanes/en_cours/banc.json" "$TIREUSES" "$VISITEURS" "$RECHARGES_PAR_MINUTE" <<'EOF'
import json, sys
banc = json.load(open(sys.argv[1]))
tireuses_actives = sys.argv[2] == "1"
visiteurs = int(sys.argv[3])
recharges_actives = float(sys.argv[4]) > 0
terminaux = 0
for festival in banc["festivals"]:
    for terminal in festival["terminaux"]:
        if terminal["role"] == "vente" and festival["points_de_vente"][terminal["point_de_vente"]]["articles"]:
            terminaux += 1
        if recharges_actives and terminal["role"] == "recharge" and festival["cartes_locales"] and festival["points_de_vente"][terminal["point_de_vente"]]["recharges"]:
            terminaux += 1
tireuses = sum(len(f["tireuses"]) for f in banc["festivals"]) if tireuses_actives else 0
print(terminaux + tireuses + visiteurs)
EOF
)

# 3. Montee : un appareil de plus toutes les 60/TERMINAUX_PAR_MINUTE secondes, plus 60 s
#    de marge (chaque terminal attend jusqu'a 20 s avant de se connecter).
# / 3. Ramp-up: one device every 60/TERMINAUX_PAR_MINUTE s, plus a 60 s margin.
RYTHME_DE_MONTEE=$(python3 -c "print(round($TERMINAUX_PAR_MINUTE / 60, 4))")
DUREE_DE_MONTEE_S=$(python3 -c "import math; print(math.ceil($NOMBRE_D_APPAREILS * 60 / $TERMINAUX_PAR_MINUTE) + 60)")
DUREE_TOTALE_S=$((DUREE_DE_MONTEE_S + DUREE_S))
echo "Generateur externe : $NOMBRE_D_APPAREILS appareils vers https://$DOMAINE/, montee ${DUREE_DE_MONTEE_S} s puis mesure ${DUREE_S} s."

# 4. Locust, ici. / 4. Locust, here.
set +e
docker run --rm --name charge_locust_externe \
    --cpuset-cpus "$COEURS_DU_GENERATEUR" \
    --user "$(id -u):$(id -g)" \
    -v "$DOSSIER_DU_BANC/locust:/mnt/locust:ro" \
    -v "$DOSSIER_DE_TRAVAIL/instantanes:/mnt/instantanes" \
    -v "$DOSSIER_DE_TRAVAIL/bruts:/mnt/bruts" \
    -w /mnt/locust \
    -e BANC_DOMAINE="$DOMAINE" \
    -e BANC_AUTORITE= \
    -e BANC_VENTES_PAR_MINUTE="$VENTES_PAR_MINUTE" \
    -e BANC_RECHARGES_PAR_MINUTE="$RECHARGES_PAR_MINUTE" \
    -e BANC_TIREUSES="$TIREUSES" \
    -e BANC_VISITEURS_WEB="$VISITEURS" \
    -e BANC_PAGES_PAR_MINUTE="$PAGES_PAR_MINUTE" \
    "$IMAGE_LOCUST" \
    -f /mnt/locust/locustfile.py --headless \
    -u "$NOMBRE_D_APPAREILS" -r "$RYTHME_DE_MONTEE" \
    --run-time "${DUREE_TOTALE_S}s" --reset-stats --stop-timeout 15 \
    --csv "/mnt/bruts/$IDENTIFIANT/locust" --only-summary \
    > "$DOSSIER_DE_TRAVAIL/bruts/$IDENTIFIANT/locust_sortie.txt" 2>&1
CODE_DE_LOCUST=$?
set -e
echo "Locust termine (code $CODE_DE_LOCUST)."

# 5. Resultats vers le serveur, puis deblocage de la mesure.
# / 5. Results to the server, then unblock the measurement.
scp -q -P "$PORT_SSH" "$DOSSIER_DE_TRAVAIL/bruts/$IDENTIFIANT/"* "$SERVEUR:$DOSSIER_DISTANT/bruts/$IDENTIFIANT/"
ssh -p "$PORT_SSH" "$SERVEUR" "echo $CODE_DE_LOCUST > $DOSSIER_DISTANT/bruts/$IDENTIFIANT/generateur_termine"
echo "Resultats copies sur le serveur : la mesure continue la-bas."
