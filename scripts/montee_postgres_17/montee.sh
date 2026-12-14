#!/usr/bin/env bash
# Monte Postgres de 13 a 17 : sauvegarde, empreinte, echange, restauration, controles
# / Upgrades Postgres from 13 to 17: dump, fingerprint, swap, restore, checks
#
# LOCALISATION : scripts/montee_postgres_17/montee.sh
# Spec : TECH_DOC/SESSIONS/POSTGRES/SPEC.md, section 5. A lancer sur l'HOTE, dans byobu/tmux.
#
# USAGE :
#   scripts/montee_postgres_17/montee.sh <prod|dev|repetition>                 la montee
#   scripts/montee_postgres_17/montee.sh <prod|dev|repetition> rouvrir         relance l'application
#   scripts/montee_postgres_17/montee.sh <prod|dev|repetition> retour-arriere  remet la 13 et rouvre
#
# UN TRONC COMMUN, TROIS ENVIRONNEMENTS. Les etapes 1 a 10 sont les memes partout. Ce qui
# change d'un environnement a l'autre est range dans des fonctions, une par environnement :
# prendre_le_verrou, verifier_que_la_cible_est_vide, arreter_les_ecrivains,
# echanger_postgres, rouvrir, retour_arriere.
# - prod       : docker-compose.prod.yml, dossier ./database -> ./database17.
# - dev        : docker-compose.yml, volume lespass_dev_db -> lespass_dev_db17 (repetition B).
# - repetition : la pile isolee de repetition.yml, repetition_pg13 -> repetition_pg17
#                (repetition A, preparee par preparer_repetition.sh).
#
# FLUX :
#  0. Verrou (prod : celui de make update, et ligne saveDb.sh de la crontab en commentaire).
#  1. Controles : aucun pg_dump en cours, place sur le disque, cible vide, pas de dump deja la.
#  2. Arret de tout ce qui ecrit dans la base. Puis : plus aucune connexion a la base.
#  3. pg_dump -Fc de la base, dans le dossier de sauvegarde.
#  4. Empreinte « avant » (empreinte.sql).
#  5. Echange : arret propre de la 13, demarrage de la 17 sur un dossier neuf.
#  6. Attente de la 17, en TCP, avec le mot de passe (comme Django). Controle des reglages.
#  7. pg_restore -j 2 --exit-on-error.
#  8. vacuumdb --analyze-only : les statistiques ne sont pas dans le dump.
#  9. Controles : aucune connexion, empreinte « apres », diff vide, manage.py check.
# 10. Point de non-retour : on rouvre (en prod, apres confirmation).
#
# EN CAS D'ECHEC, le script dit ou on en est et quoi lancer : « rouvrir » si la 13 tourne
# encore, « retour-arriere » si l'echange est fait. La 13 n'est jamais modifiee : son dossier
# reste intact, et la 17 demarre dans un dossier a part.
# / On failure, the script tells what to run next. The 13 data directory is never modified.
#
# DONNEES PERSONNELLES : le script n'affiche que des nombres, des noms de tables et des md5.

set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/../.."

ENVIRONNEMENT="${1:-}"
ACTION="${2:-montee}"
DOSSIER_DU_SCRIPT="scripts/montee_postgres_17"
DOSSIER_DES_COPIES="logs/montee_postgres_17"

case "$ENVIRONNEMENT" in
    prod|dev|repetition) ;;
    *)
        echo "usage : $0 <prod|dev|repetition> [rouvrir|retour-arriere]" >&2
        exit 1
        ;;
esac
case "$ACTION" in
    montee|rouvrir|retour-arriere) ;;
    *)
        echo "usage : $0 <prod|dev|repetition> [rouvrir|retour-arriere]" >&2
        exit 1
        ;;
esac


# ---------------------------------------------------------------------------------------
# Parametres de chaque environnement
# CONTENEUR_OUTIL : le conteneur qui a le client Postgres 17 et les variables POSTGRES_*.
# HOTE_POSTGRES_AVANT / APRES : le nom de la 13 et de la 17 sur le reseau Docker. En prod et
# en dev, c'est le meme nom : on change l'image et le dossier du meme service, car
# cron/saveDb.sh, mise_a_jour_prod.sh et l'alias « postgres » de Django en dependent.
# DOSSIER_DU_DUMP : dans le conteneur outil. En prod, hors de /Backup/dumps : saveDb.sh
# efface tout fichier de plus de 30 min dans ce dossier-la (SPEC.md, piege 13).
# / Per-environment settings.
# ---------------------------------------------------------------------------------------
case "$ENVIRONNEMENT" in
    prod)
        CONTENEUR_OUTIL="lespass_django"
        HOTE_POSTGRES_AVANT="lespass_postgres"
        HOTE_POSTGRES_APRES="lespass_postgres"
        DOSSIER_DU_DUMP="/Backup/pg17"
        FICHIER_COMPOSE="docker-compose.prod.yml"
        DOSSIER_OU_MESURER_LA_PLACE="."
        ;;
    dev)
        CONTENEUR_OUTIL="lespass_django"
        HOTE_POSTGRES_AVANT="lespass_postgres"
        HOTE_POSTGRES_APRES="lespass_postgres"
        DOSSIER_DU_DUMP="/DjangoFiles/backup/pg17"
        FICHIER_COMPOSE="docker-compose.yml"
        DOSSIER_OU_MESURER_LA_PLACE="$(docker info -f '{{.DockerRootDir}}')"
        VOLUME_CIBLE_DEV="lespass_lespass_dev_db17"
        ;;
    repetition)
        CONTENEUR_OUTIL="repetition_outil"
        HOTE_POSTGRES_AVANT="repetition_pg13"
        HOTE_POSTGRES_APRES="repetition_pg17"
        DOSSIER_DU_DUMP="/Backup/pg17"
        FICHIER_COMPOSE="$DOSSIER_DU_SCRIPT/repetition.yml"
        DOSSIER_OU_MESURER_LA_PLACE="$(docker info -f '{{.DockerRootDir}}')"
        VOLUME_CIBLE_REPETITION="repetition_pg17_data"
        ;;
esac
COMPOSE=(docker compose -f "$FICHIER_COMPOSE")
FICHIER_DU_DUMP="$DOSSIER_DU_DUMP/avant-pg17.dump"

# Les lignes du compose que le script modifie. Chaque remplacement verifie d'abord que la
# ligne existe UNE fois, exactement : un compose different de celui attendu arrete tout.
# / Compose lines the script edits. Each one must appear exactly once.
LIGNE_IMAGE_13="    image: postgres:13-bookworm"
LIGNE_IMAGE_17="    image: postgres:17-bookworm"
LIGNE_DOSSIER_13_PROD="      - ./database:/var/lib/postgresql/data"
LIGNE_DOSSIER_17_PROD="      - ./database17:/var/lib/postgresql/data"
LIGNE_COMMANDE_13_PROD="    command: postgres -c max_locks_per_transaction=4096"
# Les reglages faits a la main dans le postgresql.conf de la prod (SPEC.md, section 4.2) :
# un dossier neuf ne les a plus, ils passent donc dans la ligne de commande.
# / Production hand-made settings, lost with a new data directory: moved to the command.
LIGNE_COMMANDE_17_PROD="    command: postgres -c max_locks_per_transaction=4096 -c max_connections=50 -c shared_buffers=256MB -c work_mem=8MB -c maintenance_work_mem=256MB"
# Memoire partagee de 256 Mo au lieu de 64 (defaut de Docker) : sans elle, pg_restore echoue
# en verifiant les cles etrangeres (« could not resize shared memory segment », repetition A
# du 2026-12-02). Postgres 17 donne aussi plus de memoire aux jointures par hachage
# (hash_mem_multiplier = 2) : la meme erreur pourrait sortir en service.
# / 256 MB of shared memory: pg_restore fails with Docker's 64 MB default.
LIGNE_SHM_17="    shm_size: 256mb"
LIGNE_VOLUME_13_DEV="      - lespass_dev_db:/var/lib/postgresql/data"
LIGNE_VOLUME_17_DEV="      - lespass_dev_db17:/var/lib/postgresql/data"
LIGNE_DECLARATION_VOLUME_13_DEV="  lespass_dev_db:"
LIGNE_NGINX_NORMAL="      - ./nginx_prod/lespass_prod.conf:/etc/nginx/conf.d/default.conf:ro"
LIGNE_NGINX_MAINTENANCE_1="      - ./nginx_prod/lespass_maintenance.conf:/etc/nginx/conf.d/default.conf:ro"
LIGNE_NGINX_MAINTENANCE_2="      - ./nginx_prod/maintenance:/maintenance:ro"


# ---------------------------------------------------------------------------------------
# Outils
# ---------------------------------------------------------------------------------------

# Ou en est-on ? Sert au message d'echec. / Progress state, for the failure message.
#   rien_touche        : rien n'a change ;
#   ecrivains_arretes  : l'application est arretee, la 13 tourne, intacte ;
#   echange_fait       : la 13 est arretee, intacte ; la 17 est demarree.
ETAT="rien_touche"

arreter() {
    echo "" >&2
    echo "ARRET : $1" >&2
    exit 1
}

# Message de fin en cas d'echec : quoi faire, selon l'etat.
# / Failure message: what to do next, depending on the state.
dire_quoi_faire_apres_un_echec() {
    local code_de_sortie=$?
    if [ "$code_de_sortie" -eq 0 ]; then
        return
    fi
    echo "" >&2
    case "$ETAT" in
        rien_touche)
            echo "ECHEC. Rien n'a ete modifie." >&2
            ;;
        ecrivains_arretes)
            echo "ECHEC. La 13 tourne toujours, intacte. L'application est ARRETEE." >&2
            echo "Pour la relancer : $0 $ENVIRONNEMENT rouvrir" >&2
            ;;
        echange_fait)
            echo "ECHEC. La 13 est arretee, intacte. La 17 tourne. L'application est ARRETEE." >&2
            echo "Revenir a la 13 et rouvrir : $0 $ENVIRONNEMENT retour-arriere" >&2
            ;;
    esac
}
trap dire_quoi_faire_apres_un_echec EXIT

# Lance une commande bash dans le conteneur outil, avec les variables de connexion de
# Postgres (PGUSER, PGPASSWORD, PGDATABASE) tirees de son .env.
# L'entree standard est transmise : on peut y envoyer du SQL.
# / Runs a bash command in the tool container, with Postgres login variables set.
dans_l_outil() {
    docker exec -i "$CONTENEUR_OUTIL" bash -c \
        'export PGUSER="$POSTGRES_USER" PGPASSWORD="$POSTGRES_PASSWORD" PGDATABASE="$POSTGRES_DB"; set -euo pipefail; '"$1"
}

# Lance une requete SQL sur un serveur, et renvoie le resultat brut (sans en-tete).
# / Runs one SQL query on a server and prints the raw result.
requete_sql() {
    local hote_postgres="$1"
    local texte_sql="$2"
    echo "$texte_sql" | dans_l_outil "psql -X -A -t -v ON_ERROR_STOP=1 -h $hote_postgres"
}

# Nombre de connexions a la base, en dehors de celle qui pose la question.
# Toute connexion ici est un ecrivain possible : l'application, Celery, un psql oublie.
# / Number of client connections other than this one.
nombre_de_connexions_clientes() {
    requete_sql "$1" "SELECT count(*) FROM pg_stat_activity WHERE backend_type = 'client backend' AND pid <> pg_backend_pid();"
}

# Remplace une ligne du compose, apres avoir verifie qu'elle y est une fois, exactement.
# / Replaces one compose line, after checking it appears exactly once.
remplacer_une_ligne_du_compose() {
    local ligne_actuelle="$1"
    local ligne_nouvelle="$2"
    local nombre_de_lignes_trouvees
    nombre_de_lignes_trouvees=$(grep -cxF -- "$ligne_actuelle" "$FICHIER_COMPOSE" || true)
    if [ "$nombre_de_lignes_trouvees" != "1" ]; then
        arreter "ligne attendue $nombre_de_lignes_trouvees fois (au lieu d'une) dans $FICHIER_COMPOSE : « $ligne_actuelle »"
    fi
    # Les deux lignes passent par l'environnement (ENVIRON) et non par « awk -v » : -v
    # interprete les barres obliques inverses et refuse un retour a la ligne.
    # / Lines go through ENVIRON: awk -v would interpret backslashes and reject newlines.
    LIGNE_ACTUELLE="$ligne_actuelle" LIGNE_NOUVELLE="$ligne_nouvelle" \
        awk '$0 == ENVIRON["LIGNE_ACTUELLE"] { print ENVIRON["LIGNE_NOUVELLE"]; next } { print }' \
        "$FICHIER_COMPOSE" > "$FICHIER_COMPOSE.modification"
    mv "$FICHIER_COMPOSE.modification" "$FICHIER_COMPOSE"
}

# Ajoute une ligne juste apres une autre (une fois, exactement). / Adds a line after another.
ajouter_une_ligne_apres() {
    local ligne_existante="$1"
    local ligne_a_ajouter="$2"
    remplacer_une_ligne_du_compose "$ligne_existante" "$ligne_existante"$'\n'"$ligne_a_ajouter"
}

# Arret propre d'un Postgres : 120 s pour finir, puis on verifie dans ses journaux qu'il
# s'est bien arrete tout seul (et pas tue par Docker au bout du delai).
# / Clean Postgres shutdown, checked in its logs.
arreter_proprement_le_postgres() {
    local nom_du_service="$1"
    "${COMPOSE[@]}" stop -t 120 "$nom_du_service"
    if ! docker logs --tail 30 "$nom_du_service" 2>&1 | grep -q "database system is shut down"; then
        arreter "$nom_du_service ne s'est pas arrete proprement (pas de « database system is shut down » dans ses journaux)."
    fi
}

# Vrai si le volume Docker n'existe pas, ou s'il est vide.
# / True if the Docker volume is missing or empty.
volume_absent_ou_vide() {
    local nom_du_volume="$1"
    if ! docker volume inspect "$nom_du_volume" > /dev/null 2>&1; then
        return 0
    fi
    docker run --rm -v "$nom_du_volume":/donnees:ro postgres:17-bookworm \
        sh -c '[ -z "$(ls -A /donnees)" ]'
}

# Affiche le titre d'une etape, et la duree de la precedente.
# / Prints a step title and the duration of the previous step.
DEBUT_DE_L_ETAPE=$SECONDS
NOM_DE_L_ETAPE=""
RESUME_DES_DUREES=""
etape() {
    if [ -n "$NOM_DE_L_ETAPE" ]; then
        local duree=$(( SECONDS - DEBUT_DE_L_ETAPE ))
        echo "   -> ${duree} s"
        RESUME_DES_DUREES+="$(printf '%6d s  %s' "$duree" "$NOM_DE_L_ETAPE")"$'\n'
    fi
    NOM_DE_L_ETAPE="$1"
    DEBUT_DE_L_ETAPE=$SECONDS
    echo ""
    echo "== $1 — $(date '+%T')"
}


# ---------------------------------------------------------------------------------------
# Fonctions propres a chaque environnement (SPEC.md, section 5.2)
# ---------------------------------------------------------------------------------------

supervisorctl_prod() {
    docker exec lespass_django /usr/bin/supervisorctl -c /DjangoFiles/supervisor/supervisord.conf "$@"
}

supervisorctl_dev() {
    docker exec lespass_django /usr/bin/supervisorctl -c /DjangoFiles/supervisor/supervisord_dev.conf "$@"
}

# Prod : le verrou de make update et de la sauvegarde (descripteur 9, tenu jusqu'a la fin).
# Il attend la fin d'une sauvegarde en cours, et empeche un make update.
# / Production: the lock shared with make update and the backup.
prendre_le_verrou() {
    if [ "$ENVIRONNEMENT" != "prod" ]; then
        return
    fi
    exec 9>logs/mise_a_jour.lock
    if ! flock -n 9; then
        echo "Verrou pris (sauvegarde ou make update en cours). Attente, 30 min au plus..."
        flock -w 1800 9 || arreter "verrou toujours pris apres 30 min (logs/mise_a_jour.lock)."
    fi
}

# Prod : la ligne saveDb.sh de la crontab passe en commentaire. Le verrou seul ne suffit
# pas : une sauvegarde en attente partirait des que le verrou tombe, et un fichier verrou
# illisible la ferait partir sans verrou (cron/saveDb.sh). La crontab d'origine est
# gardee dans logs/montee_postgres_17/ et remise par rouvrir.
# / Production: comment out the saveDb.sh crontab line; the original is restored by rouvrir.
suspendre_la_sauvegarde() {
    if [ "$ENVIRONNEMENT" != "prod" ]; then
        return
    fi
    crontab -l > "$DOSSIER_DES_COPIES/crontab.avant-pg17"
    sed -E 's|^([^#].*cron/saveDb\.sh.*)$|# MONTEE PG17 # \1|' "$DOSSIER_DES_COPIES/crontab.avant-pg17" | crontab -
    echo "Crontab : ligne saveDb.sh en commentaire."
}

verifier_que_la_cible_est_vide() {
    case "$ENVIRONNEMENT" in
        prod)
            # ./database17 appartient a l'uid 999 (postgres) : on ne regarde que s'il existe.
            # / ./database17 belongs to uid 999: only check whether it exists.
            [ ! -e database17 ] || arreter "./database17 existe deja. Le supprimer d'abord (sudo rm -rf database17) s'il ne sert plus."
            ;;
        dev)
            volume_absent_ou_vide "$VOLUME_CIBLE_DEV" || arreter "le volume $VOLUME_CIBLE_DEV existe et n'est pas vide."
            ;;
        repetition)
            volume_absent_ou_vide "$VOLUME_CIBLE_REPETITION" || arreter "le volume $VOLUME_CIBLE_REPETITION existe et n'est pas vide."
            ;;
    esac
}

# Prod : affiche ou retire la page de maintenance. Sans effet si nginx est deja dans l'etat
# demande. / Production: switch nginx to or from the maintenance page.
mettre_nginx_en() {
    local mode_voulu="$1"
    if [ "$mode_voulu" = "maintenance" ] && grep -qxF -- "$LIGNE_NGINX_NORMAL" "$FICHIER_COMPOSE"; then
        remplacer_une_ligne_du_compose "$LIGNE_NGINX_NORMAL" "#$LIGNE_NGINX_NORMAL"
        remplacer_une_ligne_du_compose "#$LIGNE_NGINX_MAINTENANCE_1" "$LIGNE_NGINX_MAINTENANCE_1"
        remplacer_une_ligne_du_compose "#$LIGNE_NGINX_MAINTENANCE_2" "$LIGNE_NGINX_MAINTENANCE_2"
    fi
    if [ "$mode_voulu" = "normal" ] && grep -qxF -- "#$LIGNE_NGINX_NORMAL" "$FICHIER_COMPOSE"; then
        remplacer_une_ligne_du_compose "#$LIGNE_NGINX_NORMAL" "$LIGNE_NGINX_NORMAL"
        remplacer_une_ligne_du_compose "$LIGNE_NGINX_MAINTENANCE_1" "#$LIGNE_NGINX_MAINTENANCE_1"
        remplacer_une_ligne_du_compose "$LIGNE_NGINX_MAINTENANCE_2" "#$LIGNE_NGINX_MAINTENANCE_2"
    fi
    "${COMPOSE[@]}" up -d --no-deps lespass_nginx
}

arreter_les_ecrivains() {
    case "$ENVIRONNEMENT" in
        prod)
            mettre_nginx_en maintenance
            supervisorctl_prod stop gunicorn daphne celery
            # supervisord relance tout seul gunicorn, daphne et Celery si le conteneur
            # redemarre (autostart=true). Pendant la restauration, ils ecriraient dans une
            # 17 a moitie chargee. / No restart of lespass_django during the restore.
            docker update --restart=no lespass_django
            ;;
        dev)
            if docker exec lespass_django pgrep -f runserver > /dev/null; then
                arreter "le serveur de dev tourne. L'arreter d'abord dans son pane byobu (Ctrl-C)."
            fi
            supervisorctl_dev stop celery
            ;;
        repetition)
            echo "Pile isolee : aucune application a arreter."
            ;;
    esac
}

echanger_postgres() {
    case "$ENVIRONNEMENT" in
        prod)
            arreter_proprement_le_postgres lespass_postgres
            remplacer_une_ligne_du_compose "$LIGNE_IMAGE_13" "$LIGNE_IMAGE_17"
            remplacer_une_ligne_du_compose "$LIGNE_DOSSIER_13_PROD" "$LIGNE_DOSSIER_17_PROD"
            remplacer_une_ligne_du_compose "$LIGNE_COMMANDE_13_PROD" "$LIGNE_COMMANDE_17_PROD"
            ajouter_une_ligne_apres "$LIGNE_COMMANDE_17_PROD" "$LIGNE_SHM_17"
            "${COMPOSE[@]}" up -d --no-deps lespass_postgres
            ;;
        dev)
            arreter_proprement_le_postgres lespass_postgres
            remplacer_une_ligne_du_compose "$LIGNE_IMAGE_13" "$LIGNE_IMAGE_17"
            ajouter_une_ligne_apres "$LIGNE_COMMANDE_13_PROD" "$LIGNE_SHM_17"
            remplacer_une_ligne_du_compose "$LIGNE_VOLUME_13_DEV" "$LIGNE_VOLUME_17_DEV"
            ajouter_une_ligne_apres "$LIGNE_DECLARATION_VOLUME_13_DEV" "  lespass_dev_db17:"
            "${COMPOSE[@]}" up -d --no-deps lespass_postgres
            ;;
        repetition)
            arreter_proprement_le_postgres repetition_pg13
            "${COMPOSE[@]}" up -d --no-deps repetition_pg17
            ;;
    esac
}

rouvrir() {
    case "$ENVIRONNEMENT" in
        prod)
            docker update --restart=unless-stopped lespass_django
            supervisorctl_prod start gunicorn daphne celery
            mettre_nginx_en normal
            if [ -f "$DOSSIER_DES_COPIES/crontab.avant-pg17" ]; then
                crontab "$DOSSIER_DES_COPIES/crontab.avant-pg17"
                echo "Crontab remise telle qu'avant."
            fi
            supervisorctl_prod status || true
            echo "A verifier a la main : le site, une caisse, puis la prochaine sauvegarde jusqu'a borg."
            ;;
        dev)
            supervisorctl_dev start celery
            echo "A faire a la main : rsp dans le pane byobu du serveur, puis un 200 sur https://lespass.tibillet.localhost/"
            ;;
        repetition)
            echo "Pile isolee : rien a rouvrir."
            ;;
    esac
}

# Remet la 13 a sa place, puis rouvre. Ce qui a ete ecrit dans la 17 est perdu : a ne
# lancer qu'AVANT la reouverture sur la 17 (SPEC.md, section 9).
# / Puts the 13 back, then reopens. Only before reopening on 17.
retour_arriere() {
    case "$ENVIRONNEMENT" in
        prod|dev)
            [ -f "$DOSSIER_DES_COPIES/$FICHIER_COMPOSE.avant-pg17" ] \
                || arreter "copie du compose introuvable : $DOSSIER_DES_COPIES/$FICHIER_COMPOSE.avant-pg17"
            "${COMPOSE[@]}" stop -t 120 lespass_postgres
            cp "$DOSSIER_DES_COPIES/$FICHIER_COMPOSE.avant-pg17" "$FICHIER_COMPOSE"
            "${COMPOSE[@]}" up -d --no-deps lespass_postgres
            ;;
        repetition)
            "${COMPOSE[@]}" stop -t 120 repetition_pg17
            "${COMPOSE[@]}" up -d --no-deps repetition_pg13
            ;;
    esac
    attendre_le_postgres "$HOTE_POSTGRES_AVANT"
    echo "La 13 est revenue : $(requete_sql "$HOTE_POSTGRES_AVANT" "SHOW server_version;")"
    rouvrir
    echo "La 17 n'est pas supprimee (prod : ./database17, dev : volume lespass_lespass_dev_db17)."
    echo "La supprimer avant une nouvelle tentative."
}

# Attend qu'un Postgres reponde en TCP, avec le mot de passe, comme Django.
# Au premier demarrage, l'image lance d'abord un serveur temporaire, joignable par la socket
# seulement : une commande lancee trop tot le toucherait. Le TCP ne repond qu'au vrai serveur.
# / Waits until Postgres answers over TCP with the password, like Django.
attendre_le_postgres() {
    local hote_postgres="$1"
    for tentative in $(seq 1 90); do
        if dans_l_outil "pg_isready -q -h $hote_postgres" 2> /dev/null; then
            requete_sql "$hote_postgres" "SELECT 1;" > /dev/null && return 0
        fi
        sleep 2
    done
    arreter "$hote_postgres ne repond pas en TCP apres 3 min."
}


# ---------------------------------------------------------------------------------------
# Journal
# Extension .journal et non .log : logrotate vide chaque nuit les *.log de logs/.
# / .journal, not .log: logrotate empties the *.log files of logs/ every night.
# ---------------------------------------------------------------------------------------
umask 022
mkdir -p "$DOSSIER_DES_COPIES"
FICHIER_JOURNAL="logs/montee_postgres_17_${ENVIRONNEMENT}_${ACTION}_$(date +%F_%Hh%M).journal"
exec > >(tee -a "$FICHIER_JOURNAL") 2>&1
echo "== Montee Postgres 17 — $ENVIRONNEMENT — $ACTION — $(date '+%F %T') — journal : $FICHIER_JOURNAL"


# ---------------------------------------------------------------------------------------
# Actions « rouvrir » et « retour-arriere »
# ---------------------------------------------------------------------------------------
if [ "$ACTION" = "rouvrir" ]; then
    prendre_le_verrou
    rouvrir
    exit 0
fi
if [ "$ACTION" = "retour-arriere" ]; then
    prendre_le_verrou
    retour_arriere
    exit 0
fi


# ---------------------------------------------------------------------------------------
# 0. Verrou
# ---------------------------------------------------------------------------------------
etape "0. Verrou"
prendre_le_verrou


# ---------------------------------------------------------------------------------------
# 1. Controles avant d'agir. Un seul point faux : arret, rien n'est modifie.
# ---------------------------------------------------------------------------------------
etape "1. Controles avant d'agir"

attendre_le_postgres "$HOTE_POSTGRES_AVANT"
version_avant=$(requete_sql "$HOTE_POSTGRES_AVANT" "SHOW server_version_num;")
echo "Version du serveur actuel : $version_avant"
[ "${version_avant:0:2}" = "13" ] || arreter "le serveur actuel n'est pas un Postgres 13."

nombre_de_dumps_en_cours=$(requete_sql "$HOTE_POSTGRES_AVANT" \
    "SELECT count(*) FROM pg_stat_activity WHERE application_name LIKE 'pg_dump%';")
[ "$nombre_de_dumps_en_cours" = "0" ] || arreter "un pg_dump est en cours sur $HOTE_POSTGRES_AVANT."

# Il faut la place de la nouvelle base et celle du dump, a cote de l'ancienne base.
# / Room for the new database and the dump, next to the old one.
taille_de_la_base=$(requete_sql "$HOTE_POSTGRES_AVANT" "SELECT pg_database_size(current_database());")
place_libre=$(df --output=avail -B1 "$DOSSIER_OU_MESURER_LA_PLACE" | tail -1 | tr -d ' ')
echo "Taille de la base : $(( taille_de_la_base / 1024 / 1024 )) Mo — place libre : $(( place_libre / 1024 / 1024 )) Mo"
(( place_libre > 2 * taille_de_la_base )) || arreter "pas assez de place : il faut au moins 2 fois la taille de la base."

verifier_que_la_cible_est_vide

if dans_l_outil "test -e $FICHIER_DU_DUMP"; then
    arreter "$FICHIER_DU_DUMP existe deja (tentative precedente ?). Le deplacer ou le supprimer d'abord."
fi

# Copie du compose avant toute modification : retour_arriere la remet en place.
# / Compose copy before any change: retour_arriere puts it back.
if [ "$ENVIRONNEMENT" != "repetition" ]; then
    cp "$FICHIER_COMPOSE" "$DOSSIER_DES_COPIES/$FICHIER_COMPOSE.avant-pg17"
fi


# ---------------------------------------------------------------------------------------
# 2. Arret de tout ce qui ecrit dans la base
# ---------------------------------------------------------------------------------------
etape "2. Arret de tout ce qui ecrit dans la base"

suspendre_la_sauvegarde
ETAT="ecrivains_arretes"
arreter_les_ecrivains

# Les processus arretes peuvent mettre quelques secondes a fermer leurs connexions.
# / Stopped processes may take a few seconds to close their connections.
for tentative in $(seq 1 30); do
    connexions_restantes=$(nombre_de_connexions_clientes "$HOTE_POSTGRES_AVANT")
    [ "$connexions_restantes" = "0" ] && break
    sleep 2
done
echo "Connexions encore ouvertes sur la base : $connexions_restantes"
[ "$connexions_restantes" = "0" ] || arreter "des connexions restent ouvertes sur $HOTE_POSTGRES_AVANT."


# ---------------------------------------------------------------------------------------
# 3. Sauvegarde : pg_dump -Fc de la base seule
# Pas pg_dumpall : il emporterait le role avec son ancien hash md5 (SPEC.md, piege 1).
# Le role est cree neuf par l'image 17, depuis le .env, avec un hash scram.
# / pg_dump of the database only: the role is created fresh by the 17 image.
# ---------------------------------------------------------------------------------------
etape "3. Sauvegarde (pg_dump -Fc)"

dans_l_outil "mkdir -p $DOSSIER_DU_DUMP && pg_dump -h $HOTE_POSTGRES_AVANT -d \"\$PGDATABASE\" -Fc -f $FICHIER_DU_DUMP && ls -l $FICHIER_DU_DUMP"


# ---------------------------------------------------------------------------------------
# 4. Empreinte « avant »
# ---------------------------------------------------------------------------------------
etape "4. Empreinte avant"

dans_l_outil "psql -X -q -h $HOTE_POSTGRES_AVANT -f - > $DOSSIER_DU_DUMP/empreinte-avant.txt && wc -l < $DOSSIER_DU_DUMP/empreinte-avant.txt" \
    < "$DOSSIER_DU_SCRIPT/empreinte.sql"


# ---------------------------------------------------------------------------------------
# 5. Echange : arret propre de la 13, demarrage de la 17 sur un dossier neuf
# ---------------------------------------------------------------------------------------
etape "5. Echange de Postgres"

ETAT="echange_fait"
echanger_postgres


# ---------------------------------------------------------------------------------------
# 6. Attente de la 17, et controle de ses reglages
# Le mot de passe est verifie au passage : c'est le meme chemin que Django.
# / Wait for 17, check its settings. The password is checked on the way.
# ---------------------------------------------------------------------------------------
etape "6. Attente de la 17"

attendre_le_postgres "$HOTE_POSTGRES_APRES"
version_apres=$(requete_sql "$HOTE_POSTGRES_APRES" "SHOW server_version_num;")
echo "Version du nouveau serveur : $version_apres"
[ "${version_apres:0:2}" = "17" ] || arreter "le nouveau serveur n'est pas un Postgres 17."

reglages_de_la_17=$(requete_sql "$HOTE_POSTGRES_APRES" \
    "SELECT string_agg(name || '=' || current_setting(name), ' ' ORDER BY name) FROM pg_settings WHERE name IN ('max_locks_per_transaction', 'max_connections', 'shared_buffers', 'work_mem', 'maintenance_work_mem', 'password_encryption');")
echo "Reglages : $reglages_de_la_17"

# La base neuve doit etre vide. Une 17 qui demarre sur un dossier vide se cree toute seule,
# sans rien dire : on verifie qu'on ne restaure pas par-dessus autre chose.
# / The new database must be empty.
nombre_de_tables_dans_la_17=$(requete_sql "$HOTE_POSTGRES_APRES" \
    "SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind = 'r' AND n.nspname NOT LIKE 'pg\_%' AND n.nspname <> 'information_schema';")
[ "$nombre_de_tables_dans_la_17" = "0" ] || arreter "la base 17 n'est pas vide ($nombre_de_tables_dans_la_17 tables)."


# ---------------------------------------------------------------------------------------
# 7. Restauration
# -j 2 : la prod a 2 vCPU. --exit-on-error : la premiere erreur arrete tout.
# / Restore. -j 2: production has 2 vCPU.
# ---------------------------------------------------------------------------------------
etape "7. Restauration (pg_restore -j 2)"

dans_l_outil "pg_restore -h $HOTE_POSTGRES_APRES -d \"\$PGDATABASE\" -j 2 --exit-on-error $FICHIER_DU_DUMP"


# ---------------------------------------------------------------------------------------
# 8. Statistiques du planificateur (absentes du dump)
# Pas --analyze-in-stages : il sert quand l'application tourne deja. Ici elle est fermee.
# / Planner statistics. The application is closed: a single full pass.
# ---------------------------------------------------------------------------------------
etape "8. Statistiques (vacuumdb --analyze-only)"

dans_l_outil "vacuumdb -h $HOTE_POSTGRES_APRES --all --analyze-only -j 2 --quiet"


# ---------------------------------------------------------------------------------------
# 9. Controles
# ---------------------------------------------------------------------------------------
etape "9. Controles"

connexions_sur_la_17=$(nombre_de_connexions_clientes "$HOTE_POSTGRES_APRES")
echo "Connexions ouvertes sur la 17 : $connexions_sur_la_17"
[ "$connexions_sur_la_17" = "0" ] || arreter "quelqu'un ecrit dans la 17 pendant la montee."

dans_l_outil "psql -X -q -h $HOTE_POSTGRES_APRES -f - > $DOSSIER_DU_DUMP/empreinte-apres.txt && wc -l < $DOSSIER_DU_DUMP/empreinte-apres.txt" \
    < "$DOSSIER_DU_SCRIPT/empreinte.sql"

# Le diff ne contient que des noms de tables, des nombres et des md5.
# / The diff only holds table names, numbers and md5 hashes.
if ! dans_l_outil "diff $DOSSIER_DU_DUMP/empreinte-avant.txt $DOSSIER_DU_DUMP/empreinte-apres.txt > $DOSSIER_DU_DUMP/empreinte.diff"; then
    dans_l_outil "wc -l < $DOSSIER_DU_DUMP/empreinte.diff; head -40 $DOSSIER_DU_DUMP/empreinte.diff"
    arreter "les empreintes avant et apres different ($DOSSIER_DU_DUMP/empreinte.diff)."
fi
echo "Empreintes identiques."

# manage.py check --database default : Django se connecte a la 17, avec son mot de passe,
# et lance ses controles de base de donnees. Il n'ecrit rien.
# / Django connects to 17 and runs its database checks. Writes nothing.
dans_l_outil "cd /DjangoFiles && POSTGRES_HOST=$HOTE_POSTGRES_APRES poetry run python manage.py check --database default"


# ---------------------------------------------------------------------------------------
# 10. Point de non-retour
# Apres la reouverture, les nouvelles ecritures ne sont que dans la 17 : revenir a la 13
# les ferait perdre. En prod, on demande donc une confirmation.
# / Point of no return. In production, ask before reopening.
# ---------------------------------------------------------------------------------------
etape "10. Reouverture"

if [ "$ENVIRONNEMENT" = "prod" ]; then
    reponse=""
    read -r -p "Tout est vert. Rouvrir le site sur Postgres 17 ? [o/N] " reponse || true
    if [ "$reponse" != "o" ]; then
        echo "Site laisse ferme. Rouvrir sur la 17 : $0 prod rouvrir — ou revenir a la 13 : $0 prod retour-arriere"
        ETAT="rien_touche"
        exit 0
    fi
fi
rouvrir
ETAT="rien_touche"

etape "Fin"
echo ""
echo "Durees :"
echo "$RESUME_DES_DUREES"
echo "Montee terminee. Journal : $FICHIER_JOURNAL"
