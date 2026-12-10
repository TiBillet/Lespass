# laboutik/tasks.py
# Taches Celery pour l'app LaBoutik.
# Celery tasks for the LaBoutik app.
#
# Import des taches d'impression pour que Celery autodiscover les trouve.
# Les taches sont definies dans laboutik/printing/tasks.py mais Celery
# ne scanne que laboutik/tasks.py (pas les sous-modules).
# / Import printing tasks so Celery autodiscover finds them.
# Tasks are defined in laboutik/printing/tasks.py but Celery
# only scans laboutik/tasks.py (not submodules).
#
# Les clotures de caisse (J, H, M, A) et leurs e-mails sont des taches de
# `comptabilite/tasks.py`, planifiees par `TiBillet/celery.py`
# (cron_clotures_automatiques).
# / Register closures and their e-mails are comptabilite/tasks.py tasks.
from laboutik.printing.tasks import imprimer_async, imprimer_commande  # noqa: F401


import logging
import smtplib

from django.utils.translation import activate
from django.utils.translation import gettext as _

from TiBillet.celery import app

logger = logging.getLogger(__name__)


@app.task(
    autoretry_for=(smtplib.SMTPException, ConnectionError, TimeoutError),
    retry_backoff=True,
    retry_backoff_max=600,
    max_retries=6,
)
def envoyer_l_invitation_au_responsable_de_caisse(email_du_responsable, url_de_connexion):
    """
    Envoie le mail d'invitation à un responsable de caisse tout juste créé.
    / Sends the invitation e-mail to a freshly created register manager.

    LOCALISATION : laboutik/tasks.py

    Appelée par l'admin des responsables de caisse (Administration/admin/laboutik.py),
    après l'enregistrement (`transaction.on_commit`). Le lien mène à la connexion du
    lieu (/connexion/) : guichet commun, code reçu par mail, puis retour sur le lieu.
    Pas de code ni de lien magique dans ce mail.
    / Called by the managers admin after commit. The link leads to the venue login.

    Tourne dans le schéma du lieu (tenant-schemas-celery) : Configuration est celle
    du lieu.
    / Runs in the venue schema.

    :param email_du_responsable: str
    :param url_de_connexion: str, https://<domaine du lieu>/connexion/
    """
    from BaseBillet.models import Configuration
    from BaseBillet.tasks import CeleryMailerClass

    configuration_du_lieu = Configuration.get_solo()
    activate(configuration_du_lieu.language)
    nom_du_lieu = configuration_du_lieu.organisation or "TiBillet"

    # Jamais l'adresse entière dans les logs : le domaine suffit au diagnostic.
    # / Never the full address in logs.
    domaine_de_l_email = str(email_du_responsable).split("@")[-1]
    logger.info(f"Invitation responsable de caisse : adresse @{domaine_de_l_email}")

    mail = CeleryMailerClass(
        email_du_responsable,
        _("%(nom_du_lieu)s : vous êtes responsable de caisse") % {"nom_du_lieu": nom_du_lieu},
        template="emails/invitation_responsable_caisse.html",
        context={
            "organisation": nom_du_lieu,
            "url_de_connexion": url_de_connexion,
        },
    )
    mail.send()
