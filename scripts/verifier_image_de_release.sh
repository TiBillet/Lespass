#!/usr/bin/env bash
# Verifie que l'image tibillet/lespass:latest presente sur la machine est bien la release
# d'un commit donne : meme commit ET meme VERSION.
# / Checks that the local tibillet/lespass:latest image is the release of a given commit.
#
# LOCALISATION : scripts/verifier_image_de_release.sh
#
# Usage : bash scripts/verifier_image_de_release.sh <commit>
# L'image doit deja etre tiree (docker pull) : ce script ne telecharge rien.
# / The image must already be pulled: this script downloads nothing.
#
# Appele par :
# - make update_nuit (Makefile), au moment de la programmation : une release oubliee, ou
#   faite sur un autre commit, est vue tout de suite, devant l'ecran ;
# - scripts/mise_a_jour_prod.sh, a l'heure de la mise a jour : si une autre release a ete
#   faite entre-temps sans reprogrammer la nuit, la mise a jour est refusee (et un mail
#   part, voir mise_a_jour_prod.sh).
#
# Les deux labels sont poses par make release (scripts/release.sh) :
# - org.opencontainers.image.revision : le commit construit ;
# - org.opencontainers.image.version : la ligne VERSION=... du fichier VERSION de ce commit.
#
# Sortie 0 : une ligne « Image verifiee : ... ». Sortie 1 : la raison, sur la sortie d'erreur.
# / Exit 0 with one line; exit 1 with the reason on stderr.

set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

readonly IMAGE="tibillet/lespass:latest"

if [ "$#" -ne 1 ]; then
    echo "Usage : bash scripts/verifier_image_de_release.sh <commit>" >&2
    exit 1
fi

if ! commit_attendu=$(git rev-parse --verify --quiet "$1^{commit}"); then
    echo "$1 n'est pas un commit connu (git fetch ?)." >&2
    exit 1
fi

# La version du commit, lue comme release.sh la lit : la ligne VERSION=... du fichier.
# / The commit's version, read the way release.sh reads it.
version_attendue=$(git show "$commit_attendu:VERSION" \
    | sed -n "s/^VERSION=['\"]\{0,1\}\([^'\" ]*\)['\"]\{0,1\} *$/\1/p")
if [ -z "$version_attendue" ]; then
    echo "Pas de ligne VERSION=... dans le fichier VERSION de ${commit_attendu:0:12}." >&2
    exit 1
fi

if ! docker image inspect "$IMAGE" >/dev/null 2>&1; then
    echo "$IMAGE n'est pas sur cette machine (docker pull $IMAGE)." >&2
    exit 1
fi

# Un label absent s'affiche « <no value> » : il est alors traite comme vide.
# / A missing label prints "<no value>": treated as empty.
commit_de_l_image=$(docker image inspect -f '{{ index .Config.Labels "org.opencontainers.image.revision" }}' "$IMAGE")
version_de_l_image=$(docker image inspect -f '{{ index .Config.Labels "org.opencontainers.image.version" }}' "$IMAGE")
if [ "$commit_de_l_image" = "<no value>" ]; then
    commit_de_l_image=""
fi
if [ "$version_de_l_image" = "<no value>" ]; then
    version_de_l_image=""
fi

if [ "$commit_de_l_image" != "$commit_attendu" ]; then
    echo "$IMAGE est la release ${version_de_l_image:-inconnue} (commit ${commit_de_l_image:0:12}), pas celle de ${commit_attendu:0:12} (version $version_attendue). Une autre release a ete faite, ou celle de ce commit manque : relancer make update_nuit apres la derniere release." >&2
    exit 1
fi

if [ "$version_de_l_image" != "$version_attendue" ]; then
    echo "$IMAGE vient bien de ${commit_attendu:0:12}, mais porte la version « ${version_de_l_image:-aucune} » au lieu de « $version_attendue » : image construite hors de make release ?" >&2
    exit 1
fi

echo "Image verifiee : $IMAGE = version $version_attendue, commit ${commit_attendu:0:12}."
