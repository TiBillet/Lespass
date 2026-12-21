#!/usr/bin/env bash
# Met a jour Lespass en production sans couper le site, sans 502 et sans gel.
# / Updates Lespass in production with no downtime, no 502 and no freeze.
#
# LOCALISATION : scripts/mise_a_jour_prod.sh — appele par le Makefile (make update).
# A lancer sur l'HOTE de production, dans le dossier du depot, dans byobu/tmux.
# Spec : TECH_DOC/SESSIONS/DEPLOIEMENT/SPEC.md (geste 2). Une mise a jour avec migration
# demande la release (image Docker du commit) poussee avant : make release. Sans
# migration, la voie courte s'en passe.
# / Run on the production HOST. With a migration, the release image must be pushed first.
#
# FLUX :
# 1. Verrou partage avec la sauvegarde (cron/saveDb.sh) : un seul make update a la fois,
#    et jamais pendant un pg_dumpall. Pas de fenetre horaire : le verrou la remplace.
#    Journal dans logs/mise_a_jour_*.journal.
# 2. Etat de depart : les 3 services en RUNNING, arbre git propre, venv de prod conforme
#    a poetry.lock, aucun conteneur lespass_maj en cours.
# 3. git fetch. HEAD doit etre un ancetre de la cible. Si un fichier qui demande un geste
#    a la main a change (dependances, dockerfile, supervisor, nginx...) : arret AVANT de
#    toucher au code servi. Commits listes dans le journal ; devant un terminal,
#    confirmation demandee.
# 4. Migration necessaire ? (fichiers */migrations/*.py changes depuis la derniere
#    migration reussie). La reponse choisit la voie :
#    - oui : voie avec image (etape 5). Aucun pg_dump lance a la main en cours.
#    - non : voie courte, ni release ni docker pull. COMPLET=1 force la voie avec image.
# 5. Voie avec image : docker pull de latest, qui doit porter le commit cible (label),
#    puis conteneur jetable lespass_maj lance depuis cette image : il controle le code
#    (manage.py check, imports wsgi/asgi, resolveurs d'URLs) puis migre. Pendant ce
#    temps, le dossier servi n'a pas bouge : l'ancien code sert, sans melange.
# 6. git merge --ff-only. Voie courte : le meme controle, dans un processus neuf de
#    lespass_django ; s'il echoue, retour a l'ancien commit et arret, aucun worker touche.
#    Puis collectstatic.
# 7. Gunicorn : remplacement des workers UN PAR UN (TTIN, attente du prechauffage,
#    TTOU). Jamais moins de N workers prets.
# 8. Test : /robots.txt doit repondre 200, ou 301/302 (redirection vers le domaine principal).
# 9. Redemarrage de daphne puis de celery (hors de :58 a :04, quand tournent les taches
#    Celery beat), controle final, menage des images.
#
# REPRISE APRES UN ECHEC : relancer make update. Deux marqueurs dans logs/ disent ou on
# en est : dernier_commit_migre (base du calcul des migrations) et dernier_commit_deploye.
# Variables : CIBLE=<sha> deploie ce commit (make update_nuit la pose), et non le bout de
# la branche ; MIGRER=1 force la migration, MIGRER=0 la saute (deja faite a la main) ;
# EXECUTEUR=standard migre un lieu apres l'autre ; COMPLET=1 force la voie avec image
# meme sans migration.
# SANS_GROSSE_MAJ=1 : deploie meme si un fichier a geste manuel a change (etape 3), sans
# recreer le conteneur, sans release ni docker pull : toujours la voie courte. Le controle
# du code ET la migration tournent dans lespass_django (etape 6), avec le venv de prod.
# PREVENIR_PAR_MAIL=1 (pose par make update_nuit) : a la fin, un mail a ADMIN_EMAIL dit si
# la mise a jour a reussi, echoue ou n'avait rien a faire (gestionnaire de sortie
# a_la_sortie, commande manage.py mail_mise_a_jour).
# Avec CIBLE, l'image tibillet/lespass:latest doit etre la release de CIBLE (meme commit,
# meme VERSION), quelle que soit la voie : une release faite apres la programmation, sans
# reprogrammer la nuit, fait refuser la mise a jour (scripts/verifier_image_de_release.sh).
# / On failure, run make update again. Two marker files in logs/ track progress.
#
# CE QUE LE SCRIPT NE FAIT PAS (« grosse mise a jour », voir la spec) : dependances,
# dockerfile, conf supervisor, conf nginx, gunicorn_conf.py, docker-compose.prod.yml.

set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

CONTENEUR="lespass_django"
CONTENEUR_DE_MAJ="lespass_maj"
CONTENEUR_POSTGRES="lespass_postgres"
IMAGE="tibillet/lespass:latest"
COMPOSE=(docker compose -f docker-compose.prod.yml)
FICHIER_LOG_GUNICORN="logs/gunicorn.logs"
MARQUEUR_MIGRE="logs/dernier_commit_migre"
MARQUEUR_DEPLOYE="logs/dernier_commit_deploye"

# Fichiers dont un changement demande un geste a la main. Le script s'arrete avant le merge.
# - poetry.lock, pyproject.toml : dependances. Les workers remplaces un par un gardent le
#   venv du conteneur de prod : ils n'auraient pas les nouveaux paquets.
# - dockerfile : l'image change, le conteneur de prod doit etre recree.
# - supervisor/, start.sh : relus seulement au demarrage du conteneur.
# - gunicorn_conf.py : relu seulement par le maitre (HUP ou restart). Les workers ajoutes
#   par TTIN heritent de l'ANCIEN hook de prechauffage.
# - nginx_prod/ : monte FICHIER PAR FICHIER dans lespass_nginx. git remplace un fichier
#   par un nouveau (nouvel inode) : le conteneur garde l'ancien tant qu'il n'est pas recree.
# - docker-compose.prod.yml : docker compose up -d --no-deps <service>.
# / Files whose change needs a manual step. The script stops before the merge.
FICHIERS_A_GERER_A_LA_MAIN=(poetry.lock pyproject.toml dockerfile start.sh supervisor/
    gunicorn_conf.py nginx_prod/ docker-compose.prod.yml)

supervisorctl() {
    docker exec "$CONTENEUR" /usr/bin/supervisorctl -c /DjangoFiles/supervisor/supervisord.conf "$@"
}

# La raison d'un arret est gardee pour le mail de fin (a_la_sortie).
# / The stop reason is kept for the end mail.
raison_de_l_arret=""
arreter() {
    raison_de_l_arret="$1"
    echo "" >&2
    echo "ARRET : $1" >&2
    exit 1
}

# Si le script s'arrete entre un TTIN et son TTOU (etape 7), gunicorn garderait un worker
# de trop : a_la_sortie le rend.
# / If the script stops between a TTIN and its TTOU (step 7), a_la_sortie gives it back.
un_ttin_attend_son_ttou="non"
rendre_le_worker_en_trop() {
    if [ "$un_ttin_attend_son_ttou" = "oui" ]; then
        supervisorctl signal TTOU gunicorn || true
    fi
}

# Le resultat, pose aux deux sorties normales : « rien_a_faire » (deja a jour) et
# « reussie » (fin). Toute autre sortie (arreter, plantage imprevu sous set -e) vaut
# « echouee ».
# / Result set at the two normal exits; any other exit counts as a failure.
resultat_de_la_mise_a_jour=""
heure_de_debut=$(date +%s)

# Mail de fin, seulement si PREVENIR_PAR_MAIL=1. Il part par Django, dans le conteneur
# lespass_django (le serveur n'a pas de serveur mail). Si le conteneur ne repond pas, le
# mail ne part pas : le journal reste dans logs/. Jamais d'arret ici.
# / End mail, only if PREVENIR_PAR_MAIL=1, through Django in lespass_django. Never stops.
prevenir_par_mail() {
    local resultat="$1"
    if [ "${PREVENIR_PAR_MAIL:-0}" != "1" ]; then
        return 0
    fi
    local version_visee="?"
    if [ -n "${commit_cible:-}" ]; then
        version_visee=$(git show "$commit_cible:VERSION" 2>/dev/null \
            | sed -n "s/^VERSION=['\"]\{0,1\}\([^'\" ]*\)['\"]\{0,1\} *$/\1/p") || true
    fi
    local ancien="${commit_actuel:-?}"
    local nouveau="${commit_cible:-?}"
    # Laisser tee finir d'ecrire le journal avant d'en lire la fin.
    # / Let tee finish writing the log before reading its end.
    sleep 1
    if tail -n 80 "${FICHIER_JOURNAL:-/dev/null}" | docker exec -i -w /DjangoFiles "$CONTENEUR" \
        poetry run python manage.py mail_mise_a_jour \
        --resultat "$resultat" \
        --serveur "$(hostname)" \
        --version-lespass "${version_visee:-?}" \
        --ancien-commit "${ancien:0:12}" \
        --nouveau-commit "${nouveau:0:12}" \
        --duree "$(( $(date +%s) - heure_de_debut ))" \
        --raison "$raison_de_l_arret" \
        --journal "${FICHIER_JOURNAL:-?}"; then
        return 0
    fi
    echo "Le mail de fin n'est pas parti (conteneur $CONTENEUR, ADMIN_EMAIL, config mail ?)." >&2
}

# Le SEUL gestionnaire de sortie du script : rendre un worker en trop, puis prevenir.
# Il tourne a toute sortie : fin normale, arreter, plantage imprevu (set -e).
# / The script's ONLY exit handler: give back an extra worker, then notify.
a_la_sortie() {
    local code_de_sortie=$?
    rendre_le_worker_en_trop
    local resultat="echouee"
    if [ "$code_de_sortie" = "0" ]; then
        resultat="${resultat_de_la_mise_a_jour:-reussie}"
    fi
    prevenir_par_mail "$resultat" || true
}

# Vrai si gunicorn, daphne ET celery sont en RUNNING.
# On lit la sortie : le code retour de `status` vaut 0 meme en STARTING ou en BACKOFF, et
# 3 des qu'un programme est STOPPED, EXITED ou FATAL. `|| true` : le tableau est ecrit
# dans le journal dans tous les cas, pour savoir quel service est tombe.
# / True if the three programs are RUNNING. Read the output, not the exit code (3 as soon
# as one program is down): the table is always logged.
tous_les_services_tournent() {
    local etat_des_services
    etat_des_services=$(supervisorctl status 2>&1) || true
    echo "$etat_des_services"
    for programme in gunicorn daphne celery; do
        if ! echo "$etat_des_services" | grep -qE "^$programme +RUNNING"; then
            return 1
        fi
    done
}


# ---------------------------------------------------------------------------------------
# 1. Verrou et journal
# Le meme fichier que cron/saveDb.sh (/DjangoFiles/logs/mise_a_jour.lock dans le
# conteneur, le dossier est monte) : la sauvegarde attend la fin de make update, et
# make update attend la fin du pg_dumpall. Une sauvegarde pose un verrou sur toutes les
# tables : une migration lancee en meme temps echouerait sur son lock_timeout.
# flock marche entre l'hote et le conteneur : c'est le meme fichier, sur le meme noyau.
# Le verrou est tenu jusqu'a la fin du script (descripteur 9, ferme a la sortie).
# umask 022 : le fichier du verrou est cree ici, sur l'hote, et lu dans le conteneur par
# un autre utilisateur (tibillet). Sous sudo ou at, l'umask peut l'empecher de le lire.
# / Lock shared with cron/saveDb.sh: the backup waits for make update and vice versa.
# umask 022: the backup reads the lock file as another user, inside the container.
#
# Le journal est ouvert AVANT le verrou : sous at, il n'y a pas de terminal et la sortie
# du job est perdue (pas de serveur mail). Un arret sur le verrou doit donc etre ecrit
# dans le journal pour etre lu le lendemain.
# Extension .journal et non .log : le conteneur logrotate tourne chaque nuit tous les *.log
# de logs/ (copie puis vidage sur place), le journal d'une mise a jour serait vide le
# lendemain. Un fichier par passage, petit : pas besoin de rotation.
# / The log opens BEFORE the lock: under at, the job output is lost (no mail server).
# / .journal, not .log: logrotate would empty every *.log of logs/ each night.
# ---------------------------------------------------------------------------------------
umask 022
FICHIER_JOURNAL="logs/mise_a_jour_$(date +%F_%Hh%M).journal"
exec > >(tee -a "$FICHIER_JOURNAL") 2>&1
echo "== make update — $(date '+%F %T') — journal : $FICHIER_JOURNAL"
trap a_la_sortie EXIT

exec 9>logs/mise_a_jour.lock
if ! flock -n 9; then
    echo "Verrou pris : sauvegarde (pg_dumpall) ou autre make update en cours. Attente, 30 min au plus..."
    if ! flock -w 1800 9; then
        arreter "verrou toujours pris apres 30 min (logs/mise_a_jour.lock). Rien n'a ete modifie."
    fi
fi


# ---------------------------------------------------------------------------------------
# 2. Etat de depart
# / Starting state
# ---------------------------------------------------------------------------------------
echo "== Etat des services"
# En dev, supervisord ne tourne pas (conteneur en `sleep infinity`) : on s'arrete ici.
# / In dev, supervisord is not running: we stop here.
if ! tous_les_services_tournent; then
    arreter "supervisord ne tourne pas, ou un service n'est pas en RUNNING."
fi

# Une modification locale sur le serveur bloquerait le merge, ou serait ecrasee.
# Les fichiers non suivis (database/, backup/, logs/...) ne comptent pas.
# / A local change on the server would block the merge. Untracked files do not count.
if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
    git status --short --untracked-files=no
    arreter "le depot du serveur a des modifications locales."
fi

# Le controle du nouveau code (dans l'image a l'etape 5, dans lespass_django a l'etape 6)
# ne vaut pour les workers de prod que si leur venv est conforme au poetry.lock de HEAD
# (l'etape 3 verifie ensuite que ce poetry.lock est celui de la cible). start.sh le
# realigne a chaque demarrage du conteneur ; ici, on le verifie.
# / The new-code check only holds for the prod workers if their venv matches HEAD's
# poetry.lock.
echo "== Venv de prod"
# Sans le groupe dev, comme start.sh et le dockerfile : la prod ne l'installe pas.
# / Without the dev group, like start.sh and the dockerfile.
sortie_du_dry_run=$(docker exec -w /DjangoFiles "$CONTENEUR" poetry install --without dev --dry-run 2>&1) || true
if ! echo "$sortie_du_dry_run" | grep -qE "Package operations: 0 installs, 0 updates, 0 removals|No dependencies to install or update"; then
    echo "$sortie_du_dry_run" | grep -v "Skipped for the following reason" | head -20
    # Sans recreer le conteneur : installer dans le venv de prod, comme le fait start.sh au
    # demarrage. Les workers en place gardent les modules deja charges.
    # / Without recreating the container: install into the prod venv, like start.sh does.
    echo "" >&2
    echo "POUR PASSER OUTRE, sans coupure : aligner le venv de prod sur poetry.lock, puis relancer." >&2
    echo "  docker exec -w /DjangoFiles $CONTENEUR poetry install --without dev" >&2
    echo "  SANS_GROSSE_MAJ=1 make update" >&2
    echo "  (Si des paquets sont retires ou changent de version majeure : grosse mise a jour.)" >&2
    arreter "le venv du conteneur de prod ne correspond pas a poetry.lock : grosse mise a jour."
fi

# Un lespass_maj qui tourne : une migration est en cours (le script precedent a pu mourir,
# le conteneur continue seul). Un lespass_maj arrete : reste d'un echec, on garde sa fin
# dans le journal puis on le supprime.
# / A running lespass_maj means a migration is in progress. A stopped one is a leftover.
etat_du_conteneur_de_maj=$(docker inspect -f '{{.State.Status}}' "$CONTENEUR_DE_MAJ" 2>/dev/null || true)
if [ "$etat_du_conteneur_de_maj" = "running" ]; then
    arreter "$CONTENEUR_DE_MAJ tourne encore (migration en cours) : suivre docker logs -f $CONTENEUR_DE_MAJ."
fi
if [ -n "$etat_du_conteneur_de_maj" ]; then
    echo "== Reste d'un $CONTENEUR_DE_MAJ precedent ($etat_du_conteneur_de_maj), fin de sa sortie :"
    docker logs --tail 30 "$CONTENEUR_DE_MAJ"
    docker rm "$CONTENEUR_DE_MAJ" >/dev/null
fi


# ---------------------------------------------------------------------------------------
# 3. Recuperation du code, SANS toucher au dossier servi
# / Fetch the code WITHOUT touching the served folder
# ---------------------------------------------------------------------------------------
echo "== git fetch"
# Sous at, aucun agent SSH n'est joignable : un remote en git@github.com: echoue ici avec
# « Permission denied (publickey) ». La prod lit GitHub en HTTPS (git remote set-url).
# / Under at, no SSH agent is reachable: the fetch URL must be HTTPS.
if ! git fetch; then
    arreter "git fetch a echoue (acces au remote : git remote -v ; sous at, un remote SSH sans agent est refuse). Rien n'a ete modifie."
fi
if ! branche_suivie=$(git rev-parse --abbrev-ref --symbolic-full-name '@{u}' 2>/dev/null); then
    arreter "la branche courante ne suit aucune branche distante (git branch -u)."
fi
commit_actuel=$(git rev-parse HEAD)
# CIBLE : commit fige par make update_nuit au moment ou il a ete programme. Sans elle, un
# commit pousse entre la programmation et 02:05 partirait en prod sans que personne l'ait vu.
# Elle doit etre sur la branche suivie.
# / CIBLE: commit pinned by make update_nuit when scheduled; it must be on the tracked branch.
if [ -n "${CIBLE:-}" ]; then
    if ! commit_cible=$(git rev-parse --verify --quiet "${CIBLE}^{commit}"); then
        arreter "CIBLE=$CIBLE n'est pas un commit connu. Rien n'a ete modifie."
    fi
    if ! git merge-base --is-ancestor "$commit_cible" '@{u}'; then
        arreter "CIBLE=${commit_cible:0:12} n'est pas sur $branche_suivie. Rien n'a ete modifie."
    fi
else
    commit_cible=$(git rev-parse '@{u}')
fi
dernier_commit_deploye=$(cat "$MARQUEUR_DEPLOYE" 2>/dev/null || true)

if [ "$commit_actuel" = "$commit_cible" ] && [ "$dernier_commit_deploye" = "$commit_cible" ]; then
    echo "Deja a jour ($branche_suivie, ${commit_cible:0:12}). Rien a faire."
    resultat_de_la_mise_a_jour="rien_a_faire"
    exit 0
fi
echo "Mise a jour vers $branche_suivie : ${commit_actuel:0:12} -> ${commit_cible:0:12}"

# Mise a jour programmee (CIBLE) : l'image latest doit etre la release de CIBLE, quelle que
# soit la voie. Une release faite apres la programmation sans reprogrammer la nuit est
# refusee ici, avant toute modification. Le pull n'a aucun effet sur la prod.
# / Scheduled update: latest must be CIBLE's release, whatever the path. Nothing changed yet.
if [ -n "${CIBLE:-}" ]; then
    echo "== docker pull $IMAGE (controle de la release)"
    # Docker Hub peut ne pas repondre la nuit. L'image a deja ete tiree et verifiee a la
    # programmation : si le pull echoue, le controle tranche sur l'image locale. Une
    # release faite entre-temps reste vue, sauf si son pull echoue aussi. La voie avec
    # image (etape 5) garde un pull strict.
    # / If the pull fails, the check runs on the local image (already pulled when scheduled).
    docker pull "$IMAGE" || echo "docker pull impossible : controle sur l'image deja presente."
    if ! controle_de_l_image=$(bash scripts/verifier_image_de_release.sh "$commit_cible" 2>&1); then
        arreter "$controle_de_l_image Rien n'a ete modifie."
    fi
    echo "$controle_de_l_image"
fi

# Ce qui part en prod, ecrit dans le journal : sans release dans la voie courte, c'est la
# seule trace de ce qui a ete deploye.
# / What goes to production, written to the log.
echo "== Commits a deployer"
git log --oneline --no-decorate "$commit_actuel..$commit_cible"
git diff --stat "$commit_actuel" "$commit_cible"

# Un commit local sur le serveur (HEAD en avance), ou main reecrit (HEAD a cote) : le merge
# --ff-only repondrait « deja a jour » sans rien faire, ou echouerait APRES la migration.
# / HEAD must be an ancestor of the target: otherwise the merge does nothing, or fails
# after the migration.
if ! git merge-base --is-ancestor "$commit_actuel" "$commit_cible"; then
    arreter "HEAD (${commit_actuel:0:12}) n'est pas un ancetre de $branche_suivie (${commit_cible:0:12}) : commit local sur le serveur, ou historique reecrit. Rien n'a ete modifie."
fi

fichiers_a_gerer_qui_changent=$(git diff --name-only "$commit_actuel" "$commit_cible" -- "${FICHIERS_A_GERER_A_LA_MAIN[@]}")
if [ -n "$fichiers_a_gerer_qui_changent" ] && [ "${SANS_GROSSE_MAJ:-0}" = "1" ]; then
    echo "$fichiers_a_gerer_qui_changent"
    echo "SANS_GROSSE_MAJ=1 : ces fichiers changent, mais le conteneur n'est pas recree. Le venv"
    echo "et les confs de prod restent les anciens. Le code sera controle dans $CONTENEUR."
elif [ -n "$fichiers_a_gerer_qui_changent" ]; then
    echo "$fichiers_a_gerer_qui_changent"
    # make update ne sait pas faire ce cas. On affiche la procedure a la main (grosse mise
    # a jour, spec section 3), avec le commit cible deja rempli. Coupure d'environ 1 min.
    # / make update cannot handle this case: print the manual procedure, target filled in.
    migrations_de_la_cible=$(git diff --name-only "$commit_actuel" "$commit_cible" -- '*/migrations/*.py')
    echo "" >&2
    echo "POUR PASSER OUTRE : grosse mise a jour a la main (coupure d'environ 1 min)." >&2
    echo "  0. Sur la machine du mainteneur, la release de ${commit_cible:0:12} doit etre poussee (make release)." >&2
    echo "  1. git merge --ff-only $commit_cible" >&2
    echo "  2. docker pull $IMAGE && bash scripts/verifier_image_de_release.sh $commit_cible" >&2
    if [ -n "$migrations_de_la_cible" ]; then
        echo "  3. Migrations a passer AVANT de recreer le conteneur (dans byobu) :" >&2
        echo "     ${COMPOSE[*]} run --rm --no-deps --name $CONTENEUR_DE_MAJ $CONTENEUR_DE_MAJ bash -c 'cd /DjangoFiles && poetry run python manage.py migrate_schemas --executor=multiprocessing'" >&2
    else
        echo "  3. Aucune migration a passer." >&2
    fi
    echo "  4. ${COMPOSE[*]} up -d --no-deps $CONTENEUR   (et lespass_nginx si nginx_prod/ a change)" >&2
    echo "  5. docker exec lespass_nginx nginx -s reload" >&2
    echo "  6. MIGRER=0 make update   (remplace les workers et pose les deux marqueurs)" >&2
    echo "" >&2
    echo "OU, SANS pull/down/up : SANS_GROSSE_MAJ=1 make update" >&2
    echo "  Sans release, sans docker pull, sans coupure. Controle du code et migration dans" >&2
    echo "  $CONTENEUR, avec le venv de prod ; si l'un echoue, retour a l'ancien commit. Le conteneur" >&2
    echo "  n'est pas recree : le venv, supervisor, nginx et gunicorn_conf.py restent les anciens." >&2
    echo "  Si poetry.lock a change, le prochain make update s'arretera (venv non conforme) :" >&2
    echo "  la grosse mise a jour reste a faire." >&2
    arreter "ces fichiers demandent une grosse mise a jour (TECH_DOC/SESSIONS/DEPLOIEMENT/SPEC.md). Rien n'a ete modifie."
fi

# Confirmation, seulement devant un terminal (sous at, personne ne repond : la cible a ete
# vue et figee a la programmation). 5 min au plus : le verrou est tenu pendant l'attente, et
# la sauvegarde attend avec lui.
# / Confirmation in a terminal only; 5 min at most, since the lock is held meanwhile.
if [ -t 0 ]; then
    reponse_du_mainteneur=""
    read -r -t 300 -p "Deployer ces commits en production ? [o/N] " reponse_du_mainteneur || true
    case "$reponse_du_mainteneur" in
        o|O|oui|OUI) ;;
        *) arreter "mise a jour annulee. Rien n'a ete modifie." ;;
    esac
fi


# ---------------------------------------------------------------------------------------
# 4. Faut-il migrer ? La reponse choisit la voie.
# On compare au dernier commit MIGRE avec succes, pas a HEAD : apres une migration qui a
# echoue, la relance migre encore. Un migrate_schemas sans rien a faire coute ~15 min.
# Angle mort : les migrations d'une app tierce (montee de dependance) ne se voient pas
# ici. Ce cas passe par la grosse mise a jour, puis MIGRER=1 make update.
#
# - Migration a faire : voie avec image (etape 5). La migration tourne dans lespass_maj,
#   depuis l'image de la release, pendant que l'ancien code sert.
# - Pas de migration : voie courte, sans release ni docker pull. Le nouveau code est
#   controle a l'etape 6, dans un processus neuf de lespass_django, juste apres le merge.
#   Les dependances n'ont pas change (etape 3) : le venv de prod suffit au controle.
#   COMPLET=1 force la voie avec image.
# / 4. Migration needed? The answer picks the path: with the image (migration), or the
# short path (no release, no pull; the new code is checked inside lespass_django).
# ---------------------------------------------------------------------------------------
faut_il_migrer="non"
dernier_commit_migre=$(cat "$MARQUEUR_MIGRE" 2>/dev/null || true)
if [ "${MIGRER:-}" = "1" ]; then
    faut_il_migrer="oui"
elif [ "${MIGRER:-}" = "0" ]; then
    faut_il_migrer="non"
elif [ -z "$dernier_commit_migre" ]; then
    echo "Pas de marqueur $MARQUEUR_MIGRE (premier lancement) : on migre."
    faut_il_migrer="oui"
elif ! git cat-file -e "${dernier_commit_migre}^{commit}" 2>/dev/null; then
    # Sans ce controle, le git diff ci-dessous echouerait (dans un elif, set -e ne joue
    # pas), sa sortie vide dirait « pas de migration », et le code partirait sans elles.
    # / An unknown commit would make the diff below fail silently: no migration.
    arreter "$MARQUEUR_MIGRE contient « $dernier_commit_migre », qui n'est pas un commit connu. MIGRER=1 make update pour migrer, ou MIGRER=0 si la base est deja au niveau."
elif [ -n "$(git diff --name-only "$dernier_commit_migre" "$commit_cible" -- '*/migrations/*.py')" ]; then
    git diff --name-only "$dernier_commit_migre" "$commit_cible" -- '*/migrations/*.py'
    faut_il_migrer="oui"
fi
echo "Migration : $faut_il_migrer"

voie="image"
if [ "$faut_il_migrer" = "non" ] && [ "${COMPLET:-0}" != "1" ]; then
    voie="courte"
fi
# SANS_GROSSE_MAJ=1 : ni release ni docker pull, meme avec une migration. Elle tourne
# alors a l'etape 6, dans lespass_django, APRES le merge : pendant la migration, les
# anciens workers servent l'ancien code avec les nouveaux gabarits.
# / SANS_GROSSE_MAJ=1: no release, no pull; the migration runs in lespass_django (step 6).
if [ "${SANS_GROSSE_MAJ:-0}" = "1" ]; then
    voie="courte"
fi
echo "Voie : $voie"

if [ "$faut_il_migrer" = "oui" ]; then
    # La sauvegarde du cron est tenue a l'ecart par le verrou. Reste un pg_dump lance a la
    # main, hors de saveDb.sh. pg_dumpall s'annonce
    # « pg_dumpall », et chacun de ses pg_dump « pg_dump » : d'ou le LIKE.
    # / A running backup: pg_dumpall and its pg_dump children, hence LIKE.
    requete_sauvegarde_en_cours="SELECT count(*) FROM pg_stat_activity WHERE application_name LIKE 'pg_dump%'"
    nombre_de_sauvegardes=$(docker exec -e REQUETE="$requete_sauvegarde_en_cours" "$CONTENEUR_POSTGRES" \
        sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "$REQUETE"')
    if [ "$nombre_de_sauvegardes" != "0" ]; then
        arreter "une sauvegarde (pg_dump) est en cours. Rien n'a ete modifie."
    fi
fi


# ---------------------------------------------------------------------------------------
# Le controle du nouveau code, commun aux deux voies : lespass_maj l'execute (etape 5),
# ou lespass_django dans un processus neuf (etape 6).
#
# Le CONTROLE doit passer avant que les workers soient remplaces : un worker gunicorn qui
# ne demarre pas (code 3 ou 4) fait s'arreter le maitre ET tous les autres workers, donc
# tout le site. Il reprend ce que fait un worker : django.setup(), middlewares
# (TiBillet.wsgi), daphne (TiBillet.asgi), et les deux resolveurs du prechauffage.
# `check` ajoute les system checks (ex. admin.E039).
#
# La MIGRATION (voie avec image seulement) :
# - nice / ionice : priorite CPU et disque minimale pour les process Python. Le travail
#   fait par PostgreSQL n'est pas concerne.
# - PGOPTIONS lock_timeout : un ALTER TABLE qui attend un verrou bloque toutes les
#   requetes du site sur cette table. Au bout de 5 s, il abandonne : la migration EN COURS
#   de ce schema est annulee (les precedentes restent appliquees), les autres schemas
#   continuent, et la commande finit en erreur. Relancer make update reprend la ou on en est.
# - executor multiprocessing : quelques minutes au lieu de plusieurs heures pour 500 lieux.
#   Si une migration ajoute une cle etrangere vers une table publique : EXECUTEUR=standard
#   (interblocage vu deux fois dans ce cas).
# / The new-code check, shared by both paths; then the migration (image path only).
# ---------------------------------------------------------------------------------------
read -r -d '' COMMANDES_DU_CONTENEUR_DE_MAJ <<'FIN_DES_COMMANDES' || true
set -euo pipefail
cd /DjangoFiles
echo "== Controle du code cible"
poetry run python manage.py check
poetry run python -c "
import TiBillet.wsgi, TiBillet.asgi
from django.conf import settings
from django.urls import get_resolver
get_resolver(settings.ROOT_URLCONF)._populate()
get_resolver(settings.PUBLIC_SCHEMA_URLCONF)._populate()
print('Code cible : wsgi, asgi et URLconf OK')
"
if [ "$FAUT_IL_MIGRER" = "oui" ]; then
    echo "== migrate_schemas --executor=$EXECUTEUR (l'ancien code continue de servir)"
    nice -n 19 ionice -c3 poetry run python manage.py migrate_schemas --executor="$EXECUTEUR"
fi
FIN_DES_COMMANDES

# Un pseudo-terminal, seulement si on en a un (byobu) : sans lui, Django retire les
# couleurs ET le prefixe de django-tenants « [12/500 (2%) multiprocessing:<lieu>] »
# (OutputWrapper.style_func, isatty()).
# Sous `at` (make update_nuit), --tty ferait echouer le run : « cannot attach stdin to a
# TTY-enabled container because stdin is not a terminal ». Le journal garde alors les codes
# de couleur : le lire avec less -R.
# / A pseudo-TTY only when we have one: without it Django drops colours and the
# django-tenants prefix. Under `at`, --tty would make the run fail.
option_terminal=()
if [ -t 0 ]; then
    option_terminal=(--tty)
fi


# ---------------------------------------------------------------------------------------
# 5. Voie avec image : l'image de la release, puis le conteneur jetable lespass_maj.
#
# Le pull n'a aucun effet sur la prod ; il peut prendre plusieurs minutes si la couche du
# venv a change. Le label pose par make release dit de quel commit vient l'image.
#
# lespass_maj tourne depuis l'image du commit cible, sans volume : son code et ses
# dependances sont ceux de la nouvelle version, et le dossier servi par lespass_django n'a
# pas bouge. Il controle le code, puis migre.
#
# Lance DETACHE (-d) : un `docker compose run` attache relaie tous les signaux au
# conteneur, un Ctrl-C ou une coupure SSH interromprait la migration au milieu d'un
# schema. Detache, il finit seul si le script meurt (l'etape 2 le retrouve a la relance).
# Sans --rm : sa sortie reste lisible jusqu'au `docker rm`.
# --name est OBLIGATOIRE : `docker compose run` ignore le container_name du compose et
# invente un nom aleatoire. Le nom fixe sert a le suivre, a le retrouver a la relance, et
# empeche d'en lancer deux (« name already in use »).
# PYTHONUNBUFFERED : sans terminal, Python garde sa sortie en memoire par paquets ; la
# migration paraitrait muette pendant 15 min.
# / 5. Image path: pull the release image, then the throwaway lespass_maj container checks
# the new code and migrates. Detached, so a Ctrl-C or a lost SSH session cannot interrupt it.
# ---------------------------------------------------------------------------------------
if [ "$voie" = "image" ]; then
    echo "== docker pull $IMAGE"
    docker pull "$IMAGE"
    if ! controle_de_l_image=$(bash scripts/verifier_image_de_release.sh "$commit_cible" 2>&1); then
        echo "" >&2
        echo "POUR PASSER OUTRE, sans release ni docker pull (migration dans $CONTENEUR) :" >&2
        echo "  SANS_GROSSE_MAJ=1 make update" >&2
        arreter "$controle_de_l_image Lancer make release sur la machine du mainteneur."
    fi
    echo "$controle_de_l_image"

    echo "== Conteneur $CONTENEUR_DE_MAJ"
    "${COMPOSE[@]}" run -d "${option_terminal[@]}" --no-deps --name "$CONTENEUR_DE_MAJ" \
        -e PYTHONUNBUFFERED=1 \
        -e FAUT_IL_MIGRER="$faut_il_migrer" \
        -e EXECUTEUR="${EXECUTEUR:-multiprocessing}" \
        -e PGOPTIONS="-c lock_timeout=5s" \
        "$CONTENEUR_DE_MAJ" bash -c "$COMMANDES_DU_CONTENEUR_DE_MAJ" >/dev/null

    # `docker logs -f` rend la main quand le conteneur s'arrete.
    # / `docker logs -f` returns when the container stops.
    docker logs -f "$CONTENEUR_DE_MAJ"
    code_de_sortie_du_conteneur_de_maj=$(docker wait "$CONTENEUR_DE_MAJ")
    docker rm "$CONTENEUR_DE_MAJ" >/dev/null

    if [ "$code_de_sortie_du_conteneur_de_maj" != "0" ]; then
        echo "" >&2
        echo "Lignes utiles du journal :" >&2
        grep -inE "lock timeout|deadlock" "$FICHIER_JOURNAL" | tail -20 >&2 || true
        arreter "$CONTENEUR_DE_MAJ a echoue (code $code_de_sortie_du_conteneur_de_maj). Le code servi n'a pas change. Corriger, puis relancer make update."
    fi
    # MIGRER=0 veut dire « la base est deja au niveau de la cible » (migration faite a la
    # main, ou rien a migrer) : le marqueur est pose aussi, sinon la prochaine mise a jour
    # croirait a un premier lancement et migrerait pour rien.
    # / MIGRER=0 means the database is already at the target level: set the marker too.
    if [ "$faut_il_migrer" = "oui" ] || [ "${MIGRER:-}" = "0" ]; then
        echo "$commit_cible" > "$MARQUEUR_MIGRE"
    fi
fi


# ---------------------------------------------------------------------------------------
# 6. Le code arrive dans le dossier servi
# A partir d'ici, les anciens workers lisent les NOUVEAUX gabarits (pas de cached.Loader) :
# les etapes 6 et 7 s'enchainent sans attendre.
#
# Voie courte : le controle tourne ici, dans un processus Python neuf de lespass_django.
# Il lit le nouveau code sur le disque avec le venv de prod, comme le fera un nouveau
# worker. Les workers en place ne sont pas touches : ils ont l'ancien code en memoire.
# S'il echoue, `git reset --keep` remet le dossier a l'ancien commit (l'arbre etait propre,
# etape 2) et le script s'arrete : aucun worker n'a ete remplace.
# / From here on, old workers read the NEW templates: steps 6 and 7 run back to back.
# Short path: the check runs here, in a fresh lespass_django process; on failure the
# folder goes back to the old commit and no worker has been touched.
# ---------------------------------------------------------------------------------------
echo "== git merge --ff-only"
git merge --ff-only "$commit_cible"

# Migration dans lespass_django : seulement avec SANS_GROSSE_MAJ=1 (sinon une migration
# prend toujours la voie avec image). Memes protections que dans lespass_maj (nice,
# lock_timeout, executeur). Un Ctrl-C interrompt la migration : lancer dans byobu.
# / Migration inside lespass_django: only with SANS_GROSSE_MAJ=1.
if [ "$voie" = "courte" ]; then
    echo "== Controle dans $CONTENEUR (processus neuf), migration : $faut_il_migrer"
    if ! docker exec "${option_terminal[@]}" -w /DjangoFiles \
        -e FAUT_IL_MIGRER="$faut_il_migrer" \
        -e EXECUTEUR="${EXECUTEUR:-multiprocessing}" \
        -e PGOPTIONS="-c lock_timeout=5s" \
        "$CONTENEUR" bash -c "$COMMANDES_DU_CONTENEUR_DE_MAJ"; then
        if ! git reset --keep "$commit_actuel"; then
            arreter "le controle ou la migration a echoue, ET le retour a ${commit_actuel:0:12} aussi : git reset --keep $commit_actuel a la main. Aucun worker n'a ete remplace."
        fi
        arreter "le controle ou la migration a echoue. Le dossier servi est revenu a ${commit_actuel:0:12}, aucun worker n'a ete remplace (une migration deja passee reste passee). Corriger, puis relancer make update."
    fi
    # Meme regle que dans la voie avec image : migration faite, ou MIGRER=0, pose le marqueur.
    # / Same rule as the image path: a done migration, or MIGRER=0, sets the marker.
    if [ "$faut_il_migrer" = "oui" ] || [ "${MIGRER:-}" = "0" ]; then
        echo "$commit_cible" > "$MARQUEUR_MIGRE"
    fi
fi

# Le retour arriere de la voie courte ne couvre que le controle : ici, le code est en
# place et les anciens workers servent encore. Corriger puis relancer reprend a cette etape.
# / The short-path rollback only covers the check: here the code is in place.
echo "== collectstatic"
if ! docker exec -w /DjangoFiles "$CONTENEUR" poetry run python manage.py collectstatic --no-input; then
    arreter "collectstatic a echoue. Le dossier servi est deja a ${commit_cible:0:12}, les anciens workers servent toujours (gabarits neufs, ancien code). Corriger, puis relancer make update."
fi


# ---------------------------------------------------------------------------------------
# 7. Gunicorn : remplacement des workers un par un
# Sans --preload, chaque nouveau worker charge le code depuis le disque : le nouveau.
# TTIN ajoute un worker. TTOU en retire un : toujours le PLUS VIEUX, en douceur (il finit
# sa requete en cours). On ne retire un ancien qu'une fois le nouveau pret : sa ligne
# « warmup worker <pid> : » est ecrite par gunicorn_conf.py juste avant qu'il accepte des
# requetes. HUP ne convient pas : il arrete les anciens AVANT que les nouveaux soient prets.
# On boucle sur les PID des anciens, pas sur un nombre de tours : un worker relance par
# timeout pendant la boucle fausserait le compte et laisserait un ancien en vie.
# / Replace gunicorn workers one by one: TTIN, wait for warmup, TTOU (kills the oldest).
# ---------------------------------------------------------------------------------------
echo "== Gunicorn : remplacement des workers un par un"
pid_du_maitre=$(supervisorctl pid gunicorn)
pid_des_anciens_workers=$(docker exec "$CONTENEUR" pgrep -P "$pid_du_maitre" || true)
nombre_d_anciens_workers=$(echo "$pid_des_anciens_workers" | wc -w)
echo "Maitre $pid_du_maitre, $nombre_d_anciens_workers workers a remplacer"
# Sans ce garde-fou, la boucle serait sautee et les anciens workers serviraient l'ancien
# code, avec un « Mise a jour terminee » a la fin.
# / Without this guard, the loop would be skipped and old workers would keep serving.
if [ "$nombre_d_anciens_workers" -eq 0 ]; then
    arreter "aucun worker gunicorn trouve sous le PID $pid_du_maitre."
fi

# Un worker en trop (entre un TTIN et son TTOU) est rendu par a_la_sortie, en tete de script.
# / An extra worker is given back by a_la_sortie, at the top of the script.

compter_les_anciens_encore_vivants() {
    local workers_actuels
    local nombre_vivants=0
    workers_actuels=$(docker exec "$CONTENEUR" pgrep -P "$pid_du_maitre" || true)
    for pid_ancien in $pid_des_anciens_workers; do
        if echo "$workers_actuels" | grep -qx "$pid_ancien"; then
            nombre_vivants=$((nombre_vivants + 1))
        fi
    done
    echo "$nombre_vivants"
}

nombre_de_tours=0
anciens_encore_vivants=$(compter_les_anciens_encore_vivants)
while [ "$anciens_encore_vivants" -gt 0 ]; do
    nombre_de_tours=$((nombre_de_tours + 1))
    if [ "$nombre_de_tours" -gt $((2 * nombre_d_anciens_workers)) ]; then
        arreter "trop de tours ($nombre_de_tours) : $anciens_encore_vivants ancien(s) worker(s) encore en vie."
    fi
    if [ "$(supervisorctl pid gunicorn)" != "$pid_du_maitre" ]; then
        arreter "gunicorn a redemarre pendant la mise a jour : regarder $FICHIER_LOG_GUNICORN."
    fi

    # a. Ajouter un worker, et attendre qu'il soit pret (90 s au plus).
    # / a. Add a worker and wait until it is ready.
    taille_du_log_avant=$(stat -c %s "$FICHIER_LOG_GUNICORN")
    supervisorctl signal TTIN gunicorn >/dev/null
    un_ttin_attend_son_ttou="oui"

    nouveau_worker_pret="non"
    for seconde in $(seq 1 90); do
        lignes_ecrites_depuis=$(tail -c +"$((taille_du_log_avant + 1))" "$FICHIER_LOG_GUNICORN")
        # La ligne d'echec du prechauffage commence aussi par « warmup worker » : on la
        # teste en premier. Un worker qui l'ecrit tourne, mais ses requetes vont echouer.
        # / The warmup failure line also starts with "warmup worker": test it first.
        if echo "$lignes_ecrites_depuis" | grep -qE "warmup worker [0-9]+ echoue|Worker failed to boot|App failed to load|Shutting down: Master"; then
            echo "$lignes_ecrites_depuis" | tail -20
            # Pas de TTOU de rattrapage ici : il retirerait le PLUS VIEUX worker, donc un
            # ancien qui marche, et garderait le nouveau qui echoue.
            # / No catch-up TTOU: it would remove a healthy old worker, not the broken one.
            un_ttin_attend_son_ttou="non"
            arreter "le nouveau worker gunicorn ne demarre pas correctement. Les anciens workers servent toujours, avec un worker neuf en trop (supervisorctl signal TTOU gunicorn le rendra, une fois make update reussi). Ancien commit : $commit_actuel (spec, « Revenir en arriere »)."
        fi
        if echo "$lignes_ecrites_depuis" | grep -qE "warmup worker [0-9]+ : "; then
            nouveau_worker_pret="oui"
            break
        fi
        sleep 1
    done
    if [ "$nouveau_worker_pret" != "oui" ]; then
        un_ttin_attend_son_ttou="non"
        arreter "pas de ligne « warmup worker » en 90 s dans $FICHIER_LOG_GUNICORN (--log-level doit rester info). Gunicorn garde un worker de plus que prevu (pas de TTOU : il retirerait un ancien worker sain). Une fois la cause corrigee et make update reussi : supervisorctl signal TTOU gunicorn."
    fi

    # b. Retirer le plus vieux worker, et attendre qu'il soit parti (40 s au plus : il finit
    # sa requete en cours ; au-dela de 30 s, gunicorn l'abat de lui-meme).
    # / b. Remove the oldest worker and wait until it is gone.
    supervisorctl signal TTOU gunicorn >/dev/null
    un_ttin_attend_son_ttou="non"
    for seconde in $(seq 1 40); do
        if [ "$(compter_les_anciens_encore_vivants)" -lt "$anciens_encore_vivants" ]; then
            break
        fi
        sleep 1
    done
    anciens_encore_vivants=$(compter_les_anciens_encore_vivants)
    echo "Tour $nombre_de_tours : encore $anciens_encore_vivants ancien(s) worker(s)"
done


# ---------------------------------------------------------------------------------------
# 8. Test : le site repond. Plusieurs appels : chacun tombe sur un worker au hasard.
# X-Forwarded-Proto : nginx le pose en vrai ; sans lui, Django se croit en HTTP.
# 200 ou 301/302 : sur $DOMAIN (le tenant public), CanonicalDomainRedirectMiddleware
# redirige vers le domaine principal du tenant quand ce n'est pas $DOMAIN. Une
# redirection prouve aussi que le worker a demarre et repond (Django, tenant, middlewares).
# Un worker en panne donne 500, 502 ou 000 (pas de reponse).
# / Smoke test: 200 or a canonical-domain redirect; a broken worker gives 5xx or 000.
# ---------------------------------------------------------------------------------------
echo "== Test de /robots.txt"
for essai in 1 2 3 4 5; do
    reponse=$(docker exec "$CONTENEUR" bash -c \
        'curl -s -o /dev/null -w "%{http_code} %{redirect_url}" -H "Host: $DOMAIN" -H "X-Forwarded-Proto: https" http://127.0.0.1:8002/robots.txt') || true
    code_http=${reponse%% *}
    case "$code_http" in
        200|301|302) ;;
        *) arreter "/robots.txt repond $code_http. Les workers servent le nouveau code : regarder $FICHIER_LOG_GUNICORN." ;;
    esac
done
echo "/robots.txt : $reponse"


# ---------------------------------------------------------------------------------------
# 9. daphne et celery, controle final, menage
# Celery recoit TERM : il finit ses taches en cours avant de s'arreter.
# Supervisor annonce RUNNING au bout d'une seconde (startsecs) alors que Django met
# plusieurs secondes a demarrer : on attend avant le controle final.
# / daphne and celery, then a final check after Django had time to boot.
# ---------------------------------------------------------------------------------------
echo "== Redemarrage de daphne"
supervisorctl restart daphne
# Les taches Celery beat partent toutes a :00 (clotures comptables chaque heure, et
# d'autres a 03:00, 05:00, 08:00, toutes les 4 h) : un restart a ce moment couperait une
# tache en cours au bout de stopwaitsecs (10 s). On attend :05.
# « 10# » force la base 10 : sans lui, bash lit « 08 » et « 09 » comme de l'octal invalide.
# / Celery beat tasks all start at :00: wait until :05 before restarting celery.
minute_actuelle=$((10#$(date +%M)))
if [ "$minute_actuelle" -ge 58 ] || [ "$minute_actuelle" -le 4 ]; then
    echo "Il est $(date +%H:%M) : taches Celery beat de :00. Attente de :05 avant de redemarrer celery..."
    while [ "$minute_actuelle" -ge 58 ] || [ "$minute_actuelle" -le 4 ]; do
        sleep 20
        minute_actuelle=$((10#$(date +%M)))
    done
fi
echo "== Redemarrage de celery"
supervisorctl restart celery

sleep 15
echo "== Etat final des services"
if ! tous_les_services_tournent; then
    arreter "un service n'est pas en RUNNING apres la mise a jour."
fi

echo "$commit_cible" > "$MARQUEUR_DEPLOYE"
# La prod est a jour a partir d'ici : un echec du menage qui suit ne doit pas faire dire
# « ECHOUEE » au mail de fin.
# / The prod is up to date from here: a failed cleanup must not turn the mail into a failure.
resultat_de_la_mise_a_jour="reussie"

# Le pull a detague l'ancienne latest. `image prune` retire les images sans tag que plus
# aucun conteneur n'utilise : celle du conteneur de prod reste, tant qu'il n'est pas recree.
# Le filtre limite le menage aux images de release (label pose par make release) :
# les autres piles de l'hote ne sont pas touchees.
# / Prune untagged release images only; the prod container's image stays.
echo "== Menage des anciennes images de release"
docker image prune -f --filter "label=org.opencontainers.image.revision" \
    || echo "Menage des images impossible (sans effet sur la prod)."

echo "Mise a jour terminee : ${commit_cible:0:12}."
