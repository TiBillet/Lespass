#!/bin/bash
#  Mise à jour au démarrage : git pull sur le dépôt sparse (controlvanne/Pi/ seul).
#  Startup update: git pull on the sparse repo (controlvanne/Pi/ only).
#
#  Lancé par tibeer.service (ExecStartPre) avant chaque démarrage de main.py.
#  / Run by tibeer.service (ExecStartPre) before each start of main.py.
#
#  ÉTAPES / STEPS :
#  1. Réparer les fichiers suivis par git qui ne sont plus ceux du dépôt.
#     Sur le Pi, personne ne modifie le code à la main : un fichier différent
#     est un fichier abîmé. Exemple vu : une coupure de courant juste après un
#     pull laisse des fichiers VIDES, et le pull suivant répond « Already up to
#     date » sans les réparer.
#  2. git pull.
#  3. sync : écrire tout de suite sur la carte SD. Sans lui, Linux garde les
#     fichiers en mémoire quelques secondes, et une coupure les laisse vides.
#  4. Vérifier que le code est intact ET identique à celui du serveur git.
#  / 1. restore damaged tracked files, 2. pull, 3. sync to the SD card,
#  / 4. check the code is intact and equal to the remote.
#
#  Le résultat est écrit dans deux fichiers lus par xinitrc.bash :
#  - /tmp/tibeer_demarrage.txt : lignes de la page d'état. Ce script ÉCRASE ce
#    fichier ; main.py ajoute ensuite ses lignes à la suite.
#  - /tmp/tibeer_maj_code.txt : un seul mot, « ok » ou « erreur ». Il donne la
#    couleur du bandeau en haut de la page d'état (vert ou rouge).
#  / Results go to two files read by xinitrc.bash: the status page lines
#  / (overwritten here, main.py appends), and "ok"/"erreur" for the banner color.
#
#  Ce script se termine toujours par exit 0 : un échec de mise à jour ne doit
#  jamais empêcher la tireuse de démarrer avec le code déjà présent.
#  / Always exits 0: a failed update must never stop the tap from starting.

REPO_DIR="/home/sysop/tibeer"
FICHIER_ETAT_DEMARRAGE="/tmp/tibeer_demarrage.txt"
FICHIER_ETAT_MAJ_CODE="/tmp/tibeer_maj_code.txt"

if [ ! -d "$REPO_DIR/.git" ]; then
    echo "Repo git absent dans $REPO_DIR, saut de la mise à jour."
    echo "Mise à jour du code : pas de dépôt git dans $REPO_DIR" > "$FICHIER_ETAT_DEMARRAGE"
    echo "erreur" > "$FICHIER_ETAT_MAJ_CODE"
    exit 0
fi

# Liste des fichiers suivis par git qui diffèrent du dernier commit.
# Les fichiers non suivis (.env, .venv, logs) ne comptent pas : ils sont
# propres à chaque Pi.
# / Tracked files that differ from the last commit. Untracked files
# / (.env, .venv, logs) are ignored: they belong to each Pi.
lister_fichiers_abimes() {
    git -C "$REPO_DIR" status --porcelain --untracked-files=no
}

# --- 1. Réparation des fichiers abîmés / Restore damaged files ---
LIGNE_REPARATION=""
FICHIERS_ABIMES_AVANT_PULL=$(lister_fichiers_abimes)
if [ -n "$FICHIERS_ABIMES_AVANT_PULL" ]; then
    NOMBRE_DE_FICHIERS_ABIMES=$(echo "$FICHIERS_ABIMES_AVANT_PULL" | wc -l)
    echo "Fichiers abîmés ou modifiés, remis comme dans le dépôt :"
    echo "$FICHIERS_ABIMES_AVANT_PULL"
    git -C "$REPO_DIR" checkout -- .
    sync
    LIGNE_REPARATION="Code réparé : $NOMBRE_DE_FICHIERS_ABIMES fichier(s) abîmé(s) remis en état"
fi

# --- 2. Mise à jour / Update ---
echo "Mise à jour depuis origin..."
if SORTIE_GIT=$(git -C "$REPO_DIR" pull 2>&1); then
    RESULTAT_MISE_A_JOUR="OK"
else
    # On garde la derniere ligne de l'erreur : c'est en general la plus parlante.
    # / Keep the last error line: usually the most telling one.
    RESULTAT_MISE_A_JOUR="ÉCHEC ($(echo "$SORTIE_GIT" | tail -n 1))"
fi
echo "$SORTIE_GIT"

# --- 3. Écriture sur la carte SD / Flush to the SD card ---
sync

# --- 4. Vérifications / Checks ---
# Le code est intact : plus aucun fichier suivi ne diffère du commit.
# / The code is intact: no tracked file differs from the commit.
FICHIERS_ABIMES_APRES_PULL=$(lister_fichiers_abimes)

# Le code est à jour : le commit local est celui de la branche sur le serveur git
# (@{u}, connu grâce au pull). Si le pull a échoué, @{u} peut être ancien : le
# bandeau est alors rouge de toute façon.
# / Up to date: local commit equals the remote branch (@{u}, fetched by the pull).
COMMIT_LOCAL=$(git -C "$REPO_DIR" rev-parse HEAD 2>/dev/null)
COMMIT_DU_SERVEUR_GIT=$(git -C "$REPO_DIR" rev-parse '@{u}' 2>/dev/null)

# Version du code qui va tourner : commit court + date du commit.
# / Code version about to run: short commit + commit date.
VERSION_DU_CODE=$(git -C "$REPO_DIR" log -1 --format='%h du %cd' --date=format:'%d/%m/%Y %H:%M')

# --- Page d'état / Status page ---
echo "Mise à jour du code : $RESULTAT_MISE_A_JOUR — version $VERSION_DU_CODE" | tee "$FICHIER_ETAT_DEMARRAGE"
if [ -n "$LIGNE_REPARATION" ]; then
    echo "$LIGNE_REPARATION" | tee -a "$FICHIER_ETAT_DEMARRAGE"
fi

ETAT_MAJ_CODE="ok"
if [ "$RESULTAT_MISE_A_JOUR" != "OK" ]; then
    ETAT_MAJ_CODE="erreur"
fi
if [ -n "$FICHIERS_ABIMES_APRES_PULL" ]; then
    ETAT_MAJ_CODE="erreur"
    NOMBRE_DE_FICHIERS_ENCORE_ABIMES=$(echo "$FICHIERS_ABIMES_APRES_PULL" | wc -l)
    echo "Code abîmé : $NOMBRE_DE_FICHIERS_ENCORE_ABIMES fichier(s), réparation impossible (voir git status)" | tee -a "$FICHIER_ETAT_DEMARRAGE"
fi
if [ -z "$COMMIT_DU_SERVEUR_GIT" ] || [ "$COMMIT_LOCAL" != "$COMMIT_DU_SERVEUR_GIT" ]; then
    ETAT_MAJ_CODE="erreur"
    echo "Code différent de celui du serveur git (branche suivie : $(git -C "$REPO_DIR" rev-parse --abbrev-ref '@{u}' 2>/dev/null || echo aucune))" | tee -a "$FICHIER_ETAT_DEMARRAGE"
fi
echo "$ETAT_MAJ_CODE" > "$FICHIER_ETAT_MAJ_CODE"

exit 0
