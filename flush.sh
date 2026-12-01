#!/bin/bash
set -e

# Si le conteneur tourne sous supervisord, on arrête ses services le temps du flush :
# sinon leurs connexions PostgreSQL font échouer dropdb, et Celery recréerait la
# Configuration d'un lieu en même temps que `install` (IntegrityError).
# - En dev, supervisord ne porte que Celery (supervisord_dev.conf, start_dev.sh) : à la
#   fin, Celery est relancé (avec le code à jour), PUIS le runserver de dev.
# - En prod / pré-prod, il porte gunicorn + daphne + celery : à la fin, on les relance, et
#   jamais de runserver (il entrerait en collision avec gunicorn, port 8002).
# / Stop supervisord's services during the flush. Dev: Celery only, restarted at the end
# before runserver. Prod/pre-prod: gunicorn + daphne + celery, restarted, no runserver.
SUPERVISOR_SOCK=/DjangoFiles/logs/supervisor/supervisor.sock
SUPERVISOR_CONF=/DjangoFiles/supervisor/supervisord.conf
SUPERVISOR_DE_DEV=0
if pgrep -f "supervisord_dev.conf" > /dev/null; then
  SUPERVISOR_CONF=/DjangoFiles/supervisor/supervisord_dev.conf
  SUPERVISOR_DE_DEV=1
fi

# --no-runserver : ne lance pas le serveur de dev à la fin (rend la main,
# pratique avec `docker exec lespass_django ./flush.sh --no-runserver`).
# / --no-runserver: do not start the dev server at the end (returns control).
NO_RUNSERVER=0
if [ "$1" = "--no-runserver" ]; then
  NO_RUNSERVER=1
fi

if [ "$DEBUG" = "1" ]; then
  if [ -S "$SUPERVISOR_SOCK" ]; then
    echo "Supervisord détecté : arrêt des services le temps du flush."
    supervisorctl -c $SUPERVISOR_CONF stop all
  fi

  export PGPASSWORD=$POSTGRES_PASSWORD
  export PGUSER=$POSTGRES_USER
  export PGHOST=postgres
  dropdb $POSTGRES_DB
  createdb $POSTGRES_DB
  echo "Database reset complete."

#  poetry run python manage.py migrate
  # Un lieu après l'autre (exécuteur standard), JAMAIS --executor=multiprocessing : deux
  # lieux migrés en parallèle s'interbloquent dans PostgreSQL (clés étrangères vers les
  # tables partagées du schéma public).
  # / One venue at a time: parallel tenant migrations deadlock in PostgreSQL.
  poetry run python manage.py migrate_schemas
  poetry run python manage.py install

  # Charge toutes les données de démo (5 tenants, initiatives, fédérations).
  # --quick restaure à la place le dump SQL d'une exécution précédente.
  poetry run python manage.py demo_data_v2

  poetry run python manage.py collectstatic --no-input
#  poetry run python manage.py create_tenant_superuser --noinput --username root --email root@root.root --schema=public

  # Rafraichit le cache SEO (landing root : lieux, evenements, sitemap).
  # Sans cet appel, la landing affiche "0 lieux" tant que Celery beat n'a
  # pas tourne (toutes les 4h).
  # / Refresh SEO cache (root landing: venues, events, sitemap).
  # Without this call, the landing shows "0 lieux" until Celery beat fires
  # (every 4h).
  poetry run python manage.py refresh_seo_cache

  # Calcule l'observatoire des instances (admin, Root Configuration), APRES toutes
  # les donnees de demo : il lit leurs clotures comptables. Sans cet appel, la page
  # affiche « Aucun calcul » jusqu'au beat Celery de 2 h 30.
  # / Compute the instance observatory AFTER all demo data (it reads their closures).
  # Without it, the page shows "no computation" until the 2:30 Celery beat.
  poetry run python manage.py refresh_observatoire

  if [ -S "$SUPERVISOR_SOCK" ]; then
    # Relance Celery (dev), ou gunicorn + daphne + celery (prod), avec le code à jour.
    # / Restart Celery (dev), or gunicorn + daphne + celery (prod).
    supervisorctl -c $SUPERVISOR_CONF start all
  fi

  if [ -S "$SUPERVISOR_SOCK" ] && [ "$SUPERVISOR_DE_DEV" = "0" ]; then
    echo "Services relancés : https://"$SUB"."$DOMAIN"/"
  elif [ "$NO_RUNSERVER" = "1" ]; then
    echo "Flush terminé. Serveur de dev non lancé (--no-runserver) : rsp pour le lancer."
  else
    echo "start dev server : https://"$SUB"."$DOMAIN"/"
    poetry run python /DjangoFiles/manage.py runserver 0.0.0.0:8002
  fi
else
  echo "DEBUG environment variable is not set"
fi
