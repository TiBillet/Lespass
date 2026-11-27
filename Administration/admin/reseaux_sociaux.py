"""
Admin des réseaux sociaux : la configuration du lieu et les comptes à mentionner.
/ Social networks admin: the venue's configuration and the accounts to mention.

LOCALISATION : Administration/admin/reseaux_sociaux.py

Deux admins :
- ConfigurationReseauxSociauxAdmin : la page unique (singleton) des comptes connectés,
  du rythme des publications et des modèles de texte ;
- FicheReseauxSociauxAdmin : la liste des comptes à mentionner (artistes, partenaires).

Ce module est importé pour son effet de bord par Administration/admin_tenant.py :
c'est cet import qui exécute les @admin.register ci-dessous.
/ Imported for its side effect by admin_tenant.py, which runs the @admin.register calls.

IMPORT : `staff_admin_site` vient de Administration.admin.site, et JAMAIS de
admin_tenant.py. admin_tenant.py importe ce module : l'importer en retour créerait
un import circulaire.
/ Never import from admin_tenant.py: it imports this module (circular import).
"""

from django import forms
from django.contrib import admin, messages
from django.utils.translation import gettext_lazy as _
from unfold.widgets import UnfoldAdminPasswordWidget

from Administration.admin.base import ModelAdmin, SingletonAdmin
from Administration.admin.site import staff_admin_site
from ApiBillet.permissions import TenantAdminPermissionWithRequest
from reseaux_sociaux.mastodon import ErreurMastodon, verifier_le_jeton
from reseaux_sociaux.models import ConfigurationReseauxSociaux, FicheReseauxSociaux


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
        return TenantAdminPermissionWithRequest(request)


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
