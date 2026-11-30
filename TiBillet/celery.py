import os, logging
from celery.schedules import crontab
from django.core.management import call_command
from django.utils import timezone

from django.db import connection
from celery.signals import setup_logging, worker_process_init
logger = logging.getLogger(__name__)

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'TiBillet.settings')

from django.conf import settings

from tenant_schemas_celery.app import CeleryApp as TenantAwareCeleryApp


app = TenantAwareCeleryApp()
app.config_from_object('django.conf:settings', namespace='CELERY')
app.autodiscover_tasks(lambda: settings.INSTALLED_APPS)

@setup_logging.connect
def config_loggers(*args, **kwags):
    from logging.config import dictConfig
    from django.conf import settings
    dictConfig(settings.LOGGING)


@worker_process_init.connect
def fermer_les_sockets_memcached_heritees_du_maitre(**kwargs):
    """
    Juste apres le fork d'un processus enfant Celery : ferme les sockets
    memcached heritees du processus maitre.
    / Right after a Celery child fork: close memcached sockets inherited from the parent.

    Notre backend (TiBillet/cache_memcached.py) ne ferme jamais ses connexions
    dans close(). Le nettoyage que Django/Celery faisaient apres le fork ne
    marche donc plus : on le fait ici, explicitement.
    / Our backend never closes in close(), so we do the post-fork cleanup here.
    """
    from django.core.cache import caches

    for nom_du_cache in settings.CACHES:
        cache_du_processus = caches[nom_du_cache]
        if hasattr(cache_du_processus, "fermer_les_connexions_pour_de_vrai"):
            cache_du_processus.fermer_les_connexions_pour_de_vrai()

@app.task
def add(x, y):
    return x + y

@app.task
def schema_name():
    return connection.schema_name



@app.on_after_configure.connect
def setup_periodic_tasks(sender, **kwargs):
    # doc : https://docs.celeryq.dev/en/stable/userguide/periodic-tasks.html#crontab-schedules
    # Calls test('hello') every 10 seconds.
    # sender.add_periodic_task(10.0, periodic_test.s(f'{timezone.now()} - hello 10'), name='add every 10')
    # sender.add_periodic_task(10.0, cron_morning.s(), name='add every 10')

    # Calls test('hello') every 30 seconds.
    # It uses the same signature of previous task, an explicit name is
    # defined to avoid this task replacing the previous one defined.

    # sender.add_periodic_task(2.0, periodic_test.s(f'{timezone.now()} - hello 30'), name='add every 30')

    # Pour des taches celery qui prennent en compte le tenant, passer une tasks dans un call_command

    # sender.add_periodic_task(30.0, cron_morning.s(), name='test cron')

    logger.info(f'setup_periodic_tasks cron_morning at 5AM UTC')
    sender.add_periodic_task(
        crontab(hour=5, minute=0),
        cron_morning.s(),
    )

    # Rafraichissement du cache SEO cross-tenant toutes les 4 heures.
    # On passe par un wrapper @app.task local (pattern cron_morning) pour
    # eviter la race entre on_after_configure et autodiscover_tasks.
    # / Cross-tenant SEO cache refresh every 4 hours.
    # We go through a local @app.task wrapper (cron_morning pattern) to
    # avoid the on_after_configure vs autodiscover_tasks race.
    # cf. seo/tasks.py + TECH DOC/SESSIONS/M-To-V2/02-app-seo.md
    logger.info(f'setup_periodic_tasks cron_refresh_seo_cache every 4 hours')
    sender.add_periodic_task(
        crontab(minute=0, hour='*/4'),
        cron_refresh_seo_cache.s(),
    )

    # Purge hebdomadaire des brouillons d'onboarding non finalises
    # (Lundi 3h UTC). On passe par un wrapper @app.task local pour eviter
    # la race entre on_after_configure et autodiscover_tasks (meme pattern
    # que cron_refresh_seo_cache).
    # / Weekly cleanup of unfinalized onboarding drafts (Monday 3am UTC).
    # We go through a local @app.task wrapper to avoid the
    # on_after_configure vs autodiscover_tasks race (same pattern as
    # cron_refresh_seo_cache).
    # cf. onboard/tasks.py::purge_stale_onboard_drafts
    logger.info(f'setup_periodic_tasks cron_purge_stale_onboard_drafts at Monday 3AM UTC')
    sender.add_periodic_task(
        crontab(day_of_week=1, hour=3, minute=0),
        cron_purge_stale_onboard_drafts.s(),
    )

    # Clotures comptables : une tache CHAQUE HEURE. Chaque lieu decide en heure
    # locale : J au seuil de fermeture + 2 h, puis semaine, mois, annee precedents
    # (cf. comptabilite/tasks.py).
    # / Accounting closures: one task EVERY HOUR; each venue decides in local time.
    logger.info("setup_periodic_tasks cron_clotures_automatiques every hour")
    sender.add_periodic_task(
        crontab(minute=0),
        cron_clotures_automatiques.s(),
        name="cron_clotures_automatiques",
    )

    # Bénévolat : rappel la veille d'un créneau, chaque matin à 8h UTC (le matin, pas en
    # pleine nuit). Chaque lieu calcule « demain » dans son fuseau (booking/tasks.py).
    # / Volunteering: day-before reminder, every morning at 8am UTC.
    logger.info("setup_periodic_tasks cron_rappel_des_benevoles at 8AM UTC")
    sender.add_periodic_task(
        crontab(hour=8, minute=0),
        cron_rappel_des_benevoles.s(),
        name="cron_rappel_des_benevoles",
    )

    # Bénévolat : chaque nuit à 3h UTC, les plannings hebdomadaires ouvrent leurs semaines
    # à venir (booking/tasks.py). Chaque lieu calcule « aujourd'hui » dans son fuseau.
    # / Volunteering: every night at 3am UTC, weekly plannings open their coming weeks.
    logger.info("setup_periodic_tasks cron_besoins_des_semaines_types at 3AM UTC")
    sender.add_periodic_task(
        crontab(hour=3, minute=0),
        cron_besoins_des_semaines_types.s(),
        name="cron_besoins_des_semaines_types",
    )

    # Observatoire des instances : chaque nuit a 2 h 30 (heure de CELERY_TIMEZONE).
    # Creneau libre : a 3 h tournent les besoins de benevolat et la purge
    # d'onboarding, toutes les 4 h le cache SEO. Les chiffres sont mensuels, un
    # calcul par nuit suffit. Wrapper @app.task local, pour eviter la course entre
    # on_after_configure et autodiscover_tasks (meme pattern que
    # cron_refresh_seo_cache). Cf. TECH_DOC/SESSIONS/OBSERVATOIRE/SPEC.md.
    # / Instance observatory: every night at 2:30. Local @app.task wrapper, same
    #   reason as cron_refresh_seo_cache.
    logger.info("setup_periodic_tasks cron_refresh_observatoire at 2:30")
    sender.add_periodic_task(
        crontab(hour=2, minute=30),
        cron_refresh_observatoire.s(),
        name="cron_refresh_observatoire",
    )

    # Réseaux sociaux : toutes les 10 minutes, les annonces dont la date est passée
    # partent sur Mastodon et Instagram (reseaux_sociaux/tasks.py). Seuls les lieux qui ont le
    # module « Réseaux sociaux » sont traités.
    # / Social networks: every 10 minutes, the due announcements are published.
    logger.info("setup_periodic_tasks cron_publier_les_annonces every 10 minutes")
    sender.add_periodic_task(
        crontab(minute="*/10"),
        cron_publier_les_annonces.s(),
        name="cron_publier_les_annonces",
    )

    # Réseaux sociaux : chaque jour à 4 h UTC, les jetons Instagram de plus de 30 jours
    # sont renouvelés (un jeton long dure 60 jours, reseaux_sociaux/tasks.py).
    # / Social networks: every day at 4 UTC, Instagram tokens older than 30 days are renewed.
    logger.info("setup_periodic_tasks cron_renouveler_les_jetons_instagram at 4 UTC")
    sender.add_periodic_task(
        crontab(hour=4, minute=0),
        cron_renouveler_les_jetons_instagram.s(),
        name="cron_renouveler_les_jetons_instagram",
    )

    # Réseaux sociaux : chaque jour à 4 h 15 UTC, les jetons Mobilizon des lieux connectés
    # sont renouvelés (un jeton de renouvellement inutilisé expire au bout de 3 mois,
    # reseaux_sociaux/tasks.py).
    # / Social networks: every day at 4:15 UTC, Mobilizon tokens are renewed.
    logger.info("setup_periodic_tasks cron_renouveler_les_jetons_mobilizon at 4:15 UTC")
    sender.add_periodic_task(
        crontab(hour=4, minute=15),
        cron_renouveler_les_jetons_mobilizon.s(),
        name="cron_renouveler_les_jetons_mobilizon",
    )

    logger.info(f'setup_periodic_tasks DONE')


@app.task
def periodic_test(arg):
    logger.info(f'{arg} periodic task')
    logger.info(f'{connection.schema_name} schema_name')
    with open('/DjangoFiles/logs/Djangologfile', 'w') as f:
        f.write(f'{arg}\n')
        f.close()

    print(arg)

@app.task
def cron_morning():
    logger.info(f'call_command cron_morning START')
    call_command('cron_morning')
    logger.info(f'call_command cron_morning END')


@app.task
def cron_refresh_seo_cache():
    """
    Wrapper local pour la task seo. On passe par call_command pour
    benificier de l'enregistrement automatique au niveau de l'app Celery.
    / Local wrapper for the seo task. Goes through call_command to
    benefit from automatic registration at the Celery app level.
    """
    logger.info(f'call_command refresh_seo_cache START')
    call_command('refresh_seo_cache')
    logger.info(f'call_command refresh_seo_cache END')


@app.task
def cron_refresh_observatoire():
    """
    Calcule l'observatoire des instances, chaque nuit.
    / Computes the instance observatory, every night.

    FLUX : celery beat (crontab 2 h 30) -> CETTE TACHE ->
    seo/management/commands/refresh_observatoire.py -> seo/observatoire.py.
    C'est, avec manage.py, le seul chemin qui lance ce calcul : aucune vue ne le fait.
    / With manage.py, the only way to run this computation: no view does it.
    """
    logger.info("call_command refresh_observatoire START")
    call_command("refresh_observatoire", par="cron")
    logger.info("call_command refresh_observatoire END")


@app.task
def cron_purge_stale_onboard_drafts():
    """
    Wrapper local pour la task purge_stale_onboard_drafts (app onboard).
    On passe par un wrapper @app.task local pour eviter la race entre
    on_after_configure et autodiscover_tasks (meme pattern que
    cron_refresh_seo_cache).
    / Local wrapper for purge_stale_onboard_drafts (onboard app).
    Local @app.task wrapper avoids the on_after_configure vs
    autodiscover_tasks race (same pattern as cron_refresh_seo_cache).
    """
    # Import local pour eviter de tirer onboard.tasks au chargement du module
    # celery (qui est tres precoce dans le boot Django).
    # / Local import to avoid pulling onboard.tasks at celery module load
    # time (very early in Django boot).
    from onboard.tasks import purge_stale_onboard_drafts
    logger.info(f'purge_stale_onboard_drafts START')
    deleted = purge_stale_onboard_drafts()
    logger.info(f'purge_stale_onboard_drafts END (deleted={deleted})')


@app.task
def cron_clotures_automatiques():
    """
    Les clotures comptables automatiques de tous les lieux, chaque heure : le filet J
    (heure de fermeture + 2 h, heure locale), puis la semaine, le mois et l'annee
    precedents. Wrapper @app.task local, comme cron_purge_stale_onboard_drafts.
    / Automatic accounting closures of every venue, every hour. Local wrapper.

    FLUX : celery beat (crontab(minute=0)) -> CETTE TACHE ->
    comptabilite/tasks.py generer_les_clotures_automatiques -> une sous-tache
    generer_les_clotures_automatiques_du_lieu par lieu (un lieu lent ou en erreur ne
    retient pas les autres).
    """
    # Import local pour ne pas tirer les modeles au chargement de ce module, tres
    # precoce dans le demarrage de Django.
    # / Local import: this module loads very early in Django's boot.
    from comptabilite.tasks import generer_les_clotures_automatiques
    logger.info("generer_les_clotures_automatiques START")
    generer_les_clotures_automatiques()
    logger.info("generer_les_clotures_automatiques END")


@app.task
def cron_rappel_des_benevoles():
    """
    Les rappels de la veille des bénévoles, dans tous les lieux. Wrapper @app.task local,
    comme cron_purge_stale_onboard_drafts.
    / Day-before volunteer reminders of every venue. Local wrapper.

    FLUX : celery beat (crontab 8h UTC) -> CETTE TACHE ->
    booking/tasks.py rappeler_les_benevoles_du_lendemain -> un passage par lieu.
    """
    # Import local : ce module se charge très tôt dans le démarrage de Django.
    # / Local import: this module loads very early in Django's boot.
    from booking.tasks import rappeler_les_benevoles_du_lendemain
    logger.info("rappeler_les_benevoles_du_lendemain START")
    rappeler_les_benevoles_du_lendemain()
    logger.info("rappeler_les_benevoles_du_lendemain END")


@app.task
def cron_besoins_des_semaines_types():
    """
    Les besoins des semaines types des plannings hebdomadaires, dans tous les lieux.
    Wrapper @app.task local, comme cron_rappel_des_benevoles.
    / Template-week needs of weekly plannings, in every venue. Local wrapper.

    FLUX : celery beat (crontab 3h UTC) -> CETTE TACHE ->
    booking/tasks.py creer_les_besoins_des_semaines_types -> un passage par lieu.
    """
    # Import local : ce module se charge très tôt dans le démarrage de Django.
    # / Local import: this module loads very early in Django's boot.
    from booking.tasks import creer_les_besoins_des_semaines_types
    logger.info("creer_les_besoins_des_semaines_types START")
    creer_les_besoins_des_semaines_types()
    logger.info("creer_les_besoins_des_semaines_types END")


@app.task
def cron_publier_les_annonces():
    """
    Les annonces dues sur les réseaux sociaux, dans tous les lieux. Wrapper @app.task
    local, comme cron_rappel_des_benevoles.
    / Due social network announcements of every venue. Local wrapper.

    FLUX : celery beat (crontab toutes les 10 minutes) -> CETTE TACHE ->
    reseaux_sociaux/tasks.py publier_les_annonces_dues -> un passage par lieu.
    """
    # Import local : ce module se charge très tôt dans le démarrage de Django.
    # / Local import: this module loads very early in Django's boot.
    from reseaux_sociaux.tasks import publier_les_annonces_dues
    logger.info("publier_les_annonces_dues START")
    publier_les_annonces_dues()
    logger.info("publier_les_annonces_dues END")


@app.task
def cron_renouveler_les_jetons_instagram():
    """
    Le renouvellement des jetons Instagram, dans tous les lieux. Wrapper @app.task
    local, comme cron_publier_les_annonces.
    / Instagram token renewal of every venue. Local wrapper.

    FLUX : celery beat (crontab 4 h UTC) -> CETTE TACHE ->
    reseaux_sociaux/tasks.py renouveler_les_jetons_instagram -> un passage par lieu.
    """
    # Import local : ce module se charge très tôt dans le démarrage de Django.
    # / Local import: this module loads very early in Django's boot.
    from reseaux_sociaux.tasks import renouveler_les_jetons_instagram
    logger.info("renouveler_les_jetons_instagram START")
    renouveler_les_jetons_instagram()
    logger.info("renouveler_les_jetons_instagram END")


@app.task
def cron_renouveler_les_jetons_mobilizon():
    """
    Le renouvellement des jetons Mobilizon, dans tous les lieux. Wrapper @app.task
    local, comme cron_renouveler_les_jetons_instagram.
    / Mobilizon token renewal of every venue. Local wrapper.

    FLUX : celery beat (crontab 4 h 15 UTC) -> CETTE TACHE ->
    reseaux_sociaux/tasks.py renouveler_les_jetons_mobilizon -> un passage par lieu.
    """
    # Import local : ce module se charge très tôt dans le démarrage de Django.
    # / Local import: this module loads very early in Django's boot.
    from reseaux_sociaux.tasks import renouveler_les_jetons_mobilizon
    logger.info("renouveler_les_jetons_mobilizon START")
    renouveler_les_jetons_mobilizon()
    logger.info("renouveler_les_jetons_mobilizon END")
