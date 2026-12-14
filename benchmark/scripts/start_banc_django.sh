#!/bin/bash
# Demarrage du conteneur Django du banc de charge (Gunicorn + Daphne + Celery).
# / Startup of the bench's Django container (Gunicorn + Daphne + Celery).
#
# LOCALISATION : benchmark/scripts/start_banc_django.sh
#
# Meme principe que start.sh (production), avec trois differences :
# 1. pas de `poetry install` : le venv est celui de l'image ;
# 2. une liste d'autorites « certifi + autorite du banc » pour REQUESTS_CA_BUNDLE :
#    `requests` lit certifi, pas les autorites du systeme. Sans elle, en DEBUG=0, Lespass
#    refuserait le certificat de l'ancien Fedow du banc (TECH_DOC/SESSIONS/CHARGE/SPEC.md §5.3) ;
# 3. les logs, les statiques et la conf supervisor sont ceux du banc (montages du compose).
# / Same as start.sh, without poetry install, with a CA bundle for requests.

set -e
export PATH="/home/tibillet/.local/bin:$PATH"
cd /DjangoFiles

# 1. Liste d'autorites : celles de certifi, plus l'autorite du banc.
# / 1. CA bundle: certifi's, plus the bench authority.
CHEMIN_CERTIFI=$(poetry run python -c "import certifi; print(certifi.where())")
cat "$CHEMIN_CERTIFI" /certs/autorite.pem > /tmp/autorites_du_banc.pem
export REQUESTS_CA_BUNDLE=/tmp/autorites_du_banc.pem
export SSL_CERT_FILE=/tmp/autorites_du_banc.pem

# 2. Statiques dans le dossier www du banc (servi par le nginx du banc).
# / 2. Static files into the bench's www folder.
poetry run python manage.py collectstatic --no-input > /dev/null

# 3. Logs du banc, puis supervisord (meme suivi des logs que start.sh).
# / 3. Bench logs, then supervisord.
mkdir -p /DjangoFiles/logs/supervisor
touch /DjangoFiles/logs/gunicorn.logs /DjangoFiles/logs/daphne.logs /DjangoFiles/logs/celery.logs /DjangoFiles/logs/supervisor/supervisord.log
for s in gunicorn daphne celery; do
  tail -q -n 0 -F "/DjangoFiles/logs/$s.logs" | sed -u "s/^/[$s] /" &
done
tail -q -n 0 -F /DjangoFiles/logs/supervisor/supervisord.log | sed -u 's/^/[supervisord] /' &

echo "Banc : supervisord (gunicorn ${BANC_GUNICORN_WORKERS} workers x ${BANC_GUNICORN_THREADS} threads, celery ${BANC_CELERY_CONCURRENCY})"
/usr/bin/supervisord -c /DjangoFiles/supervisor/supervisord.conf &
wait
