#!/bin/bash
# Demarrage de l'ancien Fedow (Fedow V1) du banc de charge.
# / Startup of the bench's old Fedow (Fedow V1).
#
# LOCALISATION : benchmark/fedow/start_banc_fedow.sh (monte en /banc/ dans charge_fedow)
#
# Reprend start.sh du depot Fedow, comme en production : migrate, install, collectstatic,
# WAL, puis Gunicorn en workers sync (5 comme en production, BANC_FEDOW_WORKERS pour
# changer). Differences :
# - pas de `poetry install` (venv de l'image) ;
# - une liste d'autorites « certifi + autorite du banc » (REQUESTS_CA_BUNDLE), pour
#   que l'ancien Fedow accepte le certificat de Lespass quand il l'appelle ;
# - Gunicorn ecrit son journal d'acces, pour mesurer les temps vus par l'ancien Fedow.
# La base est SQLite, comme en production (TECH_DOC/SESSIONS/CHARGE/SPEC.md §5.4).
# / Same as Fedow's start.sh, without poetry install, with a CA bundle and an access log.

set -e
export PATH="/home/fedow/.local/bin:$PATH"
cd /home/fedow/Fedow

CHEMIN_CERTIFI=$(poetry run python -c "import certifi; print(certifi.where())")
cat "$CHEMIN_CERTIFI" /certs/autorite.pem > /tmp/autorites_du_banc.pem
export REQUESTS_CA_BUNDLE=/tmp/autorites_du_banc.pem
export SSL_CERT_FILE=/tmp/autorites_du_banc.pem

mkdir -p logs database
poetry run python3 manage.py migrate
poetry run python3 manage.py install
poetry run python3 manage.py collectstatic --noinput > /dev/null

sqlite3 ./database/db.sqlite3 'PRAGMA journal_mode=WAL;'

NOMBRE_DE_WORKERS_FEDOW="${BANC_FEDOW_WORKERS:-5}"
echo "Banc : ancien Fedow sur https://$DOMAIN/ (gunicorn $NOMBRE_DE_WORKERS_FEDOW workers sync, SQLite)"
exec poetry run gunicorn fedowallet_django.wsgi --log-level=info \
    --log-file /home/fedow/Fedow/logs/gunicorn.logs \
    --access-logfile /home/fedow/Fedow/logs/gunicorn_acces.logs \
    --access-logformat '%(h)s %(t)s "%(r)s" %(s)s %(b)s %(M)sms' \
    -w "$NOMBRE_DE_WORKERS_FEDOW" -b 0.0.0.0:8000
