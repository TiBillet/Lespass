"""
La tâche périodique qui publie les annonces dues, dans tous les lieux.
/ The periodic task that publishes the due announcements, in every venue.

LOCALISATION : reseaux_sociaux/tasks.py

FLUX : celery beat (toutes les 10 minutes) -> TiBillet/celery.py cron_publier_les_annonces
-> publier_les_annonces_dues() -> un passage par lieu (publier_les_annonces_dues_du_lieu)
-> reseaux_sociaux/publication.py publier_une_annonce(), une Publication à la fois.

Après un changement de ce fichier, redémarrer lespass_celery : le worker garde
l'ancien code en mémoire.
/ After changing this file, restart lespass_celery.

Spécification : TECH_DOC/SESSIONS/RESEAUX_SOCIAUX/SPEC.md (§7.7)
"""

import logging

from django.utils import timezone
from django_tenants.utils import get_tenant_model, tenant_context

from BaseBillet.models import Configuration
from Customers.models import Client
from reseaux_sociaux.models import Publication
from reseaux_sociaux.publication import publier_une_annonce

logger = logging.getLogger(__name__)


def publier_les_annonces_dues_du_lieu():
    """
    Publie les annonces du lieu courant dont la date est passée (dans un tenant_context).
    / Publishes the current venue's due announcements (call inside a tenant_context).

    LOCALISATION : reseaux_sociaux/tasks.py

    Les Publication « prévues » dont la date est passée, de la plus ancienne à la plus
    récente, une par une. Chacune a sa propre transaction et son propre verrou
    (voir publier_une_annonce). Une erreur inattendue sur l'une est journalisée,
    puis on passe à la suivante.
    / Due planned Publications, oldest first, one at a time.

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
        # Une annonce qui plante ne bloque pas les suivantes du lieu. Sa transaction
        # est annulée : elle reste « prévue » et sera retentée au prochain passage.
        # logger.exception garde la pile d'appels pour Sentry ; le message ne cite
        # que l'uuid de la Publication, jamais un jeton.
        # / A crashing announcement does not block the next ones. It stays planned.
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
