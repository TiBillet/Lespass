from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class OpenbadgeConfig(AppConfig):
    """
    App openbadge : les badges qu'un lieu donne aux personnes (« Cuisinier », « Stagiaire »).
    / openbadge app: the badges a venue gives to people.

    LOCALISATION : openbadge/apps.py

    App de lieu : chaque lieu a ses propres badges.
    Spec : TECH_DOC/SESSIONS/OPENBADGE/SPEC.md
    / Tenant app: each venue has its own badges.
    """

    default_auto_field = "django.db.models.BigAutoField"
    name = "openbadge"
    verbose_name = _("Groupes et reconnaissance")

    def ready(self):
        # Import à effet de bord : il branche les signaux qui donnent les badges
        # et qui lancent l'envoi vers Brevo et Ghost (openbadge/signals.py).
        # Le nom n'est jamais lu : ne pas le supprimer.
        # / Side-effect import: wires the badge signals. Never remove it.
        import openbadge.signals  # noqa: F401
