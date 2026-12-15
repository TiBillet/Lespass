#!/bin/bash
exec > /home/sysop/.xinitrc.log 2>&1
set -x

# Locale FR
export LANG=fr_FR.UTF-8
export LANGUAGE=fr_FR:fr
export LC_ALL=fr_FR.UTF-8

# URL de secours calculée depuis .env (utilisée si tibeer ne fournit pas d'URL).
# grep et pas ". .env" : sous "set -x", la clé d'API finirait dans ~/.xinitrc.log.
# / Fallback URL from .env. grep, not sourcing: "set -x" would log the API key.
FICHIER_ENV=/home/sysop/tibeer/controlvanne/Pi/.env
SERVER_URL="$(grep -m1 '^SERVER_URL=' "$FICHIER_ENV" 2>/dev/null | cut -d= -f2-)"
TIREUSE_UUID="$(grep -m1 '^TIREUSE_UUID=' "$FICHIER_ENV" 2>/dev/null | cut -d= -f2-)"
if [ -n "$TIREUSE_UUID" ]; then
    FALLBACK_URL="${SERVER_URL}/controlvanne/kiosk/${TIREUSE_UUID}/"
else
    FALLBACK_URL="${SERVER_URL}/"
fi

# Trouver Chromium
CHROMIUM_BIN="$(command -v chromium-browser || command -v chromium || true)"
[ -n "$CHROMIUM_BIN" ] || { echo "Chromium introuvable — on affiche xclock"; exec xclock; }

# Anti-veille X11 + watchdog
xset -dpms
xset s off
xset s noblank
( while true; do xset s reset; sleep 50; done ) &

# Curseur caché (après 1s)
(unclutter -idle 1 -root || true) &

# WM minimal
(openbox --startup "/bin/true" || true) & sleep 1

PROFILE_DIR="/home/sysop/.config/chromium-kiosk"
mkdir -p "$PROFILE_DIR/Default"
touch "$PROFILE_DIR/First Run"

# Attendre que tibeer ait injecté le cookie sessionid (max 30s)
# / Wait for tibeer to inject the sessionid cookie (max 30s)
WAIT=0
while [ ! -f /tmp/tibeer_cookie_ready ] && [ $WAIT -lt 60 ]; do
    sleep 0.5
    WAIT=$((WAIT + 1))
done
if [ ! -f /tmp/tibeer_cookie_ready ]; then
    echo "Programme de la tireuse : pas prêt après 30 s (voir journalctl -u tibeer)" >> /tmp/tibeer_demarrage.txt
fi
rm -f /tmp/tibeer_cookie_ready

# Lire l'URL fournie par tibeer (kiosk avec token d'auth)
# / Read the URL provided by tibeer (kiosk with auth token)
if [ -f /tmp/tibeer_kiosk_url ]; then
    URL="$(cat /tmp/tibeer_kiosk_url)"
    rm -f /tmp/tibeer_kiosk_url
else
    URL="$FALLBACK_URL"
fi

# ── Page d'état du démarrage ──────────────────────────────
# Affichée DELAI_PAGE_ETAT secondes, puis la page redirige seule vers $URL.
# Lignes : mise à jour du code (git-update.sh), serveur et écran (main.py),
# puis les adresses IP, ajoutées ici.
# IP publique introuvable = le Pi n'a pas Internet. IP publique trouvée mais
# serveur injoignable = le problème est côté serveur.
# / Startup status page, shown DELAI_PAGE_ETAT seconds, then redirects to $URL.
# / No public IP = the Pi has no Internet. Public IP but no server = server side.
DELAI_PAGE_ETAT=10
IP_LOCALE="$(hostname -I 2>/dev/null)"
IP_PUBLIQUE="$(curl -s --max-time 5 https://api.ipify.org || true)"
[ -n "$IP_LOCALE" ]   || IP_LOCALE="aucune : le Pi n'est sur aucun réseau"
[ -n "$IP_PUBLIQUE" ] || IP_PUBLIQUE="introuvable : le Pi n'a pas accès à Internet"
echo "IP locale : $IP_LOCALE"     >> /tmp/tibeer_demarrage.txt
echo "IP publique : $IP_PUBLIQUE" >> /tmp/tibeer_demarrage.txt

# Le texte vient de messages d'erreur : on neutralise & < > avant de l'insérer en HTML.
# / The text comes from error messages: escape & < > before inserting it in HTML.
LIGNES_ETAT_EN_HTML="$(sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g' /tmp/tibeer_demarrage.txt)"

# Bandeau du haut : vert si le code est à jour et intact, rouge sinon.
# git-update.sh écrit « ok » ou « erreur » dans /tmp/tibeer_maj_code.txt.
# Fichier absent (git-update.sh n'a pas tourné) : rouge.
# / Top banner: green if the code is up to date and intact, red otherwise.
ETAT_MAJ_CODE="$(cat /tmp/tibeer_maj_code.txt 2>/dev/null)"
if [ "$ETAT_MAJ_CODE" = "ok" ]; then
    CLASSE_BANDEAU_MAJ="bandeau bandeau--ok"
    TEXTE_BANDEAU_MAJ="Code à jour"
else
    CLASSE_BANDEAU_MAJ="bandeau bandeau--erreur"
    TEXTE_BANDEAU_MAJ="Code PAS à jour — voir les lignes ci-dessous"
fi

cat > /tmp/tibeer_demarrage.html <<FIN_PAGE_ETAT
<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="utf-8">
<meta http-equiv="refresh" content="${DELAI_PAGE_ETAT};url=${URL}">
<title>Tireuse — démarrage</title>
<style>
  body { background: #111; color: #eee; font-family: sans-serif; padding: 4vmin; }
  h1   { font-size: 6vmin; margin: 0 0 3vmin; }
  pre  { font-size: 4vmin; line-height: 1.5; white-space: pre-wrap; }
  p    { font-size: 3vmin; color: #aaa; }
  .bandeau         { font-size: 5vmin; font-weight: bold; padding: 2vmin 3vmin; margin: 0 0 3vmin; border-radius: 1vmin; }
  .bandeau--ok     { background: #1e7a34; color: #fff; }
  .bandeau--erreur { background: #b3261e; color: #fff; }
</style>
</head>
<body>
<h1>Tireuse — démarrage</h1>
<p class="${CLASSE_BANDEAU_MAJ}" role="status" data-testid="tireuse-bandeau-maj">${TEXTE_BANDEAU_MAJ}</p>
<pre data-testid="tireuse-etat-demarrage">${LIGNES_ETAT_EN_HTML}</pre>
<p data-testid="tireuse-mode-emploi-maj">Pour mettre à jour : redémarrer la tireuse. Le code se met à jour et se répare seul à chaque démarrage. Si le bandeau reste rouge : vérifier le réseau, puis en SSH <code>cd /home/sysop/tibeer &amp;&amp; git status</code>.</p>
<p>Ouverture de la tireuse dans ${DELAI_PAGE_ETAT} s…</p>
</body>
</html>
FIN_PAGE_ETAT

# Chromium s'ouvre d'abord sur la page d'état. Après un plantage, la boucle
# ci-dessous repart directement sur la tireuse ($FALLBACK_URL).
# / Chromium first opens the status page. After a crash, the loop goes straight
# to the tap ($FALLBACK_URL).
URL="file:///tmp/tibeer_demarrage.html"

# Boucle de relance Chromium (X reste actif si Chromium crash)
while true; do
  "$CHROMIUM_BIN" \
    --user-data-dir="$PROFILE_DIR" \
    --force-device-scale-factor=1.0 \
    --lang=fr --accept-lang=fr-FR,fr \
    --no-first-run --no-default-browser-check \
    --kiosk "$URL" --start-fullscreen \
    --overscroll-history-navigation=0 \
    --autoplay-policy=no-user-gesture-required \
    --disable-gpu --use-gl=swiftshader --disable-dev-shm-usage \
    --noerrdialogs --disable-session-crashed-bubble --disable-features=Translate,TranslateUI \
    --enable-features=UseOzonePlatform --ozone-platform=x11
  rc=$?
  echo "[KIOSK] Chromium terminé (rc=$rc), relance dans 2s…"
  sleep 2
  # Après crash/redémarrage : repasser sur l'URL kiosk réelle (le cookie de session
  # est déjà dans le profil Chromium, pas besoin de recharger le token)
  # / After crash/restart: switch back to real kiosk URL (session cookie already
  # in Chromium profile, no need to reload the token)
  URL="$FALLBACK_URL"
done
