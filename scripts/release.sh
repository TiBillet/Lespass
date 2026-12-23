#!/bin/bash
# Release : construit l'image Docker d'origin/main et la pousse sur Docker Hub.
# / Release: builds the Docker image of origin/main and pushes it to Docker Hub.
#
# LOCALISATION : scripts/release.sh — appele par le Makefile (make release), lance par le
# mainteneur, sur SA machine (connecte a Docker Hub : docker login).
# Spec : TECH_DOC/SESSIONS/DEPLOIEMENT/SPEC.md (geste 1).
#
# FLUX :
# 1. git fetch de main. L'image est TOUJOURS celle d'origin/main, quelle que soit la
#    branche ou l'on se trouve et l'etat du dossier local : c'est exactement le commit
#    que la prod tirera (make update suit origin/main).
# 2. VERSION est lu dans origin/main (fichier VERSION du commit, pas celui du dossier).
# 3. Extrait le commit (git archive) dans un dossier temporaire et construit l'image
#    depuis ce dossier. Deux barrieres contre les fuites dans l'image PUBLIQUE :
#    seuls les fichiers suivis par git, puis le .dockerignore.
# 4. Pousse les tags latest et $VERSION.
# 5. Publie la release GitHub v$VERSION sur ce commit (gh cree le tag sur GitHub, pas de
#    git tag local). Notes = les CHANGELOG/20*.md AJOUTES depuis la release v* precedente :
#    d'abord ceux qui portent « **Migration :** Oui », puis tous les titres, lies au fichier,
#    avec le lien « Documentation » et la premiere capture de chacun.
#    Premiere release (aucun tag v* avant ce commit) : DEPUIS=<sha ou tag> obligatoire.
#    DEPUIS remplace aussi le point de depart quand un tag v* existe.
# 6. Annonce la release sur Discord : une phrase d'accueil, puis un cadre par changement
#    (titre, resume « Quoi », lien vers la doc, capture). Notes et message sont fabriques
#    par scripts/notes_de_release.py.
#    Le webhook Discord est lu dans DISCORD_WEBHOOK_RELEASE (environnement, sinon ligne du
#    .env a la racine). C'est l'URL d'un webhook Discord NORMAL, sans « /github » a la fin :
#    le suffixe « /github » impose le format GitHub, sans texte ni image.
#
# 7. Propose la mise en prod : « Programmer la mise en prod cette nuit (02:05) ? [ok/N] ».
#    Sur « ok », ssh vers PROD_SSH : une mise a jour deja programmee (tache at) est
#    annulee, puis `make update_nuit` la reprogramme. PROD_SSH (environnement, sinon .env)
#    a la forme ssh://utilisateur@serveur:port/dossier (port facultatif, 22 par defaut), ou
#    alias:/dossier (alias de ~/.ssh/config). PROD_SSH vide : pas d'invite.
#
# make check-release (option --verification) : fait les etapes 1, 2 et les controles, puis
# AFFICHE les notes GitHub et le message Discord, et s'arrete. Rien n'est construit, pousse,
# publie ni envoye. Les controles qui bloquent une release deviennent des avertissements.
# / make check-release: shows the GitHub notes and the Discord message, then stops.
#
# Chaque release doit avoir son numero : le script refuse un $VERSION deja publie (le tag
# de version sert a revenir en arriere, il ne doit jamais etre ecrase).
# REFAIRE_LA_BASE=1 make release : retelecharge python:3.11 et reconstruit tout
# (systeme a jour, venv repousse). A faire lors d'une grosse mise a jour, pas a chaque
# release : sinon chaque release repousse et fait retelecharger tout le venv.
#
# L'image porte le label org.opencontainers.image.revision = SHA du commit.
# make update (scripts/mise_a_jour_prod.sh) le lit pour verifier que latest est bien
# l'image du commit qu'il deploie.
# / The image is always origin/main's; it carries the commit SHA as a label, which
# make update checks.

set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

readonly IMAGE="tibillet/lespass"
readonly BRANCHE_DE_PROD="main"
readonly REFERENCE="origin/$BRANCHE_DE_PROD"
readonly DEPOT_GITHUB="TiBillet/Lespass"

# --verification (make check-release) : on montre, on ne publie rien.
# / --verification (make check-release): show, publish nothing.
MODE_VERIFICATION=0
if [[ "${1:-}" = "--verification" ]]; then
  MODE_VERIFICATION=1
fi

# Un controle rate arrete la release. En verification, il est seulement signale : on veut
# voir le message meme si, par exemple, VERSION n'a pas encore ete incremente.
# / A failed check stops the release. In verification mode it is only reported.
arreter_ou_signaler() {
  if [[ "$MODE_VERIFICATION" = "1" ]]; then
    echo "Attention : $*"
  else
    echo "$*" >&2
    exit 1
  fi
}

# 1. Le commit a construire : le bout d'origin/main, fraichement recupere.
# / 1. The commit to build: the tip of origin/main, freshly fetched.
# --tags : les tags v* poses par les releases precedentes (crees sur GitHub, pas en local).
# / --tags: the v* tags set by previous releases (created on GitHub, not locally).
git fetch --tags origin "$BRANCHE_DE_PROD"
commit_de_la_release=$(git rev-parse "$REFERENCE")

# Seulement une information : la branche courante et le dossier local ne comptent pas.
# / Information only: the current branch and the local folder do not matter.
if [[ "$(git rev-parse HEAD)" != "$commit_de_la_release" ]]; then
  echo "Info : HEAD ($(git rev-parse --abbrev-ref HEAD), $(git rev-parse --short HEAD)) n'est pas $REFERENCE."
  echo "       L'image est construite depuis $REFERENCE, pas depuis le dossier local."
fi

# 2. VERSION tel qu'il est dans le commit construit.
# / 2. VERSION as it is in the built commit.
VERSION=$(git show "$commit_de_la_release:VERSION" | sed -n "s/^VERSION=['\"]\{0,1\}\([^'\" ]*\)['\"]\{0,1\} *$/\1/p")
if [[ -z "$VERSION" ]]; then
  echo "Pas de ligne VERSION=... dans le fichier VERSION de $REFERENCE." >&2
  exit 1
fi
echo "Release $VERSION — $REFERENCE ${commit_de_la_release:0:12}"

# Un tag de version deja publie ne s'ecrase pas : incrementer VERSION sur main.
# / A published version tag is never overwritten: bump VERSION on main.
if docker manifest inspect "$IMAGE:$VERSION" >/dev/null 2>&1; then
  arreter_ou_signaler "$IMAGE:$VERSION existe deja sur Docker Hub : incrementer VERSION sur $BRANCHE_DE_PROD, pousser, relancer."
fi

# La release GitHub non plus ne s'ecrase pas. Controle AVANT le build, gh compris.
# / The GitHub release is never overwritten either. Checked BEFORE the build, gh included.
if ! gh auth status >/dev/null 2>&1; then
  echo "gh n'est pas connecte a GitHub : gh auth login, puis relancer." >&2
  exit 1
fi
readonly TAG_DE_RELEASE="v$VERSION"
if gh release view "$TAG_DE_RELEASE" -R "$DEPOT_GITHUB" >/dev/null 2>&1; then
  arreter_ou_signaler "La release GitHub $TAG_DE_RELEASE existe deja : incrementer VERSION sur $BRANCHE_DE_PROD, pousser, relancer."
fi

# Le webhook Discord, controle AVANT le build : l'annonce est la derniere etape, il ne
# faut pas decouvrir a la fin qu'elle ne peut pas partir. L'URL n'est jamais affichee.
# / The Discord webhook, checked BEFORE the build. The URL is never printed.
webhook_discord="${DISCORD_WEBHOOK_RELEASE:-}"
if [[ -z "$webhook_discord" && -f .env ]]; then
  webhook_discord=$(sed -n "s/^DISCORD_WEBHOOK_RELEASE=['\"]\{0,1\}\([^'\" ]*\)['\"]\{0,1\} *$/\1/p" .env | tail -n 1)
fi
if [[ -z "$webhook_discord" ]]; then
  arreter_ou_signaler "DISCORD_WEBHOOK_RELEASE est vide (ni dans l'environnement, ni dans .env) : l'annonce Discord ne pourrait pas partir."
elif [[ "$webhook_discord" != https://discord.com/api/webhooks/* ]]; then
  arreter_ou_signaler "DISCORD_WEBHOOK_RELEASE ne commence pas par https://discord.com/api/webhooks/ ."
elif [[ "$webhook_discord" = */github || "$webhook_discord" = */slack ]]; then
  arreter_ou_signaler "DISCORD_WEBHOOK_RELEASE finit par /github ou /slack : retirer ce suffixe (il impose un format sans texte ni image)."
fi

# Le serveur de prod, pour l'invite de fin (etape 7). Facultatif : vide, pas d'invite.
# Deux formes : ssh://utilisateur@serveur:port/dossier, ou alias:/dossier (alias ssh).
# / The prod server for the final prompt (step 7). Optional.
prod_ssh="${PROD_SSH:-}"
if [[ -z "$prod_ssh" && -f .env ]]; then
  prod_ssh=$(sed -n "s/^PROD_SSH=['\"]\{0,1\}\([^'\" ]*\)['\"]\{0,1\} *$/\1/p" .env | tail -n 1)
fi
machine_de_prod=""
# Vide : pas d'option -p, ssh prend le port de ~/.ssh/config (alias) ou 22.
# / Empty: no -p option, ssh uses ~/.ssh/config (alias) or 22.
port_de_prod=""
dossier_de_prod=""
if [[ "$prod_ssh" == ssh://* ]]; then
  adresse_de_prod="${prod_ssh#ssh://}"
  if [[ "$adresse_de_prod" == */* ]]; then
    destination_de_prod="${adresse_de_prod%%/*}"
    dossier_de_prod="/${adresse_de_prod#*/}"
    machine_de_prod="$destination_de_prod"
    if [[ "$destination_de_prod" == *:* ]]; then
      machine_de_prod="${destination_de_prod%:*}"
      port_de_prod="${destination_de_prod##*:}"
    fi
  fi
elif [[ "$prod_ssh" == *:/* ]]; then
  machine_de_prod="${prod_ssh%%:*}"
  dossier_de_prod="${prod_ssh#*:}"
fi
options_du_port_ssh=()
port_affiche="celui de la config ssh"
if [[ -n "$port_de_prod" ]]; then
  options_du_port_ssh=(-p "$port_de_prod")
  port_affiche="$port_de_prod"
fi
if [[ -n "$prod_ssh" ]]; then
  if [[ -z "$machine_de_prod" || "$dossier_de_prod" = "/" || ! "$port_de_prod" =~ ^[0-9]*$ ]]; then
    arreter_ou_signaler "PROD_SSH mal forme. Attendu : ssh://utilisateur@serveur:port/dossier (ou alias:/dossier)."
    machine_de_prod=""
  fi
fi

# Le script lance SUR le serveur de prod, par ssh (bash -s). Le serveur execute SON
# Makefile, celui d'avant la mise a jour : l'annulation d'une mise a jour deja programmee
# est donc ici, pas dans une option de update_nuit qu'il ne connaitrait pas encore.
# Les taches de mise a jour se reconnaissent comme dans update_nuit : at -c, ligne
# « ... COMPLET=... make update ».
# $1 : le dossier Lespass. $2 : « controle » (lecture seule) ou « programmer ».
# / The script run ON the prod server over ssh. $2: "controle" (read-only) or "programmer".
read -r -d '' SCRIPT_DE_LA_PROD <<'FIN_DU_SCRIPT' || true
cd "$1" || exit 1
test -f Makefile || { echo "Pas de Makefile dans $1." >&2; exit 1; }
grep -q '^update_nuit:' Makefile || { echo "Le Makefile de $1 n'a pas de cible update_nuit." >&2; exit 1; }
command -v at >/dev/null || { echo "at n'est pas installe sur le serveur (apt install at)." >&2; exit 1; }
echo "Serveur $(hostname) : $1, branche $(git rev-parse --abbrev-ref HEAD) a $(git rev-parse --short HEAD)."
# Le .env du serveur est lu par docker compose avec SON lecteur, qui refuse une apostrophe
# en trop ou un nom de variable invalide. « config --quiet » le lit pareil, sans rien
# demarrer : un .env casse arrete ici, et pas a 02:05 au milieu de make update.
# Controle fait AVANT d'annuler une tache : un .env casse ne supprime rien.
# / Parse the server .env with docker compose's own reader, before cancelling any task.
env_illisible=0
if docker compose -f docker-compose.prod.yml config --quiet; then
  echo "Le .env du serveur se lit sans erreur."
else
  env_illisible=1
  echo "Le .env du serveur est ILLISIBLE (erreur ci-dessus) : la mise a jour de 02:05 echouerait." >&2
  if [ "$2" = "programmer" ]; then
    echo "Rien n'est programme ni annule. Corriger le .env, puis : make update_nuit" >&2
    exit 1
  fi
fi
aucune_tache=1
for numero_de_tache in $(atq | awk '{print $1}'); do
  if at -c "$numero_de_tache" | grep -q 'COMPLET=.* make update$'; then
    aucune_tache=0
    description_de_la_tache=$(atq | awk -v n="$numero_de_tache" '$1 == n')
    if [ "$2" = "programmer" ]; then
      echo "Annulee et remplacee : $description_de_la_tache"
      atrm "$numero_de_tache"
    else
      echo "Mise a jour deja programmee : $description_de_la_tache"
    fi
  fi
done
if [ "$aucune_tache" = 1 ]; then
  echo "Aucune mise a jour deja programmee."
fi
if [ "$2" = "programmer" ]; then
  make update_nuit
fi
# En controle, un .env illisible fait echouer le controle : check-release l'affiche.
# / In check mode, an unreadable .env fails the check: check-release reports it.
if [ "$env_illisible" = 1 ]; then
  exit 1
fi
FIN_DU_SCRIPT

lancer_sur_la_prod() {
  # $1 : « controle » ou « programmer ». / $1: "controle" or "programmer".
  ssh "${options_du_port_ssh[@]}" -o ConnectTimeout=10 "$machine_de_prod" \
    bash -s -- "$dossier_de_prod" "$1" <<< "$SCRIPT_DE_LA_PROD"
}

# Point de depart des notes : DEPUIS s'il est donne, sinon le dernier tag v* contenu dans ce
# commit. Aucun des deux (premiere release) : arret, pour ne pas lister 500 changelogs.
# / Notes start point: DEPUIS if given, else the latest v* tag contained in this commit.
point_de_depart="${DEPUIS:-}"
if [[ -z "$point_de_depart" ]]; then
  point_de_depart=$(git tag --list 'v[0-9]*' --merged "$commit_de_la_release" --sort=-v:refname | head -n 1)
fi
if [[ -z "$point_de_depart" ]]; then
  echo "Aucune release v* avant ce commit : donner le point de depart des notes." >&2
  echo "  make release DEPUIS=<sha ou tag du commit de la release precedente>" >&2
  exit 1
fi
if ! git rev-parse --verify --quiet "$point_de_depart^{commit}" >/dev/null; then
  echo "DEPUIS=$point_de_depart n'est pas un commit connu." >&2
  exit 1
fi

# Notes de release et message Discord, ecrits AVANT le build : une erreur ici ne laisse pas
# d'image orpheline. Le message Discord est garde hors du dossier temporaire : s'il ne part
# pas, on peut le renvoyer a la main.
# / Release notes and Discord message, written BEFORE the build. The Discord message is kept
# outside the temp folder so it can be resent by hand.
fichier_des_notes=$(mktemp)
dossier_de_construction=$(mktemp -d)
trap 'rm -rf "$dossier_de_construction" "$fichier_des_notes"' EXIT
fichier_du_message_discord="${TMPDIR:-/tmp}/lespass-release-$TAG_DE_RELEASE-discord.json"

# En verification, le script affiche aussi les notes et le message Discord, en couleurs,
# avec les captures dessinees dans le terminal.
# / In verification mode, the script also prints the notes and the Discord message.
options_de_l_apercu=()
if [[ "$MODE_VERIFICATION" = "1" ]]; then
  options_de_l_apercu=(--apercu)
fi

python3 scripts/notes_de_release.py \
  --commit "$commit_de_la_release" \
  --depuis "$point_de_depart" \
  --version "$VERSION" \
  --depot "$DEPOT_GITHUB" \
  --image-docker "$IMAGE" \
  --notes "$fichier_des_notes" \
  --discord "$fichier_du_message_discord" \
  "${options_de_l_apercu[@]}"

if [[ "$MODE_VERIFICATION" = "1" ]]; then
  rm -f "$fichier_du_message_discord"
  echo "===== Mise en prod (etape 7) ====="
  if [[ -z "$machine_de_prod" ]]; then
    echo "PROD_SSH vide ou mal forme : make release ne proposera pas de mise en prod."
  else
    echo "Serveur : $machine_de_prod, port $port_affiche, dossier $dossier_de_prod"
    echo "Controle en lecture seule (rien n'est programme) :"
    if ! lancer_sur_la_prod controle; then
      echo "Attention : le controle du serveur de prod a echoue (voir ci-dessus)."
    fi
  fi
  echo ""
  echo "Verification seulement : rien n'a ete construit, pousse, publie, envoye ni programme."
  exit 0
fi

options_de_construction=()
if [[ "${REFAIRE_LA_BASE:-0}" = "1" ]]; then
  options_de_construction=(--pull --no-cache)
fi

# 3. Construction depuis le commit extrait, et non depuis un `git archive | docker build -` :
# le .dockerignore n'est garanti que pour un contexte qui est un dossier (doc Docker,
# « build context »).
# / 3. Build from the extracted commit: .dockerignore is guaranteed for a directory context.
git archive "$commit_de_la_release" | tar -x -C "$dossier_de_construction"

docker build "${options_de_construction[@]}" \
  -f "$dossier_de_construction/dockerfile" \
  --label "org.opencontainers.image.revision=$commit_de_la_release" \
  --label "org.opencontainers.image.version=$VERSION" \
  -t "$IMAGE:latest" \
  -t "$IMAGE:$VERSION" \
  "$dossier_de_construction"

# 4. Publication.
# / 4. Publish.
docker push "$IMAGE:latest"
docker push "$IMAGE:$VERSION"

echo "Release poussee : $IMAGE:latest et $IMAGE:$VERSION ($REFERENCE ${commit_de_la_release:0:12})."

# 5. Release GitHub. gh cree le tag v$VERSION sur GitHub, sur le commit construit.
# Si cette etape echoue, l'image est deja publiee : relancer seulement cette commande.
# / 5. GitHub release. gh creates the v$VERSION tag on GitHub, on the built commit.
gh release create "$TAG_DE_RELEASE" \
  -R "$DEPOT_GITHUB" \
  --target "$commit_de_la_release" \
  --title "Lespass $VERSION" \
  --notes-file "$fichier_des_notes"

echo "Release GitHub publiee : https://github.com/$DEPOT_GITHUB/releases/tag/$TAG_DE_RELEASE"

# 6. Annonce Discord. Si elle echoue, l'image et la release sont deja publiees : renvoyer
# seulement le message (commande affichee ci-dessous).
# / 6. Discord announcement. If it fails, resend only the message.
if curl --fail-with-body --silent --show-error \
    -H "Content-Type: application/json" \
    --data-binary "@$fichier_du_message_discord" \
    "$webhook_discord" >/dev/null; then
  echo "Annonce Discord envoyee."
  rm -f "$fichier_du_message_discord"
else
  echo "L'annonce Discord n'est pas partie. Pour la renvoyer :" >&2
  echo "  curl -H 'Content-Type: application/json' --data-binary @$fichier_du_message_discord \"\$DISCORD_WEBHOOK_RELEASE\"" >&2
  code_de_sortie=1
fi

# 7. Mise en prod, seulement sur « ok » tape au clavier. Sans terminal (script, CI) : pas
# d'invite. Si l'ssh echoue, la release reste publiee : relancer la commande affichee.
# / 7. Prod update, only on a typed "ok". No terminal: no prompt.
if [[ -n "$machine_de_prod" && -t 0 ]]; then
  echo ""
  echo "Mise en prod : $machine_de_prod, port $port_affiche, dossier $dossier_de_prod."
  echo "Une mise a jour deja programmee sur ce serveur sera annulee et remplacee."

  # Le terminal garde tout ce qu'il recoit pendant la construction : touche, fleche, ou
  # reponse automatique a un programme qui demande la couleur du fond. Sans ce vidage, ces
  # restes se collent devant la reponse : l'ecran montre « ok », le script lit « xok ».
  # / The terminal keeps whatever it receives during the build. Without this flush, it is
  # glued before the answer: the screen shows "ok", the script reads "xok".
  while IFS= read -r -s -t 0.2 -n 1 _; do :; done

  # Entree seule vaut non. Une reponse inconnue est affichee, puis la question est reposee.
  # / Enter alone means no. An unknown answer is shown, then the question is asked again.
  while true; do
    reponse_du_mainteneur=""
    read -r -p "Programmer la mise en prod de $VERSION cette nuit (02:05) ? [ok/N] " reponse_du_mainteneur || true
    case "${reponse_du_mainteneur,,}" in
      ok|o|oui)
        if ! lancer_sur_la_prod programmer; then
          echo "La mise en prod n'est PAS programmee. A la main :" >&2
          echo "  ssh ${options_du_port_ssh[*]} $machine_de_prod \"cd $dossier_de_prod && make update_nuit\"" >&2
          code_de_sortie=1
        fi
        break
        ;;
      ""|n|non|no)
        echo "Pas de mise en prod programmee."
        break
        ;;
      *)
        printf 'Reponse non comprise : %q. Taper ok ou n.\n' "$reponse_du_mainteneur"
        ;;
    esac
  done
fi

exit "${code_de_sortie:-0}"
