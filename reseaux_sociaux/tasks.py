"""
Les tâches périodiques des réseaux sociaux, dans tous les lieux : publier les annonces
dues, et renouveler les jetons Instagram.
/ The social networks periodic tasks, in every venue: publish the due announcements,
and renew the Instagram tokens.

LOCALISATION : reseaux_sociaux/tasks.py

FLUX DE LA PUBLICATION : celery beat (toutes les 10 minutes) -> TiBillet/celery.py
cron_publier_les_annonces -> publier_les_annonces_dues() -> un passage par lieu
(publier_les_annonces_dues_du_lieu) -> reseaux_sociaux/publication.py
publier_une_annonce(), une Publication à la fois.

FLUX DU RENOUVELLEMENT : celery beat (chaque jour à 4 h UTC) -> TiBillet/celery.py
cron_renouveler_les_jetons_instagram -> renouveler_les_jetons_instagram() -> un passage
par lieu (renouveler_les_jetons_instagram_du_lieu) -> reseaux_sociaux/instagram.py
renouveler_le_jeton().

Après un changement de ce fichier, redémarrer lespass_celery : le worker garde
l'ancien code en mémoire.
/ After changing this file, restart lespass_celery.

Spécification : TECH_DOC/SESSIONS/RESEAUX_SOCIAUX/SPEC.md (§7.7)
"""

import logging
from datetime import timedelta

from django.db import connection
from django.utils import timezone
from django_tenants.utils import get_tenant_model, tenant_context

from BaseBillet.models import Configuration
from Customers.models import Client
from reseaux_sociaux.instagram import ErreurInstagram, renouveler_le_jeton
from reseaux_sociaux.models import ConfigurationReseauxSociaux, Publication
from reseaux_sociaux.publication import publier_une_annonce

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
