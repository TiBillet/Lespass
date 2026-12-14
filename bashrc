# only for convenient :)

alias mm="poetry run python /DjangoFiles/manage.py migrate"
alias sp="poetry run python manage.py tenant_command shell_plus"

# Celery tourne sous supervisor dans ce conteneur (start_dev.sh). Il ne recharge pas son
# code tout seul : rsp le relance une fois au lancement, rsc le relance seul.
# / Celery runs under supervisor here; rsp restarts it once at launch, rsc restarts it alone.
alias rsc="supervisorctl -c /DjangoFiles/supervisor/supervisord_dev.conf restart celery"
alias rsp="rsc; poetry run python /DjangoFiles/manage.py runserver 0.0.0.0:8002 2>&1 | tee /DjangoFiles/runserver.log"

alias guni="poetry run python /DjangoFiles/manage.py collectstatic --no-input && poetry run gunicorn TiBillet.wsgi --capture-output --reload -w 3 -b 0.0.0.0:8002 2>&1 | tee /DjangoFiles/runserver.log"

alias cel="poetry run celery -A TiBillet worker -l INFO"

alias test="poetry run python /DjangoFiles/manage.py test"

alias mmes="poetry run python manage.py makemessages -l en -i htmlcov && poetry run python manage.py  makemessages -l fr -i htmlcov"
alias cmes="poetry run python manage.py compilemessages"

alias pshell="eval $(poetry env activate)"

tibinstall() {
    poetry run python /DjangoFiles/manage.py collectstatic
    poetry run python /DjangoFiles/manage.py migrate
    poetry run python /DjangoFiles/manage.py create_public
    echo "Création du super utilisateur :"
    poetry run python /DjangoFiles/manage.py create_tenant_superuser -s public
}

load_sql() {
    export PGPASSWORD=$POSTGRES_PASSWORD
    export PGUSER=$POSTGRES_USER
    export PGHOST=postgres
    psql --dbname $POSTGRES_DB -f $1
}