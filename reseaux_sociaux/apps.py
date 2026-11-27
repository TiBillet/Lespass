from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class ReseauxSociauxConfig(AppConfig):
    """
    App reseaux_sociaux : annonce les événements sur Instagram et Mastodon.
    / reseaux_sociaux app: announces events on Instagram and Mastodon.

    LOCALISATION : reseaux_sociaux/apps.py

    App de tenant : chaque lieu a sa propre configuration, ses fiches et ses publications.
    / Tenant app: each venue has its own configuration, cards and publications.
    """

    default_auto_field = "django.db.models.BigAutoField"
    name = "reseaux_sociaux"
    verbose_name = _("Réseaux sociaux")
