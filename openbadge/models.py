"""
Les badges d'un lieu, leurs attributions et les demandes de badge.
/ A venue's badges, their awards and the badge requests.

LOCALISATION : openbadge/models.py

Spec : TECH_DOC/SESSIONS/OPENBADGE/SPEC.md (§5.1)

- Badge : la définition, propre au lieu (« Cuisinier »).
- AttributionDeBadge : telle personne a reçu tel badge. Gardée à vie.
- DemandeDeBadge : une personne a cliqué « Je veux ce badge » dans « Mon compte ».

Les sources qui donnent un badge (produit, événement, tâche, planning, ressource)
portent un champ `badges_a_donner` vers Badge, dans leur propre app.
/ The sources that give a badge carry a `badges_a_donner` field, in their own app.
"""

from uuid import uuid4

from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models
from django.utils.translation import gettext_lazy as _
from django.utils.translation import pgettext_lazy

# À l'écran, un Badge s'appelle « Groupe » (module « Groupes et reconnaissance »). Le code
# garde le mot « badge ». Le mot « Groupe » seul sert ailleurs dans le projet (groupes de
# ressources, groupes Django) : ici, il passe par le contexte « openbadge » :
# pgettext_lazy("openbadge", "Groupe").
# / On screen, a Badge is called "Groupe". The code keeps "badge". Use the "openbadge" context.

# Une couleur au format #RRGGBB, comme le donne un sélecteur de couleur.
# / A #RRGGBB colour, as given by a colour picker.
valider_la_couleur_hexadecimale = RegexValidator(
    regex=r"^#[0-9A-Fa-f]{6}$",
    message=_("La couleur doit avoir la forme #RRGGBB, par exemple #2E7D32."),
)


class Badge(models.Model):
    """
    Un badge du lieu : une reconnaissance qu'on donne aux personnes.
    Exemples : « Cuisinier », « Stagiaire », « Adhérent ».
    / A venue badge: a recognition given to people.

    LOCALISATION : openbadge/models.py

    Le nom sert aussi d'étiquette Ghost et de nom de liste Brevo (openbadge/tasks.py).
    / The name is also the Ghost label and the Brevo list name.
    """

    uuid = models.UUIDField(
        primary_key=True,
        default=uuid4,
        editable=False,
        verbose_name=_("Identifiant"),
    )

    nom = models.CharField(
        max_length=100,
        unique=True,
        verbose_name=_("Nom du groupe"),
        help_text=_(
            "Par exemple : « Cuisinier », « Stagiaire ». "
            "C'est aussi le nom de l'étiquette Ghost et de la liste Brevo."
        ),
    )

    description = models.TextField(
        blank=True,
        default="",
        verbose_name=_("Description"),
        help_text=_("Ce que reconnaît ce groupe. Affichée dans « Mon compte »."),
    )

    couleur = models.CharField(
        max_length=7,
        default="#2E7D32",
        validators=[valider_la_couleur_hexadecimale],
        verbose_name=_("Couleur"),
        help_text=_(
            "La couleur de la pastille, sur le planning et dans « Mon compte »."
        ),
    )

    peut_etre_reclame = models.BooleanField(
        default=False,
        verbose_name=_("Ouvert aux demandes de reconnaissance"),
        help_text=_(
            "Si coché, chaque personne voit ce groupe dans « Mon compte » et peut demander à y être reconnue. "
            "Un admin accepte ou refuse la demande."
        ),
    )

    # Rempli au premier envoi vers Brevo (openbadge/tasks.py) : l'id de la liste
    # Brevo qui porte le nom de ce badge. Vide = la liste n'existe pas encore.
    # / Set on the first Brevo push: the id of the Brevo list named after this badge.
    brevo_list_id = models.PositiveIntegerField(
        null=True,
        blank=True,
        editable=False,
        verbose_name=_("Liste Brevo"),
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name=_("Créé le"),
    )

    class Meta:
        verbose_name = pgettext_lazy("openbadge", "Groupe")
        verbose_name_plural = _("Groupes")
        ordering = ["nom"]

    def __str__(self):
        return self.nom


class AttributionDeBadge(models.Model):
    """
    Une personne a reçu un badge. Le badge est gardé à vie : rien ne le retire tout seul.
    / A person received a badge. Kept for life: nothing removes it automatically.

    LOCALISATION : openbadge/models.py

    Créée par openbadge/services.py (attribuer_un_badge) ou par l'inline « Badges »
    de la fiche utilisateur dans l'admin. Dans les deux cas, le post_save de
    openbadge/signals.py lance l'envoi vers Brevo et Ghost.
    / Created by the service or by the admin inline. Both go through the post_save signal.
    """

    # D'où vient le badge. / Where the badge comes from.
    ADMIN = "AD"
    DEMANDE = "DE"
    ADHESION = "AH"
    BILLET = "BI"
    BENEVOLAT = "BE"
    RESSOURCE = "RE"
    ORIGINE_CHOICES = [
        (ADMIN, _("Ajouté par un admin")),
        (DEMANDE, _("Demande acceptée")),
        (ADHESION, _("Adhésion")),
        (BILLET, _("Billet")),
        (BENEVOLAT, _("Bénévolat")),
        (RESSOURCE, _("Réservation de ressource")),
    ]

    uuid = models.UUIDField(
        primary_key=True,
        default=uuid4,
        editable=False,
        verbose_name=_("Identifiant"),
    )

    # PROTECT : un badge déjà donné ne se supprime pas par accident.
    # / PROTECT: a badge already given cannot be deleted by accident.
    badge = models.ForeignKey(
        Badge,
        on_delete=models.PROTECT,
        related_name="attributions",
        verbose_name=pgettext_lazy("openbadge", "Groupe"),
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="attributions_de_badges",
        verbose_name=_("Personne"),
    )

    attribue_le = models.DateTimeField(
        auto_now_add=True,
        verbose_name=_("Ajouté le"),
    )

    origine = models.CharField(
        max_length=2,
        choices=ORIGINE_CHOICES,
        default=ADMIN,
        verbose_name=_("Origine"),
    )

    # Un texte lisible : « Tâche Cuisine, 12/12/2026 ». Il deviendra plus tard la
    # « preuve » (evidence) d'un OpenBadge.
    # / A readable text. Later, the OpenBadge evidence.
    detail_de_l_origine = models.CharField(
        max_length=255,
        blank=True,
        default="",
        verbose_name=_("Détail de l'origine"),
    )

    attribue_par = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="badges_attribues",
        verbose_name=_("Ajouté par"),
    )

    class Meta:
        verbose_name = _("Groupe rejoint")
        verbose_name_plural = _("Groupes rejoints")
        ordering = ["-attribue_le"]
        constraints = [
            models.UniqueConstraint(
                fields=["badge", "user"],
                name="openbadge_une_attribution_par_badge_et_personne",
            ),
        ]

    def __str__(self):
        return f"{self.badge.nom} · {self.user.email}"


class DemandeDeBadge(models.Model):
    """
    « Je veux ce badge » : une personne demande un badge ouvert à la demande.
    Un admin l'accepte (le badge est donné) ou la refuse.
    / "I want this badge": a request that an admin accepts or refuses.

    LOCALISATION : openbadge/models.py

    FLUX :
    1. « Mon compte » → POST /my_account/openbadges/<uuid>/demander/ (BaseBillet/views.py)
    2. Mail immédiat aux admins (openbadge/tasks.py) + ligne dans le récap du matin
    3. Admin « Demandes de badge » → action Accepter ou Refuser (Administration/admin/openbadge.py)
    """

    EN_ATTENTE = "EA"
    ACCEPTEE = "AC"
    REFUSEE = "RF"
    STATUT_CHOICES = [
        (EN_ATTENTE, _("En attente")),
        (ACCEPTEE, _("Acceptée")),
        (REFUSEE, _("Refusée")),
    ]

    uuid = models.UUIDField(
        primary_key=True,
        default=uuid4,
        editable=False,
        verbose_name=_("Identifiant"),
    )

    badge = models.ForeignKey(
        Badge,
        on_delete=models.CASCADE,
        related_name="demandes",
        verbose_name=pgettext_lazy("openbadge", "Groupe"),
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="demandes_de_badges",
        verbose_name=_("Personne"),
    )

    statut = models.CharField(
        max_length=2,
        choices=STATUT_CHOICES,
        default=EN_ATTENTE,
        verbose_name=_("Statut"),
    )

    created_at = models.DateTimeField(
        auto_now_add=True,
        verbose_name=_("Demandé le"),
    )

    traitee_le = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name=_("Traitée le"),
    )

    traitee_par = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="demandes_de_badges_traitees",
        verbose_name=_("Traitée par"),
    )

    class Meta:
        verbose_name = _("Demande de reconnaissance")
        verbose_name_plural = _("Demandes de reconnaissance")
        ordering = ["-created_at"]
        constraints = [
            # Une seule demande EN ATTENTE par personne et par badge. Une demande
            # refusée n'empêche pas d'en refaire une.
            # / One PENDING request per person and badge. A refused one does not block.
            models.UniqueConstraint(
                fields=["badge", "user"],
                condition=models.Q(statut="EA"),
                name="openbadge_une_demande_en_attente_par_badge_et_personne",
            ),
        ]

    def __str__(self):
        return f"{self.badge.nom} · {self.user.email}"
