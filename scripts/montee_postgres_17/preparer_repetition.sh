#!/usr/bin/env bash
# Prepare la repetition A : charge un dump de la prod dans un Postgres 13 isole
# / Prepares rehearsal A: loads a production dump into an isolated Postgres 13
#
# LOCALISATION : scripts/montee_postgres_17/preparer_repetition.sh
# Spec : TECH_DOC/SESSIONS/POSTGRES/SPEC.md, section 6.1 (etapes 1 a 4).
#
# USAGE : scripts/montee_postgres_17/preparer_repetition.sh <dump de la prod .sql.gz>
# Le dump est un pg_dumpall compresse, celui que fait cron/saveDb.sh.
#
# FLUX :
# 1. Controles : le dump contient des tables et des donnees ; la pile n'existe pas encore.
# 2. db-prod/.env.repetition : le .env de dev, avec les POSTGRES_* de la prod et un mot de
#    passe et une FERNET_KEY neufs.
# 3. Demarre repetition_pg13 et repetition_outil (repetition.yml).
# 4. Charge le dump dans la 13. Les erreurs connues (SPEC.md, piege 11) sont acceptees.
#    Toute autre erreur arrete tout.
# 5. Remet un mot de passe neuf sur le role. Le hash reste en md5, comme en prod.
# 6. Affiche des comptages (lieux, schemas, tables) a comparer avec la prod.
#
# Ensuite : scripts/montee_postgres_17/montee.sh repetition
#
# DONNEES PERSONNELLES : ce script n'affiche que des nombres et des messages d'erreur
# raccourcis. Il ne lit aucune ligne de donnees.

set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/../.."

FICHIER_DUMP="${1:-}"
FICHIER_COMPOSE="scripts/montee_postgres_17/repetition.yml"
COMPOSE=(docker compose -f "$FICHIER_COMPOSE")
FICHIER_ENV_REPETITION="db-prod/.env.repetition"
FICHIER_ERREURS_DU_CHARGEMENT="db-prod/chargement_pg13.erreurs"

# Le role et la base de la prod (lus dans le dump du 2026-12-02, SPEC.md section 4.1).
# Les memes noms que la prod : sinon les « ALTER ... OWNER TO » du dump visent un role absent.
# / Same role and database names as production.
ROLE_DE_LA_PROD="ticket_postgres_user"
BASE_DE_LA_PROD="tibillet"

arreter() {
    echo "" >&2
    echo "ARRET : $1" >&2
    exit 1
}


# ---------------------------------------------------------------------------------------
# 1. Controles
# ---------------------------------------------------------------------------------------
echo "== 1. Controles"

if [ -z "$FICHIER_DUMP" ] || [ ! -r "$FICHIER_DUMP" ]; then
    arreter "usage : $0 <dump de la prod .sql.gz> (fichier lisible)"
fi

if docker ps -a --format '{{.Names}}' | grep -qE '^repetition_(pg13|pg17|outil)$'; then
    arreter "la pile de repetition existe deja. La detruire d'abord : ${COMPOSE[*]} down -v"
fi

# Un dump borg a deja contenu les roles seuls, sans aucune table (COMPTABILITE 05-R, section 6).
# / A borg dump once held only the roles, without any table.
echo "Lecture du dump (structure seulement)..."
nombre_de_create_table=$(zcat "$FICHIER_DUMP" | grep -c '^CREATE TABLE ' || true)
nombre_de_copy=$(zcat "$FICHIER_DUMP" | grep -c '^COPY ' || true)
echo "CREATE TABLE : $nombre_de_create_table — COPY : $nombre_de_copy"
if [ "$nombre_de_create_table" -eq 0 ] || [ "$nombre_de_copy" -eq 0 ]; then
    arreter "le dump ne contient pas de tables ou pas de donnees."
fi


# ---------------------------------------------------------------------------------------
# 2. Le .env de la repetition
# On part du .env de dev (toutes les variables dont Django a besoin pour manage.py check).
# On remplace les POSTGRES_* et la FERNET_KEY. Le mot de passe et la cle sont neufs :
# jamais ceux de la prod.
# / Dev .env with production role/database names, a new password and a new FERNET_KEY.
# ---------------------------------------------------------------------------------------
echo "== 2. $FICHIER_ENV_REPETITION"

mkdir -p db-prod/pg17
mot_de_passe_neuf=$(openssl rand -hex 24)
fernet_key_neuve=$(python3 -c "import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())")

umask 077
grep -vE '^(POSTGRES_[A-Z]+|FERNET_KEY)=' .env > "$FICHIER_ENV_REPETITION"
{
    echo "POSTGRES_USER=$ROLE_DE_LA_PROD"
    echo "POSTGRES_DB=$BASE_DE_LA_PROD"
    echo "POSTGRES_PASSWORD=$mot_de_passe_neuf"
    echo "FERNET_KEY=$fernet_key_neuve"
} >> "$FICHIER_ENV_REPETITION"
umask 022
# Le conteneur outil (uid 1000) lit ce fichier par env_file : c'est Docker qui le lit, pas
# lui. Les droits 600 suffisent.
# / Docker reads the env_file, 600 is enough.


# ---------------------------------------------------------------------------------------
# 3. Demarrer la 13 et l'outil
# ---------------------------------------------------------------------------------------
echo "== 3. Demarrage de repetition_pg13 et repetition_outil"

"${COMPOSE[@]}" up -d repetition_pg13 repetition_outil

# On attend la 13 en TCP, depuis l'outil : au premier demarrage, l'image lance d'abord un
# serveur temporaire, joignable par la socket seulement.
# / Wait over TCP: the first-start temporary server only listens on the socket.
for tentative in $(seq 1 60); do
    if docker exec repetition_outil pg_isready -q -h repetition_pg13; then
        break
    fi
    sleep 2
done
docker exec repetition_outil pg_isready -h repetition_pg13 || arreter "repetition_pg13 ne repond pas."


# ---------------------------------------------------------------------------------------
# 4. Charger le dump dans la 13
# Par la socket locale du conteneur (pg_hba : trust), avec le psql 13 de l'image.
# Le dump a ete fait par un client 17 : quelques lignes sont refusees par un serveur 13.
# Ce sont des erreurs connues, sans effet sur les donnees (SPEC.md, piege 11) :
# - SET transaction_timeout : reglage qui n'existe pas en 13 ;
# - CREATE ROLE et CREATE DATABASE : le role et la base existent deja (crees par l'image,
#   avec les noms de la prod) ; LOCALE_PROVIDER n'existe pas en 13 non plus.
# / Load through the local socket. Known errors (pg_dump 17 output on a 13 server) only.
# ---------------------------------------------------------------------------------------
echo "== 4. Chargement du dump dans repetition_pg13 ($(date '+%T'))"

debut_du_chargement=$SECONDS
zcat "$FICHIER_DUMP" \
    | docker exec -i repetition_pg13 sh -c 'psql -X -q -U "$POSTGRES_USER" -d postgres -o /dev/null' \
    2> "$FICHIER_ERREURS_DU_CHARGEMENT"
echo "Chargement fini en $(( SECONDS - debut_du_chargement )) s"

# Resume des erreurs : on retire le prefixe « psql:<stdin>:<ligne>: » et on coupe a 100
# caracteres. Les lignes DETAIL et CONTEXT ne sont jamais affichees (elles peuvent citer
# une valeur).
# / Error summary: ERROR lines only, cut to 100 characters, never DETAIL or CONTEXT.
resume_des_erreurs=$(grep 'ERROR:' "$FICHIER_ERREURS_DU_CHARGEMENT" \
    | sed -E 's/^psql:[^:]*:[0-9]+: //' | cut -c1-100 | sort | uniq -c || true)
echo "Erreurs du chargement :"
echo "${resume_des_erreurs:-  aucune}"

erreurs_inattendues=$(echo "$resume_des_erreurs" | grep -v '^$' \
    | grep -vE 'unrecognized configuration parameter "transaction_timeout"|role "'"$ROLE_DE_LA_PROD"'" already exists|database "'"$BASE_DE_LA_PROD"'" already exists|"LOCALE_PROVIDER"|locale_provider' \
    || true)
if [ -n "$erreurs_inattendues" ]; then
    arreter "erreurs inattendues au chargement (voir ci-dessus et $FICHIER_ERREURS_DU_CHARGEMENT)."
fi


# ---------------------------------------------------------------------------------------
# 5. Mot de passe neuf sur le role
# Le dump a remis le hash de la prod. On le remplace par celui du .env de la repetition,
# par la socket locale. La 13 chiffre encore en md5 par defaut : le piege 1 reste simule.
# / Replace the production hash with the rehearsal password; still md5 on 13.
# ---------------------------------------------------------------------------------------
echo "== 5. Mot de passe neuf sur $ROLE_DE_LA_PROD"

# Le mot de passe passe par une variable psql (:'mot_de_passe') : psql l'echappe lui-meme.
# / The password goes through a psql variable, escaped by psql.
docker exec -i repetition_pg13 sh -c \
    'psql -X -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v mot_de_passe="$POSTGRES_PASSWORD"' <<'SQL'
ALTER ROLE CURRENT_USER PASSWORD :'mot_de_passe';
SQL
type_de_hash=$(docker exec repetition_pg13 sh -c \
    'psql -X -A -t -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT left(rolpassword, 3) FROM pg_authid WHERE rolname = current_user"')
echo "Type de hash du role : $type_de_hash"
[ "$type_de_hash" = "md5" ] || arreter "le hash du role n'est pas en md5 : le piege 1 ne serait pas simule."

# Connexion par le reseau, avec le mot de passe, comme Django.
# / Network login with the password, like Django.
docker exec repetition_outil sh -c \
    'PGPASSWORD="$POSTGRES_PASSWORD" psql -X -A -t -h repetition_pg13 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT 1"' \
    > /dev/null || arreter "connexion par mot de passe refusee sur repetition_pg13."


# ---------------------------------------------------------------------------------------
# 6. Comptages, a comparer avec la prod (SPEC.md, section 4.1)
# ---------------------------------------------------------------------------------------
echo "== 6. Comptages"

docker exec -i repetition_pg13 sh -c 'psql -X -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
SELECT version();
SELECT pg_size_pretty(pg_database_size(current_database())) AS taille_de_la_base;
SELECT count(*) AS nombre_de_lieux FROM public."Customers_client";
SELECT count(*) AS nombre_de_schemas FROM pg_namespace
WHERE nspname NOT LIKE 'pg\_%' AND nspname <> 'information_schema';
SELECT count(*) AS nombre_de_tables FROM pg_class AS c
JOIN pg_namespace AS n ON n.oid = c.relnamespace
WHERE c.relkind = 'r' AND n.nspname NOT LIKE 'pg\_%' AND n.nspname <> 'information_schema';
SQL

echo ""
echo "Pret. Suite : scripts/montee_postgres_17/montee.sh repetition"
