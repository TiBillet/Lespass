"""
Modèles de l'app reseaux_sociaux.
/ Models of the reseaux_sociaux app.

LOCALISATION : reseaux_sociaux/models.py

Quatre modèles :
- ConfigurationReseauxSociaux : les comptes connectés et le rythme des publications (un par lieu) ;
- FicheReseauxSociaux : un compte à mentionner dans un texte (un artiste, un partenaire) ;
- PreparationCommunication : les textes et images préparés pour un événement ;
- Publication : une publication prévue, faite ou en échec.
"""

from datetime import time
from uuid import uuid4

from django.db import models
from django.utils.translation import gettext_lazy as _
from solo.models import SingletonModel

from root_billet.utils import fernet_decrypt, fernet_encrypt


class ConfigurationReseauxSociaux(SingletonModel):
    """
    Comptes Mastodon et Instagram du lieu, et rythme des publications.
    / The venue's Mastodon and Instagram accounts, and the publishing schedule.

    Les jetons sont chiffrés avec Fernet, comme GhostConfig. On ne lit et n'écrit
    jamais `mastodon_jeton` ou `instagram_jeton` directement : on passe par les
    méthodes get_jeton_* et set_jeton_*.
    Les heures sont des heures locales du lieu.
    """

    # --- Mastodon ---
    mastodon_url_instance = models.URLField(
        blank=True, null=True, verbose_name=_("Adresse de l'instance Mastodon")
    )
    # Jeton chiffré. / Encrypted token.
    mastodon_jeton = models.CharField(
        max_length=500,
        blank=True,
        null=True,
        verbose_name=_("Jeton Mastodon (chiffré)"),
    )
    # Forme "@nom@instance". / Form "@name@instance".
    mastodon_nom_du_compte = models.CharField(
        max_length=200, blank=True, null=True, verbose_name=_("Nom du compte Mastodon")
    )
    mastodon_limite_de_caracteres = models.PositiveIntegerField(
        default=500, verbose_name=_("Limite de caractères Mastodon")
    )

    # --- Instagram ---
    instagram_identifiant_utilisateur = models.CharField(
        max_length=100,
        blank=True,
        null=True,
        verbose_name=_("Identifiant utilisateur Instagram"),
    )
    # Sans "@". / Without "@".
    instagram_nom_du_compte = models.CharField(
        max_length=200, blank=True, null=True, verbose_name=_("Nom du compte Instagram")
    )
    # Jeton chiffré. / Encrypted token.
    instagram_jeton = models.CharField(
        max_length=1000,
        blank=True,
        null=True,
        verbose_name=_("Jeton Instagram (chiffré)"),
    )
    instagram_jeton_obtenu_le = models.DateTimeField(
        blank=True, null=True, verbose_name=_("Jeton Instagram obtenu le")
    )
    instagram_renouvellement_echoue_le = models.DateTimeField(
        blank=True,
        null=True,
        verbose_name=_("Dernier renouvellement Instagram échoué le"),
    )

    # --- Rythme (heure locale du lieu) ---
    jours_avant_le_post = models.PositiveSmallIntegerField(
        default=7, verbose_name=_("Jours avant l'événement pour le post")
    )
    heure_du_post = models.TimeField(
        default=time(12, 0), verbose_name=_("Heure du post")
    )
    heure_story_veille = models.TimeField(
        default=time(16, 0), verbose_name=_("Heure de la story de la veille")
    )
    heure_story_jour_j = models.TimeField(
        default=time(10, 0), verbose_name=_("Heure de la story du jour J")
    )
    heure_relance_mastodon = models.TimeField(
        default=time(10, 0), verbose_name=_("Heure de la relance Mastodon")
    )

    # --- Modèles de texte ---
    # Variables : {nom} {date} {heure} {lieu} {lien} {mentions} {description_courte}
    # {description_longue}. Elles sont remplacées par reseaux_sociaux/textes.py.
    # / Variables replaced by reseaux_sociaux/textes.py.
    modele_texte_instagram = models.TextField(
        default=_(
            "{nom}\n{date} à {heure} — {lieu}\n\n{description_courte}\n\n{mentions}"
            "\n\nInfos et billets : lien dans la bio."
        ),
        blank=True,
        verbose_name=_("Modèle de texte Instagram"),
    )
    modele_texte_mastodon = models.TextField(
        default=_(
            "{nom}\n{date} à {heure} — {lieu}\n\n{description_courte}\n\n{mentions}\n{lien}"
        ),
        blank=True,
        verbose_name=_("Modèle de texte Mastodon"),
    )
    modele_texte_relance_mastodon = models.TextField(
        default=_("C'est aujourd'hui ! {nom}, {heure} — {lieu}\n{mentions}\n{lien}"),
        blank=True,
        verbose_name=_("Modèle de texte de relance Mastodon"),
    )

    class Meta:
        verbose_name = _("Configuration des réseaux sociaux")

    def __str__(self):
        return str(_("Configuration des réseaux sociaux"))

    def get_jeton_mastodon(self):
        """Jeton Mastodon en clair, ou None. / Plain Mastodon token, or None."""
        if not self.mastodon_jeton:
            return None
        return fernet_decrypt(self.mastodon_jeton)

    def set_jeton_mastodon(self, jeton_en_clair):
        """Chiffre le jeton. Ne sauvegarde PAS. / Encrypts the token. Does NOT save."""
        self.mastodon_jeton = fernet_encrypt(jeton_en_clair)

    def get_jeton_instagram(self):
        """Jeton Instagram en clair, ou None. / Plain Instagram token, or None."""
        if not self.instagram_jeton:
            return None
        return fernet_decrypt(self.instagram_jeton)

    def set_jeton_instagram(self, jeton_en_clair):
        """Chiffre le jeton. Ne sauvegarde PAS. / Encrypts the token. Does NOT save."""
        self.instagram_jeton = fernet_encrypt(jeton_en_clair)

    def mastodon_est_connecte(self):
        """Vrai si l'adresse de l'instance et le jeton sont présents. / True if URL and token are set."""
        return bool(self.mastodon_url_instance and self.mastodon_jeton)

    def instagram_est_connecte(self):
        """Vrai si l'identifiant et le jeton sont présents. / True if user id and token are set."""
        return bool(self.instagram_identifiant_utilisateur and self.instagram_jeton)


class FicheReseauxSociaux(models.Model):
    """
    Un compte à mentionner dans les textes (artiste, partenaire).
    / An account to mention in texts (artist, partner).
    """

    nom = models.CharField(max_length=200, verbose_name=_("Nom"))
    # Sans "@". / Without "@".
    instagram = models.CharField(
        max_length=200, blank=True, verbose_name=_("Compte Instagram")
    )
    # Forme "nom@instance", sans "@" de tête. / Form "name@instance", no leading "@".
    mastodon = models.CharField(
        max_length=300, blank=True, verbose_name=_("Compte Mastodon")
    )

    class Meta:
        ordering = ["nom"]
        verbose_name = _("Fiche réseaux sociaux")
        verbose_name_plural = _("Fiches réseaux sociaux")

    def __str__(self):
        return self.nom


class PreparationCommunication(models.Model):
    """
    Textes et images préparés pour un événement. Un seul par événement.
    / Texts and images prepared for an event. One per event.
    """

    event = models.OneToOneField(
        "BaseBillet.Event",
        on_delete=models.CASCADE,
        related_name="preparation_communication",
        verbose_name=_("Événement"),
    )
    texte_instagram = models.TextField(blank=True, verbose_name=_("Texte Instagram"))
    texte_mastodon = models.TextField(blank=True, verbose_name=_("Texte Mastodon"))
    texte_relance_mastodon = models.TextField(
        blank=True, verbose_name=_("Texte de relance Mastodon")
    )
    comptes_a_mentionner = models.ManyToManyField(
        FicheReseauxSociaux, blank=True, verbose_name=_("Comptes à mentionner")
    )
    image_post = models.ImageField(
        upload_to="reseaux_sociaux/remplacements/",
        blank=True,
        null=True,
        verbose_name=_("Image du post"),
    )
    image_story = models.ImageField(
        upload_to="reseaux_sociaux/remplacements/",
        blank=True,
        null=True,
        verbose_name=_("Image de la story"),
    )

    class Meta:
        verbose_name = _("Préparation de communication")
        verbose_name_plural = _("Préparations de communication")

    def __str__(self):
        return str(self.event)


class Publication(models.Model):
    """
    Une publication prévue, faite ou en échec, sur un réseau.
    / A planned, done or failed publication on one network.
    """

    RESEAU_INSTAGRAM = "instagram"
    RESEAU_MASTODON = "mastodon"
    CHOIX_RESEAU = [
        (RESEAU_INSTAGRAM, "Instagram"),
        (RESEAU_MASTODON, "Mastodon"),
    ]

    FORMAT_POST = "post"
    FORMAT_STORY = "story"
    CHOIX_FORMAT = [
        (FORMAT_POST, _("Post")),
        (FORMAT_STORY, _("Story")),
    ]

    MOMENT_AVANT = "avant"
    MOMENT_VEILLE = "veille"
    MOMENT_JOUR_J = "jour_j"
    CHOIX_MOMENT = [
        (MOMENT_AVANT, _("Avant l'événement")),
        (MOMENT_VEILLE, _("La veille")),
        (MOMENT_JOUR_J, _("Le jour J")),
    ]

    # « En cours » : la tâche de publication a pris l'annonce et appelle le réseau.
    # Une annonce restée « En cours » (worker arrêté pendant l'appel) n'est jamais
    # reprise automatiquement : elle a peut-être été publiée (voir
    # reseaux_sociaux/publication.py).
    # / "In progress": the task took the announcement and is calling the network.
    # Never retried automatically: it may already have been published.
    ETAT_PREVUE = "prevue"
    ETAT_EN_COURS = "en_cours"
    ETAT_PUBLIEE = "publiee"
    ETAT_ECHEC = "echec"
    CHOIX_ETAT = [
        (ETAT_PREVUE, _("Prévue")),
        (ETAT_EN_COURS, _("En cours")),
        (ETAT_PUBLIEE, _("Publiée")),
        (ETAT_ECHEC, _("Échec")),
    ]

    uuid = models.UUIDField(primary_key=True, default=uuid4, editable=False)
    event = models.ForeignKey(
        "BaseBillet.Event",
        on_delete=models.CASCADE,
        related_name="publications_reseaux_sociaux",
        verbose_name=_("Événement"),
    )
    reseau = models.CharField(
        max_length=20, choices=CHOIX_RESEAU, verbose_name=_("Réseau")
    )
    format = models.CharField(
        max_length=10, choices=CHOIX_FORMAT, verbose_name=_("Format")
    )
    moment = models.CharField(
        max_length=10, choices=CHOIX_MOMENT, verbose_name=_("Moment")
    )
    date_prevue = models.DateTimeField(verbose_name=_("Date prévue"))
    etat = models.CharField(
        max_length=10, choices=CHOIX_ETAT, default=ETAT_PREVUE, verbose_name=_("État")
    )
    url = models.URLField(
        max_length=500, blank=True, verbose_name=_("Adresse de la publication")
    )
    identifiant_sur_le_reseau = models.CharField(
        max_length=200, blank=True, verbose_name=_("Identifiant sur le réseau")
    )
    message_d_erreur = models.TextField(blank=True, verbose_name=_("Message d'erreur"))
    traitee_le = models.DateTimeField(
        blank=True, null=True, verbose_name=_("Traitée le")
    )
    creee_le = models.DateTimeField(auto_now_add=True, verbose_name=_("Créée le"))

    class Meta:
        ordering = ["date_prevue"]
        verbose_name = _("Publication")
        verbose_name_plural = _("Publications")

    def __str__(self):
        return f"{self.reseau} {self.format} {self.moment} - {self.event}"
