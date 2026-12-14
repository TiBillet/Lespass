#!/usr/bin/env bash
# Pilote du banc de charge : preparer, instantane, recharger, mesurer, arreter.
# / Load bench driver: prepare, snapshot, reload, measure, stop.
#
# LOCALISATION : benchmark/scripts/banc.sh (appele par les cibles `make bench*`)
# Spec : TECH_DOC/SESSIONS/CHARGE/SPEC.md §6.4, §12.
#
# Sous-commandes :
#   preparer [echelle]   pile neuve, Lespass installe, fixtures (temps 1), argent (temps 2),
#                        puis instantane. echelle = petite | moyenne | complete (defaut moyenne).
#                        DETRUIT les volumes du banc (jamais ceux de dev).
#                        BANC_SANS_ANCIEN_FEDOW=1 : festivals jamais relies a l'ancien Fedow,
#                        cartes toutes locales (moteur Lespass seul). Instantane « <echelle>_sans_fedow ».
#   instantane           dump SQL de Lespass + copie SQLite de l'ancien Fedow + faux Stripe
#   recharger [id]       recharge un instantane depuis zero (defaut : le dernier)
#   mesurer              une mesure (benchmark/scripts/mesurer.py), JSON + compte rendu HTML
#   profiler [a] [d]     profil py-spy des workers Gunicorn : attend a s, profile d s (SVG)
#   arreter              arrete la pile du banc (garde les volumes)
#
# Ne fait JAMAIS de sudo : le turbo se coupe a part (make turbo-off).
# / Never uses sudo: turbo is handled by make turbo-off.

set -euo pipefail

DOSSIER_DU_BANC="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$DOSSIER_DU_BANC"
COMPOSE=(docker compose -f docker-compose.charge.yml)

# Banc DISTANT (BANC_DISTANT=1) : sur un serveur, derriere son Traefik + CrowdSec, avec un
# vrai domaine (BANC_DOMAINE). Voir docker-compose.distant.yml et le README (« Banc distant »).
# / Remote bench: on a server, behind its Traefik + CrowdSec, with a real domain.
DOMAINE_DU_BANC="${BANC_DOMAINE:-tibillet.banc}"
if [ "${BANC_DISTANT:-0}" = "1" ]; then
    if [ -z "${BANC_DOMAINE:-}" ]; then
        echo "BANC_DISTANT=1 demande BANC_DOMAINE (par exemple futur.devtib.fr)." >&2
        exit 1
    fi
    COMPOSE+=(-f docker-compose.distant.yml)
    # Coeurs 0-1 pour la pile Lespass, comme le VPS de production a 2 vCPU.
    # / Cores 0-1 for the Lespass stack, like the 2-vCPU production VPS.
    export BANC_CPUSET="${BANC_CPUSET:-0-1}"
    # Point TLS du banc : aucun (Traefik du serveur). Certificats : Let's Encrypt.
    # / No bench TLS endpoint (the server's Traefik). Let's Encrypt certificates.
    SERVICE_TLS_DU_BANC=""
    OPTIONS_CURL_DE_L_AUTORITE=()
else
    SERVICE_TLS_DU_BANC="tls"
    OPTIONS_CURL_DE_L_AUTORITE=(--cacert /certs/autorite.pem)
fi

# Echelles des fixtures (TECH_DOC/SESSIONS/CHARGE/SPEC.md §6.2). « complete » est le cas de
# reference (plusieurs heures de preparation) ; « moyenne » garde 100 terminaux et 10
# tireuses avec moins de cartes ; « petite » sert a mettre le banc au point.
# / Fixture scales: complete = reference case (hours), moyenne = 100 terminals, petite = tuning.
arguments_de_l_echelle() {
    case "$1" in
        petite)   echo "--festivals 2 --terminaux-grand 20 --terminaux-moyen 4 --tireuses 4 --cartes-grand 100 --cartes-moyen 20" ;;
        moyenne)  echo "--festivals 3 --terminaux-grand 100 --terminaux-moyen 10 --tireuses 10 --cartes-grand 2000 --cartes-moyen 200" ;;
        complete) echo "--festivals 10 --terminaux-grand 100 --terminaux-moyen 10 --tireuses 10 --cartes-grand 30000 --cartes-moyen 2000" ;;
        *) echo "Echelle inconnue : $1 (petite, moyenne, complete)" >&2; exit 1 ;;
    esac
}

# Commande Django dans un conteneur jetable DEBUG=1 TEST=1 (fixtures, migrations).
# / Django command in a throwaway DEBUG=1 TEST=1 container.
django_jetable() {
    "${COMPOSE[@]}" run --rm --no-deps -e DEBUG=1 -e TEST=1 --entrypoint bash django -c \
        "export PATH=/home/tibillet/.local/bin:\$PATH; cd /DjangoFiles && $1"
}

attendre_lespass() {
    echo "Attente de Lespass (https://$DOMAINE_DU_BANC/)..."
    for _ in $(seq 1 60); do
        code=$(docker run --rm --network charge_banc -v "$DOSSIER_DU_BANC/certs:/certs:ro" curlimages/curl:latest \
            -s -o /dev/null -w "%{http_code}" "${OPTIONS_CURL_DE_L_AUTORITE[@]}" "https://$DOMAINE_DU_BANC/" || true)
        if [ "$code" = "200" ]; then echo "Lespass repond."; return 0; fi
        sleep 5
    done
    echo "Lespass ne repond pas." >&2
    exit 1
}

demarrer_les_services_de_base() {
    bash scripts/fabriquer_certificats.sh
    python3 scripts/fabriquer_env_banc.py
    mkdir -p pile/logs pile/www pile/fedow_logs pile/fedow_www pile/faux_stripe instantanes bruts resultats comptes-rendus
    "${COMPOSE[@]}" up -d postgres redis memcached fedow_memcached faux-stripe mailpit
    # shellcheck disable=SC2086  # vide en distant / empty when remote
    "${COMPOSE[@]}" up -d --no-deps fedow $SERVICE_TLS_DU_BANC
}

demarrer_lespass() {
    "${COMPOSE[@]}" up -d --no-deps django
    "${COMPOSE[@]}" up -d --no-deps --force-recreate lespass_nginx
    attendre_lespass
}

preparer() {
    local echelle="${1:-moyenne}"
    local arguments
    arguments=$(arguments_de_l_echelle "$echelle")
    local nom_de_l_instantane="$echelle"
    # Variante sans ancien Fedow : l'ancien Fedow tourne quand meme pendant la preparation
    # (l'installation de Lespass l'attend), mais aucun festival ne lui est relie. Le nom de
    # l'instantane ne contient pas de tiret : mesurer.py lit l'echelle apres le dernier.
    # / Without the old Fedow: it runs during preparation, but no festival is linked to it.
    if [ "${BANC_SANS_ANCIEN_FEDOW:-0}" = "1" ]; then
        arguments="$arguments --sans-ancien-fedow"
        nom_de_l_instantane="${echelle}_sans_fedow"
    fi
    echo "== Preparation du banc, echelle $nom_de_l_instantane (les volumes du banc sont recrees) =="

    # La preparation n'est pas une mesure : Django y a plus de RAM que le gabarit, sinon
    # Celery (6 enfants chauds, un mail par recharge) est tue en boucle et les mails de
    # connexion se perdent. `recharger` recree Django avec la RAM du gabarit.
    # / Preparation is not a measurement: Django gets more RAM; `recharger` restores the template's.
    export BANC_MEM_DJANGO="${BANC_MEM_DJANGO_PREPARATION:-4000m}"
    # Le temps 2 connecte des milliers de cartes depuis une seule IP : le plafond de
    # demandes de code par IP est leve. `recharger` recree Django avec la valeur de
    # production (docker-compose.charge.yml).
    # / Step 2 logs in thousands of cards from one IP: per-IP code limit lifted.
    export BANC_PLAFOND_CODES_PAR_IP="${BANC_PLAFOND_CODES_PAR_IP_PREPARATION:-100000}"

    "${COMPOSE[@]}" --profile generateur down -v --remove-orphans
    rm -rf pile/faux_stripe/* pile/logs/* instantanes/en_cours
    demarrer_les_services_de_base
    echo "Attente de l'ancien Fedow..."
    for _ in $(seq 1 60); do
        if docker logs charge_fedow 2>&1 | grep -q "Banc : ancien Fedow"; then break; fi
        sleep 3
    done

    echo "== Lespass : migrations du schema public et installation =="
    django_jetable "poetry run python manage.py migrate_schemas --shared > logs/migrate_shared.log 2>&1 && poetry run python manage.py install > logs/install.log 2>&1"

    echo "== Temps 1 : fixtures ($arguments) =="
    local debut_temps_1=$SECONDS
    django_jetable "poetry run python manage.py preparer_banc_de_charge $arguments > logs/fixtures.log 2>&1"
    echo "Temps 1 : $((SECONDS - debut_temps_1)) s"

    demarrer_lespass

    echo "== Temps 2 : l'argent des cartes, par les vrais parcours =="
    local debut_temps_2=$SECONDS
    "${COMPOSE[@]}" run --rm --no-deps --entrypoint python locust /mnt/locust/construire_argent.py | tee pile/logs/argent.log
    echo "Temps 2 : $((SECONDS - debut_temps_2)) s"

    instantane "$nom_de_l_instantane"
}

instantane() {
    local echelle="${1:-inconnue}"
    local identifiant
    identifiant="$(date +%Y-%m-%d-%H%M)-$echelle"
    local dossier="instantanes/$identifiant"
    mkdir -p "$dossier"
    echo "== Instantane $identifiant =="

    # 1. Dump SQL de Lespass (format personnalise : pg_restore -j le recharge en parallele).
    # / 1. Lespass SQL dump (custom format).
    docker exec charge_postgres bash -c 'pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB"' > "$dossier/lespass.dump"

    # 2. Copie coherente de la base SQLite de l'ancien Fedow (.backup gere le WAL).
    # / 2. Consistent copy of the old Fedow's SQLite database.
    docker exec charge_fedow bash -c "sqlite3 /home/fedow/Fedow/database/db.sqlite3 \".backup '/tmp/fedow.sqlite3'\""
    docker cp charge_fedow:/tmp/fedow.sqlite3 "$dossier/fedow.sqlite3"

    # 3. Etat du faux Stripe. / 3. Fake Stripe state.
    docker run --rm --network charge_banc curlimages/curl:latest -s -X POST http://faux-stripe:8080/banc/sauvegarder > /dev/null
    cp pile/faux_stripe/faux_stripe.json "$dossier/faux_stripe.json"

    # 4. Description du banc, argent de depart, et fiche de l'instantane.
    # / 4. Bench description, starting money, snapshot card.
    cp instantanes/en_cours/banc.json "$dossier/banc.json"
    cp instantanes/en_cours/argent.json "$dossier/argent.json" 2> /dev/null || true
    python3 - "$dossier" "$identifiant" <<'EOF'
import json, subprocess, sys, datetime
dossier, identifiant = sys.argv[1], sys.argv[2]
def sortie(commande):
    return subprocess.run(commande, shell=True, capture_output=True, text=True).stdout.strip()
banc = json.load(open(f"{dossier}/banc.json"))
fiche = {
    "identifiant": identifiant,
    "date": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
    "commit_lespass": sortie("git -C .. rev-parse HEAD"),
    "commit_fedow": sortie("git -C ../../Fedow rev-parse HEAD"),
    "migrations_lespass": sortie("docker exec charge_postgres bash -c 'psql -U \"$POSTGRES_USER\" -d \"$POSTGRES_DB\" -tAc \"select count(*) from django_migrations\"'"),
    "festivals": len(banc["festivals"]),
    "terminaux": sum(len(f["terminaux"]) for f in banc["festivals"]),
    "tireuses": sum(len(f["tireuses"]) for f in banc["festivals"]),
    "cartes": sum(len(f["cartes_fed"]) + len(f["cartes_locales"]) for f in banc["festivals"]),
}
json.dump(fiche, open(f"{dossier}/instantane.json", "w"), indent=1)
print(json.dumps(fiche, indent=1))
EOF
    ln -sfn "$identifiant" instantanes/dernier
    echo "Instantane ecrit : benchmark/$dossier"
}

recharger() {
    local identifiant="${1:-dernier}"
    local dossier="instantanes/$identifiant"
    if [ ! -f "$dossier/lespass.dump" ]; then
        echo "Instantane introuvable : benchmark/$dossier" >&2
        exit 1
    fi
    echo "== Rechargement de l'instantane $(readlink -f "$dossier" | xargs basename) depuis zero =="
    demarrer_les_services_de_base
    "${COMPOSE[@]}" stop django lespass_nginx fedow > /dev/null

    # 1. Base Lespass vide, puis restauration en parallele.
    # / 1. Empty Lespass database, then parallel restore.
    docker cp "$dossier/lespass.dump" charge_postgres:/tmp/lespass.dump
    docker exec charge_postgres bash -c '
        dropdb -U "$POSTGRES_USER" --if-exists --force "$POSTGRES_DB" &&
        createdb -U "$POSTGRES_USER" "$POSTGRES_DB" &&
        pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" -j 4 --no-owner /tmp/lespass.dump &&
        psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -qc "create extension if not exists pg_stat_statements" &&
        rm /tmp/lespass.dump'

    # 2. Base SQLite de l'ancien Fedow (conteneur arrete : on passe par son volume).
    # / 2. The old Fedow's SQLite database, through its volume.
    docker run --rm -v charge_charge_fedow_db:/base -v "$DOSSIER_DU_BANC/$dossier:/instantane:ro" alpine:3 sh -c \
        'rm -f /base/db.sqlite3 /base/db.sqlite3-wal /base/db.sqlite3-shm && cp /instantane/fedow.sqlite3 /base/db.sqlite3 && chown 1000:1000 /base/db.sqlite3'

    # 3. Faux Stripe, Redis, memcached et mailpit remis a zero (SPEC §6.4).
    # / 3. Fake Stripe, Redis, memcached and mailpit reset.
    cp "$dossier/faux_stripe.json" pile/faux_stripe/faux_stripe.json
    "${COMPOSE[@]}" restart faux-stripe memcached fedow_memcached > /dev/null
    docker exec charge_redis redis-cli FLUSHALL > /dev/null
    docker run --rm --network charge_banc curlimages/curl:latest -s -X DELETE http://mailpit:8025/api/v1/messages > /dev/null

    # 4. Description du banc pour le generateur. / 4. Bench description for the generator.
    mkdir -p instantanes/en_cours
    cp "$dossier/banc.json" instantanes/en_cours/banc.json
    cp "$dossier/argent.json" instantanes/en_cours/argent.json 2> /dev/null || true

    # 5. Redemarrage, puis migrations du code courant (l'instantane peut etre plus vieux).
    #    L'ancien Fedow fait son `migrate` a son demarrage. Instantane sans ancien Fedow :
    #    il reste ARRETE. Un appel oublie vers lui sortirait en erreur dans la mesure.
    # / 5. Restart, then migrations. Without the old Fedow: it stays STOPPED, so a
    #   forgotten call shows up as an error in the measurement.
    if grep -q '"sans_ancien_fedow": true' "$dossier/banc.json"; then
        echo "Instantane sans ancien Fedow : l'ancien Fedow reste arrete."
    else
        "${COMPOSE[@]}" up -d --no-deps fedow > /dev/null
    fi
    django_jetable "poetry run python manage.py migrate_schemas --executor=multiprocessing > logs/migrate_rechargement.log 2>&1"
    demarrer_lespass
    echo "Instantane recharge."
}

# Profil du processeur des workers Gunicorn, pendant une mesure, par py-spy.
# py-spy tourne dans un conteneur jetable qui partage les processus de charge_django
# (--pid=container:) : rien n'est installe dans l'image de Lespass, donc rien n'arrive en
# production. Il tourne sur les coeurs du generateur, et lit sans mettre les workers en
# pause (--nonblocking). Resultat : un flamegraph SVG, a ouvrir dans un navigateur.
# / CPU profile of Gunicorn workers with py-spy, from a throwaway sidecar container.
profiler() {
    local attente_s="${1:-60}"
    local duree_s="${2:-300}"
    local fichier_de_sortie="${3:-bruts/profils/$(date +%Y-%m-%d-%H%M)-gunicorn.svg}"
    mkdir -p "$(dirname "$fichier_de_sortie")"
    local dossier_de_sortie
    dossier_de_sortie="$(cd "$(dirname "$fichier_de_sortie")" && pwd)"

    # Le maitre Gunicorn (le plus ancien) ; --subprocesses suit ses workers.
    # / The Gunicorn master (oldest); --subprocesses follows its workers.
    local pid_du_maitre_gunicorn
    pid_du_maitre_gunicorn=$(docker exec charge_django pgrep -of "gunicorn TiBillet.wsgi")

    echo "Profil py-spy : attente ${attente_s} s, puis ${duree_s} s -> benchmark/$fichier_de_sortie"
    sleep "$attente_s"
    docker run --rm --pid="container:charge_django" --cap-add SYS_PTRACE --cpuset-cpus 12-19 \
        -v "$dossier_de_sortie:/profils" python:3.11-slim sh -c \
        "pip install -q --root-user-action=ignore py-spy && py-spy record --pid $pid_du_maitre_gunicorn --subprocesses --nonblocking --rate 50 --duration $duree_s --output /profils/$(basename "$fichier_de_sortie"); code=\$?; chown -R 1000:1000 /profils; exit \$code"
}

case "${1:-}" in
    preparer)   preparer "${2:-moyenne}" ;;
    instantane) instantane "${2:-inconnue}" ;;
    recharger)  recharger "${2:-dernier}" ;;
    mesurer)    shift; python3 scripts/mesurer.py "$@" ;;
    profiler)   profiler "${2:-60}" "${3:-300}" "${4:-}" ;;
    arreter)    "${COMPOSE[@]}" --profile generateur stop ;;
    *) echo "Usage : banc.sh preparer [petite|moyenne|complete] | instantane | recharger [id] | mesurer | profiler [attente_s] [duree_s] | arreter" >&2; exit 1 ;;
esac
