from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class AlertesConfig(AppConfig):
    """
    App alertes : le journal des problèmes que l'admin du lieu doit régler.
    / alertes app: the log of problems the venue admin has to fix.

    LOCALISATION : alertes/apps.py

    App de lieu : chaque lieu a ses propres alertes.
    Un module signale un problème avec alertes.services.signaler_aux_admins().
    Le récap du matin (Administration/recap_quotidien.py) envoie les alertes aux admins.
    Spec : TECH_DOC/SESSIONS/ALERTES_ADMIN/SPEC.md
    / Tenant app. A module reports with signaler_aux_admins(); the morning recap sends them.
    """

    default_auto_field = "django.db.models.BigAutoField"
    name = "alertes"
    verbose_name = _("Alertes")
