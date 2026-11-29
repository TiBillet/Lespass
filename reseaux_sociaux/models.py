"""
Modèles de l'app reseaux_sociaux.
/ Models of the reseaux_sociaux app.

LOCALISATION : reseaux_sociaux/models.py

Trois modèles :
- ConfigurationReseauxSociaux : les comptes connectés et le rythme des publications (un par lieu) ;
- PreparationCommunication : les textes, les comptes à mentionner et les images préparés
  pour un événement ;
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

    Les jetons et la clé secrète de l'app Instagram sont chiffrés avec Fernet, comme
    GhostConfig. On ne lit et n'écrit jamais `mastodon_jeton`, `instagram_jeton` ou
    `instagram_cle_secrete_de_l_app` directement : on passe par les méthodes get_* et set_*.

    Chaque lieu crée sa propre app Instagram chez Meta : une app partagée par tous les
    lieux partagerait aussi son quota d'appels, et Meta pourrait la fermer.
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
    # L'app Instagram du lieu, créée dans la console Meta. C'est l'« ID de l'app
    # Instagram » du cas d'utilisation Instagram, PAS l'ID de l'app Meta.
    # / The venue's own Instagram app: the "Instagram app ID", not the Meta App ID.
    instagram_id_de_l_app = models.CharField(
        max_length=100,
        blank=True,
        null=True,
        verbose_name=_("ID de l'app Instagram"),
    )
    # Clé secrète chiffrée. / Encrypted secret.
    instagram_cle_secrete_de_l_app = models.CharField(
        max_length=500,
        blank=True,
        null=True,
        verbose_name=_("Clé secrète de l'app Instagram (chiffrée)"),
    )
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

    # --- Images envoyées à Instagram (reseaux_sociaux/images.py) ---
    # Recadrer : l'image remplit le cadre, ses bords sont coupés.
    # Flou : l'image tient entière dans le cadre ; les bandes vides montrent la même
    # image, agrandie et floutée, comme la galerie de la page événement.
    # / Crop: fills the frame, edges cut. Blur: whole image on a blurred copy of itself.
    # Mêmes valeurs que reseaux_sociaux/images.py (MODE_RECADRER, MODE_FLOU).
    # / Same values as reseaux_sociaux/images.py.
    MODE_RECADRER = "recadrer"
    MODE_FLOU = "flou"
    CHOIX_DU_MODE_DES_IMAGES = [
        (MODE_RECADRER, _("Recadrer l'image pour remplir le cadre")),
        (MODE_FLOU, _("Garder l'image entière, sur un fond flouté")),
    ]
    mode_des_images = models.CharField(
        max_length=10,
        choices=CHOIX_DU_MODE_DES_IMAGES,
        default=MODE_FLOU,
        verbose_name=_("Mise en forme des images par défaut"),
        help_text=_(
            "Pour les posts (4:5) et les stories (9:16) Instagram. « Recadrer » coupe "
            "les bords d'une image trop large ou trop haute. « Fond flouté » garde "
            "l'image entière, portrait comme paysage, et remplit les bandes vides "
            "avec la même image floutée. C'est le choix de départ de chaque nouvel "
            "évènement : il se change dans l'onglet « Réseaux sociaux » de l'évènement."
        ),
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

    def get_cle_secrete_de_l_app_instagram(self):
        """Clé secrète de l'app Instagram en clair, ou None. / Plain app secret, or None."""
        if not self.instagram_cle_secrete_de_l_app:
            return None
        return fernet_decrypt(self.instagram_cle_secrete_de_l_app)

    def set_cle_secrete_de_l_app_instagram(self, cle_secrete_en_clair):
        """Chiffre la clé secrète. Ne sauvegarde PAS. / Encrypts the secret. Does NOT save."""
        self.instagram_cle_secrete_de_l_app = fernet_encrypt(cle_secrete_en_clair)

    def app_instagram_est_renseignee(self):
        """Vrai si l'ID et la clé secrète de l'app sont présents. / True if app id and secret are set."""
        return bool(self.instagram_id_de_l_app and self.instagram_cle_secrete_de_l_app)

    def mastodon_est_connecte(self):
        """Vrai si l'adresse de l'instance et le jeton sont présents. / True if URL and token are set."""
        return bool(self.mastodon_url_instance and self.mastodon_jeton)

    def instagram_est_connecte(self):
        """Vrai si l'identifiant et le jeton sont présents. / True if user id and token are set."""
        return bool(self.instagram_identifiant_utilisateur and self.instagram_jeton)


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
    # Les comptes à mentionner, tapés à la main, séparés par des espaces. Ils
    # remplacent la variable {mentions} des textes du réseau.
    # / Accounts to mention, typed by hand, space separated; they replace {mentions}.
    mentions_instagram = models.CharField(
        max_length=500,
        blank=True,
        verbose_name=_("Comptes Instagram à mentionner"),
        help_text=_("Séparés par des espaces. Exemple : @artiste @partenaire"),
    )
    mentions_mastodon = models.CharField(
        max_length=500,
        blank=True,
        verbose_name=_("Comptes Mastodon à mentionner"),
        help_text=_(
            "Séparés par des espaces, avec leur instance. "
            "Exemple : @artiste@mastodon.social"
        ),
    )
    # La mise en forme de chaque image, choisie sous son aperçu dans l'onglet de
    # l'évènement. Valeur de départ : ConfigurationReseauxSociaux.mode_des_images.
    # / Each image's layout, chosen under its preview; starts from the venue's default.
    mode_image_post = models.CharField(
        max_length=10,
        choices=ConfigurationReseauxSociaux.CHOIX_DU_MODE_DES_IMAGES,
        default=ConfigurationReseauxSociaux.MODE_FLOU,
        verbose_name=_("Mise en forme du post"),
    )
    mode_image_story = models.CharField(
        max_length=10,
        choices=ConfigurationReseauxSociaux.CHOIX_DU_MODE_DES_IMAGES,
        default=ConfigurationReseauxSociaux.MODE_FLOU,
        verbose_name=_("Mise en forme de la story"),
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
