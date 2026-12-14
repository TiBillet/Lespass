"""
Les tâches périodiques des réseaux sociaux, dans tous les lieux : publier les annonces
dues, et renouveler les jetons Instagram et Mobilizon.
/ The social networks periodic tasks, in every venue: publish the due announcements,
and renew the Instagram and Mobilizon tokens.

LOCALISATION : reseaux_sociaux/tasks.py

FLUX DE LA PUBLICATION : celery beat (toutes les 10 minutes) -> TiBillet/celery.py
cron_publier_les_annonces -> publier_les_annonces_dues() -> un passage par lieu
(publier_les_annonces_dues_du_lieu) -> reseaux_sociaux/publication.py
publier_une_annonce(), une Publication à la fois.

FLUX DU RENOUVELLEMENT : celery beat (chaque jour à 4 h UTC) -> TiBillet/celery.py
cron_renouveler_les_jetons_instagram -> renouveler_les_jetons_instagram() -> un passage
par lieu (renouveler_les_jetons_instagram_du_lieu) -> reseaux_sociaux/instagram.py
renouveler_le_jeton().

FLUX DU RENOUVELLEMENT MOBILIZON : celery beat (chaque jour à 4 h 15 UTC) ->
TiBillet/celery.py cron_renouveler_les_jetons_mobilizon -> renouveler_les_jetons_mobilizon()
-> un passage par lieu (renouveler_les_jetons_mobilizon_du_lieu) ->
reseaux_sociaux/copie_mobilizon.py jeton_mobilizon_valide(forcer=True).

FLUX DE « PUBLIER MAINTENANT » : bouton d'une ligne de la liste des publications
(Administration/admin/reseaux_sociaux.py, PublicationAdmin.publier_maintenant) ->
publier_une_annonce_maintenant (tâche Celery de ce fichier) ->
reseaux_sociaux/publication.py publier_une_annonce().

FLUX DE LA COPIE MOBILIZON : signal post_save / pre_delete de l'Event
(reseaux_sociaux/signals.py) -> transaction.on_commit -> synchroniser_la_copie_mobilizon
ou annuler_l_evenement_mobilizon (tâches Celery de ce fichier).

Après un changement de ce fichier, redémarrer Celery (`rsc` dans lespass_django) : le
worker garde l'ancien code en mémoire.
/ After changing this file, restart Celery (`rsc` in lespass_django).

Spécification : TECH_DOC/SESSIONS/RESEAUX_SOCIAUX/SPEC.md (§7.7) et
CHANTIER-06-mobilizon.md (§5.3)
"""

import logging
from datetime import timedelta

from django.db import connection
from django.utils import timezone
from django_tenants.utils import get_tenant_model, tenant_context

from BaseBillet.models import Configuration, Event
from Customers.models import Client
from reseaux_sociaux.copie_mobilizon import jeton_mobilizon_valide, synchroniser_la_copie
from reseaux_sociaux.instagram import ErreurInstagram, renouveler_le_jeton
from reseaux_sociaux.mobilizon import ErreurMobilizon, annuler_l_evenement
from reseaux_sociaux.models import ConfigurationReseauxSociaux, Publication
from reseaux_sociaux.publication import publier_une_annonce
from TiBillet.celery import app

logger = logging.getLogger(__name__)

# Un jeton Instagram long dure 60 jours. On le renouvelle quand il a plus de 30 jours :
# la tâche a ainsi trente essais quotidiens avant qu'il n'expire.
# / A long Instagram token lasts 60 days; it is renewed past 30 days, leaving thirty
# daily attempts before it expires.
AGE_DU_JETON_INSTAGRAM_A_RENOUVELER_EN_JOURS = 30


def publier_les_annonces_dues_du_lieu():
    """
    Publie les annonces du lieu courant dont la date est passée (dans un tenant_context).
    / Publishes the current venue's due announcements (call inside a tenant_context).

    LOCALISATION : reseaux_sociaux/tasks.py

    Les Publication « prévues » dont la date est passée, de la plus ancienne à la plus
    récente, une par une. Chacune est prise par sa propre transaction courte (voir
    publier_une_annonce). Une Publication « En cours » n'est jamais reprise. Une
    erreur inattendue sur l'une est journalisée, puis on passe à la suivante.
    / Due planned Publications, oldest first, one at a time. "In progress" ones are
    never taken again.

    :return: None
    """
    maintenant = timezone.now()
    uuids_des_annonces_dues = list(
        Publication.objects.filter(
            etat=Publication.ETAT_PREVUE, date_prevue__lte=maintenant
        )
        .order_by("date_prevue")
        .values_list("uuid", flat=True)
    )
    for uuid_de_l_annonce in uuids_des_annonces_dues:
        # Une annonce qui plante ne bloque pas les suivantes du lieu. Elle reste
        # « En cours », visible dans l'onglet de l'événement : elle n'est pas retentée,
        # car elle a peut-être été publiée.
        # logger.exception garde la pile d'appels pour Sentry ; le message ne cite
        # que l'uuid de la Publication, jamais un jeton.
        # / A crashing announcement does not block the next ones. It stays "in
        # progress" and is not retried.
        try:
            publier_une_annonce(uuid_de_l_annonce)
        except Exception:
            logger.exception(
                f"publier_les_annonces_dues_du_lieu : Publication {uuid_de_l_annonce} en erreur"
            )


def publier_les_annonces_dues():
    """
    Publie les annonces dues de tous les lieux qui ont le module « Réseaux sociaux ».
    / Publishes the due announcements of every venue with the social networks module.

    LOCALISATION : reseaux_sociaux/tasks.py
    Programmée dans TiBillet/celery.py (cron_publier_les_annonces, toutes les 10 minutes).

    Même boucle que rappeler_les_benevoles_du_lendemain (booking/tasks.py) : on saute
    `public` et les emplacements vides (WAITING_CONFIG, schéma peut-être pas migré).
    Un lieu en erreur est journalisé et n'empêche pas les suivants.
    / Skips public and WAITING_CONFIG slots; a failing venue doesn't stop the others.

    :return: None
    """
    lieux = (
        get_tenant_model()
        .objects.exclude(schema_name="public")
        .exclude(categorie=Client.WAITING_CONFIG)
    )
    for lieu in lieux:
        try:
            with tenant_context(lieu):
                le_module_est_actif = Configuration.get_solo().module_reseaux_sociaux
                if not le_module_est_actif:
                    continue
                publier_les_annonces_dues_du_lieu()
        except Exception:
            # logger.exception garde la pile d'appels : Sentry la reçoit. Le message
            # ne cite que le lieu, jamais un jeton.
            # / logger.exception keeps the traceback for Sentry. Never a token in it.
            logger.exception(
                f"publier_les_annonces_dues : lieu {lieu.schema_name} en erreur"
            )


def renouveler_les_jetons_instagram_du_lieu():
    """
    Renouvelle le jeton Instagram du lieu courant s'il a plus de 30 jours
    (dans un tenant_context).
    / Renews the current venue's Instagram token if older than 30 days
    (call inside a tenant_context).

    LOCALISATION : reseaux_sociaux/tasks.py

    - Instagram non connecté, ou jeton de 30 jours ou moins : rien.
    - Succès : nouveau jeton chiffré, nouvelle date d'obtention, échec précédent effacé.
    - Échec (ErreurInstagram) : la date de l'échec est notée, le jeton ne change pas.
      Le récap quotidien signale cet échec. La tâche réessaie le lendemain.
    / Success: new encrypted token, new date, failure cleared. Failure: the failure
    date is stored, the token is unchanged.

    :return: None
    """
    configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
    if not configuration_reseaux.instagram_est_connecte():
        return

    date_limite = timezone.now() - timedelta(
        days=AGE_DU_JETON_INSTAGRAM_A_RENOUVELER_EN_JOURS
    )
    date_d_obtention = configuration_reseaux.instagram_jeton_obtenu_le
    le_jeton_est_recent = date_d_obtention is not None and date_d_obtention > date_limite
    if le_jeton_est_recent:
        return

    try:
        nouveau_jeton = renouveler_le_jeton(configuration_reseaux.get_jeton_instagram())
    except ErreurInstagram as erreur_instagram:
        # Le message d'ErreurInstagram ne contient jamais le jeton.
        # / ErreurInstagram's message never contains the token.
        logger.warning(
            f"renouveler_les_jetons_instagram_du_lieu : lieu {connection.schema_name}, "
            f"échec : {erreur_instagram}"
        )
        configuration_reseaux.instagram_renouvellement_echoue_le = timezone.now()
        # Seul le champ modifié est écrit (voir la règle plus bas).
        # / Only the changed field is written (see the rule below).
        configuration_reseaux.save(update_fields=["instagram_renouvellement_echoue_le"])
        return

    configuration_reseaux.set_jeton_instagram(nouveau_jeton)
    configuration_reseaux.instagram_jeton_obtenu_le = timezone.now()
    configuration_reseaux.instagram_renouvellement_echoue_le = None
    # RÈGLE : on écrit seulement les champs Instagram modifiés, jamais la ligne entière.
    # L'objet vient de get_solo(), qui peut lire un cache ancien. Un save() complet
    # réécrirait alors l'ancien jeton de renouvellement Mobilizon, déjà invalidé par un
    # renouvellement fait entre-temps (reseaux_sociaux/copie_mobilizon.py).
    # / RULE: write only the changed Instagram fields; a full save() from a stale
    # object would put back an already-invalidated Mobilizon refresh token.
    configuration_reseaux.save(
        update_fields=[
            "instagram_jeton",
            "instagram_jeton_obtenu_le",
            "instagram_renouvellement_echoue_le",
        ]
    )


def renouveler_les_jetons_instagram():
    """
    Renouvelle les jetons Instagram de tous les lieux qui ont le module
    « Réseaux sociaux ».
    / Renews the Instagram tokens of every venue with the social networks module.

    LOCALISATION : reseaux_sociaux/tasks.py
    Programmée dans TiBillet/celery.py (cron_renouveler_les_jetons_instagram, chaque
    jour à 4 h UTC).

    Même boucle que publier_les_annonces_dues : on saute `public` et les emplacements
    vides (WAITING_CONFIG). Un lieu en erreur est journalisé et n'empêche pas les suivants.
    / Same loop as publier_les_annonces_dues.

    :return: None
    """
    lieux = (
        get_tenant_model()
        .objects.exclude(schema_name="public")
        .exclude(categorie=Client.WAITING_CONFIG)
    )
    for lieu in lieux:
        try:
            with tenant_context(lieu):
                le_module_est_actif = Configuration.get_solo().module_reseaux_sociaux
                if not le_module_est_actif:
                    continue
                renouveler_les_jetons_instagram_du_lieu()
        except Exception:
            # logger.exception garde la pile d'appels : Sentry la reçoit. Le message
            # ne cite que le lieu, jamais un jeton.
            # / logger.exception keeps the traceback for Sentry. Never a token in it.
            logger.exception(
                f"renouveler_les_jetons_instagram : lieu {lieu.schema_name} en erreur"
            )


def renouveler_les_jetons_mobilizon_du_lieu():
    """
    Renouvelle le jeton Mobilizon du lieu courant, même s'il est encore valide
    (dans un tenant_context).
    / Renews the current venue's Mobilizon token, even if still valid
    (call inside a tenant_context).

    LOCALISATION : reseaux_sociaux/tasks.py

    Un jeton de renouvellement inutilisé expire au bout de 3 mois. Un lieu qui ne
    publie rien pendant 3 mois serait donc déconnecté : on le renouvelle chaque jour.
    / An unused refresh token expires after 3 months: it is renewed every day.

    - Mobilizon non connecté : rien.
    - Le renouvellement passe par jeton_mobilizon_valide(), le seul point de
      renouvellement (reseaux_sociaux/copie_mobilizon.py). Un refus y note la date de
      l'échec (le récap quotidien la signale), puis lève ErreurMobilizon.
    / Not connected: nothing. Renewal goes through jeton_mobilizon_valide(), which
    stores the failure date and raises ErreurMobilizon on refusal.

    :return: None
    :raises ErreurMobilizon: Mobilizon a refusé le renouvellement, ou est injoignable
    """
    configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
    if not configuration_reseaux.mobilizon_est_connecte():
        return

    jeton_mobilizon_valide(forcer=True)


def renouveler_les_jetons_mobilizon():
    """
    Renouvelle les jetons Mobilizon de tous les lieux qui ont le module
    « Réseaux sociaux ».
    / Renews the Mobilizon tokens of every venue with the social networks module.

    LOCALISATION : reseaux_sociaux/tasks.py
    Programmée dans TiBillet/celery.py (cron_renouveler_les_jetons_mobilizon, chaque
    jour à 4 h 15 UTC).

    Même boucle que renouveler_les_jetons_instagram : on saute `public` et les
    emplacements vides (WAITING_CONFIG). Un lieu en erreur est journalisé et n'empêche
    pas les suivants.
    / Same loop as renouveler_les_jetons_instagram.

    :return: None
    """
    lieux = (
        get_tenant_model()
        .objects.exclude(schema_name="public")
        .exclude(categorie=Client.WAITING_CONFIG)
    )
    for lieu in lieux:
        try:
            with tenant_context(lieu):
                le_module_est_actif = Configuration.get_solo().module_reseaux_sociaux
                if not le_module_est_actif:
                    continue
                renouveler_les_jetons_mobilizon_du_lieu()
        except Exception:
            # logger.exception garde la pile d'appels : Sentry la reçoit. Le message
            # d'ErreurMobilizon ne contient jamais un jeton.
            # / logger.exception keeps the traceback for Sentry. Never a token in it.
            logger.exception(
                f"renouveler_les_jetons_mobilizon : lieu {lieu.schema_name} en erreur"
            )


@app.task
def publier_une_annonce_maintenant(uuid_de_la_publication):
    """
    Publie tout de suite une annonce « prévue », sans attendre sa date.
    / Publishes a planned announcement right now, without waiting for its date.

    LOCALISATION : reseaux_sociaux/tasks.py

    FLUX : bouton « Publier maintenant » (PublicationAdmin.publier_maintenant, qui met
    la ligne à « prévue ») -> CETTE TÂCHE -> publier_une_annonce().
    Le schéma du lieu suit la tâche (tenant_schemas_celery).

    Pas de doublon avec cron_publier_les_annonces : publier_une_annonce() ne prend
    que l'état « prévue », sous verrou. Si le moteur l'a prise avant, cette tâche ne
    trouve rien et s'arrête.
    La publication tourne ici et non dans la requête : un carrousel Instagram peut
    dépasser le délai de 30 s de gunicorn, qui tuerait le worker en plein envoi.
    / No duplicate with the periodic task: only "planned" rows are taken, under lock.
    Runs here, not in the request: an Instagram carousel can exceed gunicorn's 30 s.

    :param uuid_de_la_publication: l'uuid de la Publication (str)
    :return: None
    """
    publier_une_annonce(uuid_de_la_publication)


@app.task(autoretry_for=(ErreurMobilizon,), max_retries=3, retry_backoff=True)
def synchroniser_la_copie_mobilizon(uuid_de_l_evenement):
    """
    Tient la copie Mobilizon de l'événement à jour.
    / Keeps the event's Mobilizon copy up to date.

    LOCALISATION : reseaux_sociaux/tasks.py

    FLUX : signal post_save de l'Event (reseaux_sociaux/signals.py) ->
    transaction.on_commit -> CETTE TÂCHE -> reseaux_sociaux/copie_mobilizon.py
    synchroniser_la_copie().
    Le schéma du lieu suit la tâche (tenant_schemas_celery).
    Une ErreurMobilizon est réessayée trois fois, avec un délai qui grandit.
    / Launched after commit by the post_save signal; retried 3 times on ErreurMobilizon.

    :param uuid_de_l_evenement: l'uuid de l'Event (str)
    :return: None
    """
    event = Event.objects.get(uuid=uuid_de_l_evenement)
    synchroniser_la_copie(event)


@app.task
def annuler_l_evenement_mobilizon(url_instance, identifiant):
    """
    Annule sur Mobilizon la copie d'un événement supprimé de Lespass.
    / Cancels on Mobilizon the copy of an event deleted from Lespass.

    LOCALISATION : reseaux_sociaux/tasks.py

    FLUX : signal pre_delete de l'Event (reseaux_sociaux/signals.py) ->
    transaction.on_commit -> CETTE TÂCHE.
    L'événement et sa Publication n'existent plus : le signal passe l'adresse de
    l'instance Mobilizon et l'id de la copie. Un échec n'a plus de ligne où s'écrire : il ne va que dans Sentry.
    / The event and its row are gone: a failure only goes to Sentry.

    :param url_instance: l'adresse de l'instance de la copie
    :param identifiant: l'id Mobilizon de la copie
    :return: None
    """
    jeton = jeton_mobilizon_valide()
    annuler_l_evenement(url_instance, jeton, identifiant)
