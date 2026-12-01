#!/bin/bash
# shellcheck disable=SC2154,SC2034
# (SC2034 : les variables remplies ici sont lues par le script appelant.)
#
# Fonctions communes a make secours et make restore. Ce fichier est LU (source) par
# scripts/secours_sauvegarde.sh et scripts/restaurer_sauvegarde.sh, jamais lance seul.
# / Shared functions for make secours and make restore. Sourced, never run alone.
#
# LOCALISATION : scripts/sauvegarde_commun.sh
# SPEC : TECH_DOC/SESSIONS/SAUVEGARDE/SPEC.md
#
# Le script appelant definit AVANT de lire ce fichier :
#   outils <commande...>   lance une commande dans un conteneur JETABLE de l'image Lespass.
#                          Ce conteneur a borg, gunzip et psql 17 (meme version que le
#                          pg_dumpall de la sauvegarde), ./backup monte sur /Backup, et les
#                          variables BORG_REPO, BORG_PASSPHRASE, DOMAIN, POSTGRES_* du .env.
#   outils_avec_mot_de_passe <commande...>
#                          pareil, avec la variable PGPASSWORD de l'hote transmise au
#                          conteneur (docker compose run -e PGPASSWORD).
#   NOM_DU_DOSSIER         dossier de travail, sous ./backup/ (hote) et /Backup/ (conteneur)
#   HOTE_POSTGRES          nom du serveur Postgres vu depuis le conteneur jetable
#
# Les archives sont celles de cron/saveDb.sh :
#   <DOMAIN>-M<migration>-<AAAA-MM-JJ-HH-MM>        Backup/dumps/<meme nom>.sql.gz, DjangoFiles/.env
#   <DOMAIN>-M<migration>-MEDIA-<AAAA-MM-JJ-HH-MM>  DjangoFiles/www/...

dire()    { echo "[$ETIQUETTE] $*"; }
avertir() { echo "[$ETIQUETTE] [ATTENTION] $*" >&2; }
arreter() { echo "[$ETIQUETTE] ERREUR : $*" >&2; exit 1; }
etape()   { echo; echo "[$ETIQUETTE] ===== $* ====="; }


# Lit une valeur dans un fichier .env, sans l'executer (un .env n'est pas du bash sur).
# Comme docker compose : une valeur entre guillemets s'arrete au guillemet fermant (ce
# qui suit, un commentaire « # ... », est ignore) ; sans guillemets, un « # » precede
# d'un espace commence un commentaire.
# / Reads a value from a .env file without sourcing it, the way docker compose does:
# quoted value ends at the closing quote; unquoted, " #" starts a comment.
valeur_env() {
  local fichier_env="$1"
  local cle="$2"
  awk -v cle="$cle" '
    index($0, cle "=") == 1 {
      valeur = substr($0, length(cle) + 2)
      premier_caractere = substr(valeur, 1, 1)
      if (premier_caractere == "\"" || premier_caractere == "\047") {
        reste = substr(valeur, 2)
        valeur = substr(reste, 1, index(reste, premier_caractere) - 1)
      } else {
        sub(/[ \t]+#.*$/, "", valeur)
        sub(/[ \t]+$/, "", valeur)
      }
      print valeur
    }' "$fichier_env" | tail -n 1
}


# Numero de la derniere migration de BaseBillet dans le depot, calcule comme saveDb.sh.
# / Latest BaseBillet migration number in the repository, computed like saveDb.sh.
numero_de_migration_du_depot() {
  local fichiers_de_migration=(BaseBillet/migrations/0*)
  local derniere_migration="${fichiers_de_migration[-1]##*/}"
  echo "${derniere_migration:0:4}"
}


# Choisit l'archive du dump (ARCHIVE=<nom>, sinon la derniere) et l'archive MEDIA de la
# meme date. Remplit ARCHIVE_DUMP, ARCHIVE_MEDIA et NUMERO_DE_MIGRATION_DE_L_ARCHIVE.
# / Picks the dump archive (ARCHIVE=<name> or the latest) and the MEDIA archive of the same date.
choisir_les_archives() {
  local domaine="$1"
  local liste_des_archives
  # sh -c '...' _ "$domaine" : le domaine arrive en $1 dans le conteneur, sans etre
  # recolle dans le texte de la commande. / The domain is passed as $1, not pasted in.
  liste_des_archives="$(outils sh -c 'borg list --glob-archives "$1-M*" --format "{archive}{NL}" "$BORG_REPO"' _ "$domaine")"

  ARCHIVE_DUMP="${ARCHIVE:-}"
  if [ -z "$ARCHIVE_DUMP" ]; then
    ARCHIVE_DUMP="$(grep -v -- '-MEDIA-' <<<"$liste_des_archives" | tail -n 1 || true)"
    [ -n "$ARCHIVE_DUMP" ] || arreter "aucune archive $domaine-M* dans le depot."
  fi
  grep -qxF -- "$ARCHIVE_DUMP" <<<"$liste_des_archives" \
    || arreter "archive $ARCHIVE_DUMP introuvable dans le depot."
  case "$ARCHIVE_DUMP" in
    *-MEDIA-*) arreter "ARCHIVE doit etre l'archive du dump, pas l'archive MEDIA." ;;
  esac

  # La date (16 caracteres, AAAA-MM-JJ-HH-MM) termine le nom. L'archive MEDIA porte
  # « MEDIA- » juste avant. / The date ends the name; the MEDIA archive has "MEDIA-" before it.
  local date_de_l_archive="${ARCHIVE_DUMP: -16}"
  local debut_du_nom="${ARCHIVE_DUMP%"$date_de_l_archive"}"
  ARCHIVE_MEDIA="${debut_du_nom}MEDIA-${date_de_l_archive}"
  grep -qxF -- "$ARCHIVE_MEDIA" <<<"$liste_des_archives" \
    || arreter "archive des medias $ARCHIVE_MEDIA introuvable (meme date que le dump)."

  # <DOMAIN>-M0247-... -> 0247 / migration number from the name
  NUMERO_DE_MIGRATION_DE_L_ARCHIVE="${ARCHIVE_DUMP#"$domaine"-M}"
  NUMERO_DE_MIGRATION_DE_L_ARCHIVE="${NUMERO_DE_MIGRATION_DE_L_ARCHIVE:0:4}"

  dire "archive du dump   : $ARCHIVE_DUMP"
  dire "archive des medias : $ARCHIVE_MEDIA"
}


# Verifie qu'il y a la place d'extraire et de charger la base, AVANT toute extraction.
# Estimation : 10 x le dump compresse (la base chargee prend bien plus que le dump gzip)
# + la taille de www. On compte la taille de CE dump, pas de toute l'archive : l'archive
# contient parfois aussi le dump precedent (saveDb.sh ne les efface qu'apres 30 min).
# / Checks free space before extracting: 10 x the compressed dump + the size of www.
controler_l_espace_disque() {
  local taille_du_dump taille_de_www espace_necessaire espace_libre
  taille_du_dump="$(outils sh -c 'borg list --format "{size}{TAB}{path}{NL}" "$BORG_REPO::$1" "Backup/dumps/$1.sql.gz"' _ "$ARCHIVE_DUMP" \
    | awk -F'\t' '{ total += $1 } END { printf "%d\n", total }')"
  taille_de_www="$(outils sh -c 'borg list --format "{size}{NL}" "$BORG_REPO::$1" DjangoFiles/www' _ "$ARCHIVE_MEDIA" \
    | awk '{ total += $1 } END { printf "%d\n", total }')"
  [ "$taille_du_dump" -gt 0 ] || arreter "le dump Backup/dumps/$ARCHIVE_DUMP.sql.gz est absent ou vide dans l'archive."

  espace_necessaire=$(( taille_du_dump * 10 + taille_de_www ))
  espace_libre="$(df -B1 --output=avail backup | tail -n 1 | tr -d ' ')"
  dire "dump $((taille_du_dump / 1024 / 1024)) Mo, www $((taille_de_www / 1024 / 1024)) Mo : besoin estime $((espace_necessaire / 1024 / 1024)) Mo, libre $((espace_libre / 1024 / 1024)) Mo"
  [ "$espace_libre" -gt "$espace_necessaire" ] \
    || arreter "pas assez d'espace libre sous ./backup pour extraire et charger cette sauvegarde."
}


# Extrait le dump, le .env (s'il est dans l'archive) et www, a plat, dans
# ./backup/$NOM_DU_DOSSIER/ : <archive>.sql.gz, .env, www/.
# --strip-components retire les dossiers de tete : Backup/dumps/ (2), DjangoFiles/ (1).
# / Extracts the dump, the .env (if archived) and www, flat, into ./backup/$NOM_DU_DOSSIER/.
extraire_les_archives() {
  outils sh -c '
    set -e
    mkdir -p "/Backup/$1"
    cd "/Backup/$1"
    borg extract --strip-components 2 "$BORG_REPO::$2" "Backup/dumps/$2.sql.gz"
    borg extract --strip-components 1 "$BORG_REPO::$3" DjangoFiles/www
  ' _ "$NOM_DU_DOSSIER" "$ARCHIVE_DUMP" "$ARCHIVE_MEDIA"

  # Le .env n'est dans l'archive que depuis 2026-12. Un chemin absent ferait sortir
  # borg extract en erreur : on regarde d'abord s'il y est.
  # / The .env is only archived since 2026-12: check before extracting it.
  local env_dans_l_archive
  env_dans_l_archive="$(outils sh -c 'borg list --format "{path}{NL}" "$BORG_REPO::$1" DjangoFiles/.env' _ "$ARCHIVE_DUMP")"
  if [ -n "$env_dans_l_archive" ]; then
    outils sh -c 'cd "/Backup/$1" && borg extract --strip-components 1 "$BORG_REPO::$2" DjangoFiles/.env' \
      _ "$NOM_DU_DOSSIER" "$ARCHIVE_DUMP"
    ENV_ARCHIVE_PRESENT=1
    dire "extrait : dump, .env, www"
  else
    ENV_ARCHIVE_PRESENT=0
    avertir "pas de .env dans cette archive (archive anterieure a 2026-12)."
    dire "extrait : dump, www"
  fi
}


# Lit le dump EN ENTIER (gunzip -> awk). Il doit finir par la ligne de fin de pg_dumpall.
# Remplit NOMBRE_DE_SCHEMAS_DU_DUMP. Meme regle que cron/check_backup.sh, etape 3.
# / Reads the whole dump. It must end with pg_dumpall's end line.
verifier_le_dump_en_entier() {
  local resultat fin_presente nombre_de_lignes
  # bash -o pipefail : un gzip corrompu fait echouer la lecture (sh n'a pas pipefail).
  # / bash -o pipefail: a broken gzip fails the read.
  resultat="$(outils bash -o pipefail -c '
    gunzip -c "/Backup/$1/$2.sql.gz" | awk "
      /^-- PostgreSQL database cluster dump complete\$/ { ligne_de_fin = NR }
      /^CREATE SCHEMA / { schemas++ }
      END { printf \"%d %d %d\\n\", (ligne_de_fin > 0 && NR - ligne_de_fin <= 5), NR, schemas }"
  ' _ "$NOM_DU_DOSSIER" "$ARCHIVE_DUMP")" || arreter "dump illisible (gzip corrompu ?)."
  read -r fin_presente nombre_de_lignes NOMBRE_DE_SCHEMAS_DU_DUMP <<<"$resultat"
  [ "$fin_presente" = 1 ] \
    || arreter "dump INCOMPLET ($nombre_de_lignes lignes, pas de ligne de fin de pg_dumpall)."
  dire "dump complet : $nombre_de_lignes lignes, $NOMBRE_DE_SCHEMAS_DU_DUMP schema(s)"
}


# Attend que Postgres reponde EN TCP. Le serveur temporaire d'initialisation de l'image
# postgres n'ecoute que sur le socket unix, puis s'arrete : un rechargement lance sur lui
# serait coupe en route. / Waits for Postgres over TCP, not the init-time unix socket server.
attendre_postgres() {
  local essai
  for essai in $(seq 1 120); do
    if outils pg_isready -q -h "$HOTE_POSTGRES" >/dev/null 2>&1; then
      dire "Postgres repond (${essai} essai(s))"
      return 0
    fi
    sleep 2
  done
  arreter "Postgres ne repond pas apres 4 min."
}


# Recharge le dump dans le Postgres NEUF, avec psql 17 (celui de pg_dumpall), en TCP.
#
# Le dump vient de pg_dumpall 17, le serveur est Postgres 13, et l'image postgres a deja
# cree POSTGRES_USER et la base vide POSTGRES_DB. Trois ordres echouent donc, sans
# consequence : CREATE ROLE <POSTGRES_USER>, SET transaction_timeout (inconnu en 13),
# CREATE DATABASE ... LOCALE_PROVIDER (option 15+). Le « \connect <POSTGRES_DB> » qui
# suit reussit sur la base vide : tout se charge au bon endroit.
#
# psql sort en code 0 avec ON_ERROR_STOP=0 : tout repose sur stderr. Liste FERMEE : toute
# ligne de stderr hors des trois erreurs ci-dessus (et des lignes « LINE n: » et « ^ » qui
# les suivent) fait echouer le rechargement. Un \connect rate, par exemple, ferme la
# connexion : tout ce qui suit echoue et la base reste vide.
#
# / Reloads the dump with psql 17 over TCP. psql exits 0 anyway: stderr is checked
# against a CLOSED list of three harmless errors; anything else fails the reload.
recharger_le_dump() {
  local utilisateur_postgres="$1"
  local mot_de_passe_postgres="$2"
  local base_postgres="$3"
  local fichier_des_erreurs="backup/$NOM_DU_DOSSIER/erreurs_psql.txt"

  dire "rechargement du dump (long : plusieurs minutes, voire dizaines de minutes)..."
  # PGPASSWORD passe par l'environnement de « docker compose run -e », jamais en
  # argument : il n'apparait pas dans la liste des processus.
  # / PGPASSWORD goes through the environment, never as an argument.
  # bash -o pipefail : un gzip corrompu interrompt le rechargement avec une erreur.
  # / bash -o pipefail: a broken gzip stops the reload with an error.
  PGPASSWORD="$mot_de_passe_postgres" outils_avec_mot_de_passe bash -o pipefail -c '
    gunzip -c "/Backup/$1/$2.sql.gz" \
      | psql -X -q -h "$3" -U "$4" -d postgres -v ON_ERROR_STOP=0 \
          >/dev/null 2>"/Backup/$1/erreurs_psql.txt"
  ' _ "$NOM_DU_DOSSIER" "$ARCHIVE_DUMP" "$HOTE_POSTGRES" "$utilisateur_postgres" \
    || arreter "rechargement interrompu (gzip illisible ou psql arrete)."

  local lignes_refusees
  lignes_refusees="$(awk -v role="$utilisateur_postgres" '
    {
      tolere_ici = 0
      if (index($0, "ERROR:  role \"" role "\" already exists") > 0) tolere_ici = 1
      if (index($0, "ERROR:  unrecognized configuration parameter \"transaction_timeout\"") > 0) tolere_ici = 1
      if (index($0, "ERROR:  option \"locale_provider\" not recognized") > 0) tolere_ici = 1
      if (tolere_ici) { apres_une_erreur_toleree = 1; next }
      if (apres_une_erreur_toleree && ($0 ~ /^LINE [0-9]+:/ || $0 ~ /^ *\^ *$/)) next
      apres_une_erreur_toleree = 0
      print
    }' "$fichier_des_erreurs")"
  if [ -n "$lignes_refusees" ]; then
    echo "$lignes_refusees" | head -n 30 >&2
    arreter "erreurs inattendues pendant le rechargement (detail : $fichier_des_erreurs)."
  fi
  dire "rechargement termine, aucune erreur hors des 3 erreurs connues"

  # Nombre de schemas = celui du dump. Le dump n'a pas de CREATE SCHEMA public.
  # / Schema count must match the dump's (the dump has no CREATE SCHEMA public).
  local nombre_de_schemas_en_base
  nombre_de_schemas_en_base="$(PGPASSWORD="$mot_de_passe_postgres" outils_avec_mot_de_passe \
    psql -X -tA -h "$HOTE_POSTGRES" -U "$utilisateur_postgres" -d "$base_postgres" -c \
    "select count(*) from pg_namespace where nspname not in ('public', 'information_schema') and nspname not like 'pg\_%'")"
  [ "$nombre_de_schemas_en_base" = "$NOMBRE_DE_SCHEMAS_DU_DUMP" ] \
    || arreter "$nombre_de_schemas_en_base schema(s) en base, $NOMBRE_DE_SCHEMAS_DU_DUMP dans le dump."
  dire "schemas en base : $nombre_de_schemas_en_base (identique au dump)"
}


# Lance une requete SQL (sortie brute, une ligne par resultat) dans la base rechargee.
# / Runs a SQL query (raw output) in the reloaded database.
requete_sql() {
  local utilisateur_postgres="$1"
  local mot_de_passe_postgres="$2"
  local base_postgres="$3"
  local requete="$4"
  PGPASSWORD="$mot_de_passe_postgres" outils_avec_mot_de_passe \
    psql -X -tA -h "$HOTE_POSTGRES" -U "$utilisateur_postgres" -d "$base_postgres" -c "$requete"
}


# Domaines principaux de 3 lieux, sous DOMAIN. Un domaine secondaire repond 302
# (CanonicalDomainRedirectMiddleware) et un domaine personnalise absent de
# ADDITIONAL_DOMAINS repond 400 : ils ne prouvent pas le rendu d'une page.
# / Primary domains of 3 venues under DOMAIN.
domaines_de_lieux_a_tester() {
  local domaine="$1"
  shift
  requete_sql "$@" "select d.domain from \"Customers_domain\" d join \"Customers_client\" c on c.uuid = d.tenant_id where d.is_primary and c.schema_name <> 'public' and d.domain like '%.$domaine' order by d.id limit 3"
}
