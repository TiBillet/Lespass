"""
Le journal des alertes pour les admins du lieu.
/ The alert log for the venue admins.

LOCALISATION : alertes/models.py

Une alerte dit à l'admin du lieu qu'un problème l'attend, et qu'il est seul à pouvoir
le régler (exemple : Brevo refuse la clé API du lieu).

FLUX :
1. Un module appelle alertes.services.signaler_aux_admins(code, detail, lien).
2. Le récap du matin (Administration/recap_quotidien.py, _rubrique_alertes) montre
   les alertes pas encore envoyées.
3. Une fois le mail parti, les alertes passent à envoyee_dans_le_recap=True.

Spec : TECH_DOC/SESSIONS/ALERTES_ADMIN/SPEC.md
/ A module reports, the morning recap shows unsent alerts, then marks them as sent.
"""

from uuid import uuid4

from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _


class CodeAlerte(models.TextChoices):
    """
    Les types d'alerte. Le libellé est le texte montré aux admins, dans le récap et
    dans l'admin. Il est écrit en français, puis traduit dans la langue du lieu.
    / The alert types. The label is the text shown to the admins (French msgid).

    Ces choix ne sont PAS posés sur le champ Alerte.code : ajouter un code ne doit pas
    demander une migration sur les ~500 schémas des lieux. Alerte.libelle() lit le
    libellé ici.
    / Not set as field choices: a new code must not need a migration on every schema.
    """

    BREVO_CLE_REFUSEE = (
        "BREVO_CLE_REFUSEE",
        _(
            "Brevo refuse la connexion : les nouveaux adhérents ne sont plus envoyés à "
            "Brevo. Vérifiez la clé API. Pour la changer, supprimez les réglages Brevo, "
            "puis saisissez la nouvelle clé."
        ),
    )


class Alerte(models.Model):
    """
    Une alerte : un problème signalé une ou plusieurs fois.
    / An alert: a problem reported one or more times.

    LOCALISATION : alertes/models.py

    Une ligne regroupe les signalements d'un même code tant qu'elle n'est pas envoyée
    dans le récap. Après l'envoi, le signalement suivant ouvre une nouvelle ligne.
    Le journal garde ainsi l'historique : une ligne par code et par récap.
    / One row groups the reports of one code until the recap sends it.
    """

    uuid = models.UUIDField(primary_key=True, default=uuid4, editable=False)

    # Un code de CodeAlerte. Pas de `choices` ici (voir CodeAlerte).
    # / A CodeAlerte code. No `choices` here (see CodeAlerte).
    code = models.CharField(
        max_length=50, db_index=True, verbose_name=_("Type d'alerte")
    )

    # Le message technique du DERNIER signalement. Jamais d'e-mail d'adhérent :
    # le code qui signale choisit ce qu'il écrit ici.
    # / The technical message of the LAST report. Never a member's e-mail.
    detail = models.TextField(
        blank=True, default="", verbose_name=_("Détail technique")
    )

    nombre = models.PositiveIntegerField(default=1, verbose_name=_("Nombre de fois"))

    # signaler_aux_admins écrit ces deux dates lui-même, avec un seul timezone.now().
    # Le default ne sert qu'aux créations faites ailleurs (tests, shell).
    # / signaler_aux_admins writes both dates itself; the default is for other creations.
    # / default=timezone.now, not auto_now_add: tests freeze timezone.now.
    premiere_le = models.DateTimeField(
        default=timezone.now, verbose_name=_("Première fois le")
    )
    derniere_le = models.DateTimeField(
        default=timezone.now, verbose_name=_("Dernière fois le")
    )

    # Un CHEMIN dans l'admin du lieu (« /admin/BaseBillet/brevoconfig/ »), pas une
    # adresse complète : le récap ajoute « https://<domaine du lieu> » devant.
    # Vide = la liste des alertes.
    # / A PATH in the venue admin; the recap adds the domain. Empty = the alert list.
    lien = models.CharField(
        max_length=300, blank=True, default="", verbose_name=_("Page à ouvrir")
    )

    envoyee_dans_le_recap = models.BooleanField(
        default=False, db_index=True, verbose_name=_("Envoyée dans le récap")
    )

    class Meta:
        ordering = ["-derniere_le"]
        verbose_name = _("Alerte")
        verbose_name_plural = _("Alertes")

    def __str__(self):
        return self.libelle()

    def libelle(self):
        """
        Le texte du code, traduit dans la langue active.
        Un code qui n'existe plus dans CodeAlerte est rendu tel quel : une vieille
        ligne ne doit pas faire planter le récap.
        / The code's text, translated. An unknown code is returned as is.
        """
        codes_connus = CodeAlerte.values
        if self.code not in codes_connus:
            return self.code
        return str(CodeAlerte(self.code).label)
