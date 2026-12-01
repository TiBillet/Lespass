#!/bin/bash
set -euo pipefail

##### INSTRUCTION
#
# Exercice de secours : remonte une sauvegarde borg dans une copie JETABLE et prouve
# qu'elle repond. Ne touche jamais la prod. / Rescue drill: brings a borg backup up in a
# THROWAWAY copy and proves it answers. Never touches production.
#
# LOCALISATION : scripts/secours_sauvegarde.sh
# SPEC : TECH_DOC/SESSIONS/SAUVEGARDE/SPEC.md
#
#   make secours                     la derniere sauvegarde
#   make secours ARCHIVE=<nom>       une archive de dump precise (borg list)
#   make secours-stop                arrete la copie et efface ./backup/secours/
#
# A lancer sur un AUTRE serveur que la prod (il refuse s'il la detecte), dans un clone
# du depot, avec :
#   - le .env de prod copie depuis le coffre (BORG_REPO, BORG_PASSPHRASE, DOMAIN) ;
#   - la cle SSH du depot borg dans ./ssh/ (et l'hote BWH dans ./ssh/known_hosts) ;
#   - ./backup/ et ./ssh/ appartenant a l'uid 1000 (utilisateur tibillet de l'image).
#
# FLUX :
#   1. refus si la prod est detectee ou si une copie existe deja
#   2. choix de l'archive, controle d'espace, extraction dans ./backup/secours/,
#      dump lu en entier                                    (scripts/sauvegarde_commun.sh)
#   3. .env de l'application = celui de l'archive (sinon le .env local)
#   4. Postgres neuf, rechargement du dump, nombre de schemas = celui du dump
#   5. redis, memcached, mailpit, django (gunicorn seul, reseau sans Internet)
#   6. preuves : HTTP sur 3 lieux, mail recu par mailpit, Internet coupe
#
# La copie reste demarree pour inspection, jusqu'a make secours-stop.
#####

cd "$(dirname "$0")/.."
ETIQUETTE="secours"
NOM_DU_DOSSIER="secours"
HOTE_POSTGRES="postgres"
COMPOSE=(docker compose -p lespass-secours -f docker-compose.secours.yml)

# Conteneur jetable (service « outils »). </dev/null : « compose run » lirait sinon le
# stdin du script. / Throwaway container; </dev/null keeps it off the script's stdin.
outils() { "${COMPOSE[@]}" run --rm --no-deps -T outils "$@" </dev/null; }
outils_avec_mot_de_passe() { "${COMPOSE[@]}" run --rm --no-deps -T -e PGPASSWORD outils "$@" </dev/null; }

# shellcheck source=scripts/sauvegarde_commun.sh
. scripts/sauvegarde_commun.sh


# ---------------------------------------------------------------------------------------
# make secours-stop : tout arreter et tout effacer.
# Les fichiers de la base appartiennent a l'uid 999 (postgres) : on les efface depuis un
# conteneur, en root. / Database files belong to uid 999: removed from a root container.
# ---------------------------------------------------------------------------------------
if [ "${1:-}" = "stop" ]; then
  "${COMPOSE[@]}" --profile outils down -v --remove-orphans
  if [ -d backup/secours ]; then
    docker run --rm --user 0 --entrypoint rm -v "$PWD/backup":/b tibillet/lespass:latest -rf /b/secours
  fi
  dire "copie de secours arretee et effacee."
  exit 0
fi


etape "1. Sommes-nous sur la prod ?"
# Signe 1 : la base de la prod vit dans ./database (docker-compose.prod.yml).
# Signe 2 : un lespass_django tourne avec DEBUG different de 1 (en dev, DEBUG=1).
# / Sign 1: production database folder. Sign 2: a lespass_django running without DEBUG=1.
if [ -e database/PG_VERSION ]; then
  arreter "./database/PG_VERSION existe : ce dossier est celui de la prod. Lancer le secours sur un autre serveur."
fi
if [ -n "$(docker ps -q --filter 'name=^lespass_django$')" ]; then
  debug_du_lespass_qui_tourne="$(docker exec lespass_django printenv DEBUG 2>/dev/null || true)"
  if [ "$debug_du_lespass_qui_tourne" != "1" ]; then
    arreter "un lespass_django tourne ici sans DEBUG=1 : c'est une prod. Lancer le secours sur un autre serveur."
  fi
fi
dire "pas de prod detectee"

[ -f .env ] || arreter "pas de .env ici : copier celui de la prod depuis le coffre."
if [ -d backup/secours ]; then
  arreter "./backup/secours/ existe deja : make secours-stop d'abord."
fi
DOMAINE="$(valeur_env .env DOMAIN)"
[ -n "$DOMAINE" ] || arreter "DOMAIN manque dans le .env."
case "$(valeur_env .env BORG_REPO)" in
  ssh://*) [ -d ssh ] || arreter "BORG_REPO est distant : la cle SSH du depot doit etre dans ./ssh/." ;;
esac
# Dossier cree par nous (pas par docker, qui le creerait en root).
# / Created here, not by docker (which would create it as root).
mkdir -p backup


etape "2. Archive, espace disque, extraction"
choisir_les_archives "$DOMAINE"
NUMERO_DE_MIGRATION_DU_DEPOT="$(numero_de_migration_du_depot)"
if [ "$NUMERO_DE_MIGRATION_DE_L_ARCHIVE" != "$NUMERO_DE_MIGRATION_DU_DEPOT" ]; then
  avertir "archive en migration $NUMERO_DE_MIGRATION_DE_L_ARCHIVE, depot en $NUMERO_DE_MIGRATION_DU_DEPOT : le code ne correspond pas a la base. Se placer sur le bon commit pour un test fiable."
fi
controler_l_espace_disque
mkdir -p backup/secours/logs
extraire_les_archives
verifier_le_dump_en_entier


etape "3. .env de l'application"
if [ "$ENV_ARCHIVE_PRESENT" = 1 ]; then
  cp backup/secours/.env backup/secours/env_app
  dire "le .env de l'archive est utilise"
else
  cp .env backup/secours/env_app
  avertir "le .env local est utilise (FERNET_KEY doit etre celui de l'epoque de l'archive)."
fi
chmod 600 backup/secours/env_app
UTILISATEUR_POSTGRES="$(valeur_env backup/secours/env_app POSTGRES_USER)"
MOT_DE_PASSE_POSTGRES="$(valeur_env backup/secours/env_app POSTGRES_PASSWORD)"
BASE_POSTGRES="$(valeur_env backup/secours/env_app POSTGRES_DB)"


etape "4. Postgres neuf et rechargement du dump"
"${COMPOSE[@]}" up -d --quiet-pull postgres
attendre_postgres
recharger_le_dump "$UTILISATEUR_POSTGRES" "$MOT_DE_PASSE_POSTGRES" "$BASE_POSTGRES"


etape "5. Demarrage de Lespass (sans Internet)"
"${COMPOSE[@]}" up -d --quiet-pull redis memcached mailpit django


etape "6. Preuves"
NOMBRE_DE_PREUVES_EN_ECHEC=0
preuve_ok() { echo "  [ok]   $*"; }
preuve_ko() { echo "  [KO]   $*" >&2; NOMBRE_DE_PREUVES_EN_ECHEC=$((NOMBRE_DE_PREUVES_EN_ECHEC + 1)); }
dans_django() { "${COMPOSE[@]}" exec -T django "$@" </dev/null; }

# Code HTTP d'un lieu, appele comme Traefik l'appellerait (Host + https d'origine).
# / HTTP code of a venue, called the way Traefik would.
code_http_du_lieu() {
  dans_django curl -s -o /dev/null -m 30 -w '%{http_code}' \
    -H "Host: $1" -H "X-Forwarded-Proto: https" http://localhost:8002/ || true
}

DOMAINES_A_TESTER="$(domaines_de_lieux_a_tester "$DOMAINE" "$UTILISATEUR_POSTGRES" "$MOT_DE_PASSE_POSTGRES" "$BASE_POSTGRES")"
[ -n "$DOMAINES_A_TESTER" ] || arreter "aucun domaine principal de lieu sous $DOMAINE dans la base."
PREMIER_DOMAINE="$(head -n 1 <<<"$DOMAINES_A_TESTER")"

# Gunicorn met quelques secondes a demarrer : on attend une premiere reponse (3 min max).
# / Wait for gunicorn's first answer (3 min max).
for _ in $(seq 1 90); do
  [ "$(code_http_du_lieu "$PREMIER_DOMAINE")" != "000" ] && break
  sleep 2
done

NOMBRE_DE_LIEUX_EN_200=0
while read -r domaine_du_lieu; do
  code_http="$(code_http_du_lieu "$domaine_du_lieu")"
  case "$code_http" in
    200) preuve_ok "HTTP $code_http : $domaine_du_lieu"; NOMBRE_DE_LIEUX_EN_200=$((NOMBRE_DE_LIEUX_EN_200 + 1)) ;;
    2??|3??) preuve_ok "HTTP $code_http : $domaine_du_lieu" ;;
    *) preuve_ko "HTTP $code_http : $domaine_du_lieu" ;;
  esac
done <<<"$DOMAINES_A_TESTER"
[ "$NOMBRE_DE_LIEUX_EN_200" -gt 0 ] || preuve_ko "aucun lieu n'a repondu 200 (voir : ${COMPOSE[*]} logs django)"

# Un mail de test doit arriver dans mailpit, et nulle part ailleurs. L'expediteur est
# donne explicitement : sendtestemail prendrait DEFAULT_FROM_EMAIL, parfois absent du .env.
# / A test mail must land in mailpit. Explicit sender: DEFAULT_FROM_EMAIL may be unset.
ADRESSE_DE_TEST="secours-$(date +%s)@exemple.invalid"
ENVOI_DU_MAIL_DE_TEST="from django.core.mail import send_mail; send_mail('Secours', 'Mail de test du secours.', 'secours@exemple.invalid', ['$ADRESSE_DE_TEST'])"
dans_django /home/tibillet/.local/bin/poetry run python manage.py shell -c "$ENVOI_DU_MAIL_DE_TEST" >/dev/null 2>&1 || true
MESSAGES_RECUS_PAR_MAILPIT="$(dans_django curl -s -m 10 http://mailpit:8025/api/v1/messages || true)"
if grep -qF "$ADRESSE_DE_TEST" <<<"$MESSAGES_RECUS_PAR_MAILPIT"; then
  preuve_ok "mail de test recu par mailpit ($ADRESSE_DE_TEST)"
else
  preuve_ko "mail de test non recu par mailpit"
fi

# Internet doit etre coupe : aucun appel vers Stripe, Fedow, Mastodon...
# / Internet must be cut off.
if dans_django curl -s -o /dev/null -m 5 https://api.stripe.com >/dev/null 2>&1; then
  preuve_ko "Django JOINT Internet (api.stripe.com) : le reseau n'est pas isole. make secours-stop tout de suite."
else
  preuve_ok "Internet coupe pour Django (api.stripe.com injoignable)"
fi

echo
if [ "$NOMBRE_DE_PREUVES_EN_ECHEC" -eq 0 ]; then
  dire "SECOURS OK : l'archive $ARCHIVE_DUMP se recharge et Lespass repond."
else
  dire "SECOURS EN ECHEC : $NOMBRE_DE_PREUVES_EN_ECHEC preuve(s) KO." >&2
fi
dire "La copie reste demarree pour inspection :"
dire "  ${COMPOSE[*]} logs django"
dire "  ${COMPOSE[*]} exec django curl -s -H 'Host: $PREMIER_DOMAINE' -H 'X-Forwarded-Proto: https' http://localhost:8002/"
dire "Pour tout arreter et effacer : make secours-stop"
[ "$NOMBRE_DE_PREUVES_EN_ECHEC" -eq 0 ]
