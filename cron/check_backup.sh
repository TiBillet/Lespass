#!/bin/bash
set -euo pipefail

##### INSTRUCTION
#
# La derniere sauvegarde borg est-elle REELLEMENT restaurable ? Sans rien restaurer.
# / Is the latest borg backup REALLY restorable? Without restoring anything.
#
# LOCALISATION : cron/check_backup.sh
#
# Lance DANS le conteneur lespass_django, comme cron/saveDb.sh : il y trouve borg,
# BORG_REPO, BORG_PASSPHRASE et DOMAIN (env_file .env).
#   make check
#   docker exec lespass_django /DjangoFiles/cron/check_backup.sh
#
# Il verifie les deux archives que cron/saveDb.sh cree a chaque passage :
#   <DOMAIN>-M<migration>-<date>        : le dump de la base (Backup/dumps/<meme nom>.sql.gz)
#                                         et le .env (DjangoFiles/.env)
#   <DOMAIN>-M<migration>-MEDIA-<date>  : le dossier www (medias des lieux)
#
#   1. Fraicheur : la derniere archive de chaque sorte a moins de AGE_MAX_HEURES.
#                  Sinon, le cron de sauvegarde ne tourne plus.
#   2. Contenu   : le dump attendu et le .env sont dans l'archive, non vides ;
#                  l'archive MEDIA contient des fichiers sous www/media/.
#   3. Dump      : le dump est TELECHARGE et DECOMPRESSE EN ENTIER. Il doit finir par
#                  la ligne de fin de pg_dumpall. Un dump tronque a une taille
#                  credible, mais il ne se restaure pas : seule une lecture complete
#                  le prouve.
#
# Sort en code non nul si quelque chose cloche : la crontab peut alerter dessus.
#
# COUT : l'etape 3 telecharge tout le dump depuis le depot distant. Le lancer une
# fois par jour, pas a chaque sauvegarde (toutes les 30 min). Exemple de crontab hote :
#   15 6 * * * docker exec lespass_django /DjangoFiles/cron/check_backup.sh >> <journal> 2>&1
#
# LIMITE : il ouvre le depot avec la passphrase du .env, pas avec celle du coffre.
# Verifier une fois, depuis une autre machine, que la passphrase du coffre ouvre le depot.
#
# / Checks the two archives created by cron/saveDb.sh: freshness, content, and a full
# read of the database dump. Non-zero exit code on failure. Downloads the whole dump:
# run it once a day, not after every backup.
#####

# Age maximal de la derniere archive, en heures. La sauvegarde tourne toutes les
# 30 min ; 2 h laissent passer une sauvegarde sautee pendant un make update.
# / Max age of the latest archive, in hours. Backups run every 30 min.
AGE_MAX_HEURES="${AGE_MAX_HEURES:-2}"

# Attente du verrou du depot, en secondes. Pendant un borg create de saveDb.sh, le
# depot est verrouille : on attend la fin au lieu d'echouer tout de suite.
# / Repository lock wait, in seconds: wait for a running saveDb.sh instead of failing.
ATTENTE_VERROU_SECONDES=1800

# Memes reglages que cron/saveDb.sh.
# / Same settings as cron/saveDb.sh.
export BORG_REPO="${BORG_REPO:?BORG_REPO manque dans le .env}"
export BORG_PASSPHRASE="${BORG_PASSPHRASE:?BORG_PASSPHRASE manque dans le .env}"
export BORG_UNKNOWN_UNENCRYPTED_REPO_ACCESS_IS_OK=yes
export BORG_RELOCATED_REPO_ACCESS_IS_OK=yes
DOMAIN="${DOMAIN:?DOMAIN manque dans le .env}"

# Une commande qui echoue hors des controles (depot injoignable, mauvaise passphrase)
# arrete le script (set -e) : on le dit clairement, avec le code de sortie.
# / An unexpected failure stops the script (set -e): say it clearly.
trap 'echo "[check] ARRET INATTENDU (code $?) : la sauvegarde N EST PAS verifiee." >&2' ERR

NOMBRE_D_ERREURS=0
ok()   { echo "  [ok]   $*"; }
ko()   { echo "  [KO]   $*" >&2; NOMBRE_D_ERREURS=$((NOMBRE_D_ERREURS + 1)); }
info() { echo "  [--]   $*"; }

echo "[check] $(date '+%Y-%m-%d %H:%M') : depot $BORG_REPO (archives $DOMAIN-M*)"


echo
echo "1. Fraicheur / Freshness"

# Une ligne par archive du lieu : nom, TAB, date de creation. borg les liste de la
# plus ancienne a la plus recente.
# / One line per archive: name, TAB, creation date, oldest first.
LISTE_DES_ARCHIVES="$(borg list --lock-wait "$ATTENTE_VERROU_SECONDES" \
  --glob-archives "$DOMAIN-M*" \
  --format '{archive}{TAB}{time:%Y-%m-%d %H:%M:%S}{NL}' "$BORG_REPO")"

# Les deux sortes d'archives se distinguent par « -MEDIA- » dans le nom.
# / The two kinds of archives differ by "-MEDIA-" in their name.
DERNIERE_LIGNE_DUMP="$(awk -F'\t' 'index($1, "-MEDIA-") == 0' <<<"$LISTE_DES_ARCHIVES" | tail -n 1)"
DERNIERE_LIGNE_MEDIA="$(awk -F'\t' 'index($1, "-MEDIA-") > 0' <<<"$LISTE_DES_ARCHIVES" | tail -n 1)"

# Verifie l'age d'une archive. Arguments : la sorte (pour le message), la ligne « nom TAB date ».
# / Checks an archive's age. Args: kind (for the message), the "name TAB date" line.
verifier_fraicheur() {
  local sorte_d_archive="$1"
  local ligne_de_l_archive="$2"
  if [ -z "$ligne_de_l_archive" ]; then
    ko "$sorte_d_archive : aucune archive $DOMAIN-M* trouvee. La sauvegarde n'a jamais tourne ?"
    return
  fi
  local nom_de_l_archive="${ligne_de_l_archive%%$'\t'*}"
  local date_de_l_archive="${ligne_de_l_archive#*$'\t'}"
  local age_en_heures=$(( ( $(date +%s) - $(date -d "$date_de_l_archive" +%s) ) / 3600 ))
  if [ "$age_en_heures" -lt "$AGE_MAX_HEURES" ]; then
    ok "$sorte_d_archive : $nom_de_l_archive (il y a ${age_en_heures} h)"
  else
    ko "$sorte_d_archive : $nom_de_l_archive, il y a ${age_en_heures} h (max ${AGE_MAX_HEURES} h). Le cron de saveDb.sh tourne-t-il encore ?"
  fi
}

verifier_fraicheur "dump  " "$DERNIERE_LIGNE_DUMP"
verifier_fraicheur "medias" "$DERNIERE_LIGNE_MEDIA"


echo
echo "2. Contenu / Content"

ARCHIVE_DUMP="${DERNIERE_LIGNE_DUMP%%$'\t'*}"
ARCHIVE_MEDIA="${DERNIERE_LIGNE_MEDIA%%$'\t'*}"

# saveDb.sh nomme le fichier du dump comme l'archive : <archive>.sql.gz.
# borg stocke les chemins sans le « / » de tete.
# / saveDb.sh names the dump file after the archive. borg stores paths without the leading "/".
CHEMIN_DU_DUMP_DANS_L_ARCHIVE="Backup/dumps/$ARCHIVE_DUMP.sql.gz"
DUMP_PRESENT_ET_NON_VIDE=0

if [ -n "$ARCHIVE_DUMP" ]; then
  # Une ligne par fichier : taille, TAB, chemin. {size} vaut 0 pour un dossier.
  # / One line per file: size, TAB, path. {size} is 0 for a directory.
  CONTENU_DE_L_ARCHIVE_DUMP="$(borg list --lock-wait "$ATTENTE_VERROU_SECONDES" \
    --format '{size}{TAB}{path}{NL}' "$BORG_REPO::$ARCHIVE_DUMP")"
  TAILLE_DU_DUMP_EN_OCTETS="$(awk -F'\t' -v chemin="$CHEMIN_DU_DUMP_DANS_L_ARCHIVE" \
    '$2 == chemin { print $1 }' <<<"$CONTENU_DE_L_ARCHIVE_DUMP")"
  TAILLE_DU_ENV_EN_OCTETS="$(awk -F'\t' '$2 == "DjangoFiles/.env" { print $1 }' <<<"$CONTENU_DE_L_ARCHIVE_DUMP")"

  # Le .env porte FERNET_KEY : sans lui, les champs chiffres de la base restauree sont
  # illisibles. saveDb.sh sauvegarde sans lui s'il ne peut pas le lire.
  # / The .env holds FERNET_KEY; saveDb.sh skips it when it cannot read it.
  if [ -n "$TAILLE_DU_ENV_EN_OCTETS" ] && [ "$TAILLE_DU_ENV_EN_OCTETS" -gt 0 ]; then
    ok ".env   : present dans l'archive"
  else
    ko ".env   : absent de l'archive. Le .env est-il lisible par l'uid 1000 du conteneur ?"
  fi

  if [ -z "$TAILLE_DU_DUMP_EN_OCTETS" ]; then
    ko "dump   : $CHEMIN_DU_DUMP_DANS_L_ARCHIVE absent de l'archive."
  elif [ "$TAILLE_DU_DUMP_EN_OCTETS" -eq 0 ]; then
    ko "dump   : $CHEMIN_DU_DUMP_DANS_L_ARCHIVE est vide (0 octet)."
  else
    ok "dump   : $CHEMIN_DU_DUMP_DANS_L_ARCHIVE ($((TAILLE_DU_DUMP_EN_OCTETS / 1024 / 1024)) Mo compresse)"
    DUMP_PRESENT_ET_NON_VIDE=1
  fi
fi

if [ -n "$ARCHIVE_MEDIA" ]; then
  NOMBRE_DE_FICHIERS_MEDIA="$(borg list --lock-wait "$ATTENTE_VERROU_SECONDES" \
    --format '{size}{TAB}{path}{NL}' "$BORG_REPO::$ARCHIVE_MEDIA" \
    | awk -F'\t' '$1 > 0 && index($2, "DjangoFiles/www/media/") == 1' | wc -l)"
  if [ "$NOMBRE_DE_FICHIERS_MEDIA" -gt 0 ]; then
    ok "medias : $NOMBRE_DE_FICHIERS_MEDIA fichier(s) sous www/media/"
  else
    ko "medias : aucun fichier sous DjangoFiles/www/media/ dans l'archive."
  fi
fi


echo
echo "3. Dump lu en entier / Dump read to the end"

if [ "$DUMP_PRESENT_ET_NON_VIDE" -eq 1 ]; then
  # Une seule passe : borg -> gunzip -> awk. awk lit TOUT le flux : un « head » ou un
  # « grep -q » fermerait le tuyau avant la fin, borg recevrait SIGPIPE et pipefail
  # ferait echouer le controle a tort. Un gzip tronque ou corrompu fait echouer gunzip,
  # donc tout le pipeline (pipefail).
  #
  # pg_dumpall ecrit « -- PostgreSQL database cluster dump complete » en toute fin, puis
  # « -- ». On exige cette ligne dans les 6 dernieres : sinon le dump s'est arrete en route.
  # Il ecrit aussi « -- PostgreSQL database dump complete » apres chaque base.
  #
  # / One pass, awk reads the whole stream (head or grep -q would SIGPIPE borg). A broken
  # gzip fails the pipeline. The cluster end marker must be in the last 6 lines.
  if RESULTAT_DE_LA_LECTURE="$(borg extract --lock-wait "$ATTENTE_VERROU_SECONDES" \
      --stdout "$BORG_REPO::$ARCHIVE_DUMP" "$CHEMIN_DU_DUMP_DANS_L_ARCHIVE" \
    | gunzip -c \
    | awk '
        /^-- PostgreSQL database cluster dump complete$/ { ligne_de_fin = NR }
        /^-- PostgreSQL database dump complete$/          { bases_completes++ }
        /^CREATE SCHEMA /                                 { schemas++ }
        END {
          fin_presente = (ligne_de_fin > 0 && NR - ligne_de_fin <= 5) ? 1 : 0
          printf "%d %d %d %d\n", fin_presente, NR, bases_completes, schemas
        }')"; then
    read -r FIN_PRESENTE NOMBRE_DE_LIGNES NOMBRE_DE_BASES NOMBRE_DE_SCHEMAS <<<"$RESULTAT_DE_LA_LECTURE"
    if [ "$FIN_PRESENTE" -eq 1 ] && [ "$NOMBRE_DE_BASES" -gt 0 ]; then
      ok "dump complet : $NOMBRE_DE_LIGNES lignes, $NOMBRE_DE_BASES base(s), $NOMBRE_DE_SCHEMAS schema(s)"
    else
      ko "dump INCOMPLET : pas de ligne de fin de pg_dumpall ($NOMBRE_DE_LIGNES lignes, $NOMBRE_DE_BASES base(s) terminee(s)). Il ne se restaure pas."
    fi
  else
    ko "dump illisible : borg extract ou gunzip a echoue (archive ou gzip corrompu)."
  fi
else
  info "pas de dump a lire (voir l'etape 2)"
fi


echo
if [ "$NOMBRE_D_ERREURS" -eq 0 ]; then
  echo "[check] La derniere sauvegarde est restaurable."
  exit 0
fi
echo "[check] $NOMBRE_D_ERREURS probleme(s) : cette sauvegarde n'est pas fiable." >&2
exit 1
