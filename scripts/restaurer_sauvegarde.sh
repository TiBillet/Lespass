#!/bin/bash
set -euo pipefail

##### INSTRUCTION
#
# VRAIE restauration de la prod depuis une sauvegarde borg : la base et www reviennent a
# l'instant de l'archive. Rien n'est efface : l'etat d'avant est renomme *.avant-<date>.
# / REAL production restore from a borg backup. Nothing is deleted: the previous state is
# renamed *.avant-<date>.
#
# LOCALISATION : scripts/restaurer_sauvegarde.sh
# SPEC : TECH_DOC/SESSIONS/SAUVEGARDE/SPEC.md
#
#   make restore                     la derniere sauvegarde
#   make restore ARCHIVE=<nom>       une archive de dump precise
#
# Marche sur la prod existante OU sur un serveur neuf (clone du depot, .env du coffre,
# cle SSH du depot borg dans ./ssh/, `make env` deja passe). Sur un serveur neuf,
# l'ancienne prod doit etre ARRETEE : deux prods parleraient a Fedow et a Stripe.
#
# FLUX :
#   1. choix de l'archive                              (scripts/sauvegarde_commun.sh)
#   2. confirmation : taper le DOMAIN
#   3. verrou partage avec cron/saveDb.sh et make update
#   4. controle d'espace, extraction dans ./backup/restauration-<date>/, dump lu en entier
#   5. arret si le FERNET_KEY archive differe du .env en place
#   6. arret de TOUTE la pile
#   7. database, www et le marqueur de migration renommes *.avant-<date>
#   8. Postgres neuf, rechargement, nombre de schemas = celui du dump
#   9. redis vide (FLUSHALL), puis toute la pile demarre, attente d'un HTTP 200
#
# Pas de retour arriere automatique : en cas d'echec, le script affiche les commandes,
# le mainteneur decide.
#####

cd "$(dirname "$0")/.."
ETIQUETTE="restore"
DATE_DE_LA_RESTAURATION="$(date +%F_%Hh%M)"
NOM_DU_DOSSIER="restauration-$DATE_DE_LA_RESTAURATION"
# Nom du conteneur Postgres sur le reseau backend (container_name du compose de prod).
# / Postgres container name on the backend network.
HOTE_POSTGRES="lespass_postgres"
COMPOSE=(docker compose -f docker-compose.prod.yml)

# Conteneur jetable : le service lespass_django lance par « run » (comme make update).
# Il a borg, ./backup sur /Backup, ./ssh et le .env. « run » ignore container_name.
# / Throwaway container: lespass_django started with "run", like make update.
outils() { "${COMPOSE[@]}" run --rm --no-deps -T lespass_django "$@" </dev/null; }
outils_avec_mot_de_passe() { "${COMPOSE[@]}" run --rm --no-deps -T -e PGPASSWORD lespass_django "$@" </dev/null; }

# shellcheck source=scripts/sauvegarde_commun.sh
. scripts/sauvegarde_commun.sh

[ -f .env ] || arreter "pas de .env ici : copier celui de la prod depuis le coffre."
DOMAINE="$(valeur_env .env DOMAIN)"
UTILISATEUR_POSTGRES="$(valeur_env .env POSTGRES_USER)"
MOT_DE_PASSE_POSTGRES="$(valeur_env .env POSTGRES_PASSWORD)"
BASE_POSTGRES="$(valeur_env .env POSTGRES_DB)"
[ -n "$DOMAINE" ] || arreter "DOMAIN manque dans le .env."
case "$(valeur_env .env BORG_REPO)" in
  ssh://*) [ -d ssh ] || arreter "BORG_REPO est distant : la cle SSH du depot doit etre dans ./ssh/." ;;
esac
# Dossiers crees par nous (pas par docker, qui les creerait en root).
# / Created here, not by docker (which would create them as root).
mkdir -p backup logs

# Journal du passage, comme make update. Extension .journal : logrotate vide les *.log.
# / Run log, like make update. .journal: logrotate empties *.log files.
umask 022
FICHIER_JOURNAL="logs/restauration_$DATE_DE_LA_RESTAURATION.journal"
exec > >(tee -a "$FICHIER_JOURNAL") 2>&1
dire "make restore — $(date '+%F %T') — journal : $FICHIER_JOURNAL"


etape "1. Archive"
choisir_les_archives "$DOMAINE"
NUMERO_DE_MIGRATION_DU_DEPOT="$(numero_de_migration_du_depot)"
MIGRATION_DIFFERENTE=0
if [ "$NUMERO_DE_MIGRATION_DE_L_ARCHIVE" != "$NUMERO_DE_MIGRATION_DU_DEPOT" ]; then
  MIGRATION_DIFFERENTE=1
  avertir "archive en migration $NUMERO_DE_MIGRATION_DE_L_ARCHIVE, code en $NUMERO_DE_MIGRATION_DU_DEPOT. Apres la restauration, il faudra lancer : MIGRER=1 make update"
fi


etape "2. Confirmation"
echo "  La base et www de $DOMAINE vont etre REMPLACES par l'archive $ARCHIVE_DUMP."
echo "  L'etat actuel est garde : database.avant-$DATE_DE_LA_RESTAURATION, www.avant-$DATE_DE_LA_RESTAURATION."
echo "  Le site sera coupe pendant toute l'operation (de quelques minutes a plus d'une heure)."
echo "  Fedow fait foi : la base revient a un instant passe, les ecarts avec Fedow seront a reprendre."
echo "  Si l'ancienne prod tourne sur un AUTRE serveur, l'arreter d'abord."
read -r -p "  Pour continuer, taper le domaine ($DOMAINE) : " domaine_tape
[ "$domaine_tape" = "$DOMAINE" ] || arreter "domaine different : rien n'a ete modifie."


etape "3. Verrou"
# Meme fichier que cron/saveDb.sh et make update : pas de sauvegarde ni de mise a jour
# pendant la restauration. Tenu jusqu'a la fin (descripteur 9).
# / Same lock file as saveDb.sh and make update, held until the end.
exec 9>logs/mise_a_jour.lock
if ! flock -n 9; then
  dire "verrou pris (sauvegarde ou make update en cours) : attente, 30 min au plus..."
  flock -w 1800 9 || arreter "verrou toujours pris apres 30 min. Rien n'a ete modifie."
fi
dire "verrou pris"


etape "4. Espace disque, extraction, lecture du dump"
controler_l_espace_disque
extraire_les_archives
verifier_le_dump_en_entier


etape "5. Cle de chiffrement (FERNET_KEY)"
# Les champs chiffres de la base (cles API Fedow...) ne se lisent qu'avec le FERNET_KEY
# de leur epoque. / Encrypted fields only decrypt with the FERNET_KEY of their time.
if [ "$ENV_ARCHIVE_PRESENT" = 1 ]; then
  if [ "$(valeur_env "backup/$NOM_DU_DOSSIER/.env" FERNET_KEY)" != "$(valeur_env .env FERNET_KEY)" ]; then
    arreter "le FERNET_KEY de l'archive differe du .env en place. Les champs chiffres seraient illisibles. Comparer avec backup/$NOM_DU_DOSSIER/.env et le coffre. Rien n'a ete modifie."
  fi
  dire "FERNET_KEY identique a celui de l'archive"
else
  avertir "archive sans .env : impossible de verifier FERNET_KEY. Il doit etre celui de l'epoque de l'archive."
fi


# A partir d'ici, la prod est modifiee. En cas d'arret, ces commandes ramenent l'etat
# d'avant. / From here on, production is modified. These commands bring it back.
afficher_le_retour_arriere() {
  echo
  echo "  Pour revenir a l'etat d'avant la restauration :"
  echo "    ${COMPOSE[*]} stop"
  [ -e "database.avant-$DATE_DE_LA_RESTAURATION" ] && echo "    mv database database.restauree-$DATE_DE_LA_RESTAURATION && mv database.avant-$DATE_DE_LA_RESTAURATION database"
  [ -e "www.avant-$DATE_DE_LA_RESTAURATION" ] && echo "    mv www www.restauree-$DATE_DE_LA_RESTAURATION && mv www.avant-$DATE_DE_LA_RESTAURATION www"
  [ -e "logs/dernier_commit_migre.avant-$DATE_DE_LA_RESTAURATION" ] && echo "    mv logs/dernier_commit_migre.avant-$DATE_DE_LA_RESTAURATION logs/dernier_commit_migre"
  echo "    ${COMPOSE[*]} up -d"
  return 0
}
trap 'if [ $? -ne 0 ]; then afficher_le_retour_arriere; fi' EXIT


etape "6. Arret de toute la pile"
# Toute la pile : nginx monte ./www (un montage suit le dossier, pas son nom : il
# servirait www.avant-...), memcached garde les caches de l'ancienne base.
# / The whole stack: nginx mounts ./www, memcached holds the old database's caches.
"${COMPOSE[@]}" stop


etape "7. Mise de cote de l'etat actuel"
if [ -e database ]; then
  mv database "database.avant-$DATE_DE_LA_RESTAURATION"
  dire "database -> database.avant-$DATE_DE_LA_RESTAURATION"
fi
if [ -e www ]; then
  mv www "www.avant-$DATE_DE_LA_RESTAURATION"
  dire "www -> www.avant-$DATE_DE_LA_RESTAURATION"
fi
mv "backup/$NOM_DU_DOSSIER/www" www
dire "www de l'archive mis en place"
# Le marqueur dit a make update que la base est migree jusqu'a ce commit. Il ne vaut plus
# pour la base restauree : sans lui, le prochain make update migre.
# / The marker tells make update the database is migrated; it no longer holds.
if [ -e logs/dernier_commit_migre ]; then
  mv logs/dernier_commit_migre "logs/dernier_commit_migre.avant-$DATE_DE_LA_RESTAURATION"
  dire "logs/dernier_commit_migre mis de cote : le prochain make update migrera"
fi


etape "8. Postgres neuf et rechargement du dump"
"${COMPOSE[@]}" up -d lespass_postgres
attendre_postgres
recharger_le_dump "$UTILISATEUR_POSTGRES" "$MOT_DE_PASSE_POSTGRES" "$BASE_POSTGRES"


etape "9. Redemarrage"
# La file Celery de redis vise des lignes de l'ancienne base : on la vide.
# / The Celery queue in redis targets rows of the old database: flush it.
"${COMPOSE[@]}" up -d lespass_redis
"${COMPOSE[@]}" exec -T lespass_redis redis-cli FLUSHALL </dev/null
"${COMPOSE[@]}" up -d

DOMAINE_DE_CONTROLE="$(domaines_de_lieux_a_tester "$DOMAINE" "$UTILISATEUR_POSTGRES" "$MOT_DE_PASSE_POSTGRES" "$BASE_POSTGRES" | head -n 1)"
[ -n "$DOMAINE_DE_CONTROLE" ] || arreter "aucun domaine principal de lieu sous $DOMAINE dans la base restauree."
# start.sh fait poetry install et collectstatic avant de lancer gunicorn : 10 min max.
# / start.sh runs poetry install and collectstatic before gunicorn: 10 min max.
dire "attente d'un HTTP 200 sur $DOMAINE_DE_CONTROLE (10 min au plus)..."
code_http="000"
for _ in $(seq 1 120); do
  code_http="$("${COMPOSE[@]}" exec -T lespass_django curl -s -o /dev/null -m 10 -w '%{http_code}' \
    -H "Host: $DOMAINE_DE_CONTROLE" -H "X-Forwarded-Proto: https" http://localhost:8002/ </dev/null 2>/dev/null || true)"
  [ "$code_http" = "200" ] && break
  sleep 5
done
[ "$code_http" = "200" ] || arreter "$DOMAINE_DE_CONTROLE ne repond pas 200 (dernier code : $code_http). Voir : ${COMPOSE[*]} logs lespass_django"


etape "Restauration terminee"
dire "base et www revenus a l'archive $ARCHIVE_DUMP, $DOMAINE_DE_CONTROLE repond 200."
dire "A FAIRE :"
if [ "$MIGRATION_DIFFERENTE" = 1 ]; then
  dire "  - MIGRER=1 make update (la base est en migration $NUMERO_DE_MIGRATION_DE_L_ARCHIVE, le code en $NUMERO_DE_MIGRATION_DU_DEPOT)"
fi
dire "  - reprendre les ecarts avec Fedow : il fait foi, la base revient a un instant passe"
dire "  - make check apres la prochaine sauvegarde"
dire "  - effacer a la main, plus tard, ce qui existe parmi : database.avant-$DATE_DE_LA_RESTAURATION, www.avant-$DATE_DE_LA_RESTAURATION, backup/$NOM_DU_DOSSIER"
afficher_le_retour_arriere
