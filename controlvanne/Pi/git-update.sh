#!/bin/bash
#  Mise à jour au démarrage : git pull sur le dépôt sparse (controlvanne/Pi/ seul).
#  Startup update: git pull on the sparse repo (controlvanne/Pi/ only).
#
#  Le resultat est aussi ecrit dans /tmp/tibeer_demarrage.txt : c'est la
#  premiere ligne de la page d'etat affichee au demarrage (voir xinitrc.bash).
#  Ce script ECRASE ce fichier ; main.py ajoute ensuite ses lignes a la suite.
#  / The result also goes to /tmp/tibeer_demarrage.txt, first line of the
#  startup status page (see xinitrc.bash). This script OVERWRITES the file;
#  main.py then appends its own lines.

REPO_DIR="/home/sysop/tibeer"
FICHIER_ETAT_DEMARRAGE="/tmp/tibeer_demarrage.txt"

if [ ! -d "$REPO_DIR/.git" ]; then
    echo "Repo git absent dans $REPO_DIR, saut de la mise à jour."
    echo "Mise à jour du code : pas de dépôt git dans $REPO_DIR" > "$FICHIER_ETAT_DEMARRAGE"
    exit 0
fi

echo "Mise à jour depuis origin..."
if SORTIE_GIT=$(git -C "$REPO_DIR" pull 2>&1); then
    RESULTAT_MISE_A_JOUR="OK"
else
    # On garde la derniere ligne de l'erreur : c'est en general la plus parlante.
    # / Keep the last error line: usually the most telling one.
    RESULTAT_MISE_A_JOUR="ÉCHEC ($(echo "$SORTIE_GIT" | tail -n 1))"
fi
echo "$SORTIE_GIT"

# Version du code qui va tourner : commit court + date du commit.
# / Code version about to run: short commit + commit date.
VERSION_DU_CODE=$(git -C "$REPO_DIR" log -1 --format='%h du %cd' --date=format:'%d/%m/%Y %H:%M')

echo "Mise à jour du code : $RESULTAT_MISE_A_JOUR — version $VERSION_DU_CODE" | tee "$FICHIER_ETAT_DEMARRAGE"
