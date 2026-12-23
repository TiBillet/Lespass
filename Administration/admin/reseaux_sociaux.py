"""
Admin des réseaux sociaux : la configuration du lieu et l'onglet de l'événement.
/ Social networks admin: the venue's configuration and the event tab.

LOCALISATION : Administration/admin/reseaux_sociaux.py

Deux admins :
- ConfigurationReseauxSociauxAdmin : la page unique (singleton) des comptes connectés,
  de l'app Instagram du lieu, de la connexion Mobilizon, du rythme des publications et
  des modèles de texte ;
- PublicationAdmin : la liste, en lecture seule, de toutes les publications du lieu.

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

import os

from django import forms
from django.contrib import admin, messages
from django.db import connection, transaction
from django.db.models import Case, IntegerField, Q, Value, When
from django.http import HttpResponse, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.template.loader import render_to_string
from django.urls import path, reverse
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.html import format_html, format_html_join
from django.utils.translation import gettext_lazy as _
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST
from unfold.admin import StackedInline
from unfold.decorators import display
from unfold.widgets import (
    UnfoldAdminPasswordWidget,
    UnfoldAdminRadioSelectWidget,
    UnfoldAdminSelectWidget,
)

from Administration.admin.base import ModelAdmin, SingletonAdmin
from Administration.admin.filtres import RangeDateTimeFilterWithTimeZone
from Administration.admin.site import staff_admin_site
from ApiBillet.permissions import TenantAdminPermissionWithRequest
from BaseBillet.models import Configuration, Event
from reseaux_sociaux.copie_mobilizon import (
    adresse_de_retour_mobilizon,
    copier_les_evenements_a_venir,
    creer_le_groupe_du_lieu,
)
from reseaux_sociaux.images import (
    MODE_FLOU,
    MODE_RECADRER,
    TAILLE_POST,
    TAILLE_STORY,
    chemin_du_jpeg,
    fabriquer_un_apercu,
    supprimer_un_jpeg,
)
from reseaux_sociaux.instagram import (
    ErreurInstagram,
    adresse_d_autorisation,
    adresse_de_retour,
)
from reseaux_sociaux.mastodon import ErreurMastodon, verifier_le_jeton
# `adresse_d_autorisation` existe aussi pour Instagram (plus haut) : celle de Mobilizon
# est importée sous un nom qui dit son réseau.
# / Instagram has an `adresse_d_autorisation` too: Mobilizon's gets its own name.
from reseaux_sociaux.mobilizon import ErreurMobilizon, enregistrer_l_app
from reseaux_sociaux.mobilizon import (
    adresse_d_autorisation as adresse_d_autorisation_mobilizon,
)
from reseaux_sociaux.models import (
    ConfigurationReseauxSociaux,
    PreparationCommunication,
    Publication,
)
from reseaux_sociaux.tasks import publier_une_annonce_maintenant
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

    # Même règle que pour le jeton Mastodon : la clé chiffrée ne va jamais dans la page.
    # / Same rule as the Mastodon token: the encrypted secret never reaches the page.
    nouvelle_cle_secrete_instagram = forms.CharField(
        required=False,
        strip=True,
        widget=UnfoldAdminPasswordWidget(render_value=False),
        label=_("Nouvelle clé secrète de l'app Instagram"),
        help_text=_(
            "Dans la console Meta de votre app : Cas d'utilisation, Instagram, "
            "Configuration de l'API avec connexion Instagram. Collez la « Clé secrète "
            "de l'app Instagram ». Laissez vide pour garder la clé actuelle."
        ),
    )

    # Le menu du groupe Mobilizon où publier. Ses choix viennent des groupes lus à la
    # connexion (mobilizon_groupes), dans __init__. Un id qui n'est pas dans la liste
    # est refusé par la validation du menu.
    # / The Mobilizon group menu; its choices come from the groups read at connection.
    mobilizon_groupe_choisi = forms.ChoiceField(
        required=False,
        widget=UnfoldAdminSelectWidget(),
        label=_("Groupe Mobilizon où publier"),
        help_text=_(
            "Les groupes où votre compte peut publier un événement (créateur, "
            "administrateur ou modérateur). Ils sont lus à la connexion."
        ),
    )

    class Meta:
        model = ConfigurationReseauxSociaux
        # INDISPENSABLE : save_model n'écrit QUE ces champs (et ceux qu'il calcule
        # lui-même). Un champ du formulaire absent d'ici ne serait jamais enregistré.
        # / save_model writes ONLY these fields (and the ones it computes itself).
        fields = [
            "mastodon_url_instance",
            "instagram_id_de_l_app",
            "mobilizon_url_instance",
            "mobilizon_groupe_choisi",
            "jours_avant_le_post",
            "heure_du_post",
            "heure_story_veille",
            "heure_story_jour_j",
            "heure_relance_mastodon",
            "mode_des_images",
            "modele_texte_instagram",
            "modele_texte_mastodon",
            "modele_texte_relance_mastodon",
        ]
        help_texts = {
            "mobilizon_url_instance": _(
                "L'adresse de votre instance Mobilizon, par exemple "
                "https://mobilizon.fr. Enregistrez, puis cliquez sur « Connecter "
                "Mobilizon ». Changer d'adresse efface la connexion. Changer "
                "d'instance ne recopie pas les événements déjà copiés : "
                "enregistrez-les à nouveau."
            ),
        }

    def __init__(self, *args, **kwargs):
        """
        Remplit le menu des groupes Mobilizon avec les groupes lus à la connexion.
        / Fills the Mobilizon group menu with the groups read at connection.

        LOCALISATION : Administration/admin/reseaux_sociaux.py
        """
        super().__init__(*args, **kwargs)
        choix_des_groupes = [("", _("— Aucun groupe choisi —"))]
        for groupe in self.instance.mobilizon_groupes:
            libelle_du_groupe = f"{groupe['nom']} (@{groupe['nom_d_utilisateur']})"
            choix_des_groupes.append((groupe["id_du_groupe"], libelle_du_groupe))
        self.fields["mobilizon_groupe_choisi"].choices = choix_des_groupes

    def clean_mobilizon_groupe_choisi(self):
        """
        Aucun groupe choisi : None en base, pas une chaîne vide.
        / No group chosen: None in the database, not an empty string.

        LOCALISATION : Administration/admin/reseaux_sociaux.py
        """
        return self.cleaned_data["mobilizon_groupe_choisi"] or None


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

    # Les formulaires des boutons « Tester la connexion » (Mastodon) et « Créer le
    # groupe » (Mobilizon), rendus APRÈS le formulaire de la page (voir
    # bouton_de_test_mastodon et bouton_de_connexion_mobilizon).
    # / The forms of the "Tester la connexion" and "Créer le groupe" buttons, rendered
    # AFTER the page form.
    change_form_outer_after_template = (
        "admin/reseaux_sociaux/formulaires_hors_de_la_page.html"
    )

    # Rouvre l'onglet où était la personne après un rechargement de la page (Unfold
    # ouvre toujours le premier).
    # / Reopens the person's tab after a page reload (Unfold always opens the first).
    change_form_after_template = (
        "admin/reseaux_sociaux/onglet_actif_configuration.html"
    )

    # Ces valeurs viennent des réseaux eux-mêmes (vérification du jeton, connexion
    # Instagram). Elles ne se saisissent pas à la main.
    # / These values come from the networks themselves; they are not typed by hand.
    readonly_fields = [
        "mastodon_nom_du_compte",
        "mastodon_limite_de_caracteres",
        "bouton_de_test_mastodon",
        "adresse_de_retour_a_declarer_chez_meta",
        "cle_secrete_instagram_enregistree",
        "etat_de_la_connexion_instagram",
        "bouton_de_connexion_instagram",
        "instagram_nom_du_compte",
        "instagram_jeton_obtenu_le",
        "etat_de_la_connexion_mobilizon",
        "bouton_de_connexion_mobilizon",
    ]

    # INDISPENSABLE : ce sont les fieldsets qui décident des champs du formulaire
    # (pas Meta.fields). Ne jamais y ajouter `mastodon_jeton`, `instagram_jeton` ni
    # `instagram_cle_secrete_de_l_app` : le champ renverrait le secret chiffré dans la page.
    # Même règle pour `mobilizon_client_secret`, `mobilizon_jeton` et
    # `mobilizon_jeton_de_renouvellement`.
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
                    "bouton_de_test_mastodon",
                ),
            },
        ),
        (
            _("Instagram"),
            {
                "classes": ("tab",),
                "fields": (
                    "instagram_id_de_l_app",
                    "nouvelle_cle_secrete_instagram",
                    "cle_secrete_instagram_enregistree",
                    "adresse_de_retour_a_declarer_chez_meta",
                    "etat_de_la_connexion_instagram",
                    "bouton_de_connexion_instagram",
                    "instagram_nom_du_compte",
                    "instagram_jeton_obtenu_le",
                ),
            },
        ),
        (
            _("Mobilizon"),
            {
                "classes": ("tab",),
                "fields": (
                    "mobilizon_url_instance",
                    "mobilizon_groupe_choisi",
                    "etat_de_la_connexion_mobilizon",
                    "bouton_de_connexion_mobilizon",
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
            _("Images"),
            {
                "classes": ("tab",),
                "fields": ("mode_des_images",),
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

    @admin.display(description=_("Test de la connexion"))
    def bouton_de_test_mastodon(self, configuration):
        """
        Le bouton « Tester la connexion ». Il mène à tester_mastodon (plus bas), qui
        vérifie le jeton enregistré et ses droits de publication, sans rien publier.
        / The "Tester la connexion" button, leading to tester_mastodon: it checks the
        saved token and its posting rights, without posting anything.

        Sans jeton enregistré, le bouton est désactivé et une phrase dit pourquoi.
        Styles en ligne : les classes Tailwind absentes du paquet d'Unfold ne s'affichent pas.
        / Without a saved token, the button is disabled with an explanation.

        LOCALISATION : Administration/admin/reseaux_sociaux.py
        """
        texte_du_bouton = _("Tester la connexion")
        style_du_bouton = (
            "display: inline-block; padding: 6px 14px; border-radius: 6px; "
            "background-color: var(--color-primary-600); color: white; font-weight: 600;"
        )

        if not configuration.mastodon_est_connecte():
            return format_html(
                '<button type="button" disabled aria-disabled="true" '
                'data-testid="reseaux-sociaux-bouton-tester-mastodon" '
                'style="{} opacity: 0.5; cursor: not-allowed;">{}</button>'
                '<p style="margin-top: 6px;">{}</p>',
                style_du_bouton,
                texte_du_bouton,
                _("Collez d'abord un jeton Mastodon, puis enregistrez."),
            )

        # INDISPENSABLE : ce champ est affiché DANS le formulaire de la page. Le bouton
        # appartient à un AUTRE formulaire, rendu après celui de la page
        # (change_form_outer_after_template), par son attribut `form`. Sans cela, il
        # serait le bouton par défaut de la page : la touche Entrée dans n'importe quel
        # champ lancerait le test au lieu d'enregistrer.
        # / This field is INSIDE the page form: the button belongs to ANOTHER form,
        # through its `form` attribute; otherwise Enter in any field would run the test.
        return format_html(
            '<button type="submit" form="formulaire-tester-mastodon" '
            'data-testid="reseaux-sociaux-bouton-tester-mastodon" '
            'style="{}">{}</button>'
            '<p style="margin-top: 6px;">{}</p>',
            style_du_bouton,
            texte_du_bouton,
            _(
                "Vérifie que le jeton enregistré peut lire le compte, publier un "
                "statut et envoyer une image. Rien n'est publié."
            ),
        )

    @admin.display(description=_("Adresse de retour à déclarer chez Meta"))
    def adresse_de_retour_a_declarer_chez_meta(self, configuration):
        """
        L'adresse à copier dans la console Meta de l'app du lieu (« URI de redirection »).
        Elle est sur le domaine principal du lieu : à redéclarer si ce domaine change.
        / The URL to copy into the venue app's Meta console, on the venue's primary domain.
        """
        return adresse_de_retour()

    @admin.display(description=_("Clé secrète enregistrée"), boolean=True)
    def cle_secrete_instagram_enregistree(self, configuration):
        """Vrai si une clé secrète est en base. / True if a secret is stored."""
        return bool(configuration.instagram_cle_secrete_de_l_app)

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

        Sans l'ID ou la clé secrète de l'app Instagram du lieu, le bouton est désactivé
        et une phrase dit pourquoi : Instagram refuserait la connexion.
        Styles en ligne : les classes Tailwind absentes du paquet d'Unfold ne s'affichent pas.
        / Without the venue's app id or secret, the button is disabled with an explanation.
        """
        texte_du_bouton = _("Connecter Instagram")
        style_du_bouton = (
            "display: inline-block; padding: 6px 14px; border-radius: 6px; "
            "background-color: var(--color-primary-600); color: white; font-weight: 600;"
        )

        if not configuration.app_instagram_est_renseignee():
            return format_html(
                '<button type="button" disabled aria-disabled="true" '
                'data-testid="reseaux-sociaux-bouton-connecter-instagram" '
                'style="{} opacity: 0.5; cursor: not-allowed;">{}</button>'
                '<p style="margin-top: 6px;">{}</p>',
                style_du_bouton,
                texte_du_bouton,
                _(
                    "Renseignez d'abord l'ID et la clé secrète de l'app Instagram "
                    "de votre lieu, puis enregistrez."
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

    @admin.display(description=_("État de la connexion"))
    def etat_de_la_connexion_mobilizon(self, configuration):
        """
        Dit en une phrase où en est la connexion Mobilizon, et ce qu'il reste à faire.
        / Says in one sentence where the Mobilizon connection stands, and what is left.

        LOCALISATION : Administration/admin/reseaux_sociaux.py
        """
        if configuration.mobilizon_renouvellement_echoue_le:
            return _(
                "Le jeton Mobilizon n'a pas pu être renouvelé. Reconnectez Mobilizon."
            )
        if configuration.mobilizon_est_connecte():
            groupe_choisi = configuration.groupe_mobilizon_choisi()
            # Le groupe choisi peut ne plus être dans la liste lue à la connexion.
            # / The chosen group may be missing from the list read at connection.
            if groupe_choisi is None:
                return _("Connecté. Choisissez le groupe où publier, puis enregistrez.")
            return _("Connecté. Les événements sont copiés dans le groupe %(nom)s.") % {
                "nom": groupe_choisi["nom"],
            }
        if not configuration.mobilizon_jeton_de_renouvellement:
            return _("Mobilizon n'est pas connecté.")
        if not configuration.mobilizon_groupes:
            return _(
                "Connecté, mais votre compte ne peut publier dans aucun groupe. "
                "Créez le groupe du lieu avec le bouton ci-dessous."
            )
        return _("Connecté. Choisissez le groupe où publier, puis enregistrez.")

    @admin.display(description=_("Connexion"))
    def bouton_de_connexion_mobilizon(self, configuration):
        """
        Le bouton « Connecter Mobilizon ». Il mène à connecter_mobilizon (plus bas),
        qui envoie la personne vers la page d'autorisation de son instance.
        / The "Connecter Mobilizon" button, leading to connecter_mobilizon.

        Sans adresse d'instance enregistrée, le bouton est désactivé et une phrase dit
        pourquoi. Styles en ligne : les classes Tailwind absentes du paquet d'Unfold
        ne s'affichent pas.
        / Without a saved instance URL, the button is disabled with an explanation.

        Connecté (jeton de renouvellement) mais sans aucun groupe où publier : le bouton
        « Créer le groupe » est affiché avant. Il mène à creer_groupe_mobilizon (plus bas).
        / Connected without any group: the "Créer le groupe" button comes first.

        LOCALISATION : Administration/admin/reseaux_sociaux.py
        """
        texte_du_bouton = _("Connecter Mobilizon")
        style_du_bouton = (
            "display: inline-block; padding: 6px 14px; border-radius: 6px; "
            "background-color: var(--color-primary-600); color: white; font-weight: 600;"
        )

        if not configuration.mobilizon_url_instance:
            return format_html(
                '<button type="button" disabled aria-disabled="true" '
                'data-testid="reseaux-sociaux-bouton-connecter-mobilizon" '
                'style="{} opacity: 0.5; cursor: not-allowed;">{}</button>'
                '<p style="margin-top: 6px;">{}</p>',
                style_du_bouton,
                texte_du_bouton,
                _("Renseignez d'abord l'adresse de votre instance, puis enregistrez."),
            )

        bouton_de_connexion = format_html(
            '<a href="{}" data-testid="reseaux-sociaux-bouton-connecter-mobilizon" '
            'style="{}">{}</a>'
            '<p style="margin-top: 6px;">{}</p>',
            reverse(
                "staff_admin:reseaux_sociaux_configurationreseauxsociaux_connecter_mobilizon"
            ),
            style_du_bouton,
            texte_du_bouton,
            _(
                "Vous partez sur votre instance Mobilizon pour autoriser TiBillet. "
                "Connectez-vous avec le compte membre du groupe du lieu."
            ),
        )

        le_lieu_est_connecte_sans_groupe = bool(
            configuration.mobilizon_jeton_de_renouvellement
            and not configuration.mobilizon_groupes
        )
        if not le_lieu_est_connecte_sans_groupe:
            return bouton_de_connexion

        # INDISPENSABLE : ce champ est affiché DANS le formulaire de la page. Le bouton
        # appartient à un AUTRE formulaire, rendu après celui de la page
        # (change_form_outer_after_template), par son attribut `form`. Sans cela, il
        # serait le bouton par défaut de la page : la touche Entrée dans n'importe quel
        # champ créerait un groupe sur Mobilizon.
        # / This field is INSIDE the page form: the button belongs to ANOTHER form,
        # rendered after it, through its `form` attribute; otherwise Enter in any field
        # would create a group.
        bouton_de_creation_du_groupe = format_html(
            '<button type="submit" form="formulaire-creer-groupe-mobilizon" '
            'data-testid="reseaux-sociaux-bouton-creer-groupe-mobilizon" '
            'style="{}">{}</button>'
            '<p style="margin-top: 6px; margin-bottom: 12px;">{}</p>',
            style_du_bouton,
            _("Créer le groupe « %(nom)s »")
            % {"nom": Configuration.get_solo().organisation},
            _(
                "TiBillet crée le groupe sur votre instance, avec le nom, la description "
                "courte et l'adresse du lieu. Votre profil Mobilizon en devient "
                "l'administrateur. Pas encore de profil ? Créez d'abord votre profil "
                "sur l'instance."
            ),
        )
        return format_html("{}{}", bouton_de_creation_du_groupe, bouton_de_connexion)

    def get_urls(self):
        """
        Ajoute les routes « tester-mastodon/ », « connecter-instagram/ »,
        « connecter-mobilizon/ » et « creer-groupe-mobilizon/ » devant celles du singleton.
        / Adds the "tester-mastodon/", "connecter-instagram/", "connecter-mobilizon/" and
        "creer-groupe-mobilizon/" routes before the singleton's.

        admin_view() réserve la route aux admins du lieu (StaffAdminSite.has_permission).
        La création du groupe modifie l'instance : POST seulement, avec le jeton CSRF.
        Le test Mastodon envoie des requêtes d'écriture (vides) avec le jeton du lieu :
        POST seulement aussi, pour qu'un simple lien ne puisse pas le déclencher.
        / admin_view() restricts the route to the venue's admins. Creating the group
        changes the instance, and the Mastodon test sends (empty) write requests with
        the venue's token: POST only, CSRF checked.
        """
        routes_de_l_admin = super().get_urls()
        routes_de_la_connexion = [
            path(
                "tester-mastodon/",
                self.admin_site.admin_view(
                    csrf_protect(require_POST(self.tester_mastodon))
                ),
                name="reseaux_sociaux_configurationreseauxsociaux_tester_mastodon",
            ),
            path(
                "connecter-instagram/",
                self.admin_site.admin_view(self.connecter_instagram),
                name="reseaux_sociaux_configurationreseauxsociaux_connecter_instagram",
            ),
            path(
                "connecter-mobilizon/",
                self.admin_site.admin_view(self.connecter_mobilizon),
                name="reseaux_sociaux_configurationreseauxsociaux_connecter_mobilizon",
            ),
            path(
                "creer-groupe-mobilizon/",
                self.admin_site.admin_view(
                    csrf_protect(require_POST(self.creer_groupe_mobilizon))
                ),
                name="reseaux_sociaux_configurationreseauxsociaux_creer_groupe_mobilizon",
            ),
        ]
        return routes_de_la_connexion + routes_de_l_admin

    def tester_mastodon(self, request):
        """
        Vérifie le jeton Mastodon enregistré et ses droits de publication, puis revient
        à la page de configuration avec un message.
        / Checks the saved Mastodon token and its posting rights, then goes back to the
        configuration page with a message.

        LOCALISATION : Administration/admin/reseaux_sociaux.py

        FLUX : bouton « Tester la connexion » (bouton_de_test_mastodon) -> CETTE VUE
        -> reseaux_sociaux/mastodon.py verifier_le_jeton() -> retour sur la page de
        configuration.

        Un échec n'efface PAS le jeton : l'instance peut être en panne pour un moment
        (HTTP 503). Le message dit quoi corriger.
        Un succès relit le nom du compte et la limite de caractères : l'instance a pu
        les changer. On écrit avec update_fields, jamais un save() complet (voir
        save_model).
        / A failure does NOT erase the token: the instance may be down for a while.
        A success refreshes the account name and the limit, with update_fields only.
        """
        adresse_de_la_configuration = reverse(
            "staff_admin:reseaux_sociaux_configurationreseauxsociaux_changelist"
        )
        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()

        if not configuration_reseaux.mastodon_est_connecte():
            messages.error(
                request,
                _("Aucun jeton Mastodon n'est enregistré : il n'y a rien à tester."),
            )
            return HttpResponseRedirect(adresse_de_la_configuration)

        try:
            compte_verifie = verifier_le_jeton(
                configuration_reseaux.mastodon_url_instance,
                configuration_reseaux.get_jeton_mastodon(),
            )
        except ErreurMastodon as erreur_mastodon:
            # Le message de ErreurMastodon ne contient jamais le jeton.
            # / ErreurMastodon's message never contains the token.
            messages.error(
                request,
                _("Le test de la connexion Mastodon a échoué : %(erreur)s")
                % {"erreur": erreur_mastodon},
            )
            return HttpResponseRedirect(adresse_de_la_configuration)

        configuration_reseaux.mastodon_nom_du_compte = compte_verifie["nom_du_compte"]
        configuration_reseaux.mastodon_limite_de_caracteres = compte_verifie[
            "limite_de_caracteres"
        ]
        configuration_reseaux.save(
            update_fields=["mastodon_nom_du_compte", "mastodon_limite_de_caracteres"]
        )
        messages.success(
            request,
            _(
                "Connexion Mastodon vérifiée pour %(nom_du_compte)s : le jeton peut "
                "lire le compte, publier un statut et envoyer une image."
            )
            % {"nom_du_compte": compte_verifie["nom_du_compte"]},
        )
        return HttpResponseRedirect(adresse_de_la_configuration)

    def connecter_instagram(self, request):
        """
        Envoie la personne vers la page d'autorisation d'Instagram, avec un `state`
        signé qui porte l'uuid du lieu courant.
        / Sends the person to Instagram's authorization page, with a signed state
        carrying the current venue's uuid.

        LOCALISATION : Administration/admin/reseaux_sociaux.py

        FLUX : bouton « Connecter Instagram » -> CETTE VUE -> instagram.com ->
        reseaux_sociaux/views.py RetourInstagramViewSet (domaine principal du lieu) ->
        retour sur la page de configuration avec ?instagram=connecte ou ?instagram=echec.
        """
        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
        if not configuration_reseaux.app_instagram_est_renseignee():
            messages.error(
                request,
                _(
                    "Renseignez d'abord l'ID et la clé secrète de l'app Instagram "
                    "de votre lieu, puis enregistrez."
                ),
            )
            return HttpResponseRedirect(
                reverse("staff_admin:reseaux_sociaux_configurationreseauxsociaux_changelist")
            )

        uuid_du_lieu_courant = str(connection.tenant.uuid)
        return HttpResponseRedirect(
            adresse_d_autorisation(
                uuid_du_lieu_courant, configuration_reseaux.instagram_id_de_l_app
            )
        )

    def connecter_mobilizon(self, request):
        """
        Enregistre l'app de Lespass sur l'instance si besoin, puis envoie la personne
        vers la page d'autorisation de l'instance, avec un `state` signé qui porte
        l'uuid du lieu courant.
        / Registers Lespass' app on the instance if needed, then sends the person to
        the instance's authorization page, with a signed state carrying the venue uuid.

        LOCALISATION : Administration/admin/reseaux_sociaux.py

        FLUX : bouton « Connecter Mobilizon » -> CETTE VUE -> page d'autorisation de
        l'instance -> reseaux_sociaux/views.py RetourMobilizonViewSet (domaine principal
        du lieu) -> retour sur la page de configuration avec ?mobilizon=...

        L'app est enregistrée (POST /apps) :
        - si le lieu n'en a pas encore sur cette instance ;
        - ou si l'adresse de retour du lieu a changé (nouveau domaine principal) : elle
          est figée dans l'app, il faut donc une nouvelle app.
        / The app is registered if there is none yet, or if the callback URL changed.

        CONTRAINTE : cette vue ne tourne pas dans une transaction (ATOMIC_REQUESTS est
        éteint, et admin_view n'en ouvre pas). L'appel à Mobilizon ne garde donc aucun
        verrou en base.
        / No transaction here: the Mobilizon call holds no database lock.
        """
        adresse_de_la_configuration = reverse(
            "staff_admin:reseaux_sociaux_configurationreseauxsociaux_changelist"
        )
        # On lit la ligne EN BASE, pas le cache de django-solo.
        # / Read the row from the DATABASE, not the solo cache.
        configuration_reseaux = ConfigurationReseauxSociaux.objects.get(
            pk=ConfigurationReseauxSociaux.singleton_instance_id
        )
        if not configuration_reseaux.mobilizon_url_instance:
            messages.error(
                request,
                _("Renseignez d'abord l'adresse de votre instance, puis enregistrez."),
            )
            return HttpResponseRedirect(adresse_de_la_configuration)

        adresse_de_retour_du_lieu = adresse_de_retour_mobilizon()
        l_app_est_a_enregistrer = (
            not configuration_reseaux.mobilizon_client_id
            or configuration_reseaux.mobilizon_adresse_de_retour
            != adresse_de_retour_du_lieu
        )
        if l_app_est_a_enregistrer:
            configuration_du_lieu = Configuration.get_solo()
            domaine_principal_du_lieu = connection.tenant.get_primary_domain().domain
            try:
                client_id, client_secret = enregistrer_l_app(
                    configuration_reseaux.mobilizon_url_instance,
                    f"TiBillet – {configuration_du_lieu.organisation}",
                    adresse_de_retour_du_lieu,
                    f"https://{domaine_principal_du_lieu}/",
                )
            except ErreurMobilizon as erreur_mobilizon:
                # Le message d'ErreurMobilizon ne contient jamais de secret.
                # / ErreurMobilizon's message never contains a secret.
                messages.error(
                    request,
                    _("L'instance Mobilizon a refusé la connexion : %(erreur)s")
                    % {"erreur": erreur_mobilizon},
                )
                return HttpResponseRedirect(adresse_de_la_configuration)

            configuration_reseaux.mobilizon_client_id = client_id
            configuration_reseaux.set_client_secret_mobilizon(client_secret)
            configuration_reseaux.mobilizon_adresse_de_retour = adresse_de_retour_du_lieu
            # RÈGLE : seulement les champs de l'app, jamais la ligne entière : un
            # save() complet pourrait réécrire un jeton déjà renouvelé ailleurs.
            # / RULE: the app fields only, never the whole row.
            configuration_reseaux.save(
                update_fields=[
                    "mobilizon_client_id",
                    "mobilizon_client_secret",
                    "mobilizon_adresse_de_retour",
                ]
            )

        uuid_du_lieu_courant = str(connection.tenant.uuid)
        return HttpResponseRedirect(
            adresse_d_autorisation_mobilizon(
                configuration_reseaux.mobilizon_url_instance,
                configuration_reseaux.mobilizon_client_id,
                configuration_reseaux.mobilizon_adresse_de_retour,
                uuid_du_lieu_courant,
            )
        )

    def creer_groupe_mobilizon(self, request):
        """
        Crée le groupe Mobilizon du lieu, puis revient à la page de configuration avec
        un message.
        / Creates the venue's Mobilizon group, then goes back to the configuration page
        with a message.

        LOCALISATION : Administration/admin/reseaux_sociaux.py

        FLUX : bouton « Créer le groupe » (bouton_de_connexion_mobilizon) -> CETTE VUE
        -> reseaux_sociaux/copie_mobilizon.py creer_le_groupe_du_lieu() -> retour sur
        la page de configuration.

        CONTRAINTE : cette vue ne tourne pas dans une transaction (ATOMIC_REQUESTS est
        éteint, et admin_view n'en ouvre pas). C'est indispensable :
        jeton_mobilizon_valide() doit être appelée hors de toute transaction.
        / No transaction here, as jeton_mobilizon_valide() requires.
        """
        adresse_de_la_configuration = reverse(
            "staff_admin:reseaux_sociaux_configurationreseauxsociaux_changelist"
        )
        try:
            creer_le_groupe_du_lieu()
        except ErreurMobilizon as erreur_mobilizon:
            # Le message d'ErreurMobilizon ne contient jamais de jeton.
            # / ErreurMobilizon's message never contains a token.
            messages.error(
                request,
                _("Mobilizon a refusé la création du groupe : %(erreur)s")
                % {"erreur": erreur_mobilizon},
            )
            return HttpResponseRedirect(adresse_de_la_configuration)

        messages.success(
            request,
            _("Groupe Mobilizon créé. Les événements à venir vont y être copiés."),
        )
        return HttpResponseRedirect(adresse_de_la_configuration)

    def change_view(self, request, object_id, form_url="", extra_context=None):
        """
        Affiche le résultat de la connexion Instagram, lu dans ?instagram=, et celui de
        la connexion Mobilizon, lu dans ?mobilizon=.
        / Shows the Instagram and Mobilizon connection results, read from the URL.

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

            resultat_de_la_connexion_mobilizon = request.GET.get("mobilizon")
            if resultat_de_la_connexion_mobilizon == "connecte":
                messages.success(request, _("Mobilizon connecté."))
            elif resultat_de_la_connexion_mobilizon == "aucun_groupe":
                messages.warning(
                    request,
                    _(
                        "Votre compte ne peut publier dans aucun groupe Mobilizon : "
                        "créez le groupe du lieu avec le bouton « Créer le groupe »."
                    ),
                )
            elif resultat_de_la_connexion_mobilizon == "echec":
                messages.error(
                    request,
                    _(
                        "La connexion Mobilizon a échoué. Vérifiez l'adresse de "
                        "l'instance, puis réessayez."
                    ),
                )
        return super().change_view(request, object_id, form_url, extra_context)

    def save_model(self, request, obj, form, change):
        """
        Enregistre la configuration. Si un nouveau jeton Mastodon est collé,
        il est d'abord vérifié auprès de l'instance. Une nouvelle clé secrète Instagram
        est chiffrée telle quelle : Instagram ne la vérifie qu'à la connexion.
        / Saves the configuration. A newly pasted Mastodon token is checked first; a
        new Instagram app secret is encrypted as is.

        LOCALISATION : Administration/admin/reseaux_sociaux.py

        FLUX :
        1. Si l'adresse de l'instance a changé, l'ancien jeton et le nom du compte
           sont effacés, quelle que soit la suite. Sans nouveau jeton : avertissement.
        2. Nouveau jeton : verifier_le_jeton() interroge l'instance.
           - Succès : le jeton est chiffré, le nom du compte et la limite de
             caractères sont enregistrés, avec un message de succès.
           - Échec : message d'erreur. Le jeton N'EST PAS écrit. Le reste du
             formulaire est enregistré quand même.
        3. Si l'adresse de l'instance Mobilizon a changé : l'app, les jetons, les
           groupes et le groupe choisi sont effacés. Un jeton ne part jamais vers une
           autre instance.
        4. Enregistrement des seuls champs du formulaire et des champs calculés ici.
        5. Si un groupe Mobilizon vient d'être choisi, les événements à venir
           reçoivent leur Publication Mobilizon (copier_les_evenements_a_venir).

        RÈGLE : jamais de save() complet. L'objet de l'admin a été lu au début de la
        requête. Entre-temps, une tâche a pu renouveler le jeton Mobilizon : le jeton
        de renouvellement change à chaque usage, et l'ancien devient invalide. Un save()
        complet réécrirait l'ancien. On écrit donc avec update_fields, et les champs
        mobilizon_jeton* ne sont écrits QUE pour être effacés (changement d'instance).
        / RULE: never a full save(). A token renewal may have happened since the admin
        read the object; a full save() would put back an invalidated refresh token.

        INDISPENSABLE : set_jeton_mastodon() n'est appelé QU'APRÈS une vérification
        réussie. Un jeton refusé ne doit jamais arriver en base, même chiffré.
        / set_jeton_mastodon() is called ONLY after a successful check.

        Pas de sanitize_textfields() ici : les modèles de texte sont du texte brut,
        pas du HTML. clean_html() remplacerait « & » par « &amp; » dans les posts.
        / No sanitize_textfields(): templates are plain text, clean_html() would
        turn "&" into "&amp;" in the posts.
        """
        nouveau_jeton = form.cleaned_data.get("nouveau_jeton_mastodon")

        # Les champs à écrire : ceux du formulaire, puis ceux calculés plus bas.
        # Un même nom peut être ajouté deux fois : save() en fait un ensemble.
        # / Fields to write: the form's, then the ones computed below. A name added
        # twice is fine: save() turns the list into a set.
        champs_a_enregistrer = list(ConfigurationReseauxSociauxForm.Meta.fields)

        # La clé secrète va avec son app : quand l'ID de l'app change, l'ancienne
        # clé est effacée, puis remplacée par la nouvelle si elle est collée.
        # / The secret belongs to its app: a new app id clears the old secret.
        nouvelle_cle_secrete = form.cleaned_data.get("nouvelle_cle_secrete_instagram")
        if "instagram_id_de_l_app" in form.changed_data:
            obj.instagram_cle_secrete_de_l_app = None
            champs_a_enregistrer.append("instagram_cle_secrete_de_l_app")
        if nouvelle_cle_secrete:
            obj.set_cle_secrete_de_l_app_instagram(nouvelle_cle_secrete)
            champs_a_enregistrer.append("instagram_cle_secrete_de_l_app")

        # Le jeton d'une instance ne part jamais vers une autre. Quand l'adresse
        # change, l'ancien jeton et le nom du compte sont effacés D'ABORD, quelle que
        # soit la suite : un nouveau jeton refusé ne les fait pas revenir.
        # / A token is never sent to another server: a new URL clears the old token
        # and account name FIRST, whatever happens next.
        l_adresse_de_l_instance_a_change = "mastodon_url_instance" in form.changed_data
        if l_adresse_de_l_instance_a_change:
            # L'avertissement ne parle que d'un jeton qui existait vraiment : au premier
            # enregistrement de l'adresse, il n'y a rien à effacer.
            # / The warning only mentions a token that really existed.
            il_y_avait_un_jeton_mastodon = bool(obj.mastodon_jeton)
            obj.mastodon_jeton = None
            obj.mastodon_nom_du_compte = None
            champs_a_enregistrer.append("mastodon_jeton")
            champs_a_enregistrer.append("mastodon_nom_du_compte")
            if il_y_avait_un_jeton_mastodon and not nouveau_jeton:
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
                    champs_a_enregistrer.append("mastodon_jeton")
                    champs_a_enregistrer.append("mastodon_nom_du_compte")
                    champs_a_enregistrer.append("mastodon_limite_de_caracteres")
                    messages.success(
                        request,
                        _(
                            "Compte Mastodon connecté : %(nom_du_compte)s. Le jeton "
                            "peut lire le compte, publier un statut et envoyer une image."
                        )
                        % {"nom_du_compte": compte_verifie["nom_du_compte"]},
                    )

        # Mobilizon : même règle que Mastodon. Une nouvelle adresse d'instance efface
        # l'app, les jetons, les groupes et le groupe choisi. C'est le SEUL cas où
        # l'admin écrit les champs de jetons Mobilizon : pour les effacer.
        # / Mobilizon: same rule as Mastodon. A new instance URL clears the app, the
        # tokens and the groups: the ONLY case where the admin writes token fields.
        l_instance_mobilizon_a_change = "mobilizon_url_instance" in form.changed_data
        if l_instance_mobilizon_a_change:
            # Une connexion existait si l'app était enregistrée sur l'ancienne instance.
            # Au premier enregistrement de l'adresse, il n'y a rien à effacer.
            # / A connection existed if the app was registered on the old instance.
            il_y_avait_une_connexion_mobilizon = bool(
                obj.mobilizon_client_id or obj.mobilizon_jeton_de_renouvellement
            )
            obj.mobilizon_client_id = None
            obj.mobilizon_client_secret = None
            obj.mobilizon_adresse_de_retour = None
            obj.mobilizon_jeton = None
            obj.mobilizon_jeton_de_renouvellement = None
            obj.mobilizon_jeton_expire_le = None
            obj.mobilizon_renouvellement_echoue_le = None
            obj.mobilizon_groupes = []
            obj.mobilizon_groupe_choisi = None
            champs_a_enregistrer.extend(
                [
                    "mobilizon_client_id",
                    "mobilizon_client_secret",
                    "mobilizon_adresse_de_retour",
                    "mobilizon_jeton",
                    "mobilizon_jeton_de_renouvellement",
                    "mobilizon_jeton_expire_le",
                    "mobilizon_renouvellement_echoue_le",
                    "mobilizon_groupes",
                    "mobilizon_groupe_choisi",
                ]
            )
            if il_y_avait_une_connexion_mobilizon and obj.mobilizon_url_instance:
                messages.warning(
                    request,
                    _(
                        "L'adresse de l'instance Mobilizon a changé : la connexion "
                        "précédente est effacée. Cliquez sur « Connecter Mobilizon »."
                    ),
                )

        le_groupe_mobilizon_vient_d_etre_choisi = bool(
            "mobilizon_groupe_choisi" in form.changed_data
            and obj.mobilizon_groupe_choisi
            and not l_instance_mobilizon_a_change
        )

        obj.save(update_fields=champs_a_enregistrer)

        # save() de django-solo met la ligne ENTIÈRE de cet objet dans son cache, même
        # avec update_fields : les jetons Mobilizon lus au début de la requête y
        # reviendraient. On vide le cache : le prochain get_solo() relit la base.
        # / solo's save() caches this WHOLE object, even with update_fields, so the
        # tokens read at request start would come back: clear the cache instead.
        ConfigurationReseauxSociaux.clear_cache()
        # save_model tourne dans la transaction de changeform_view. Avant le commit,
        # un get_solo() d'une autre requête lit encore l'ANCIENNE ligne en base et la
        # remet en cache. On vide donc le cache une seconde fois, après le commit.
        # / save_model runs inside changeform_view's transaction: a concurrent
        # get_solo() before the commit would cache the OLD row, so clear again after.
        transaction.on_commit(ConfigurationReseauxSociaux.clear_cache)

        if le_groupe_mobilizon_vient_d_etre_choisi and obj.mobilizon_est_connecte():
            copier_les_evenements_a_venir()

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


class PublicationDateFilter(admin.SimpleListFilter):
    """
    « Dans le futur » par défaut, « Passé », « Tous ». Même mécanisme qu'EventDateFilter
    (Administration/admin_tenant.py) : le premier choix (aucune valeur dans l'URL) est
    renommé « Dans le futur » et filtre. « Tous » a sa propre valeur.
    / "In the future" by default, then "Past" and "All", like EventDateFilter.

    « Dans le futur » garde aussi les publications passées qui ne sont pas publiées
    (en échec, en cours, en retard) : elles demandent une action, et s'affichent en
    tête de liste (PublicationAdmin.get_queryset).
    / "In the future" also keeps past unpublished ones: they need an action.

    LOCALISATION : Administration/admin/reseaux_sociaux.py

    La date comparée est la date prévue de la publication, pas celle de l'événement.
    / Compares the publication's planned date, not the event's date.
    """

    title = _("Date prévue")
    parameter_name = "date_publication"

    def choices(self, changelist):
        choix = list(super().choices(changelist))
        choix[0]["display"] = _("Dans le futur")
        return choix

    def lookups(self, request, model_admin):
        return [
            ("passe", _("Passé")),
            ("tous", _("Tous")),
        ]

    def queryset(self, request, queryset):
        maintenant = timezone.now()
        if self.value() is None:
            return queryset.filter(
                Q(date_prevue__gte=maintenant) | ~Q(etat=Publication.ETAT_PUBLIEE)
            )
        if self.value() == "passe":
            return queryset.filter(date_prevue__lt=maintenant)
        return queryset


@admin.register(Publication, site=staff_admin_site)
class PublicationAdmin(ModelAdmin):
    """
    Toutes les publications du lieu : prévues, en cours, publiées ou en échec.
    / All the venue's publications: planned, in progress, published or failed.

    LOCALISATION : Administration/admin/reseaux_sociaux.py

    Lecture seule : les publications sont créées par la programmation
    (reseaux_sociaux/programmation.py) et mises à jour par l'envoi
    (reseaux_sociaux/publication.py). Rien ne se saisit à la main.
    reseaux_sociaux est une app de tenant : la table est dans le schéma du lieu, la
    liste ne montre donc que les publications de ce lieu.
    / Read-only. Tenant app: the table lives in the venue's schema.

    Seule action : le bouton « Publier maintenant » de chaque ligne (colonne
    bouton_publier_maintenant, vues publier_maintenant et etat_du_bouton).
    / Only action: the per-row "Publier maintenant" button.
    """

    # Le style du petit spinner du bouton « Publier maintenant ».
    # / The style of the "Publier maintenant" button's spinner.
    list_before_template = "admin/reseaux_sociaux/style_du_bouton_publier_maintenant.html"

    list_display = [
        "date_prevue_a_l_heure_du_lieu",
        "evenement_annonce",
        "reseau",
        "format",
        "moment",
        "etat_de_la_publication",
        "lien_de_la_publication",
        "message_d_erreur",
        "bouton_publier_maintenant",
    ]
    # Mêmes filtres que la liste des événements : futur / passé / tous, puis une plage
    # de dates. Les prochaines publications s'affichent en premier.
    # / Same filters as the event list; next publications first.
    list_filter = [
        PublicationDateFilter,
        ("date_prevue", RangeDateTimeFilterWithTimeZone),
        "etat",
        "reseau",
        "format",
        "moment",
    ]
    date_hierarchy = "date_prevue"
    search_fields = ["event__name"]
    list_select_related = ["event"]

    def get_queryset(self, request):
        """
        Chaque publication reçoit `a_traiter` : 0 si elle demande une action (en
        échec, ou date passée sans être publiée), 1 sinon. Lu par get_ordering().
        / Each publication gets `a_traiter`: 0 when it needs an action, else 1.

        Pas de super().get_queryset() : il trie avec get_ordering() AVANT
        l'annotation, et `a_traiter` n'existerait pas encore (FieldError).
        / No super(): it orders before the annotation exists.
        """
        maintenant = timezone.now()
        publication_a_traiter = Q(etat=Publication.ETAT_ECHEC) | (
            Q(date_prevue__lt=maintenant) & ~Q(etat=Publication.ETAT_PUBLIEE)
        )
        publications_annotees = Publication.objects.annotate(
            a_traiter=Case(
                When(publication_a_traiter, then=Value(0)),
                default=Value(1),
                output_field=IntegerField(),
            )
        )
        return publications_annotees.order_by(*self.get_ordering(request))

    def get_ordering(self, request):
        # Celles qui demandent une action en tête, puis les prochaines en premier.
        # Pas dans `ordering` : l'annotation n'est pas un champ du modèle, le
        # contrôle de l'admin (admin.E033) la refuserait.
        # / Publications needing an action first, then the next ones.
        return ["a_traiter", "date_prevue"]

    @display(description=_("Date prévue"), ordering="date_prevue")
    def date_prevue_a_l_heure_du_lieu(self, publication):
        """
        La date prévue à l'heure du lieu, précédée du jour de la semaine en abrégé
        (« Lun », « Mar »...), comme la liste des événements.
        / The planned date in the venue's time, prefixed with the abbreviated weekday.
        """
        fuseau_du_lieu = Configuration.get_solo().get_tzinfo()
        date_prevue_locale = timezone.localtime(publication.date_prevue, fuseau_du_lieu)
        # Le format "D" de Django est traduit selon la langue active.
        # / Django's "D" format is translated into the active language.
        jour_de_la_semaine_abrege = date_format(date_prevue_locale, "D").capitalize()
        date_et_heure = date_format(date_prevue_locale, "DATETIME_FORMAT")
        return f"{jour_de_la_semaine_abrege} {date_et_heure}"

    @display(description=_("Événement"), ordering="event__name")
    def evenement_annonce(self, publication):
        """
        Le nom de l'événement, en lien vers son onglet « Réseaux sociaux ».
        / The event name, linking to its "Réseaux sociaux" tab.
        """
        adresse_de_l_onglet = (
            reverse("staff_admin:BaseBillet_event_change", args=[publication.event.pk])
            + "#preparation_communication"
        )
        return format_html('<a href="{}">{}</a>', adresse_de_l_onglet, publication.event.name)

    @display(
        description=_("État"),
        ordering="etat",
        label={
            Publication.ETAT_PREVUE: "info",
            Publication.ETAT_EN_COURS: "warning",
            Publication.ETAT_PUBLIEE: "success",
            Publication.ETAT_ECHEC: "danger",
        },
    )
    def etat_de_la_publication(self, publication):
        """
        L'état, en pastille de couleur. Une copie Mobilizon annulée reste « publiée »
        (elle existe toujours sur Mobilizon) : la pastille dit qu'elle est annulée.
        / The state, as a coloured label; a cancelled Mobilizon copy says so.
        """
        if publication.annulee_sur_le_reseau:
            return publication.etat, _("Annulée sur Mobilizon")
        return publication.etat, publication.get_etat_display()

    @display(description=_("Lien"))
    def lien_de_la_publication(self, publication):
        """
        Le lien du post publié, dans un nouvel onglet. Une story renvoie à la page des
        stories du compte, visible 24 h seulement.
        / The published post's link; a story links to the account's stories page.
        """
        if not publication.url:
            return "—"
        return format_html(
            '<a href="{}" target="_blank" rel="noopener noreferrer">{}</a>',
            publication.url,
            _("Voir"),
        )

    # --- « Publier maintenant » / "Publish now" ---

    def raison_de_ne_pas_publier_maintenant(self, publication):
        """
        Dit pourquoi cette publication ne peut pas partir tout de suite.
        Renvoie None si elle le peut.
        / Says why this publication cannot go right now; None if it can.

        LOCALISATION : Administration/admin/reseaux_sociaux.py

        Une publication peut partir tout de suite si :
        - c'est une annonce Instagram ou Mastodon (la copie Mobilizon a sa propre
          synchronisation, voir reseaux_sociaux/copie_mobilizon.py) ;
        - elle est « prévue » ou « en échec » ;
        - l'événement n'a pas commencé (sinon : « Trop tard ») ;
        - pour un échec : aucune autre annonce du même événement, au même moment, sur
          le même réseau, n'est prévue, en cours ou publiée. Sinon le post partirait
          deux fois (la programmation recrée une annonce prévue après un échec).

        :param publication: la Publication
        :return: un message traduit, ou None
        """
        c_est_une_annonce = publication.reseau in (
            Publication.RESEAU_INSTAGRAM,
            Publication.RESEAU_MASTODON,
        )
        if not c_est_une_annonce:
            return _("La copie Mobilizon se met à jour toute seule.")

        if publication.etat not in (Publication.ETAT_PREVUE, Publication.ETAT_ECHEC):
            return _("Cette annonce est déjà partie ou en cours d'envoi.")

        l_evenement_a_commence = publication.event.datetime <= timezone.now()
        if l_evenement_a_commence:
            return _("Trop tard : l'événement a commencé.")

        if publication.etat == Publication.ETAT_ECHEC:
            une_autre_annonce_existe = (
                Publication.objects.filter(
                    event=publication.event,
                    reseau=publication.reseau,
                    moment=publication.moment,
                    etat__in=[
                        Publication.ETAT_PREVUE,
                        Publication.ETAT_EN_COURS,
                        Publication.ETAT_PUBLIEE,
                    ],
                )
                .exclude(uuid=publication.uuid)
                .exists()
            )
            if une_autre_annonce_existe:
                return _(
                    "Une autre annonce de ce moment est déjà prévue ou publiée : "
                    "utilisez sa ligne."
                )

        return None

    def rendre_le_bouton(self, request, publication, message=None):
        """
        Le fragment HTML de la colonne « Publier maintenant », selon l'état de la ligne.
        Sert à l'affichage de la liste (request = None) et aux réponses htmx.
        / The "Publier maintenant" cell fragment, by row state; used by the list
        (request = None) and by the htmx answers.

        LOCALISATION : Administration/admin/reseaux_sociaux.py

        Les quatre affichages (gabarit bouton_publier_maintenant.html) :
        - « bouton » : la ligne peut partir. Un échec montre son message au-dessus ;
        - « suivi » : la ligne est prévue ou en cours après un clic. Le fragment se
          redemande toutes les 2 s, jusqu'à « publiée » ou « échec » ;
        - « publiee » : le lien « Voir » du post ;
        - « rien » : un tiret, ou la raison du refus.

        :param request: la requête, ou None pendant l'affichage de la liste
        :param publication: la Publication, ou None si elle a été supprimée
        :param message: un message à afficher (refus, erreur)
        :return: du HTML (SafeString)
        """
        uuid_de_la_publication = None
        if publication is not None:
            uuid_de_la_publication = publication.uuid

        contexte = {
            "publication": publication,
            "uuid_de_la_publication": uuid_de_la_publication,
            "message": message,
            "affichage": "rien",
        }
        if publication is not None:
            if publication.etat == Publication.ETAT_PUBLIEE:
                contexte["affichage"] = "publiee"
            elif self.raison_de_ne_pas_publier_maintenant(publication) is None:
                contexte["affichage"] = "bouton"
                if publication.etat == Publication.ETAT_ECHEC and message is None:
                    contexte["message"] = publication.message_d_erreur

        return render_to_string(
            "admin/reseaux_sociaux/bouton_publier_maintenant.html",
            contexte,
            request=request,
        )

    @display(description=_("Publier"))
    def bouton_publier_maintenant(self, publication):
        """
        La colonne « Publier » : le bouton « Publier maintenant », ou un tiret.
        / The "Publier" column: the "Publier maintenant" button, or a dash.
        """
        return self.rendre_le_bouton(None, publication)

    def get_urls(self):
        """
        Ajoute les deux routes du bouton « Publier maintenant » devant celles de la liste.
        / Adds the two "Publier maintenant" routes before the list's.

        admin_view() réserve les routes aux admins du lieu (StaffAdminSite.has_permission).
        Le lancement envoie l'annonce sur un réseau : POST seulement, avec le jeton CSRF.
        / admin_view() restricts the routes to the venue's admins. Launching posts on a
        network: POST only, CSRF checked.
        """
        routes_de_l_admin = super().get_urls()
        routes_du_bouton = [
            path(
                "<uuid:uuid_de_la_publication>/publier-maintenant/",
                self.admin_site.admin_view(
                    csrf_protect(require_POST(self.publier_maintenant))
                ),
                name="reseaux_sociaux_publication_publier_maintenant",
            ),
            path(
                "<uuid:uuid_de_la_publication>/etat-du-bouton/",
                self.admin_site.admin_view(self.etat_du_bouton),
                name="reseaux_sociaux_publication_etat_du_bouton",
            ),
        ]
        return routes_du_bouton + routes_de_l_admin

    def publier_maintenant(self, request, uuid_de_la_publication):
        """
        Lance la publication d'une annonce tout de suite, puis renvoie le fragment de
        suivi (spinner) qui se redemande toutes les 2 s.
        / Launches an announcement right now, then returns the polling fragment.

        LOCALISATION : Administration/admin/reseaux_sociaux.py

        FLUX :
        1. Clic sur « Publier maintenant » (hx-post, bouton désactivé pendant l'envoi).
        2. raison_de_ne_pas_publier_maintenant() : un refus renvoie le fragment avec
           sa raison.
        3. La ligne passe (ou reste) « prévue », avec la date de maintenant. Un échec
           perd son ancien message. Si le moteur ne la voit plus « prévue » ou
           « échec » (prise entre-temps), on ne lance rien.
        4. reseaux_sociaux/tasks.py publier_une_annonce_maintenant (Celery) publie.
           Si Celery ne la prend pas, la date de maintenant la fait partir au
           prochain passage du moteur (10 minutes au plus).
        5. Le fragment de suivi interroge etat_du_bouton toutes les 2 s.

        Pas de doublon : publier_une_annonce() ne prend que l'état « prévue », sous
        verrou (voir reseaux_sociaux/publication.py).
        / No duplicate: only "planned" rows are taken, under lock.
        """
        publication = get_object_or_404(
            Publication.objects.select_related("event"), uuid=uuid_de_la_publication
        )

        raison_du_refus = self.raison_de_ne_pas_publier_maintenant(publication)
        if raison_du_refus is not None:
            return HttpResponse(
                self.rendre_le_bouton(request, publication, message=raison_du_refus)
            )

        # La condition sur l'état rend l'écriture sûre : si le moteur a pris la ligne
        # entre la lecture et ici, update() ne touche rien.
        # / The state condition makes the write safe: if the engine took the row
        # meanwhile, update() changes nothing.
        nombre_de_lignes_relancees = Publication.objects.filter(
            uuid=publication.uuid,
            etat__in=[Publication.ETAT_PREVUE, Publication.ETAT_ECHEC],
        ).update(
            etat=Publication.ETAT_PREVUE,
            date_prevue=timezone.now(),
            message_d_erreur="",
        )
        if nombre_de_lignes_relancees == 1:
            publier_une_annonce_maintenant.delay(str(publication.uuid))

        return HttpResponse(
            render_to_string(
                "admin/reseaux_sociaux/bouton_publier_maintenant.html",
                {
                    "publication": publication,
                    "uuid_de_la_publication": publication.uuid,
                    "affichage": "suivi",
                },
                request=request,
            )
        )

    def etat_du_bouton(self, request, uuid_de_la_publication):
        """
        Le fragment de la colonne « Publier », relu en base. Appelé toutes les 2 s par
        le fragment de suivi, tant que la ligne est prévue ou en cours.
        / The "Publier" cell, re-read from the database; polled every 2 s while the
        row is planned or in progress.

        LOCALISATION : Administration/admin/reseaux_sociaux.py

        - Prévue ou en cours : le fragment de suivi, qui continue d'interroger.
        - Publiée : le lien « Voir ». Échec : le message et le bouton. Le suivi s'arrête.
        - Supprimée (événement dépublié ou archivé pendant l'envoi) : un message.
        / Planned or in progress: keep polling. Published, failed or deleted: stop.
        """
        publication = (
            Publication.objects.select_related("event")
            .filter(uuid=uuid_de_la_publication)
            .first()
        )
        if publication is None:
            return HttpResponse(
                self.rendre_le_bouton(
                    request,
                    None,
                    message=_(
                        "L'annonce a été retirée : l'événement est dépublié ou archivé."
                    ),
                )
            )

        la_publication_est_en_attente = publication.etat in (
            Publication.ETAT_PREVUE,
            Publication.ETAT_EN_COURS,
        )
        if la_publication_est_en_attente:
            return HttpResponse(
                render_to_string(
                    "admin/reseaux_sociaux/bouton_publier_maintenant.html",
                    {
                        "publication": publication,
                        "uuid_de_la_publication": publication.uuid,
                        "affichage": "suivi",
                    },
                    request=request,
                )
            )

        return HttpResponse(self.rendre_le_bouton(request, publication))

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_add_permission(self, request):
        # Les publications sont créées par la programmation, jamais à la main.
        # / Publications are created by the scheduling, never by hand.
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


# Les statuts de communication où la longueur des textes est vérifiée : des annonces
# vont être créées (« À programmer »), ou des annonces déjà prévues peuvent encore
# partir (« Programmée », « En erreur »).
# Avec « Pas besoin », « Com' à faire » et « Publiée », rien ne part : la fiche
# s'enregistre même avec un texte trop long.
# / Statuses where text length is checked: announcements will be created or may still
# be sent. With the other statuses nothing is sent, so the page always saves.
STATUTS_OU_LES_TEXTES_SONT_VERIFIES = [
    Event.COMMUNICATION_A_PROGRAMMER,
    Event.COMMUNICATION_PROGRAMMEE,
    Event.COMMUNICATION_EN_ERREUR,
]


class PreparationCommunicationForm(forms.ModelForm):
    """
    Formulaire de l'onglet « Réseaux sociaux » de la fiche événement.
    / Form of the event page's "Réseaux sociaux" tab.

    LOCALISATION : Administration/admin/reseaux_sociaux.py

    Un champ hors modèle : la case « Régénérer les textes depuis le modèle ».
    Cochée, elle remplace les trois textes par ceux des modèles du lieu, à
    l'enregistrement. Pas de bouton ni de JavaScript.
    / One non-model field: the "regenerate" box rewrites the three texts on save.

    clean() refuse un texte trop long, compté APRÈS le remplacement des mentions,
    seulement si des annonces peuvent partir (voir STATUTS_OU_LES_TEXTES_SONT_VERIFIES).
    / clean() refuses a too long text, only when announcements may be sent.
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
            "mentions_instagram",
            "mentions_mastodon",
            "texte_instagram",
            "texte_mastodon",
            "texte_relance_mastodon",
            "image_post",
            "mode_image_post",
            "image_story",
            "mode_image_story",
        ]
        # Les deux choix sous chaque aperçu : des boutons radio, pas un menu.
        # / The two choices under each preview: radio buttons, not a menu.
        widgets = {
            "mode_image_post": UnfoldAdminRadioSelectWidget(),
            "mode_image_story": UnfoldAdminRadioSelectWidget(),
        }

    def clean(self):
        """
        Vérifie la longueur des textes des réseaux connectés, mentions comprises, si le
        statut de la com' choisi à l'écran le demande.
        / Checks the connected networks' texts, if the chosen status requires it.

        Les valeurs viennent de cleaned_data, pas de l'instance : l'instance n'a pas
        encore les textes et les comptes saisis.
        Si la case « Régénérer » est cochée, ce sont les textes régénérés qui seront
        enregistrés : ce sont eux qu'on vérifie.
        / Values come from cleaned_data. With "regenerate" ticked, the regenerated
        texts are the ones saved, so they are the ones checked.
        """
        cleaned_data = super().clean()

        # INDISPENSABLE : l'événement vient de cleaned_data["event"], ajouté par le
        # formset de l'admin. Il porte les valeurs saisies à l'écran, dont le statut.
        # Ici, self.instance.event est encore l'événement relu en base, avec l'ANCIEN
        # statut. Il ne sert que si le formulaire est utilisé seul, sans formset.
        # / REQUIRED: the formset's "event" holds the typed values, including the
        # status. self.instance.event is still the database version at this point.
        evenement = cleaned_data.get("event") or self.instance.event

        if evenement.statut_communication not in STATUTS_OU_LES_TEXTES_SONT_VERIFIES:
            return cleaned_data

        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()

        if cleaned_data.get("regenerer_depuis_le_modele"):
            textes_a_verifier = textes_depuis_les_modeles(
                evenement,
                configuration_reseaux,
                mentions_instagram=cleaned_data.get("mentions_instagram") or "",
                mentions_mastodon=cleaned_data.get("mentions_mastodon") or "",
            )
        else:
            textes_a_verifier = cleaned_data

        # Un champ invalide n'est pas dans cleaned_data : get() avec un texte vide.
        # / An invalid field is missing from cleaned_data.
        erreurs_par_champ = erreurs_de_longueur(
            textes_a_verifier,
            cleaned_data.get("mentions_instagram") or "",
            cleaned_data.get("mentions_mastodon") or "",
            configuration_reseaux,
        )
        # Chaque erreur va sous son champ, jamais en erreur générale : le gabarit
        # d'onglet d'Unfold n'affiche pas les erreurs générales. On ne verrait que
        # « Corrigez l'erreur ci-dessous », sans savoir laquelle.
        # / Each error goes under its field: Unfold's tab template hides general errors.
        for nom_du_champ, message_d_erreur in erreurs_par_champ.items():
            self.add_error(nom_du_champ, message_d_erreur)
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
            # Les mentions saisies comptent dans la longueur : la description longue
            # est coupée pour que le texte tienne AVEC elles.
            # / The typed mentions count: the long description is cut to fit with them.
            textes_regeneres = textes_depuis_les_modeles(
                self.instance.event,
                ConfigurationReseauxSociaux.get_solo(),
                mentions_instagram=self.cleaned_data.get("mentions_instagram") or "",
                mentions_mastodon=self.cleaned_data.get("mentions_mastodon") or "",
            )
            self.instance.texte_instagram = textes_regeneres["texte_instagram"]
            self.instance.texte_mastodon = textes_regeneres["texte_mastodon"]
            self.instance.texte_relance_mastodon = textes_regeneres[
                "texte_relance_mastodon"
            ]
        preparation_enregistree = super().save(commit=commit)

        # Les aperçus de la mise en forme NON choisie ne servent plus : on supprime
        # leurs JPEG. L'aperçu choisi et les images d'origine restent.
        # / The previews of the layout NOT chosen are deleted; the chosen one and the
        # original images stay.
        supprimer_un_jpeg(nom_de_l_apercu(
            preparation_enregistree, "post", autre_mode(preparation_enregistree.mode_image_post)
        ))
        supprimer_un_jpeg(nom_de_l_apercu(
            preparation_enregistree, "story", autre_mode(preparation_enregistree.mode_image_story)
        ))
        return preparation_enregistree


def nom_de_l_apercu(preparation, format_de_l_image, mode):
    """
    Le nom du JPEG d'aperçu d'une préparation, pour un format et une mise en forme.
    Exemple : « apercu-12-post-flou ».
    / The preview JPEG's name for a preparation, a format and a layout.
    """
    return f"apercu-{preparation.pk}-{format_de_l_image}-{mode}"


def autre_mode(mode):
    """L'autre mise en forme. / The other layout."""
    if mode == MODE_FLOU:
        return MODE_RECADRER
    return MODE_FLOU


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

    fields = [
        "mentions_instagram",
        "mentions_mastodon",
        "texte_instagram",
        "texte_mastodon",
        "texte_relance_mastodon",
        "regenerer_depuis_le_modele",
        "image_post",
        "apercu_de_l_image_du_post",
        "mode_image_post",
        "image_story",
        "apercu_de_l_image_de_la_story",
        "mode_image_story",
        "publications_de_l_evenement",
    ]
    readonly_fields = [
        "apercu_de_l_image_du_post",
        "apercu_de_l_image_de_la_story",
        "publications_de_l_evenement",
    ]

    def _apercus_d_une_image(self, preparation, image_source, format_de_l_image, taille):
        """
        Les deux vrais JPEG d'une image, côte à côte : recadré et sur fond flouté,
        exactement comme ils partiraient à Instagram (reseaux_sociaux/images.py). Le
        choix se fait avec les boutons placés juste dessous (mode_image_post ou
        mode_image_story). Un JPEG n'est refabriqué que si l'image source a changé.
        Styles en ligne : les classes Tailwind absentes du paquet d'Unfold ne s'affichent pas.
        / Both real JPEGs side by side; the radio buttons below choose one.

        :param preparation: la PreparationCommunication
        :param image_source: le fichier image d'origine (ImageFieldFile), ou None
        :param format_de_l_image: "post" ou "story"
        :param taille: TAILLE_POST ou TAILLE_STORY
        :return: le HTML des deux aperçus, ou un texte
        """
        if not image_source:
            return _("Aucune image.")

        libelles_des_modes = [
            (MODE_RECADRER, _("Recadrée")),
            (MODE_FLOU, _("Fond flouté")),
        ]
        vignettes = []
        try:
            for mode, libelle_du_mode in libelles_des_modes:
                nom_du_jpeg = nom_de_l_apercu(preparation, format_de_l_image, mode)
                adresse_de_l_apercu = fabriquer_un_apercu(
                    image_source.path, taille, nom_du_jpeg, mode
                )
                # La date de fabrication dans l'adresse : un JPEG refabriqué (image
                # source changée) n'est pas resservi depuis le cache du navigateur.
                # / The build time in the URL busts the browser cache.
                date_de_fabrication = int(os.path.getmtime(chemin_du_jpeg(nom_du_jpeg)))
                adresse_de_l_apercu = f"{adresse_de_l_apercu}?v={date_de_fabrication}"
                vignettes.append((adresse_de_l_apercu, libelle_du_mode, format_de_l_image, mode))
        except ErreurInstagram as erreur_d_image:
            # Image illisible ou introuvable : on le dit, sans casser l'onglet.
            # / Unreadable or missing image: say so without breaking the tab.
            return str(erreur_d_image)

        return format_html(
            '<div style="display: flex; gap: 12px; flex-wrap: wrap">{}</div>',
            format_html_join(
                "",
                '<figure style="margin: 0; width: 140px" '
                'data-testid="reseaux-sociaux-apercu-{}-{}">'
                '<img src="{}" alt="" style="width: 100%; border-radius: 4px">'
                '<figcaption style="text-align: center; font-size: 12px">{}</figcaption>'
                "</figure>",
                (
                    (format_vignette, mode_vignette, adresse, libelle)
                    for adresse, libelle, format_vignette, mode_vignette in vignettes
                ),
            ),
        )

    @admin.display(description=_("Aperçus du post (4:5)"))
    def apercu_de_l_image_du_post(self, preparation):
        """
        Les deux mises en forme du post. L'image de remplacement si elle existe, sinon
        l'image de l'événement (get_img() : événement, puis lieu, puis configuration).
        / The post's two layouts, from the replacement image or the event's image.
        """
        image_source = preparation.image_post or preparation.event.get_img()
        return self._apercus_d_une_image(preparation, image_source, "post", TAILLE_POST)

    @admin.display(description=_("Aperçus de la story (9:16)"))
    def apercu_de_l_image_de_la_story(self, preparation):
        """
        Les deux mises en forme de la story.
        / The story's two layouts.
        """
        image_source = preparation.image_story or preparation.event.get_img()
        return self._apercus_d_une_image(preparation, image_source, "story", TAILLE_STORY)

    @admin.display(description=_("Publications"))
    def publications_de_l_evenement(self, preparation):
        """
        Les publications de l'événement : date (heure du lieu), réseau, format, état,
        lien, et le message d'erreur. Une copie Mobilizon « publiée » peut aussi avoir
        un message : celui de sa dernière mise à jour ratée. Une copie annulée sur
        Mobilizon affiche « Annulée sur Mobilizon » à la place de son état.
        / The event's publications: local date, network, format, state, link, and the
        error message (a published Mobilizon copy may hold a failed update's message).
        A cancelled Mobilizon copy shows "Annulée sur Mobilizon" as its state.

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
            # Une copie repassée en « prévue » garde le message de son échec : il n'est
            # montré que sur une publication en échec ou publiée.
            # / A copy planned again keeps its old message: shown only when failed
            # or published.
            message_de_l_echec = ""
            la_publication_a_un_message_d_echec = (
                publication.etat in [Publication.ETAT_ECHEC, Publication.ETAT_PUBLIEE]
                and publication.message_d_erreur
            )
            if la_publication_a_un_message_d_echec:
                message_de_l_echec = format_html("— {}", publication.message_d_erreur)
            etat_affiche = publication.get_etat_display()
            if publication.annulee_sur_le_reseau:
                etat_affiche = _("Annulée sur Mobilizon")
            lignes_de_la_liste.append(
                (
                    date_locale,
                    publication.get_reseau_display(),
                    publication.get_format_display(),
                    etat_affiche,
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
