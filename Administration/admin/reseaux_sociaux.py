"""
Admin des réseaux sociaux : la configuration du lieu et les comptes à mentionner.
/ Social networks admin: the venue's configuration and the accounts to mention.

LOCALISATION : Administration/admin/reseaux_sociaux.py

Deux admins :
- ConfigurationReseauxSociauxAdmin : la page unique (singleton) des comptes connectés,
  du rythme des publications et des modèles de texte ;
- FicheReseauxSociauxAdmin : la liste des comptes à mentionner (artistes, partenaires).

Un inline :
- PreparationCommunicationInline : l'onglet « Réseaux sociaux » de la fiche événement.
  EventAdmin (Administration/admin_tenant.py) l'ajoute par get_inlines().

Ce module est importé pour son effet de bord par Administration/admin_tenant.py :
c'est cet import qui exécute les @admin.register ci-dessous.
/ Imported for its side effect by admin_tenant.py, which runs the @admin.register calls.

IMPORT : `staff_admin_site` vient de Administration.admin.site, et JAMAIS de
admin_tenant.py. admin_tenant.py importe ce module : l'importer en retour créerait
un import circulaire.
/ Never import from admin_tenant.py: it imports this module (circular import).
"""

from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.db import connection
from django.http import HttpResponseRedirect
from django.urls import path, reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.html import format_html, format_html_join
from django.utils.translation import gettext_lazy as _
from unfold.admin import StackedInline
from unfold.widgets import UnfoldAdminPasswordWidget

from Administration.admin.base import ModelAdmin, SingletonAdmin
from Administration.admin.site import staff_admin_site
from ApiBillet.permissions import TenantAdminPermissionWithRequest
from BaseBillet.models import Configuration
from reseaux_sociaux.instagram import adresse_d_autorisation
from reseaux_sociaux.mastodon import ErreurMastodon, verifier_le_jeton
from reseaux_sociaux.models import (
    ConfigurationReseauxSociaux,
    FicheReseauxSociaux,
    PreparationCommunication,
    Publication,
)
from reseaux_sociaux.textes import erreurs_de_longueur, textes_depuis_les_modeles


class ConfigurationReseauxSociauxForm(forms.ModelForm):
    """
    Formulaire de la configuration, avec un champ hors modèle pour coller le jeton Mastodon.
    / Configuration form, with an extra non-model field to paste the Mastodon token.

    Le champ chiffré `mastodon_jeton` n'est JAMAIS dans le formulaire : il ne sort
    jamais de la base vers la page. Le jeton collé arrive par `nouveau_jeton_mastodon`,
    un champ mot de passe qui ne réaffiche jamais sa valeur (render_value=False).
    C'est save_model qui le vérifie, puis le chiffre.
    / The encrypted field is NEVER in the form. The pasted token comes through a
    password field that never re-renders its value; save_model checks then encrypts it.
    """

    nouveau_jeton_mastodon = forms.CharField(
        required=False,
        strip=True,
        widget=UnfoldAdminPasswordWidget(render_value=False),
        label=_("Nouveau jeton Mastodon"),
        help_text=_(
            "Dans votre instance : Préférences, Développement, Nouvelle application. "
            "Cochez les portées read:accounts, write:statuses et write:media, puis collez "
            "le jeton d'accès ici. Laissez vide pour garder le jeton actuel."
        ),
    )

    class Meta:
        model = ConfigurationReseauxSociaux
        fields = [
            "mastodon_url_instance",
            "jours_avant_le_post",
            "heure_du_post",
            "heure_story_veille",
            "heure_story_jour_j",
            "heure_relance_mastodon",
            "modele_texte_instagram",
            "modele_texte_mastodon",
            "modele_texte_relance_mastodon",
        ]


@admin.register(ConfigurationReseauxSociaux, site=staff_admin_site)
class ConfigurationReseauxSociauxAdmin(SingletonAdmin):
    """
    La page de configuration des réseaux sociaux du lieu.
    / The venue's social networks configuration page.

    LOCALISATION : Administration/admin/reseaux_sociaux.py
    """

    compressed_fields = True
    warn_unsaved_form = True

    # Mis à None : SingletonModelAdmin vient de django-solo, et sans cela le gabarit
    # d'Unfold n'est jamais atteint.
    # / Set to None: SingletonModelAdmin comes from django-solo; without this the
    # Unfold template is never reached.
    change_form_template = None

    form = ConfigurationReseauxSociauxForm

    # Ces valeurs viennent des réseaux eux-mêmes (vérification du jeton, connexion
    # Instagram). Elles ne se saisissent pas à la main.
    # / These values come from the networks themselves; they are not typed by hand.
    readonly_fields = [
        "mastodon_nom_du_compte",
        "mastodon_limite_de_caracteres",
        "etat_de_la_connexion_instagram",
        "bouton_de_connexion_instagram",
        "instagram_nom_du_compte",
        "instagram_jeton_obtenu_le",
    ]

    # INDISPENSABLE : ce sont les fieldsets qui décident des champs du formulaire
    # (pas Meta.fields). Ne jamais y ajouter `mastodon_jeton` ni `instagram_jeton` :
    # le champ renverrait le jeton chiffré dans la page.
    # / The fieldsets decide the form's fields (not Meta.fields). Never add the
    # encrypted token fields here: the page would carry the encrypted token.
    fieldsets = (
        (
            _("Mastodon"),
            {
                "classes": ("tab",),
                "fields": (
                    "mastodon_url_instance",
                    "nouveau_jeton_mastodon",
                    "mastodon_nom_du_compte",
                    "mastodon_limite_de_caracteres",
                ),
            },
        ),
        (
            _("Instagram"),
            {
                "classes": ("tab",),
                "fields": (
                    "etat_de_la_connexion_instagram",
                    "bouton_de_connexion_instagram",
                    "instagram_nom_du_compte",
                    "instagram_jeton_obtenu_le",
                ),
            },
        ),
        (
            _("Rythme"),
            {
                "classes": ("tab",),
                "fields": (
                    "jours_avant_le_post",
                    "heure_du_post",
                    "heure_story_veille",
                    "heure_story_jour_j",
                    "heure_relance_mastodon",
                ),
            },
        ),
        (
            _("Modèles de texte"),
            {
                "classes": ("tab",),
                "fields": (
                    "modele_texte_instagram",
                    "modele_texte_mastodon",
                    "modele_texte_relance_mastodon",
                ),
            },
        ),
    )

    @admin.display(description=_("État de la connexion"))
    def etat_de_la_connexion_instagram(self, configuration):
        """
        Dit en une phrase si le compte Instagram est connecté.
        / Says in one sentence whether the Instagram account is connected.
        """
        if configuration.instagram_est_connecte():
            return _("Connecté au compte %(nom_du_compte)s.") % {
                "nom_du_compte": configuration.instagram_nom_du_compte or "",
            }
        return _("Aucun compte Instagram n'est connecté.")

    @admin.display(description=_("Connexion"))
    def bouton_de_connexion_instagram(self, configuration):
        """
        Le bouton « Connecter Instagram ». Il mène à connecter_instagram (plus bas),
        qui envoie la personne vers la page d'autorisation d'Instagram.
        / The "Connecter Instagram" button, leading to connecter_instagram.

        Sans INSTAGRAM_APP_ID (variable d'environnement), le bouton est désactivé et
        une phrase dit pourquoi : Instagram refuserait la connexion.
        Styles en ligne : les classes Tailwind absentes du paquet d'Unfold ne s'affichent pas.
        / Without INSTAGRAM_APP_ID, the button is disabled with an explanation.
        """
        texte_du_bouton = _("Connecter Instagram")
        style_du_bouton = (
            "display: inline-block; padding: 6px 14px; border-radius: 6px; "
            "background-color: var(--color-primary-600); color: white; font-weight: 600;"
        )

        if not settings.INSTAGRAM_APP_ID:
            return format_html(
                '<button type="button" disabled aria-disabled="true" '
                'data-testid="reseaux-sociaux-bouton-connecter-instagram" '
                'style="{} opacity: 0.5; cursor: not-allowed;">{}</button>'
                '<p style="margin-top: 6px;">{}</p>',
                style_du_bouton,
                texte_du_bouton,
                _(
                    "La connexion Instagram n'est pas configurée sur ce serveur : "
                    "la variable d'environnement INSTAGRAM_APP_ID est vide. "
                    "Contactez l'équipe technique de TiBillet."
                ),
            )

        return format_html(
            '<a href="{}" data-testid="reseaux-sociaux-bouton-connecter-instagram" '
            'style="{}">{}</a>'
            '<p style="margin-top: 6px;">{}</p>',
            reverse(
                "staff_admin:reseaux_sociaux_configurationreseauxsociaux_connecter_instagram"
            ),
            style_du_bouton,
            texte_du_bouton,
            _(
                "Le compte doit être un compte Instagram professionnel. Sur l'écran "
                "d'Instagram, ne désactivez aucune autorisation."
            ),
        )

    def get_urls(self):
        """
        Ajoute la route « connecter-instagram/ » devant celles du singleton.
        / Adds the "connecter-instagram/" route before the singleton's.

        admin_view() réserve la route aux admins du lieu (StaffAdminSite.has_permission).
        / admin_view() restricts the route to the venue's admins.
        """
        routes_de_l_admin = super().get_urls()
        routes_de_la_connexion = [
            path(
                "connecter-instagram/",
                self.admin_site.admin_view(self.connecter_instagram),
                name="reseaux_sociaux_configurationreseauxsociaux_connecter_instagram",
            ),
        ]
        return routes_de_la_connexion + routes_de_l_admin

    def connecter_instagram(self, request):
        """
        Envoie la personne vers la page d'autorisation d'Instagram, avec un `state`
        signé qui porte l'uuid du lieu courant.
        / Sends the person to Instagram's authorization page, with a signed state
        carrying the current venue's uuid.

        LOCALISATION : Administration/admin/reseaux_sociaux.py

        FLUX : bouton « Connecter Instagram » -> CETTE VUE -> instagram.com ->
        reseaux_sociaux/views.py RetourInstagramViewSet (schéma public) ->
        retour sur la page de configuration avec ?instagram=connecte ou ?instagram=echec.
        """
        uuid_du_lieu_courant = str(connection.tenant.uuid)
        return HttpResponseRedirect(adresse_d_autorisation(uuid_du_lieu_courant))

    def change_view(self, request, object_id, form_url="", extra_context=None):
        """
        Affiche le résultat de la connexion Instagram, lu dans ?instagram=.
        / Shows the Instagram connection result, read from ?instagram=.

        Seulement sur un GET : le formulaire est renvoyé à la même adresse, paramètre
        compris, et le message ne doit pas revenir à l'enregistrement.
        / GET only: the form posts back to the same URL, parameter included.
        """
        if request.method == "GET":
            resultat_de_la_connexion = request.GET.get("instagram")
            if resultat_de_la_connexion == "connecte":
                messages.success(request, _("Compte Instagram connecté."))
            elif resultat_de_la_connexion == "echec":
                messages.error(
                    request,
                    _(
                        "La connexion Instagram a échoué. Vérifiez que le compte est "
                        "professionnel et qu'aucune autorisation n'a été retirée, "
                        "puis réessayez."
                    ),
                )
        return super().change_view(request, object_id, form_url, extra_context)

    def save_model(self, request, obj, form, change):
        """
        Enregistre la configuration. Si un nouveau jeton Mastodon est collé,
        il est d'abord vérifié auprès de l'instance.
        / Saves the configuration. A newly pasted Mastodon token is checked first.

        LOCALISATION : Administration/admin/reseaux_sociaux.py

        FLUX :
        1. Si l'adresse de l'instance a changé, l'ancien jeton et le nom du compte
           sont effacés, quelle que soit la suite. Sans nouveau jeton : avertissement.
        2. Nouveau jeton : verifier_le_jeton() interroge l'instance.
           - Succès : le jeton est chiffré, le nom du compte et la limite de
             caractères sont enregistrés, avec un message de succès.
           - Échec : message d'erreur. Le jeton N'EST PAS écrit. Le reste du
             formulaire est enregistré quand même.

        INDISPENSABLE : set_jeton_mastodon() n'est appelé QU'APRÈS une vérification
        réussie. Un jeton refusé ne doit jamais arriver en base, même chiffré.
        / set_jeton_mastodon() is called ONLY after a successful check.

        Pas de sanitize_textfields() ici : les modèles de texte sont du texte brut,
        pas du HTML. clean_html() remplacerait « & » par « &amp; » dans les posts.
        / No sanitize_textfields(): templates are plain text, clean_html() would
        turn "&" into "&amp;" in the posts.
        """
        nouveau_jeton = form.cleaned_data.get("nouveau_jeton_mastodon")

        # Le jeton d'une instance ne part jamais vers une autre. Quand l'adresse
        # change, l'ancien jeton et le nom du compte sont effacés D'ABORD, quelle que
        # soit la suite : un nouveau jeton refusé ne les fait pas revenir.
        # / A token is never sent to another server: a new URL clears the old token
        # and account name FIRST, whatever happens next.
        l_adresse_de_l_instance_a_change = "mastodon_url_instance" in form.changed_data
        if l_adresse_de_l_instance_a_change:
            obj.mastodon_jeton = None
            obj.mastodon_nom_du_compte = None
            if not nouveau_jeton:
                messages.warning(
                    request,
                    _(
                        "L'adresse de l'instance a changé : l'ancien jeton Mastodon "
                        "est effacé. Collez le jeton de la nouvelle instance."
                    ),
                )

        if nouveau_jeton:
            if not obj.mastodon_url_instance:
                messages.error(
                    request,
                    _(
                        "Le jeton Mastodon n'est pas enregistré : renseignez d'abord "
                        "l'adresse de l'instance."
                    ),
                )
            else:
                try:
                    compte_verifie = verifier_le_jeton(
                        obj.mastodon_url_instance, nouveau_jeton
                    )
                except ErreurMastodon as erreur_mastodon:
                    # Le message de ErreurMastodon ne contient jamais le jeton.
                    # / ErreurMastodon's message never contains the token.
                    messages.error(
                        request,
                        _("Le jeton Mastodon n'est pas enregistré : %(erreur)s")
                        % {"erreur": erreur_mastodon},
                    )
                else:
                    obj.set_jeton_mastodon(nouveau_jeton)
                    obj.mastodon_nom_du_compte = compte_verifie["nom_du_compte"]
                    obj.mastodon_limite_de_caracteres = compte_verifie[
                        "limite_de_caracteres"
                    ]
                    messages.success(
                        request,
                        _("Compte Mastodon connecté : %(nom_du_compte)s.")
                        % {"nom_du_compte": compte_verifie["nom_du_compte"]},
                    )

        super().save_model(request, obj, form, change)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_add_permission(self, request, obj=None):
        # Singleton : la ligne unique est créée par django-solo, jamais par l'admin.
        # / Singleton: the single row is created by django-solo, never by the admin.
        return False

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_delete_permission(self, request, obj=None):
        # Singleton : la ligne unique ne se supprime pas depuis l'admin.
        # / Singleton: the single row is never deleted from the admin.
        return False


@admin.register(FicheReseauxSociaux, site=staff_admin_site)
class FicheReseauxSociauxAdmin(ModelAdmin):
    """
    Les comptes à mentionner dans les textes : un artiste, un partenaire.
    / The accounts to mention in texts: an artist, a partner.

    LOCALISATION : Administration/admin/reseaux_sociaux.py

    INDISPENSABLE : search_fields. L'onglet « Réseaux sociaux » de l'événement choisit
    ces fiches par autocomplétion, et l'autocomplétion de Django exige un search_fields
    sur l'admin du modèle ciblé (sinon : erreur admin.E040 au démarrage).
    / REQUIRED: autocomplete_fields on the event tab need search_fields here (admin.E040).
    """

    compressed_fields = True
    warn_unsaved_form = True

    list_display = ["nom", "instagram", "mastodon"]
    search_fields = ["nom", "instagram", "mastodon"]

    fields = ["nom", "instagram", "mastodon"]

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_add_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


class PreparationCommunicationForm(forms.ModelForm):
    """
    Formulaire de l'onglet « Réseaux sociaux » de la fiche événement.
    / Form of the event page's "Réseaux sociaux" tab.

    LOCALISATION : Administration/admin/reseaux_sociaux.py

    Un champ hors modèle : la case « Régénérer les textes depuis le modèle ».
    Cochée, elle remplace les trois textes par ceux des modèles du lieu, à
    l'enregistrement. Pas de bouton ni de JavaScript.
    / One non-model field: the "regenerate" box rewrites the three texts on save.

    clean() refuse un texte trop long, compté APRÈS le remplacement des mentions.
    / clean() refuses a text that is too long once the mentions are replaced.
    """

    regenerer_depuis_le_modele = forms.BooleanField(
        required=False,
        label=_("Régénérer les textes depuis le modèle"),
        help_text=_(
            "À l'enregistrement, les trois textes sont remplacés par les modèles "
            "de la configuration des réseaux sociaux."
        ),
    )

    class Meta:
        model = PreparationCommunication
        fields = [
            "comptes_a_mentionner",
            "texte_instagram",
            "texte_mastodon",
            "texte_relance_mastodon",
            "image_post",
            "image_story",
        ]

    def clean(self):
        """
        Vérifie la longueur des textes, mentions comprises.
        / Checks the texts' length, mentions included.

        Les valeurs viennent de cleaned_data, pas de l'instance : l'instance n'a pas
        encore les textes saisis, et les comptes cochés ne sont écrits qu'à save_m2m().
        Si la case « Régénérer » est cochée, ce sont les textes régénérés qui seront
        enregistrés : ce sont eux qu'on vérifie.
        / Values come from cleaned_data. With "regenerate" ticked, the regenerated
        texts are the ones saved, so they are the ones checked.
        """
        cleaned_data = super().clean()
        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()

        if cleaned_data.get("regenerer_depuis_le_modele"):
            textes_a_verifier = textes_depuis_les_modeles(
                self.instance.event, configuration_reseaux
            )
        else:
            textes_a_verifier = cleaned_data

        # Un champ invalide n'est pas dans cleaned_data : get() avec une liste vide.
        # / An invalid field is missing from cleaned_data.
        comptes_coches = cleaned_data.get("comptes_a_mentionner") or []
        erreurs = erreurs_de_longueur(
            textes_a_verifier,
            comptes_coches,
            configuration_reseaux.mastodon_limite_de_caracteres,
        )
        if erreurs:
            raise ValidationError(erreurs)
        return cleaned_data

    def save(self, commit=True):
        """
        Enregistre la préparation. Si la case « Régénérer » est cochée, les trois
        textes sont d'abord réécrits depuis les modèles du lieu.
        / Saves the preparation; "regenerate" ticked rewrites the three texts first.

        L'admin enregistre l'événement AVANT les onglets : les textes régénérés
        reprennent donc le nom, la date et le lieu tout juste saisis.
        / The admin saves the event BEFORE the inlines: texts use the new values.
        """
        if self.cleaned_data.get("regenerer_depuis_le_modele"):
            textes_regeneres = textes_depuis_les_modeles(
                self.instance.event, ConfigurationReseauxSociaux.get_solo()
            )
            self.instance.texte_instagram = textes_regeneres["texte_instagram"]
            self.instance.texte_mastodon = textes_regeneres["texte_mastodon"]
            self.instance.texte_relance_mastodon = textes_regeneres[
                "texte_relance_mastodon"
            ]
        return super().save(commit=commit)


class PreparationCommunicationInline(StackedInline):
    """
    L'onglet « Réseaux sociaux » de la fiche événement : comptes à mentionner,
    textes, images et publications de l'événement.
    / The event page's "Réseaux sociaux" tab: mentions, texts, images, publications.

    LOCALISATION : Administration/admin/reseaux_sociaux.py

    FLUX :
    1. EventAdmin.changeform_view() crée la préparation à la première ouverture de
       la fiche, textes remplis depuis les modèles du lieu ;
    2. EventAdmin.get_inlines() n'ajoute cet onglet que sur un événement déjà
       enregistré, et seulement si le module « Réseaux sociaux » est allumé ;
    3. à l'enregistrement, EventAdmin.save_related() programme les annonces
       (reseaux_sociaux/programmation.py).

    Les aperçus d'image et la liste des publications sont en lecture seule.
    Styles en ligne : les classes Tailwind absentes du paquet d'Unfold ne s'affichent pas.
    / Previews and the publication list are read-only. Inline styles only.
    """

    model = PreparationCommunication
    form = PreparationCommunicationForm
    tab = True
    max_num = 1
    can_delete = False
    verbose_name = _("Réseaux sociaux")
    verbose_name_plural = _("Réseaux sociaux")

    # INDISPENSABLE : FicheReseauxSociauxAdmin.search_fields (voir plus haut).
    # / REQUIRED: FicheReseauxSociauxAdmin.search_fields (see above).
    autocomplete_fields = ["comptes_a_mentionner"]

    fields = [
        "comptes_a_mentionner",
        "texte_instagram",
        "texte_mastodon",
        "texte_relance_mastodon",
        "regenerer_depuis_le_modele",
        "image_post",
        "apercu_de_l_image_du_post",
        "image_story",
        "apercu_de_l_image_de_la_story",
        "publications_de_l_evenement",
    ]
    readonly_fields = [
        "apercu_de_l_image_du_post",
        "apercu_de_l_image_de_la_story",
        "publications_de_l_evenement",
    ]

    @admin.display(description=_("Aperçu du post (4:5)"))
    def apercu_de_l_image_du_post(self, preparation):
        """
        L'image du post, recadrée au centre en 4:5 par le CSS.
        / The post image, centre-cropped to 4:5 by CSS.

        L'image de remplacement si elle existe, sinon l'image de l'événement
        (get_img() : événement, puis lieu, puis configuration).
        / The replacement image if any, else the event's image.
        """
        if preparation.image_post:
            image_affichee = preparation.image_post
        else:
            image_affichee = preparation.event.get_img()
        if not image_affichee:
            return _("Aucune image.")
        return format_html(
            '<img src="{}" alt="{}" data-testid="reseaux-sociaux-apercu-post" '
            'style="aspect-ratio: 4 / 5; object-fit: cover; width: 160px">',
            image_affichee.url,
            _("Aperçu de l'image du post"),
        )

    @admin.display(description=_("Aperçu de la story (9:16)"))
    def apercu_de_l_image_de_la_story(self, preparation):
        """
        L'image de la story, recadrée au centre en 9:16 par le CSS.
        / The story image, centre-cropped to 9:16 by CSS.
        """
        if preparation.image_story:
            image_affichee = preparation.image_story
        else:
            image_affichee = preparation.event.get_img()
        if not image_affichee:
            return _("Aucune image.")
        return format_html(
            '<img src="{}" alt="{}" data-testid="reseaux-sociaux-apercu-story" '
            'style="aspect-ratio: 9 / 16; object-fit: cover; width: 160px">',
            image_affichee.url,
            _("Aperçu de l'image de la story"),
        )

    @admin.display(description=_("Publications"))
    def publications_de_l_evenement(self, preparation):
        """
        Les publications de l'événement : date (heure du lieu), réseau, format, état,
        lien, et le message d'erreur d'une publication en échec.
        / The event's publications: local date, network, format, state, link, and the
        error message of a failed publication.

        Le message d'erreur est affiché en entier : c'est ici que l'admin lit ce qu'il
        faut corriger (le récap quotidien n'en montre que le début). format_html()
        l'échappe : il peut contenir le corps d'une réponse du réseau.
        / The full error message is shown here, escaped by format_html().
        """
        publications = preparation.event.publications_reseaux_sociaux.all()
        if not publications:
            return _("Aucune publication programmée.")

        fuseau_du_lieu = Configuration.get_solo().get_tzinfo()
        lignes_de_la_liste = []
        for publication in publications:
            date_locale = date_format(
                timezone.localtime(publication.date_prevue, fuseau_du_lieu),
                "SHORT_DATETIME_FORMAT",
            )
            lien_de_la_publication = ""
            if publication.url:
                lien_de_la_publication = format_html(
                    '<a href="{}" target="_blank" rel="noopener" '
                    'style="text-decoration: underline;">{}</a>',
                    publication.url,
                    _("Voir"),
                )
            message_de_l_echec = ""
            la_publication_a_un_message_d_echec = (
                publication.etat == Publication.ETAT_ECHEC
                and publication.message_d_erreur
            )
            if la_publication_a_un_message_d_echec:
                message_de_l_echec = format_html("— {}", publication.message_d_erreur)
            lignes_de_la_liste.append(
                (
                    date_locale,
                    publication.get_reseau_display(),
                    publication.get_format_display(),
                    publication.get_etat_display(),
                    lien_de_la_publication,
                    message_de_l_echec,
                )
            )

        return format_html(
            '<ul data-testid="reseaux-sociaux-publications" '
            'style="margin: 0; padding-left: 1rem; list-style: disc;">{}</ul>',
            format_html_join(
                "",
                "<li>{} · {} {} · {} {} {}</li>",
                lignes_de_la_liste,
            ),
        )

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_add_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_delete_permission(self, request, obj=None):
        # Une préparation vit et meurt avec son événement.
        # / A preparation lives and dies with its event.
        return False
