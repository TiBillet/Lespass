#!/bin/bash
set -e
# Sans pipefail, « pg_dumpall | gzip » renvoie le code de gzip (0) même si pg_dumpall échoue :
# le dump tronqué part dans borg et les anciens dumps sont supprimés.
set -o pipefail

# pour load une sql :
# après avoir lancé les 'export'
# Mais sans avoir fait de migrate !
# psql --dbname $POSTGRES_DB -f yourfile.sql
export DOMAIN=$DOMAIN

export PGPASSWORD=$POSTGRES_PASSWORD
export PGUSER=$POSTGRES_USER
export PGHOST=lespass_postgres

# Dans le cas d'un nouveau dépot BorgWarehouse ou d'un déplacement depuis ancienne méthode :
# Ajouter l'adresse et une clé dans le .env ( l'adresse se récupère sur le front de BWH )
# borg init --encryption=repokey-blake2 $BORG_REPO
# borg init --encryption=repokey-blake2 /Backup/borg

DATE_NOW=$(date +%Y-%m-%d-%H-%M)
MIGRATION=$(ls /DjangoFiles/BaseBillet/migrations | grep -E '^[0]' | tail -1 | head -c 4)

PREFIX=$DOMAIN-M$MIGRATION

DUMPS_DIRECTORY="/Backup/dumps"
mkdir -p $DUMPS_DIRECTORY

# Verrou partage avec make update (scripts/mise_a_jour_prod.sh), seulement le temps du
# pg_dumpall : il pose un verrou sur toutes les tables, une migration lancee en meme temps
# echouerait. Pendant un make update, la sauvegarde attend ; apres 25 min (avant le cron
# suivant, pour ne pas les empiler), elle est sautee : la suivante passera.
# Le fichier est cree par make update (hote, dossier monte) ; ouvert en lecture seule,
# flock n'a pas besoin du droit d'ecriture. Absent : aucun make update n'a jamais tourne.
# Present mais illisible (droits poses par un autre utilisateur) : la sauvegarde part sans
# verrou. Sans ce cas, `exec 9<` echouerait et set -e arreterait tout avant pg_dumpall :
# plus aucune sauvegarde.
# / Lock shared with make update, held only during pg_dumpall. Unreadable lock file: the
# backup runs without the lock rather than not at all.
VERROU_MISE_A_JOUR="/DjangoFiles/logs/mise_a_jour.lock"
if [ -r "$VERROU_MISE_A_JOUR" ]; then
  exec 9<"$VERROU_MISE_A_JOUR"
  if ! /usr/bin/flock -w 1500 9; then
    echo $DATE_NOW" make update tourne depuis plus de 25 min : sauvegarde sautee" >&2
    exit 1
  fi
elif [ -e "$VERROU_MISE_A_JOUR" ]; then
  echo $DATE_NOW" $VERROU_MISE_A_JOUR illisible : sauvegarde SANS verrou (chmod a+r du fichier sur l'hote)" >&2
fi

echo $DATE_NOW" on dump la db en sql "
/usr/bin/pg_dumpall | gzip >$DUMPS_DIRECTORY/$PREFIX-$DATE_NOW.sql.gz

# Le dump est fini : make update peut partir pendant l'envoi borg.
# / Dump done: make update may start during the borg upload.
exec 9<&-

echo $DATE_NOW" on supprime les vieux dumps sql de plus de 30min"
/usr/bin/find $DUMPS_DIRECTORY -mmin +30 -type f -delete

#### BORG SEND TO SSH ####

export BORG_REPO=$BORG_REPO
export BORG_PASSPHRASE=$BORG_PASSPHRASE
export BORG_UNKNOWN_UNENCRYPTED_REPO_ACCESS_IS_OK=yes
export BORG_RELOCATED_REPO_ACCESS_IS_OK=yes

# Le .env part avec le dump : FERNET_KEY chiffre des champs en base. Sans le .env de la
# meme epoque, la base restauree a des champs illisibles. L'archive est chiffree : la
# passphrase borg qu'il contient ne sert a rien sans elle.
# Le .env est en droits 600 : le conteneur (uid 1000) ne le lit que si son proprietaire
# sur l'hote est aussi l'uid 1000. S'il est illisible, on sauvegarde sans lui plutot que
# de faire echouer toute la sauvegarde (borg sortirait en code 1, set -e arreterait tout).
# make check signale alors son absence.
# / The .env goes with the dump (FERNET_KEY encrypts database fields). Unreadable .env:
# back up without it rather than fail the whole backup; make check reports it.
FICHIER_ENV="/DjangoFiles/.env"
FICHIERS_A_SAUVEGARDER_AVEC_LE_DUMP="$DUMPS_DIRECTORY"
if [ -r "$FICHIER_ENV" ]; then
  FICHIERS_A_SAUVEGARDER_AVEC_LE_DUMP="$DUMPS_DIRECTORY $FICHIER_ENV"
else
  echo $DATE_NOW" $FICHIER_ENV illisible pour $(id -un) : archive SANS le .env" >&2
fi

echo $DATE_NOW" on cree l'archive borg "
/usr/bin/borg create -vs --compression lz4 \
  $BORG_REPO::$PREFIX-$DATE_NOW \
  $FICHIERS_A_SAUVEGARDER_AVEC_LE_DUMP

### BORG WWW FOLDER : media and logs
echo $DATE_NOW" on cree l'archive pour www (media et logs) "
/usr/bin/borg create -vs --compression lz4 \
  $BORG_REPO::$PREFIX-"MEDIA"-$DATE_NOW \
  /DjangoFiles/www


#### BORG PRUNE ET COMPACT ####
# Le prune se fait EN DEUX FOIS : une fois pour les dumps, une fois pour les medias.
# Un seul prune sur tout le depot melangerait les deux sortes d'archives : chaque jour,
# --keep-daily garderait seulement la derniere archive creee, c'est-a-dire celle des
# medias. Au-dela de 7 jours, il ne resterait plus aucun dump.
# Les deux motifs couvrent tous les numeros de migration (M????) :
#   - dumps  : <DOMAIN>-M0247-2026-12-01-20-30 (la date suit directement la migration) ;
#   - medias : <DOMAIN>-M0247-MEDIA-2026-12-01-20-30.
# Les deux sortes ont la meme politique et sont creees au meme passage : un dump garde
# a donc toujours ses medias du meme passage (make secours et make restore les apparient).
# / Prune dumps and medias SEPARATELY: a single prune keeps only the last archive of each
# day (the media one), and no dump would survive past 7 days.
REGLES_DE_CONSERVATION="--keep-within=7d --keep-daily=30 --keep-weekly=12 --keep-monthly=-1 --keep-yearly=-1"

echo $DATE_NOW" on prune les vieux dumps borg :"
/usr/bin/borg prune -v --list $REGLES_DE_CONSERVATION \
  --glob-archives "$DOMAIN-M????-20*" $BORG_REPO

echo $DATE_NOW" on prune les vieilles archives medias borg :"
/usr/bin/borg prune -v --list $REGLES_DE_CONSERVATION \
  --glob-archives "$DOMAIN-M????-MEDIA-*" $BORG_REPO

# Depuis borg 1.2, prune ne libere pas la place sur le disque : il faut compact.
# compact est rapide quand il y a peu a liberer : on le lance a chaque passage.
# / Since borg 1.2, prune frees no disk space: compact does.
echo $DATE_NOW" on compacte le depot borg :"
/usr/bin/borg compact $BORG_REPO
