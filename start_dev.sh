set -e
mkdir -p /DjangoFiles/logs

# check id
id
ls -l /DjangoFiles
ls -l /DjangoFiles/logs

touch /DjangoFiles/logs/nginxAccess.log
touch /DjangoFiles/logs/nginxError.log
touch /DjangoFiles/logs/gunicorn.logs
touch /DjangoFiles/logs/Djangologfile

# Celery (taches + beat) sous supervisor, comme en production : meme fichier
# supervisor/conf.d/celery.conf. Ses journaux vont dans logs/celery.logs, recopies dans
# `docker logs lespass_django`. Le serveur web reste manuel : `rsp` (qui relance Celery).
# / Celery under supervisor, like production. The web server stays manual: `rsp`.
mkdir -p /DjangoFiles/logs/supervisor
touch /DjangoFiles/logs/celery.logs
tail -q -n 0 -F /DjangoFiles/logs/celery.logs | sed -u "s/^/[celery] /" &
/usr/bin/supervisord -c /DjangoFiles/supervisor/supervisord_dev.conf &

echo "dev mode : sleep infinity"
echo "To start the server : rsp (restarts Celery too) ; Celery only : rsc"
sleep infinity
#poetry run python /DjangoFiles/manage.py runserver 0.0.0.0:8002
