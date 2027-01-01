"""
Administration des modeles LaBoutik (caisse, points de vente, imprimantes, tables).
/ Admin for LaBoutik models (POS, points of sale, printers, tables).

LOCALISATION : Administration/admin/laboutik.py
"""
import logging
from datetime import date, timedelta

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import connection, transaction
from django.db.models import Case, IntegerField, Value, When
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import path, reverse
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST
from django.utils.html import format_html
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
# ModelAdmin vient de Administration/admin/base.py : c'est le ModelAdmin
# d'Unfold plus le placeholder de recherche tire de search_fields.
# / Project ModelAdmin: Unfold's, plus the search placeholder.
from Administration.admin.base import ModelAdmin, SingletonAdmin
from Administration.admin.filtres import ArchivedFilter, ArchiveFilter
from unfold.admin import TabularInline
from unfold.contrib.filters.admin import RelatedDropdownFilter
from unfold.decorators import display, action
from unfold.widgets import UnfoldAdminSelect2Widget

from Administration.admin.products import ICON_POS, IconPickerWidget
from Administration.admin.site import staff_admin_site
from ApiBillet.permissions import TenantAdminPermissionWithRequest
from QrcodeCashless.models import CarteCashless
from TiBillet.identifiants_pour_les_logs import carte_courte, uuid_court
from AuthBillet.models import TibilletUser
from AuthBillet.utils import get_or_create_user
from laboutik.tasks import envoyer_l_invitation_au_responsable_de_caisse
from BaseBillet.models import Configuration, Product
from comptabilite.balance import balance_de_la_periode, generer_csv_de_la_balance
from comptabilite.ventilation import EcritureDesequilibree
from fedow_connect.fedow_api import CarteInconnueDeFedow, FedowAPI
from laboutik.carte_primaire_ancien_fedow import (
    declarer_la_carte_primaire_a_l_ancien_fedow,
    retirer_la_carte_primaire_de_l_ancien_fedow,
)
from laboutik.models import (
    ImprimanteDeCategorie,
    LaboutikConfiguration,
    Printer,
    Terminal,
    TPEBancaire,
    PointDeVente, ResponsableCaisse, CategorieTable, Table,
    ClotureCaisse,
    ImpressionLog,
    JournalOperation,
    HistoriqueFondDeCaisse,
    CompteComptable,
    MappingMonnaie,
    MappingMoyenDePaiement,
)
from laboutik.services_table import vente_de_l_addition_de_la_table
from laboutik.plan_comptable import (
    CompteComptableManquant,
    ce_qui_manque_pour_exporter,
    monnaies_acceptees_par_le_lieu,
    nom_de_la_monnaie,
    s_assurer_que_le_plan_existe,
)
from unfold.widgets import (
    UnfoldAdminEmailInputWidget,
    UnfoldAdminRadioSelectWidget,
    UnfoldAdminSelectWidget,
    UnfoldAdminTextInputWidget,
)

logger = logging.getLogger(__name__)


class LaboutikConfigurationForm(forms.ModelForm):
    """
    Reglages de la caisse, avec la saisie des identifiants Sunmi Cloud.
    / POS settings, with the Sunmi Cloud credentials input.

    LOCALISATION : Administration/admin/laboutik.py

    Les identifiants sont chiffres en base. On les saisit dans deux champs a part, jamais
    pre-remplis : la page ne montre ni la valeur, ni sa version chiffree. Un champ laisse
    vide garde la valeur enregistree.
    / Credentials are encrypted at rest and typed in two never-prefilled fields.
    """
    nouvel_app_id_sunmi = forms.CharField(
        required=False,
        max_length=60,
        label=_("Nouvel App ID"),
        widget=UnfoldAdminTextInputWidget(attrs={"autocomplete": "off"}),
        help_text=_("Laissez vide pour garder l'identifiant enregistré."),
    )
    nouvelle_app_key_sunmi = forms.CharField(
        required=False,
        max_length=60,
        label=_("Nouvelle App Key"),
        widget=UnfoldAdminTextInputWidget(attrs={"autocomplete": "off"}),
        help_text=_("Laissez vide pour garder la clé enregistrée."),
    )

    class Meta:
        model = LaboutikConfiguration
        # Ces deux champs ne doivent jamais etre ecrits par le formulaire : ils le
        # seraient en clair. Seul save_model les ecrit, chiffres.
        # / Never written by the form (it would be plain text), only by save_model.
        exclude = ("sunmi_app_id", "sunmi_app_key")


@admin.register(LaboutikConfiguration, site=staff_admin_site)
class LaboutikConfigurationAdmin(SingletonAdmin):
    """Admin singleton pour la configuration globale de l'interface caisse.
    Singleton admin for the global POS interface configuration.
    LOCALISATION : Administration/admin/laboutik.py"""
    compressed_fields = True
    warn_unsaved_form = True

    # Mis à None, parce que "SingletonModelAdmin" est une classe de django,
    # et que le template d'unfold n'est pas atteint si on ne fais rien. Permet de respecter les settings.py
    change_form_template = None

    # Le compteur de tickets est en lecture seule pour eviter une remise a zero accidentelle.
    # / Receipt counter is read-only to prevent accidental reset.
    readonly_fields = ('compteur_tickets', 'identifiants_sunmi_enregistres')
    form = LaboutikConfigurationForm

    @display(description=_("Identifiants enregistrés"), boolean=True)
    def identifiants_sunmi_enregistres(self, configuration):
        """Les deux identifiants sont-ils enregistres ? / Are both credentials stored?"""
        return bool(configuration.sunmi_app_id and configuration.sunmi_app_key)

    def save_model(self, request, obj, form, change):
        """
        Chiffre les identifiants Sunmi Cloud saisis, puis enregistre.
        / Encrypts the typed Sunmi Cloud credentials, then saves.
        """
        nouvel_app_id = form.cleaned_data.get("nouvel_app_id_sunmi")
        if nouvel_app_id:
            obj.set_sunmi_app_id(nouvel_app_id)
        nouvelle_app_key = form.cleaned_data.get("nouvelle_app_key_sunmi")
        if nouvelle_app_key:
            obj.set_sunmi_app_key(nouvelle_app_key)
        super().save_model(request, obj, form, change)

    fieldsets = (
        (_('Interface caisse / POS interface'), {
            'fields': (
                'taille_police_articles',
                # `mode_ecole` est volontairement absent : le mecanisme est
                # desactive (l'origine de vente qu'il utilisait n'existe pas,
                # l'activer bloquait tout encaissement). Le champ reste en base,
                # a False, le temps du chantier de remise en conformite LNE.
                # / mode_ecole is deliberately absent: the mechanism is disabled.
                # The field stays in the database, at False, until the LNE
                # compliance work is done.
                # Voir CHANGELOG/2026-07-22-mode-ecole-desactive.md
            ),
        }),
        (_("Ouverture de la caisse"), {
            'fields': (
                # Décochée : tout le monde ouvre la caisse en posant sa carte NFC
                # primaire. Cochée : le bouton « Choisir un·e responsable » s'affiche,
                # sauf pour les responsables « carte NFC uniquement » ou en mode recharge.
                # / Unchecked: everyone opens with the NFC card.
                'ouverture_sans_carte',
            ),
        }),
        (_("Écran de fin de paiement"), {
            'fields': (
                # Montre les adhesions actives de la carte apres un paiement cashless.
                # Voir CHANGELOG/2026-10-03-laboutik-adhesions-apres-paiement.md
                'show_membership_after_payment',
            ),
        }),
        (_('Sunmi Cloud'), {
            'fields': (
                'identifiants_sunmi_enregistres',
                'nouvel_app_id_sunmi',
                'nouvelle_app_key_sunmi',
            ),
            'description': _("Identifiants Sunmi Cloud. Ils sont chiffrés à l'enregistrement."),
        }),
        (_('Ticket de vente / Sale receipt'), {
            'fields': (
                'pied_ticket',
                'compteur_tickets',
            ),
            'description': _(
                "Personnalisation des tickets de vente. "
                "/ Sale receipt customization."
            ),
        }),
        # `rapport_emails` et `rapport_periodicite` sont volontairement absents : les
        # destinataires des rapports de clôture sont ceux du lieu (`Configuration`).
        # Les champs restent en base jusqu'au retrait de l'ancienne clôture.
        # / The register's report e-mail fields are deliberately absent: recipients
        #   are the venue's. The fields stay in the database for now.
    )

    def has_add_permission(self, request):
        # Singleton : pas de creation manuelle — get_or_create suffit
        # Singleton: no manual creation — get_or_create is enough
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


class RadioAvecDescriptionWidget(UnfoldAdminRadioSelectWidget):
    """
    Boutons radio Unfold, avec une phrase d'explication sous chaque choix.
    / Unfold radio buttons, with an explanation under each choice.

    LOCALISATION : Administration/admin/laboutik.py

    Gabarit d'un choix : admin/widgets/radio_option_avec_description.html
    La description est reliee au bouton par aria-describedby :
    le lecteur d'ecran la lit avec le libelle.
    / The description is linked to the radio with aria-describedby.

    :param descriptions_par_valeur: dict {valeur du choix: texte de la description}
    """
    option_template_name = "admin/widgets/radio_option_avec_description.html"

    def __init__(self, descriptions_par_valeur, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.descriptions_par_valeur = descriptions_par_valeur

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(
            name, value, label, selected, index, subindex=subindex, attrs=attrs,
        )

        # On ajoute la description du choix, si elle existe
        # / Add the choice description, if any
        description_du_choix = self.descriptions_par_valeur.get(value, "")
        option["description"] = description_du_choix

        identifiant_du_bouton = option["attrs"].get("id")
        if description_du_choix and identifiant_du_bouton:
            option["attrs"]["aria-describedby"] = f"{identifiant_du_bouton}-description"

        return option


# Types de point de vente proposes dans l'admin, avec leur explication.
# Ne sont PAS proposes :
# - ADHESION : il se comporte comme DIRECT. Les adhesions se choisissent
#   dans la liste « Produits », sur n'importe quel point de vente.
# - TIREUSE : le point de vente d'une tireuse est cree tout seul avec la tireuse
#   (controlvanne/signals.py).
# - CASHLESS : les recharges et le vidage de carte se font depuis le bouton
#   « check carte », sur n'importe quel point de vente. Les points de vente
#   Cashless existants sont caches (migration laboutik 0009) et absents de l'admin.
# / POS types offered in the admin, with their explanation.
#   ADHESION behaves like DIRECT, TIREUSE is auto-created,
#   CASHLESS is replaced by the "check card" button.
DESCRIPTIONS_DES_TYPES_DE_POINT_DE_VENTE = {
    PointDeVente.DIRECT: _(
        "Vend les produits choisis dans la liste « Produits », plus bas : "
        "boissons, nourriture, adhésions… Pour un bar, une buvette, une boutique ou un accueil."
    ),
    # CASHLESS n'est plus propose : tout passe par le bouton « check carte ».
    # / CASHLESS is no longer offered: everything goes through "check card".
    # PointDeVente.CASHLESS: _(
    #     "Comme Direct, avec deux différences. "
    #     "1) Pour chaque vente, la caisse demande la carte du client avant le paiement. "
    #     "2) Une nouvelle monnaie ajoute sa recharge à cette caisse. "
    #     "Les recharges des monnaies plus anciennes se choisissent dans « Produits », plus bas. "
    #     "Les recharges ne s'affichent que pour un caissier dont la carte primaire "
    #     "est en « mode recharge »."
    # ),
    PointDeVente.BILLETTERIE: _(
        "Pour vendre des billets sur place. Les tarifs des événements à venir "
        "s'affichent tout seuls, en plus des produits de la liste « Produits »."
    ),
    PointDeVente.RESTAURANT: _(
        "Pour servir à table. La caisse s'ouvre sur la grille des tables, et chaque "
        "table a son addition. Les produits viennent de la liste « Produits »."
    ),
}


class PointDeVenteForm(forms.ModelForm):
    """Formulaire pour les points de vente avec selecteur visuel d'icones.
    Form for points of sale with visual icon picker.
    LOCALISATION : Administration/admin/laboutik.py"""

    icon = forms.ChoiceField(
        choices=[("", _("— Aucune icône —"))] + list(ICON_POS),
        required=False,
        label=_("Icon"),
        widget=IconPickerWidget(),
    )

    comportement = forms.ChoiceField(
        label=_("Type de caisse"),
        help_text=_(
            "Quel que soit le type, la caisse propose toujours les produits "
            "de la liste « Produits »."
        ),
        widget=RadioAvecDescriptionWidget(
            descriptions_par_valeur=DESCRIPTIONS_DES_TYPES_DE_POINT_DE_VENTE,
        ),
    )

    class Meta:
        model = PointDeVente
        fields = '__all__'

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Les choix proposes : ceux qui ont une description.
        # / Offered choices: the ones with a description.
        choix_proposes = []
        for valeur, libelle in PointDeVente.COMPORTEMENT_CHOICES:
            if valeur in DESCRIPTIONS_DES_TYPES_DE_POINT_DE_VENTE:
                choix_proposes.append((valeur, libelle))

        # Un point de vente existant peut deja avoir un type non propose
        # (Adhesions). On le garde dans la liste pour lui seul :
        # sinon l'enregistrement serait refuse ou changerait son type.
        # / An existing POS may already have a type that is not offered.
        #   Keep it in the list for this POS only, so saving never changes it.
        type_actuel = self.instance.comportement
        point_de_vente_existant = not self.instance._state.adding
        if point_de_vente_existant and type_actuel not in DESCRIPTIONS_DES_TYPES_DE_POINT_DE_VENTE:
            choix_proposes.append((type_actuel, self.instance.get_comportement_display()))

        self.fields["comportement"].choices = choix_proposes

        # Les produits de recharge ne sont pas proposes dans la liste « Produits » :
        # une recharge se fait depuis le bouton « check carte », ou s'ajoute au panier
        # a l'ecran « client identifie ». Une tuile de recharge sur la grille ne sert
        # plus. Un point de vente qui en avait les perd au prochain enregistrement.
        # / Top-up products are not offered in the "Products" list: top-ups go through
        #   "check card" or the identified-client screen. A POS that had some loses
        #   them on its next save.
        self.fields["products"].queryset = self.fields["products"].queryset.exclude(
            methode_caisse__in=[
                Product.RECHARGE_EUROS,
                Product.RECHARGE_CADEAU,
                Product.RECHARGE_TEMPS,
            ],
        )

        # Les articles pour tireuses connectées non plus : ils se vendent à la tireuse.
        # INDISPENSABLE : un .exclude() à part. Deux conditions dans un même .exclude()
        # n'écartent que les produits qui remplissent les DEUX.
        # / Connected-tap items are not offered either. Keep a separate .exclude():
        #   two conditions in one call only drop products matching BOTH.
        self.fields["products"].queryset = self.fields["products"].queryset.exclude(
            categorie_article=Product.FUT,
        )


@admin.register(PointDeVente, site=staff_admin_site)
class PointDeVenteAdmin(ModelAdmin):
    """Admin pour les points de vente.
    Admin for points of sale.
    LOCALISATION : Administration/admin/laboutik.py"""
    form = PointDeVenteForm
    compressed_fields = True
    warn_unsaved_form = True

    list_display = ('name', 'comportement', 'hidden')
    list_filter = ['comportement', 'hidden']
    search_fields = ['name']
    ordering = ('poid_liste', 'name')
    filter_horizontal = ('products',)

    fieldsets = (
        (_('General'), {
            'fields': (
                'name',
                'icon',
                'comportement',
                'poid_liste',
                'hidden',
                'code_journal',
            ),
        }),
        (_('Options'), {
            'fields': (
                'afficher_les_prix',
                'accepte_especes',
                'accepte_carte_bancaire',
                'accepte_cheque',
                'imprimer_le_bon_sur_le_terminal',
            ),
        }),
        (_('Products'), {
            'fields': (
                'products',
            ),
        }),
    )

    def get_queryset(self, request):
        # N'affiche pas les points de vente de type tireuse : elles ont leur propre admin.
        # N'affiche pas non plus les points de vente Cashless : ce type n'est plus
        # utilise, le bouton « check carte » le remplace.
        # / Hides taps (own admin) and Cashless POS (replaced by "check card").
        return super().get_queryset(request).exclude(
            comportement__in=[PointDeVente.TIREUSE, PointDeVente.CASHLESS]
        )

    def has_add_permission(self, request):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


def prevenir_des_papiers_a_verifier(request):
    """
    Affiche un avertissement par imprimante dont la largeur de papier est une supposition.
    / Shows one warning per printer whose paper width is a guess.

    LOCALISATION : Administration/admin/laboutik.py
    Hors des classes admin : Unfold enveloppe les methodes d'un ModelAdmin.

    Ces imprimantes naissent a l'appairage d'une tablette (laboutik/printing/appairage.py).
    L'avertissement s'affiche sur la liste des terminaux, ou le gestionnaire vient de lire
    son code PIN, et sur la liste des imprimantes. Il disparait quand la fiche de
    l'imprimante est enregistree.
    """
    # Une action de liste est un POST suivi d'une redirection : on n'ecrit qu'au GET, sinon
    # le message sortirait deux fois. / GET only, or the message would show twice.
    if request.method != "GET":
        return
    for printer in Printer.objects.filter(papier_a_verifier=True):
        messages.warning(
            request,
            format_html(
                _(
                    "« {} » a été créée toute seule, avec un papier de {}. "
                    "Est-ce la bonne largeur ? <a href=\"{}\"><u>Vérifier</u></a>"
                ),
                printer.name,
                printer.get_dots_per_line_display(),
                reverse("staff_admin:laboutik_printer_change", args=[printer.pk]),
            ),
        )


class ImprimanteDeCategorieForm(forms.ModelForm):
    """
    Une ligne « categorie + point de vente » de la fiche d'une imprimante.
    / One "category + point of sale" row of a printer's page.
    LOCALISATION : Administration/admin/laboutik.py
    """

    class Meta:
        model = ImprimanteDeCategorie
        fields = ["categorie", "point_de_vente"]

    def clean(self):
        """
        Une categorie ne sort que sur une imprimante par point de vente. L'autre imprimante
        peut etre sur une autre fiche : le message donne son nom.
        / One printer per category and point of sale; the message names the other printer.
        """
        donnees = super().clean()
        deja_prise = (
            ImprimanteDeCategorie.objects.filter(
                categorie=donnees.get("categorie"),
                point_de_vente=donnees.get("point_de_vente"),
            )
            .exclude(pk=self.instance.pk)
            .exclude(printer=self.instance.printer_id)
            .select_related("printer")
            .first()
        )
        if deja_prise is not None:
            self.add_error(
                "categorie",
                _(
                    "Les commandes de cette catégorie, pour ce point de vente, sortent déjà "
                    "sur « %(imprimante)s ». Retirez-les d'abord de cette imprimante."
                )
                % {"imprimante": deja_prise.printer.name},
            )
        return donnees


class ImprimanteDeCategorieInline(TabularInline):
    """
    Les commandes a preparer qui sortent sur cette imprimante.
    / The preparation orders printed on this printer.

    LOCALISATION : Administration/admin/laboutik.py

    Un article de cette categorie, pris depuis ce point de vente, part en preparation et
    son ticket sort ici, quel que soit le terminal. Pour une table, le ticket part a
    l'envoi en preparation. Pour une vente directe, il part au paiement. Une categorie
    sans imprimante pour un point de vente ne part pas en preparation.
    / Applies to tables (on sending) and to direct sales (on payment).

    Lu par / Read by : laboutik/services_table.py, laboutik/printing/tasks.py
    """

    model = ImprimanteDeCategorie
    form = ImprimanteDeCategorieForm
    fk_name = "printer"
    extra = 0
    fields = ("categorie", "point_de_vente")

    verbose_name = _("Commandes à préparer")
    verbose_name_plural = _("Commandes à préparer")

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        """
        Listes deroulantes avec recherche (Select2). Toutes les options sont dans la page :
        la recherche filtre dans le navigateur, sans appel au serveur.
        / Searchable dropdowns; every option is in the page.
        """
        if db_field.name in ("categorie", "point_de_vente"):
            kwargs["widget"] = UnfoldAdminSelect2Widget
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_add_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


class PrinterForm(forms.ModelForm):
    """
    Formulaire d'une imprimante. / Printer form.
    LOCALISATION : Administration/admin/laboutik.py
    """

    class Meta:
        model = Printer
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Seule une caisse en service peut porter une imprimante.
        # / Only an active POS terminal may host a printer.
        self.fields["host"].queryset = Terminal.objects.filter(
            archived=False, terminal_role=TibilletUser.ROLE_LABOUTIK
        ).order_by("name")

    def clean(self):
        donnees = super().clean()
        type_d_imprimante = donnees.get("printer_type")

        est_sur_le_reseau_local = type_d_imprimante in Printer.TYPES_DU_RESEAU_LOCAL
        if est_sur_le_reseau_local and not donnees.get("ip_address"):
            self.add_error(
                "ip_address",
                _("Une imprimante du réseau local a besoin de son adresse IP."),
            )

        # Le champ de la tablette est cache pour les autres types : on le vide, sinon une
        # ancienne valeur invisible resterait enregistree.
        # / Hidden for the other types: cleared, so no stale value survives.
        if type_d_imprimante != Printer.SUNMI_INNER:
            donnees["host"] = None
        elif not donnees.get("host") and "host" not in self.errors:
            self.add_error(
                "host", _("Choisissez la tablette qui porte cette imprimante.")
            )
        return donnees


@admin.register(Printer, site=staff_admin_site)
class PrinterAdmin(ModelAdmin):
    """Admin pour les imprimantes thermiques (Sunmi Cloud, intégrée, réseau local).
    Admin for thermal printers (Sunmi Cloud, built-in, local network).

    Deux reglages, a deux endroits :
    - les commandes a preparer se reglent ICI (ImprimanteDeCategorieInline) ;
    - les tickets des clients se reglent sur la fiche de chaque terminal (Terminal.printer).
      Cette fiche les montre en lecture seule.
    / Orders are set HERE; customer tickets are set on each terminal's page.

    LOCALISATION : Administration/admin/laboutik.py"""
    compressed_fields = True
    warn_unsaved_form = True

    form = PrinterForm
    inlines = [ImprimanteDeCategorieInline]
    readonly_fields = ('terminaux_qui_impriment',)
    # Le formulaire ne montre que le reglage utile au type choisi.
    # / The form only shows the setting the chosen type needs.
    conditional_fields = {
        "sunmi_serial_number": "printer_type == 'SC'",
        "ip_address": "printer_type == 'LN' || printer_type == 'EP'",
        "host": "printer_type == 'SI'",
    }

    list_display = (
        'name', 'printer_type', 'dots_per_line', 'sunmi_serial_number',
        'terminaux_qui_impriment', 'active',
    )
    list_filter = ['printer_type', 'active']
    search_fields = ['name', 'sunmi_serial_number']
    ordering = ('name',)

    def changelist_view(self, request, extra_context=None):
        prevenir_des_papiers_a_verifier(request)
        return super().changelist_view(request, extra_context=extra_context)

    def save_model(self, request, obj, form, change):
        # Le gestionnaire a vu la largeur du papier et enregistre : elle est verifiee.
        # / The manager saw the paper width and saved: it is checked.
        obj.papier_a_verifier = False
        super().save_model(request, obj, form, change)

    @admin.display(description=_("Tickets des clients de"))
    def terminaux_qui_impriment(self, printer):
        """
        Les terminaux qui sortent leurs tickets sur cette imprimante.
        Plusieurs terminaux peuvent partager la meme imprimante.
        / The terminals that print their tickets on this printer.
        """
        noms_des_terminaux = [
            terminal.name or str(terminal.id)
            for terminal in printer.terminaux.all()
        ]
        if not noms_des_terminaux:
            return "—"
        return ", ".join(noms_des_terminaux)

    def get_queryset(self, request):
        # Prefetch pour eviter une requete par imprimante dans la colonne ci-dessus.
        # / Prefetch to avoid one query per printer in the column above.
        return super().get_queryset(request).prefetch_related('terminaux')

    actions = ['imprimer_un_ticket_de_test']

    @admin.action(description=_("Imprimer un ticket de test"))
    def imprimer_un_ticket_de_test(self, request, queryset):
        """
        Envoie un ticket de test sur les imprimantes selectionnees.
        / Sends a test ticket to the selected printers.

        LOCALISATION : Administration/admin/laboutik.py

        Sert a valider une imprimante qu'on vient de configurer, sans avoir a faire une
        vraie vente. L'envoi est SYNCHRONE : le gestionnaire doit voir l'erreur tout de
        suite si l'imprimante ne repond pas. C'est tout l'interet du test.
        / Synchronous on purpose: the manager must see the error immediately.
        """
        from laboutik.printing import imprimer_ticket_de_test

        for printer in queryset:
            resultat = imprimer_ticket_de_test(printer)

            # Reseau local : c'est une tablette qui imprime. Le serveur ne sait pas si le
            # ticket est sorti : on dit donc quelle tablette regarder.
            # / Local network: a tablet prints, so name the tablet to look at.
            nom_de_la_caisse = resultat.get("confie_a")
            if resultat["ok"] and nom_de_la_caisse:
                self.message_user(request, _(
                    "%(nom)s : ticket de test confié à la caisse « %(caisse)s ». "
                    "Elle doit être allumée, avec l'application ouverte."
                ) % {"nom": printer.name, "caisse": nom_de_la_caisse}, level=messages.INFO)
            elif resultat["ok"]:
                self.message_user(request, _(
                    "%(nom)s : ticket de test envoyé."
                ) % {"nom": printer.name}, level=messages.SUCCESS)
            else:
                self.message_user(request, _(
                    "%(nom)s : échec — %(err)s"
                ) % {
                    "nom": printer.name,
                    "err": resultat.get("error", ""),
                }, level=messages.ERROR)

    fieldsets = (
        (_('General'), {
            'fields': (
                'name',
                'printer_type',
                'host',
                'ip_address',
                'sunmi_serial_number',
                'dots_per_line',
                'copies_des_commandes',
                'active',
                'terminaux_qui_impriment',
            ),
        }),
    )

    def has_add_permission(self, request):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


class TerminalForm(forms.ModelForm):
    """
    Formulaire d'un terminal : creation et edition.
    / Terminal form: creation and editing.

    LOCALISATION : Administration/admin/laboutik.py

    A LA CREATION, le gestionnaire declare un appareil : son nom et ce qu'il sait faire.
    L'enregistrement fabrique un code PIN, qu'il ira taper sur l'appareil.

    A L'EDITION, il lui branche une imprimante. Le lecteur de carte bancaire, lui, se branche
    depuis SON propre ecran (« TPE bancaires ») : c'est le lecteur qu'on deplace d'un appareil
    a l'autre, le lien vit donc de son cote.

    LE ROLE « TIREUSE » N'EST PAS PROPOSE. Une tireuse se cree depuis son propre ecran
    (Tireuses) : elle porte du metier — un fut, un debitmetre, un prix — et c'est elle qui
    fabrique son terminal. Un terminal de role Tireuse cree ici n'aurait aucune tireuse
    derriere lui, et l'appairage echouerait.
    / The TAP role is NOT offered: a tap is created from its own screen and issues its own
    terminal. A tap-role terminal created here would have no tap behind it.
    """

    class Meta:
        model = Terminal
        # Ni le compte (term_user), ni le lecteur de carte ne sont dans ce formulaire :
        #
        # - term_user est le COMPTE de l'appareil. Il n'existe pas avant l'appairage, et il
        #   est pose par le claim. Le gestionnaire ne doit jamais le choisir a la main : le
        #   rattacher a un autre compte casserait le lien avec la cle d'API et la revocation.
        #   Il apparait en lecture seule dans TerminalAdmin.
        #
        # - le lecteur de carte (TPEBancaire) est un objet a part, qui designe LUI l'appareil
        #   sur lequel il est branche. On le branche depuis « TPE bancaires ».
        # / Neither the account (posed by the claim) nor the card reader (a separate object)
        # belongs in this form.
        fields = ["name", "terminal_role", "printer", "archived"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Le role ne se choisit qu'A LA CREATION. Une fois l'appareil appaire, en changer
        # rendrait sa cle d'API incoherente avec ce qu'il est cense faire.
        #
        # ON TESTE _state.adding, PAS self.instance.pk.
        # Terminal.id est un UUIDField(default=uuid4) : son pk est donc DEJA REMPLI sur une
        # instance neuve, avant meme l'enregistrement. Tester `self.instance.pk` renverrait
        # toujours vrai, et le formulaire de creation se croirait en edition.
        # / Test _state.adding, NOT self.instance.pk: the UUID pk is already filled on a
        # brand-new instance, so testing pk would always be true.
        # / Same trap as AuthBillet.TermUser.save().
        terminal_deja_enregistre = (
            self.instance is not None and not self.instance._state.adding
        )
        if terminal_deja_enregistre:
            self.fields["terminal_role"].disabled = True
        else:
            from AuthBillet.models import TibilletUser

            self.fields["terminal_role"].choices = [
                (valeur, libelle)
                for valeur, libelle in TibilletUser.TERMINAL_ROLE_CHOICES
                if valeur != TibilletUser.ROLE_TIREUSE
            ]


# --- Lecteur de carte bancaire (TPE) ---
# / Card reader

class TPEBancaireForm(forms.ModelForm):
    """
    Formulaire d'un lecteur de carte bancaire.
    / Card reader form.

    LOCALISATION : Administration/admin/laboutik.py

    C'est ICI qu'on branche un lecteur sur un appareil, et qu'on l'en debranche pour le
    mettre ailleurs : le lien est porte par le lecteur, parce que c'est le lecteur qu'on
    deplace physiquement. Un seul geste, sur l'objet qu'on a en main.
    """

    class Meta:
        model = TPEBancaire
        fields = ["name", "tpe_type", "terminal", "registration_code", "active"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # On ne propose que les appareils en service.
        # / Only offer devices that are in service.
        self.fields["terminal"].queryset = Terminal.objects.filter(
            archived=False,
        ).order_by("name")
        self.fields["terminal"].empty_label = _("— Non branché —")

    def clean(self):
        cleaned_data = super().clean()

        deja_enregistre_chez_stripe = bool(
            self.instance.stripe_id if self.instance and not self.instance._state.adding
            else None
        )
        code_enregistrement = cleaned_data.get("registration_code")

        if not code_enregistrement and not deja_enregistre_chez_stripe:
            raise ValidationError({
                "registration_code": _(
                    "Le code d'enregistrement est obligatoire pour enregistrer le lecteur "
                    "chez Stripe."
                ),
            })

        # LE MEME LECTEUR PHYSIQUE NE PEUT PAS EXISTER DEUX FOIS.
        #
        # Sinon deux fiches piloteraient le meme appareil : un client verrait s'afficher, sur
        # le lecteur devant lui, le montant de la vente d'a cote — et pourrait la payer.
        # Stripe refuserait de toute facon un code deja consomme, mais son message est
        # cryptique : on le dit ici, clairement, avant meme de l'appeler.
        # / The same physical reader cannot exist twice.
        if code_enregistrement:
            un_autre_lecteur_a_deja_ce_code = TPEBancaire.objects.filter(
                registration_code=code_enregistrement,
            ).exclude(
                pk=self.instance.pk if self.instance else None,
            ).exists()

            if un_autre_lecteur_a_deja_ce_code:
                raise ValidationError({
                    "registration_code": _(
                        "Ce code est déjà utilisé par un autre lecteur. "
                        "Un lecteur physique ne peut être enregistré qu'une fois."
                    ),
                })

        return cleaned_data

    def _post_clean(self):
        # L'enregistrement chez Stripe se fait ICI, pas dans save_model : un code refuse par
        # Stripe doit invalider le formulaire — l'admin voit l'erreur sous le champ, et rien
        # n'est enregistre — au lieu de creer un lecteur orphelin, sans identifiant Stripe.
        # / Stripe registration happens HERE, not in save_model: a rejected code must
        # invalidate the form instead of creating an orphan reader with no Stripe id.
        super()._post_clean()

        if self.errors:
            return

        # Deja enregistre : rien a faire.
        # / Already registered: nothing to do.
        if self.instance.stripe_id:
            return

        try:
            self.instance.appairer_chez_stripe()
        except Exception as erreur_stripe:
            self.add_error("registration_code", _(
                "Échec de l'enregistrement du lecteur chez Stripe : %(err)s"
            ) % {"err": erreur_stripe})


@admin.register(TPEBancaire, site=staff_admin_site)
class TPEBancaireAdmin(ModelAdmin):
    """
    Admin des lecteurs de carte bancaire.
    / Card reader admin.

    LOCALISATION : Administration/admin/laboutik.py
    """
    compressed_fields = True
    warn_unsaved_form = True
    form = TPEBancaireForm

    list_display = ('name', 'tpe_type', 'terminal', 'etat_chez_stripe', 'active')
    list_select_related = ('terminal',)
    list_filter = ['tpe_type', 'active']
    search_fields = ['name', 'stripe_id']

    @admin.display(description=_("Stripe"))
    def etat_chez_stripe(self, tpe):
        """
        Le lecteur est-il enregistre chez Stripe ? Sans cela, il ne peut rien encaisser.
        / Is the reader registered at Stripe? Without it, it cannot take payments.
        """
        if tpe.est_appaire_chez_stripe():
            return format_html(
                '<span style="color: #16a34a; font-weight: 600;">✓ {}</span>',
                _("Enregistré"),
            )
        return format_html(
            '<span style="color: #dc2626;">✗ {}</span>',
            _("Non enregistré"),
        )

    actions = ['verifier_le_statut_chez_stripe']

    @admin.action(description=_("Vérifier le statut chez Stripe"))
    def verifier_le_statut_chez_stripe(self, request, queryset):
        """
        Demande a Stripe l'etat reel des lecteurs selectionnes (en ligne, hors ligne...).
        / Asks Stripe for the real state of the selected readers.

        LOCALISATION : Administration/admin/laboutik.py

        Utile a l'installation : on sait tout de suite si le lecteur est joignable, sans
        avoir a lancer une vraie vente.
        """
        for tpe in queryset:
            if not tpe.est_appaire_chez_stripe():
                self.message_user(request, _(
                    "%(nom)s : pas encore enregistré chez Stripe."
                ) % {"nom": tpe.name}, level=messages.WARNING)
                continue

            try:
                statut = tpe.statut_chez_stripe()
                self.message_user(request, _(
                    "%(nom)s : %(statut)s"
                ) % {"nom": tpe.name, "statut": statut}, level=messages.SUCCESS)
            except Exception as erreur_stripe:
                self.message_user(request, _(
                    "%(nom)s : échec — %(err)s"
                ) % {"nom": tpe.name, "err": erreur_stripe}, level=messages.ERROR)

    def has_add_permission(self, request):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


@admin.register(Terminal, site=staff_admin_site)
class TerminalAdmin(ModelAdmin):
    """
    Admin des terminaux : tablettes Sunmi, Raspberry Pi, bornes libre-service.
    / Terminal admin: Sunmi tablets, Raspberry Pi, self-service kiosks.

    LOCALISATION : Administration/admin/laboutik.py
    """
    compressed_fields = True
    warn_unsaved_form = True
    form = TerminalForm

    list_display = (
        'name', 'terminal_role', 'etat_de_l_appairage',
        'printer', 'lecteur_de_carte', 'archived',
    )
    list_select_related = ('term_user', 'printer', 'tpe')
    list_filter = ['terminal_role', ArchivedFilter]
    search_fields = ['name']

    # Le compte de l'appareil est en LECTURE SEULE. Il est pose par l'appairage (le claim),
    # jamais choisi a la main : le rattacher a un autre compte casserait le lien avec sa
    # cle d'API et la revocation. On le montre, on ne le touche pas.
    # / The device's account is READ-ONLY: it is set by pairing, never chosen by hand.
    readonly_fields = ('compte_de_l_appareil',)

    def changelist_view(self, request, extra_context=None):
        prevenir_des_papiers_a_verifier(request)
        return super().changelist_view(request, extra_context=extra_context)

    @admin.display(description=_("Compte de l'appareil"))
    def compte_de_l_appareil(self, terminal):
        """
        Le compte pose par l'appairage. Vide tant que l'appareil n'a pas ete appaire.
        / The account set by pairing. Empty until the device has been paired.
        """
        if terminal.term_user is None:
            return _("— en attente d'appairage —")
        # first_name porte le nom lisible ; l'email est synthetique.
        # / first_name carries the readable name; the email is synthetic.
        return terminal.term_user.first_name or terminal.term_user.email

    @admin.display(description=_("TPE bancaire"))
    def lecteur_de_carte(self, terminal):
        """
        Le lecteur de carte branche sur cet appareil, s'il y en a un.
        / The card reader plugged into this device, if any.

        En lecture seule : on le branche et on le debranche depuis « TPE bancaires », parce
        que c'est le lecteur qu'on deplace, pas l'appareil.
        """
        lecteur = getattr(terminal, "tpe", None)
        if lecteur is None:
            return "—"
        return lecteur.name

    @admin.display(description=_("État"))
    def etat_de_l_appairage(self, terminal):
        """
        Ou en est cet appareil : appaire, en attente avec son code PIN, ou a relancer.
        / Where this device stands: paired, waiting with its PIN, or needing a fresh PIN.

        LOCALISATION : Administration/admin/laboutik.py

        C'est la colonne que le gestionnaire regarde : elle lui donne le code a taper sur
        l'appareil, sans qu'il ait a aller le chercher ailleurs.
        """
        if terminal.est_appaire():
            if terminal.term_user.is_active:
                return format_html(
                    '<span style="color: #16a34a; font-weight: 600;">✓ {}</span>',
                    _("Appairé"),
                )
            return format_html(
                '<span style="color: #dc2626; font-weight: 600;">✗ {}</span>',
                _("Révoqué"),
            )

        code_pin = terminal.code_pin_en_attente()
        if code_pin is None:
            return format_html(
                '<span style="color: #999;">{}</span>',
                _("Code PIN expiré — à régénérer"),
            )

        code_lisible = f"{str(code_pin)[:3]} {str(code_pin)[3:]}"
        return format_html(
            '<span style="font-family: monospace; font-size: 1.15em; font-weight: 700; '
            'letter-spacing: 0.1em;">{}</span>',
            code_lisible,
        )

    actions = ['revoquer_les_terminaux', 'generer_un_nouveau_code_pin']

    @admin.action(description=_("Générer un nouveau code PIN (appairer un autre appareil)"))
    def generer_un_nouveau_code_pin(self, request, queryset):
        """
        Redonne un code PIN au terminal, pour y appairer un appareil.
        / Issues a fresh PIN so a device can be paired onto this terminal.

        LOCALISATION : Administration/admin/laboutik.py

        C'est le geste a faire quand l'appareil est perdu, vole, ou grille. Le terminal, lui,
        SURVIT : il garde son imprimante, son lecteur de carte, et la tireuse qui le designe
        garde tout son historique. Seul le materiel est remplace.

        Trois situations, traitees dans cet ordre :

        1. Le terminal est appaire. On revoque d'abord l'appareil actuel — son compte ET sa
           cle — puis on detache le compte. INDISPENSABLE : sans revocation, l'appareil perdu
           continuerait de fonctionner avec sa cle, qui est stockee dessus.
        2. Un code PIN circule encore (il a juste expire). On le regenere.
        3. Le terminal n'a ni compte ni code. On lui en fabrique un.
        """
        from discovery.models import PairingDevice
        from discovery.services import fabriquer_le_code_pin_d_appairage

        RELATIONS_VERS_LES_CLES = ('laboutik_api_key', 'tireuse_api_key')
        nombre_de_codes_generes = 0

        for terminal in queryset:
            # 1. Couper l'acces de l'appareil actuel, s'il y en a un.
            # / 1. Cut off the current device's access, if any.
            if terminal.est_appaire():
                compte_de_l_ancien_appareil = terminal.term_user

                compte_de_l_ancien_appareil.is_active = False
                compte_de_l_ancien_appareil.save(update_fields=['is_active'])

                for nom_de_la_relation in RELATIONS_VERS_LES_CLES:
                    cle_api = getattr(compte_de_l_ancien_appareil, nom_de_la_relation, None)
                    if cle_api is not None:
                        cle_api.revoked = True
                        cle_api.save(update_fields=['revoked'])

                # On detache le compte sans le supprimer : il reste comme trace de l'appareil
                # remplace (sa derniere connexion, notamment).
                # / Detach without deleting: it stays as a trace of the replaced device.
                terminal.term_user = None
                terminal.save(update_fields=['term_user'])

            # 2. Un code circule encore ? On le regenere plutot que d'en empiler un second.
            # / 2. A PIN still circulating? Regenerate it rather than stacking a second one.
            code_en_circulation = PairingDevice.objects.filter(
                cible_uuid=terminal.id,
                claimed_at__isnull=True,
            ).first()

            if code_en_circulation is not None:
                code_en_circulation.regenerer_le_pin()
            else:
                # 3. Rien en circulation : on en fabrique un.
                # / 3. Nothing circulating: issue one.
                fabriquer_le_code_pin_d_appairage(terminal)

            nombre_de_codes_generes += 1

        self.message_user(request, _(
            "%(nb)s code(s) PIN généré(s). Tapez-le sur l'appareil pour l'appairer."
        ) % {"nb": nombre_de_codes_generes})

    @admin.action(description=_("Révoquer le terminal (coupe son accès)"))
    def revoquer_les_terminaux(self, request, queryset):
        """
        Coupe l'acces d'un terminal. Il faut agir sur DEUX leviers.
        / Cuts a terminal's access. TWO levers are needed.

        LOCALISATION : Administration/admin/laboutik.py

        1. term_user.is_active = False
           Coupe le pont d'authentification et refuse les reconnexions WebSocket.

        2. La cle d'API : revoked = True
           Coupe l'en-tete Api-Key. INDISPENSABLE en plus du point 1 : la cle est stockee
           sur l'appareil. Sans la revoquer, il suffirait de reactiver le compte pour que
           l'appareil se reconnecte tout seul.

        Un terminal porte UNE cle, mais de deux classes possibles : LaBoutikAPIKey pour une
        caisse ou une borne, TireuseAPIKey pour une tireuse. Les permissions de controlvanne
        s'appuient sur une classe distincte : on coupe donc les deux, sans se demander de
        quel role il s'agit.
        / A terminal holds ONE key, of one of two classes. We revoke both, regardless of role.
        """
        nombre_de_terminaux_revoques = 0

        # Le nom de la relation inverse pour chaque classe de cle.
        # / The reverse relation name for each key class.
        RELATIONS_VERS_LES_CLES = ('laboutik_api_key', 'tireuse_api_key')

        for terminal in queryset:
            if not terminal.term_user:
                continue

            terminal.term_user.is_active = False
            terminal.term_user.save(update_fields=['is_active'])

            for nom_de_la_relation in RELATIONS_VERS_LES_CLES:
                # La cle peut ne pas exister : le champ user est nullable des deux cotes
                # (cles creees avant le pont V2), et un terminal n'a de toute facon qu'une
                # seule des deux classes.
                # / The key may not exist: the user field is nullable on both classes.
                cle_api = getattr(terminal.term_user, nom_de_la_relation, None)
                if cle_api is not None:
                    cle_api.revoked = True
                    cle_api.save(update_fields=['revoked'])

            nombre_de_terminaux_revoques += 1

        self.message_user(request, _(
            "%(nb)s terminal(aux) révoqué(s)."
        ) % {"nb": nombre_de_terminaux_revoques})

    def save_model(self, request, obj, form, change):
        """
        A la creation d'un terminal, on lui fabrique aussitot son code PIN.
        / On terminal creation, issue its PIN right away.

        LOCALISATION : Administration/admin/laboutik.py

        C'est ce qui rend l'appareil appairable : le gestionnaire declare l'appareil ici,
        lit le code dans la colonne « Etat », et va le taper dessus.

        Le code est fabrique par un appel EXPLICITE, pas par un signal : un signal sur
        Terminal en fabriquerait un a chaque creation, y compris dans les tests qui creent
        des terminaux directement. Voir discovery/services.py.
        """
        super().save_model(request, obj, form, change)

        terminal_vient_d_etre_cree = not change
        if terminal_vient_d_etre_cree:
            from discovery.services import fabriquer_le_code_pin_d_appairage

            fabriquer_le_code_pin_d_appairage(obj)

    def has_add_permission(self, request):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


def _declarer_la_carte_du_compte_a_l_ancien_fedow(compte):
    """
    Déclare la carte du compte comme carte primaire du lieu, sur l'ancien Fedow.
    Lève une ValidationError lisible si l'ancien Fedow refuse.
    / Declares the account's card as a venue primary card on the old Fedow.

    LOCALISATION : Administration/admin/laboutik.py

    Appelée par le clean() des deux formulaires du responsable de caisse, À CHAQUE
    enregistrement : c'est le geste de réparation après un changement de carte
    (l'ancien Fedow répond 208 si la carte est déjà déclarée). Sans carte, ou lieu
    non relié à l'ancien Fedow : rien à faire.

    POURQUOI DANS clean() ET PAS DANS save_model() :
    save_model() ne peut pas lever de ValidationError (Django la laisse remonter en
    erreur 500). Une erreur levée depuis clean() s'affiche en tête du formulaire, et
    rien n'est enregistré en local.
    / Called on EVERY save (repair after a card change). Errors are raised from
    clean() so they show at the top of the form.

    :param compte: TibilletUser du responsable
    """
    carte_du_compte = CarteCashless.objects.filter(user=compte).order_by("pk").first()
    if carte_du_compte is None:
        return

    try:
        declarer_la_carte_primaire_a_l_ancien_fedow(carte_du_compte)

    except CarteInconnueDeFedow:
        raise ValidationError(
            _(
                "La carte %(numero)s de ce compte est inconnue de l'ancien Fedow : "
                "elle ne peut pas être carte primaire."
            ),
            params={"numero": carte_du_compte.number},
            code="carte_inconnue_de_l_ancien_fedow",
        )

    except Exception as erreur_de_l_ancien_fedow:
        logger.error(
            f"Déclaration de la carte primaire {carte_courte(carte_du_compte.number)} à "
            f"l'ancien Fedow : {erreur_de_l_ancien_fedow}"
        )
        raise ValidationError(
            _(
                "L'ancien Fedow a refusé la carte %(numero)s comme carte primaire. "
                "Rien n'a été enregistré. Détail : %(detail)s"
            ),
            params={"numero": carte_du_compte.number, "detail": str(erreur_de_l_ancien_fedow)},
            code="ancien_fedow_refuse_la_carte_primaire",
        )


class ResponsableCaisseAddForm(forms.ModelForm):
    """
    Formulaire d'AJOUT d'un responsable de caisse : on saisit un email.
    / ADD form of a register manager: an e-mail is typed.

    LOCALISATION : Administration/admin/laboutik.py

    FLUX :
    1. clean_email : compte trouvé ou créé (get_or_create_user, SANS mail de code).
       Refus si l'email appartient à un compte non humain (terminal), si l'adresse
       est en erreur, ou si ce compte est déjà responsable dans ce lieu.
    2. clean : la carte du compte, s'il en a une, est déclarée à l'ancien Fedow.
    3. ResponsableCaisseAdmin.save_model : prénom et nom (seulement ceux
       qui manquent au compte), portefeuille Fedow, puis mail d'invitation après le COMMIT.
    / Account found or created without the code e-mail; card declared; then names,
    wallet and invitation e-mail in save_model.
    """

    # Champs hors modèle : Unfold ne leur pose pas ses widgets tout seul (il ne
    # le fait que pour les champs du modèle). Sans widget Unfold, le champ
    # s'affiche sans bordure ni fond, donc invisible.
    # / Non-model fields: Unfold widgets must be set by hand, or the input is invisible.
    email = forms.EmailField(
        label=_("Email du responsable"),
        widget=UnfoldAdminEmailInputWidget(),
        help_text=_(
            "Le compte est créé s'il n'existe pas. Un mail l'invite à se connecter."
        ),
    )
    prenom = forms.CharField(
        label=_("Prénom"), max_length=200, required=False,
        widget=UnfoldAdminTextInputWidget(),
        help_text=_("Enregistré seulement si le compte n'a pas encore de prénom."),
    )
    nom = forms.CharField(
        label=_("Nom"), max_length=200, required=False,
        widget=UnfoldAdminTextInputWidget(),
        help_text=_("Enregistré seulement si le compte n'a pas encore de nom."),
    )

    class Meta:
        model = ResponsableCaisse
        fields = ('points_de_vente', 'edit_mode', 'mode_recharge', 'carte_nfc_obligatoire')

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()

        # Un compte non humain (terminal, compte technique) avec cet email :
        # get_or_create_user tenterait une création et l'unicité lèverait une erreur 500.
        # / Non-human account with this e-mail: refused (get_or_create_user would crash).
        un_compte_non_humain_a_cet_email = (
            TibilletUser.objects.filter(email=email)
            .exclude(espece=TibilletUser.TYPE_HUM)
            .exists()
        )
        if un_compte_non_humain_a_cet_email:
            raise ValidationError(_("Cet email appartient à un compte qui n'est pas une personne."))

        compte = get_or_create_user(email, send_mail=False)

        # None : l'adresse est marquée en erreur (mails refusés).
        # / None: the address is flagged as failing.
        if compte is None:
            raise ValidationError(_("Cette adresse email est marquée en erreur : les mails n'y arrivent pas."))

        if ResponsableCaisse.objects.filter(user=compte).exists():
            raise ValidationError(_("Ce compte est déjà responsable de caisse dans ce lieu."))

        self.compte_du_responsable = compte
        return email

    def clean(self):
        donnees_nettoyees = super().clean()
        compte = getattr(self, "compte_du_responsable", None)
        if compte is not None:
            _declarer_la_carte_du_compte_a_l_ancien_fedow(compte)
        return donnees_nettoyees


class ResponsableCaisseChangeForm(forms.ModelForm):
    """
    Formulaire de MODIFICATION d'un responsable de caisse : droits seulement.
    Chaque enregistrement redéclare sa carte à l'ancien Fedow (réparation).
    / CHANGE form: rights only. Each save re-declares the card (repair).

    LOCALISATION : Administration/admin/laboutik.py
    """

    class Meta:
        model = ResponsableCaisse
        fields = ('points_de_vente', 'edit_mode', 'mode_recharge', 'carte_nfc_obligatoire')

    def clean(self):
        donnees_nettoyees = super().clean()
        _declarer_la_carte_du_compte_a_l_ancien_fedow(self.instance.user)
        return donnees_nettoyees


def _retirer_la_carte_primaire_et_prevenir_le_gestionnaire(request, carte):
    """
    Retire la carte de l'ancien Fedow, après la suppression du responsable. Un refus
    est affiché au gestionnaire, avec le numéro imprimé et le code de la réponse.
    Jamais le tag NFC : il est secret, qui le connaît peut copier la puce.
    / Withdraws the card from the old Fedow after the manager is deleted. A refusal is
    shown to the manager, with the printed number (never the secret NFC tag).

    LOCALISATION : Administration/admin/laboutik.py

    Fonction du module, hors de la classe d'admin : Unfold enveloppe les méthodes
    d'un ModelAdmin (skill unfold, piège 23).
    / Module-level function: Unfold wraps ModelAdmin methods.
    """
    try:
        retirer_la_carte_primaire_de_l_ancien_fedow(carte)
    except Exception as erreur_de_l_ancien_fedow:
        logger.error(
            f"Retrait de la carte primaire {carte_courte(carte.number)} de l'ancien Fedow : "
            f"{erreur_de_l_ancien_fedow}"
        )
        messages.error(
            request,
            _(
                "Responsable supprimé ici, mais l'ancien Fedow a refusé de retirer sa "
                "carte %(numero)s. Détail : %(detail)s"
            ) % {"numero": carte.number, "detail": str(erreur_de_l_ancien_fedow)},
        )


def _creer_le_portefeuille_sans_bloquer(compte):
    """
    Portefeuille Fedow du compte, comme à la connexion (BaseBillet/views.py,
    connexion_retour, étape 6) : une panne de Fedow ne bloque pas l'admin.
    / Fedow wallet, like at login: a Fedow outage does not block the admin.
    """
    if compte.wallet:
        return
    try:
        FedowAPI().wallet.get_or_create_wallet(compte)
    except Exception as erreur_fedow:
        logger.error(
            f"Responsable de caisse : portefeuille Fedow non créé pour "
            f"{uuid_court(compte.pk)} : {erreur_fedow}"
        )


@admin.register(ResponsableCaisse, site=staff_admin_site)
class ResponsableCaisseAdmin(ModelAdmin):
    """Admin des responsables de caisse : qui ouvre la caisse, avec quels droits.
    / Register managers admin: who opens the register, with which rights.

    LOCALISATION : Administration/admin/laboutik.py

    La carte primaire d'un responsable est la carte NFC de son compte : elle
    n'est pas choisie ici, elle est affichée (numéro imprimé). L'ancien Fedow suit
    les cartes primaires du lieu : chaque enregistrement déclare la carte du
    compte, la suppression la retire.
    / The primary card is the account's NFC card, shown here, not picked."""
    compressed_fields = True
    warn_unsaved_form = True
    form = ResponsableCaisseChangeForm
    add_form = ResponsableCaisseAddForm

    list_display = (
        'get_nom', 'get_email', 'get_numero_de_carte',
        'edit_mode', 'mode_recharge', 'carte_nfc_obligatoire', 'datetime',
    )
    # Les cases se cochent depuis la liste. Le formulaire de la liste est un formulaire
    # simple de Django (get_changelist_form), pas ResponsableCaisseChangeForm : rien
    # n'est déclaré à l'ancien Fedow (seuls les droits changent, pas la carte).
    # / Boxes are editable from the list; plain Django form, no old Fedow call.
    list_editable = ('edit_mode', 'mode_recharge', 'carte_nfc_obligatoire')
    list_filter = ['edit_mode', 'mode_recharge', 'carte_nfc_obligatoire']
    search_fields = ['user__email', 'user__first_name', 'user__last_name']
    filter_horizontal = ('points_de_vente',)
    readonly_fields = ('get_nom', 'get_email', 'get_numero_de_carte')

    @display(description=_("Nom"))
    def get_nom(self, responsable):
        return responsable.nom_affiche()

    @display(description=_("Email"))
    def get_email(self, responsable):
        return responsable.user.email

    @display(description=_("Carte primaire (numéro imprimé)"))
    def get_numero_de_carte(self, responsable):
        carte_du_responsable = responsable.carte_primaire()
        if carte_du_responsable is None:
            return _("Aucune carte")
        return carte_du_responsable.number

    def get_queryset(self, request):
        return super().get_queryset(request).select_related('user')

    def get_fieldsets(self, request, obj=None):
        # Ajout : on saisit l'email. Modification : le compte est affiché, pas modifiable.
        # / Add: type the e-mail. Change: the account is shown, read-only.
        if obj is None:
            return (
                (None, {
                    'fields': (
                        'email', 'prenom', 'nom', 'points_de_vente',
                        'edit_mode', 'mode_recharge', 'carte_nfc_obligatoire',
                    ),
                }),
            )
        return (
            (None, {
                'fields': (
                    'get_nom', 'get_email', 'get_numero_de_carte',
                    'points_de_vente', 'edit_mode', 'mode_recharge',
                    'carte_nfc_obligatoire',
                ),
            }),
        )

    def get_form(self, request, obj=None, **kwargs):
        """
        Formulaire d'ajout ou de modification, et liste des points de vente
        sans ceux des tireuses (une tireuse ne s'ouvre pas avec la caisse).
        / Add or change form; POS list without the taps.
        """
        defaults = {}
        if obj is None:
            defaults['form'] = self.add_form
        defaults.update(kwargs)
        form = super().get_form(request, obj, **defaults)
        champ_points_de_vente = form.base_fields["points_de_vente"]
        # Sans les Cashless non plus : ce type n'est plus utilise (check carte).
        # / Without Cashless POS either: no longer used (check card).
        champ_points_de_vente.queryset = PointDeVente.objects.exclude(
            comportement__in=[PointDeVente.TIREUSE, PointDeVente.CASHLESS]
        )

        # Pas de menu pour créer, modifier ou voir un point de vente depuis ici :
        # on les gère sur leur propre page d'admin. Le widget est enveloppé par
        # Django (RelatedFieldWidgetWrapper) : on le règle donc sur le formulaire final.
        # / No add / change / view menu for POS here: they are managed on their own page.
        widget_des_points_de_vente = champ_points_de_vente.widget
        widget_des_points_de_vente.can_add_related = False
        widget_des_points_de_vente.can_change_related = False
        widget_des_points_de_vente.can_delete_related = False
        widget_des_points_de_vente.can_view_related = False
        return form

    def save_model(self, request, obj, form, change):
        if change:
            super().save_model(request, obj, form, change)
            return

        compte = form.compte_du_responsable
        obj.user = compte

        # Prénom et nom : on remplit seulement ce qui manque au compte. Un compte est
        # partagé entre les lieux : on ne renomme pas la personne partout.
        # / Only fill the missing names: an account is shared by venues, never rename it.
        prenom_saisi = form.cleaned_data.get('prenom', '')
        nom_saisi = form.cleaned_data.get('nom', '')
        champs_du_compte_a_enregistrer = []
        if prenom_saisi and not compte.first_name:
            compte.first_name = prenom_saisi
            champs_du_compte_a_enregistrer.append('first_name')
        if nom_saisi and not compte.last_name:
            compte.last_name = nom_saisi
            champs_du_compte_a_enregistrer.append('last_name')
        if champs_du_compte_a_enregistrer:
            compte.save(update_fields=champs_du_compte_a_enregistrer)

        super().save_model(request, obj, form, change)

        _creer_le_portefeuille_sans_bloquer(compte)

        # Le mail part après le COMMIT : le worker Celery doit lire un compte enregistré.
        # / The e-mail leaves after COMMIT.
        url_de_connexion_du_lieu = request.build_absolute_uri(reverse("connexion"))
        email_du_responsable = compte.email
        transaction.on_commit(
            lambda: envoyer_l_invitation_au_responsable_de_caisse.delay(
                email_du_responsable, url_de_connexion_du_lieu
            )
        )

    def delete_model(self, request, obj):
        # La carte est lue avant la suppression : on la retire ensuite de
        # l'ancien Fedow. / The card is read before deletion, then withdrawn.
        carte_du_responsable = obj.carte_primaire()
        super().delete_model(request, obj)
        if carte_du_responsable is not None:
            _retirer_la_carte_primaire_et_prevenir_le_gestionnaire(
                request, carte_du_responsable
            )

    def delete_queryset(self, request, queryset):
        # Suppression groupée : chaque carte est retirée une fois.
        # / Bulk delete: each card is withdrawn once.
        cartes_des_responsables = []
        for responsable in queryset.select_related('user'):
            carte_du_responsable = responsable.carte_primaire()
            if carte_du_responsable is not None:
                cartes_des_responsables.append(carte_du_responsable)
        super().delete_queryset(request, queryset)
        for carte in cartes_des_responsables:
            _retirer_la_carte_primaire_et_prevenir_le_gestionnaire(request, carte)

    def has_add_permission(self, request):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


@admin.register(CategorieTable, site=staff_admin_site)
class CategorieTableAdmin(ModelAdmin):
    """Admin minimal pour les categories de table (Phase 4 = restaurant).
    Minimal admin for table categories (Phase 4 = restaurant).
    LOCALISATION : Administration/admin/laboutik.py"""
    list_display = ('name', 'icon')
    search_fields = ['name']

    def has_add_permission(self, request):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


def _la_table_doit_encore_quelque_chose(table):
    """
    Vrai si la table a une addition non encaissee (une vente EN_ATTENTE).
    / True if the table has an unsettled bill (a pending sale).

    LOCALISATION : Administration/admin/laboutik.py

    Une table qui doit quelque chose ne s'archive pas depuis l'admin : archiver la
    table la cacherait de la caisse, et son addition ne pourrait plus etre encaissee
    ni partagee.
    / A table that owes something cannot be archived from the admin.

    Fonction au niveau du module : Unfold enveloppe les methodes d'un ModelAdmin.
    / Module-level function: Unfold wraps ModelAdmin methods.
    """
    return vente_de_l_addition_de_la_table(table) is not None


def _la_table_a_deja_eu_une_vente(table):
    """
    Vrai si une vente porte cette table (`Vente.table`, en PROTECT).
    / True if a sale carries this table.

    Une telle table ne se supprime pas : la base le refuse, pour que sa vente garde sa
    table. Elle s'archive (si elle ne doit plus rien).
    / Such a table cannot be deleted, only archived.
    """
    return table.ventes.exists()


class TableAdminForm(forms.ModelForm):
    """
    Formulaire de l'admin des tables : refuse l'archivage d'une table qui doit
    quelque chose, et explique un nom deja pris par une table temporaire.
    / Table admin form: refuses archiving a table that owes something, and explains
    a name already taken by a temporary table.

    LOCALISATION : Administration/admin/laboutik.py
    """

    class Meta:
        model = Table
        fields = ('name', 'categorie', 'poids', 'archive')

    def clean_name(self):
        # Les tables temporaires (creees en caisse) sont cachees de cette liste.
        # Sans ce message, l'erreur d'unicite citerait une table invisible ici.
        # / Temporary tables are hidden from this list: explain the conflict.
        nom_de_la_table = self.cleaned_data["name"]
        table_temporaire_du_meme_nom = Table.objects.filter(
            name=nom_de_la_table,
            ephemere=True,
        ).exclude(pk=self.instance.pk)
        if table_temporaire_du_meme_nom.exists():
            raise ValidationError(
                _(
                    "Une table temporaire, créée depuis la caisse, porte déjà ce nom. "
                    "Supprimez-la depuis la caisse ou choisissez un autre nom."
                )
            )
        return nom_de_la_table

    def clean_archive(self):
        table_a_archiver = self.cleaned_data["archive"]
        table_deja_enregistree = self.instance.pk is not None and not self.instance._state.adding
        if (
            table_a_archiver
            and table_deja_enregistree
            and _la_table_doit_encore_quelque_chose(self.instance)
        ):
            raise ValidationError(
                _(
                    "Cette table a une addition non encaissée : encaissez-la ou "
                    "abandonnez-la depuis la caisse avant de l'archiver."
                )
            )
        return table_a_archiver


@admin.register(Table, site=staff_admin_site)
class TableAdmin(ModelAdmin):
    """
    Admin des tables DEFINITIVES du restaurant (le plan de salle fixe).
    / Admin for the restaurant's PERMANENT tables (the fixed floor plan).

    LOCALISATION : Administration/admin/laboutik.py

    Une table definitive est creee ici par le gestionnaire. Elle ne peut pas etre
    supprimee depuis la caisse (services_table.supprimer_la_table la refuse).
    Les tables temporaires (ephemere=True) sont creees a la volee en caisse
    (CaisseViewSet.ajouter_table) : elles ne sont pas listees ici.

    Le statut (libre, occupee, servie) est pilote par la caisse : il est affiche
    dans la liste, mais il n'est pas modifiable dans le formulaire.
    """
    form = TableAdminForm
    list_display = ('name', 'categorie', 'poids', 'statut', 'archive')
    list_filter = ['categorie', ArchiveFilter]
    search_fields = ['name']
    ordering = ('poids', 'name')
    fields = ('name', 'categorie', 'poids', 'archive')
    autocomplete_fields = ['categorie']

    def get_queryset(self, request):
        # Seulement les tables definitives : les temporaires vivent en caisse.
        # / Permanent tables only: temporary ones live in the POS.
        queryset_de_toutes_les_tables = super().get_queryset(request)
        return queryset_de_toutes_les_tables.filter(ephemere=False)

    def save_model(self, request, obj, form, change):
        # Une table creee ou modifiee dans l'admin est toujours definitive.
        # Sans cette ligne, elle disparaitrait de cette liste (filtre du queryset).
        # / A table saved from the admin is always permanent.
        obj.ephemere = False
        super().save_model(request, obj, form, change)

    def has_add_permission(self, request):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_delete_permission(self, request, obj=None):
        # Une table qui a deja eu une vente ne se supprime pas : elle s'archive (voir
        # _la_table_a_deja_eu_une_vente). Une addition en cours compte aussi : c'est
        # une vente. La suppression groupee passe aussi par ici : Django verifie
        # chaque table selectionnee, et refuse tout (403) si l'une d'elles a une vente.
        # / A table that ever had a sale cannot be deleted, only archived. Bulk delete
        # checks each selected table too.
        if not TenantAdminPermissionWithRequest(request):
            return False
        if obj is not None and _la_table_a_deja_eu_une_vente(obj):
            return False
        return True

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


# --- Cloture de caisse (Phase 5) ---
# --- Cash register closure (Phase 5) ---

# --- Helpers d'export pour ClotureCaisseAdmin ---
# Definis HORS de la classe pour eviter qu'Unfold les wrappe avec @action.
# / Defined OUTSIDE the class to prevent Unfold from wrapping them with @action.

def _euros(centimes):
    """Convertit des centimes (int) en euros (float arrondi). / Converts cents to euros."""
    if centimes is None:
        return 0.0
    return round(centimes / 100, 2)


def _ecrire_rapport_csv_excel(writer, cloture, rapport):
    """
    Ecrit le rapport section par section dans un writer generique.
    Le writer doit implementer append_title, append_row, append_header, append_blank.
    / Writes the report section by section into a generic writer.
    """
    e = _euros

    # --- En-tete ---
    writer.append_title(str(_("Closure report")))
    writer.append_row([str(_("Level")), cloture.get_niveau_display()])
    writer.append_row([str(_("Number")), f"#{cloture.numero_sequentiel}"])
    writer.append_row([str(_("Point of sale")), cloture.point_de_vente.name if cloture.point_de_vente else "—"])
    writer.append_row([str(_("Responsible")), str(cloture.responsable or "—")])
    writer.append_row([str(_("Period")), f"{cloture.datetime_ouverture} → {cloture.datetime_cloture}"])
    writer.append_blank()

    # --- Section 1 : Totaux par moyen de paiement ---
    section = rapport.get("totaux_par_moyen", {})
    if section:
        writer.append_title(str(_("Totals by payment method")))
        writer.append_header([str(_("Payment method")), str(_("Amount"))])
        writer.append_row([str(_("Cash")), e(section.get("especes", 0))])
        writer.append_row([str(_("Credit card")), e(section.get("carte_bancaire", 0))])
        writer.append_row([str(_("Cashless")), e(section.get("cashless", 0))])
        for asset in section.get("cashless_detail", []):
            writer.append_row([f"  ↳ {asset['nom']} ({asset['code']})", e(asset["montant"])])
        writer.append_row([str(_("Check")), e(section.get("cheque", 0))])
        writer.append_row([str(_("Total")), e(section.get("total", 0))])
        writer.append_blank()

    # --- Section 2 : Detail des ventes ---
    section = rapport.get("detail_ventes", {})
    if section:
        writer.append_title(str(_("Sales detail")))
        writer.append_header([
            str(_("Category")), str(_("Product")),
            str(_("Sold")), str(_("Free")), str(_("Total qty")),
            str(_("HT")), str(_("VAT")), str(_("TTC")),
            str(_("Cost")), str(_("Profit")),
        ])
        for cat_nom, cat_data in section.items():
            for article in cat_data.get("articles", []):
                writer.append_row([
                    cat_nom, article.get("nom", "—"),
                    article.get("qty_vendus", 0), article.get("qty_offerts", 0),
                    article.get("qty_total", 0),
                    e(article.get("total_ht", 0)), e(article.get("total_tva", 0)),
                    e(article.get("total_ttc", 0)),
                    e(article.get("cout_total", 0)), e(article.get("benefice", 0)),
                ])
            writer.append_row([f"Total {cat_nom}", "", "", "", "", "", "", e(cat_data.get("total_ttc", 0)), "", ""])
        writer.append_blank()

    # --- Section 3 : TVA ---
    section = rapport.get("tva", {})
    if section:
        writer.append_title(str(_("VAT breakdown")))
        writer.append_header([str(_("Rate")), str(_("HT")), str(_("VAT")), str(_("TTC"))])
        for taux, data in section.items():
            writer.append_row([taux, e(data.get("total_ht", 0)), e(data.get("total_tva", 0)), e(data.get("total_ttc", 0))])
        writer.append_blank()

    # --- Section 3 bis : Articles offerts (hors argent, jamais dans un total) ---
    # / Gifted items (not money, never in a total)
    section = rapport.get("offerts", {})
    if section and section.get("par_produit"):
        writer.append_title(str(_("Offerts (hors argent)")))
        writer.append_header([str(_("Article")), str(_("Quantité")), str(_("Valeur offerte")), str(_("Coût d'achat"))])
        for offert in section["par_produit"]:
            writer.append_row([offert.get("nom", "—"), offert.get("qty", 0), e(offert.get("valeur", 0)), e(offert.get("cout_achat", 0))])
        writer.append_blank()

    # --- Section 3 ter : Ventes en points ou en temps (hors argent) ---
    # Une ligne par monnaie ; le total est dans l'unite de la monnaie.
    # / Points or time sales (not money): one row per currency, in its own unit.
    section = rapport.get("non_monetaire", {})
    if section and section.get("par_monnaie"):
        writer.append_title(str(_("Non monétaire (hors argent)")))
        writer.append_header([str(_("Monnaie")), str(_("Quantité")), str(_("Total"))])
        for monnaie in section["par_monnaie"]:
            # Total ecrit avec le nom de la monnaie : jamais un nombre lu en euros
            # / Total written with the currency name: never read as euros
            total_dans_la_monnaie = f"{monnaie.get('unites', 0) / 100:.2f} {monnaie.get('nom', '')}"
            writer.append_row([monnaie.get("nom", "—"), monnaie.get("qty_articles", 0), total_dans_la_monnaie])
        writer.append_blank()

    # --- Section 4 : Solde caisse ---
    section = rapport.get("solde_caisse", {})
    if section:
        writer.append_title(str(_("Cash register balance")))
        writer.append_row([str(_("Opening float")), e(section.get("fond_de_caisse", 0))])
        writer.append_row([str(_("Cash income")), e(section.get("entrees_especes", 0))])
        writer.append_row([str(_("Balance")), e(section.get("solde", 0))])
        writer.append_blank()

    # --- Section 5 : Recharges ---
    section = rapport.get("recharges", {})
    if section and section.get("detail"):
        writer.append_title(str(_("Cashless top-ups")))
        writer.append_header([str(_("Product")), str(_("Currency")), str(_("Payment method")), str(_("Amount")), str(_("Count"))])
        for cle, rec in section["detail"].items():
            writer.append_row([rec.get("nom_produit", "—"), rec.get("nom_monnaie", "—"), rec.get("moyen_paiement", "—"), e(rec.get("total", 0)), rec.get("nb", 0)])
        writer.append_row([str(_("Total")), "", "", e(section.get("total", 0)), ""])
        writer.append_blank()

    # --- Section 6 : Adhesions ---
    section = rapport.get("adhesions", {})
    if section and section.get("detail"):
        writer.append_title(str(_("Memberships")))
        writer.append_header([str(_("Product")), str(_("Price tier")), str(_("Payment method")), str(_("Count")), str(_("Amount"))])
        for cle, adh in section["detail"].items():
            # Adhesion payee en points ou en temps : le montant est dans sa monnaie,
            # ecrit avec son nom (jamais un nombre lu comme des euros).
            # / Points/time membership: amount written with its currency name.
            montant_de_l_adhesion = e(adh.get("total", 0))
            if adh.get("unite"):
                montant_de_l_adhesion = f"{adh.get('total', 0) / 100:.2f} {adh['unite']}"
            writer.append_row([adh.get("nom_produit", "—"), adh.get("nom_tarif", "—"), adh.get("moyen_paiement", "—"), adh.get("nb", 0), montant_de_l_adhesion])
        writer.append_row([str(_("Total")), "", "", section.get("nb", 0), e(section.get("total", 0))])
        writer.append_blank()

    # --- Section 7 : Remboursements ---
    section = rapport.get("remboursements", {})
    if section:
        writer.append_title(str(_("Refunds")))
        writer.append_row([str(_("Count")), section.get("nb", 0)])
        writer.append_row([str(_("Total")), e(section.get("total", 0))])
        writer.append_blank()

    # --- Section 8 : Habitus ---
    section = rapport.get("habitus", {})
    if section:
        writer.append_title(str(_("Customer statistics")))
        writer.append_row([str(_("Cards used")), section.get("nb_cartes", 0)])
        writer.append_row([str(_("Total spent")), e(section.get("total", 0))])
        writer.append_row([str(_("Average basket")), e(section.get("panier_moyen", 0))])
        writer.append_row([str(_("Median spend")), e(section.get("depense_mediane", 0))])
        writer.append_row([str(_("Median top-up")), e(section.get("recharge_mediane", 0))])
        writer.append_blank()

    # --- Section 9 : Billets ---
    section = rapport.get("billets", {})
    if section and section.get("detail"):
        writer.append_title(str(_("Tickets")))
        writer.append_header([str(_("Event")), str(_("Date")), str(_("Product / Price tier")), str(_("Count")), str(_("Amount"))])
        for cle, b in section["detail"].items():
            tarif_label = b.get("nom_produit", "")
            if b.get("nom_tarif"):
                tarif_label += f" / {b['nom_tarif']}"
            writer.append_row([b.get("nom_event", "—"), b.get("date_event", "—"), tarif_label, b.get("nb", 0), e(b.get("total", 0))])
        writer.append_row([str(_("Total")), "", "", section.get("nb", 0), e(section.get("total", 0))])
        writer.append_blank()

    # --- Section 10 : Synthese ---
    section = rapport.get("synthese_operations", {})
    if section:
        writer.append_title(str(_("Operations summary")))
        writer.append_header([str(_("Operation")), str(_("Cash")), str(_("Credit card")), str(_("Cashless")), str(_("Total"))])
        for op_nom, op_data in section.items():
            writer.append_row([op_nom.title(), e(op_data.get("especes", 0)), e(op_data.get("carte_bancaire", 0)), e(op_data.get("cashless", 0)), e(op_data.get("total", 0))])
        writer.append_blank()


# PAS ENREGISTRÉ dans l'admin : l'ancienne clôture de la caisse lit l'ancien moteur
# (`laboutik/reports.py`), qui recalcule la TVA depuis le taux de la ligne. C'est faux
# pour une part payée en jetons (hors TVA par sa `part_en_jetons`). Les clôtures se
# lisent dans l'admin de `comptabilite` (comptabilite/admin.py).
# TODO : retirer cette classe, ses exports et le modèle avec la fiche H-2.
# / NOT registered in the admin: the old register closure reads the old engine, which
# recomputes VAT from the rate (wrong for a token part). TODO: remove with sheet H-2.
class ClotureCaisseAdmin(ModelAdmin):
    """Admin lecture seule pour les clotures de caisse.
    Document comptable immuable — aucune modification possible.
    Read-only admin for cash register closures.
    Immutable accounting document — no modification allowed.
    LOCALISATION : Administration/admin/laboutik.py"""

    def _recalculer_rapport(self, cloture):
        """
        Recalcule le rapport a la volee depuis les LigneArticle.
        Garantit que les modifications de reports.py sont visibles
        sans avoir a regenerer les clotures existantes.
        / Recalculates the report on-the-fly from LigneArticle.
        Ensures reports.py changes are visible
        without regenerating existing closures.
        """
        from laboutik.reports import RapportComptableService
        service = RapportComptableService(
            point_de_vente=cloture.point_de_vente,
            datetime_debut=cloture.datetime_ouverture,
            datetime_fin=cloture.datetime_cloture,
        )
        return service.generer_rapport_complet()

    list_display = (
        'datetime_cloture',
        'niveau', 'numero_sequentiel',
        'responsable',
        'ca_ttc_euros',
    )
    list_display_links = ('datetime_cloture',)
    list_filter = ['niveau']
    search_fields = ['point_de_vente__name', 'responsable__email']
    ordering = ('-datetime_cloture',)
    # Pas de fieldsets — tout le contenu est dans le change_form_before_template.
    # Le rapport comptable remplace le formulaire standard.
    # / No fieldsets — all content is in the change_form_before_template.
    # The accounting report replaces the standard form.
    fieldsets = ()
    readonly_fields = ()
    change_form_before_template = "admin/cloture/rapport_before.html"

    @admin.display(description=_("Revenue incl. tax"))
    def ca_ttc_euros(self, obj):
        """Affiche le total general en euros. / Displays grand total in euros."""
        from django.utils.html import format_html
        euros = obj.total_general / 100
        euros_formate = f"{euros:,.2f} €".replace(",", " ")
        return format_html('<span style="font-variant-numeric: tabular-nums;">{}</span>', euros_formate)

    def changelist_view(self, request, extra_context=None):
        """
        Injecte l'URL de l'export fiscal dans le contexte du changelist.
        Affiche un bandeau avec le bouton "Export fiscal" en haut de la liste.
        / Injects the fiscal export URL into the changelist context.
        Displays a banner with the "Export fiscal" button at the top of the list.
        LOCALISATION : Administration/admin/laboutik.py
        """
        extra_context = extra_context or {}
        extra_context['export_fiscal_url'] = '/laboutik/caisse/export-fiscal/'
        extra_context['export_fec_url'] = '/laboutik/caisse/export-fec/'
        extra_context['export_csv_comptable_url'] = '/laboutik/caisse/export-csv-comptable/'
        return super().changelist_view(request, extra_context)

    list_before_template = "admin/cloture/changelist_before.html"

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        """
        Injecte le rapport recalcule dans le contexte du template before.
        Le template before affiche le rapport complet + boutons export.
        / Injects the recalculated report into the before template context.
        The before template displays the full report + export buttons.
        LOCALISATION : Administration/admin/laboutik.py
        """
        extra_context = extra_context or {}
        if object_id:
            cloture = get_object_or_404(ClotureCaisse, pk=object_id)
            extra_context["rapport"] = self._recalculer_rapport(cloture)
            extra_context["cloture_obj"] = cloture
        return super().changeform_view(request, object_id, form_url, extra_context)

    def get_urls(self):
        """
        URLs custom pour les exports (CSV, PDF, Excel, fiscal ZIP).
        Le rapport est affiche via changeform_view (pas d'URL custom).
        / Custom URLs for exports (CSV, PDF, Excel, fiscal ZIP).
        The report is displayed via changeform_view (no custom URL).
        """
        from django.urls import path
        urls = super().get_urls()
        custom_urls = [
            path(
                '<path:object_id>/exporter-csv/',
                self.admin_site.admin_view(self.exporter_csv),
                name='laboutik_cloturecaisse_exporter_csv',
            ),
            path(
                '<path:object_id>/exporter-pdf/',
                self.admin_site.admin_view(self.exporter_pdf),
                name='laboutik_cloturecaisse_exporter_pdf',
            ),
            path(
                '<path:object_id>/exporter-excel/',
                self.admin_site.admin_view(self.exporter_excel),
                name='laboutik_cloturecaisse_exporter_excel',
            ),
            path(
                '<path:object_id>/exporter-fec/',
                self.admin_site.admin_view(self.exporter_fec),
                name='laboutik_cloturecaisse_exporter_fec',
            ),
            path(
                '<path:object_id>/exporter-csv-comptable/',
                self.admin_site.admin_view(self.exporter_csv_comptable),
                name='laboutik_cloturecaisse_exporter_csv_comptable',
            ),
        ]
        return custom_urls + urls

    def exporter_csv(self, request, object_id):
        """
        Exporte le rapport de cloture en CSV structure (delimiteur ;).
        Meme structure que le HTML, pas de JSON brut.
        / Exports the closure report as structured CSV (delimiter ;).
        Same structure as HTML, no raw JSON.
        LOCALISATION : Administration/admin/laboutik.py
        """
        import csv
        from django.http import HttpResponse

        cloture = get_object_or_404(ClotureCaisse, pk=object_id)
        rapport = self._recalculer_rapport(cloture)

        response = HttpResponse(content_type='text/csv; charset=utf-8')
        filename = f"rapport_{cloture.get_niveau_display()}_{cloture.numero_sequentiel}.csv"
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        response.write('\ufeff')

        csv_writer = csv.writer(response, delimiter=';')

        # Adaptateur CSV pour le writer generique
        # / CSV adapter for the generic writer
        class CsvWriterAdapter:
            def append_title(self, titre):
                csv_writer.writerow([])
                csv_writer.writerow([titre.upper()])
            def append_header(self, cols):
                csv_writer.writerow(cols)
            def append_row(self, cols):
                csv_writer.writerow(cols)
            def append_blank(self):
                csv_writer.writerow([])

        _ecrire_rapport_csv_excel(CsvWriterAdapter(), cloture, rapport)
        return response

    def exporter_pdf(self, request, object_id):
        """
        Exporte le rapport de cloture en PDF A4 (WeasyPrint).
        / Exports the closure report as A4 PDF (WeasyPrint).
        LOCALISATION : Administration/admin/laboutik.py
        """
        from django.http import HttpResponse
        from django.template.loader import render_to_string
        from weasyprint import HTML
        from BaseBillet.models import Configuration

        cloture = get_object_or_404(ClotureCaisse, pk=object_id)
        rapport = self._recalculer_rapport(cloture)
        config = Configuration.get_solo()

        # Adresse complete assemblee depuis les parties disponibles
        # / Full address assembled from available parts
        parties_adresse = []
        if config.adress:
            parties_adresse.append(config.adress)
        if config.postal_code:
            parties_adresse.append(str(config.postal_code))
        if config.city:
            parties_adresse.append(config.city)

        context = {
            "cloture": cloture,
            "rapport": rapport,
            "config_org": config.organisation or "",
            "config_siret": config.siren or "",
            "config_address": " ".join(parties_adresse),
            "now": timezone.localtime(timezone.now()).strftime("%d/%m/%Y %H:%M"),
        }

        html_string = render_to_string(
            "laboutik/pdf/rapport_comptable.html", context,
        )
        pdf_bytes = HTML(string=html_string).write_pdf()

        response = HttpResponse(pdf_bytes, content_type='application/pdf')
        filename = f"rapport_{cloture.get_niveau_display()}_{cloture.numero_sequentiel}.pdf"
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response

    def exporter_excel(self, request, object_id):
        """
        Exporte le rapport de cloture en Excel (1 seul onglet, mise en forme soignee).
        Meme structure que le HTML, pas de JSON brut.
        / Exports the closure report as Excel (single sheet, clean formatting).
        Same structure as HTML, no raw JSON.
        LOCALISATION : Administration/admin/laboutik.py
        """
        import openpyxl
        from django.http import HttpResponse
        from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
        from openpyxl.utils import get_column_letter

        cloture = get_object_or_404(ClotureCaisse, pk=object_id)
        rapport = self._recalculer_rapport(cloture)

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Rapport"

        # Styles
        titre_font = Font(bold=True, size=14)
        section_font = Font(bold=True, size=11, color="FFFFFF")
        section_fill = PatternFill(start_color="333333", end_color="333333", fill_type="solid")
        header_font = Font(bold=True, size=10)
        header_fill = PatternFill(start_color="F0F0F0", end_color="F0F0F0", fill_type="solid")
        total_font = Font(bold=True, size=10)
        total_fill = PatternFill(start_color="E8F5E9", end_color="E8F5E9", fill_type="solid")
        thin_border = Border(
            left=Side(style='thin', color='DDDDDD'),
            right=Side(style='thin', color='DDDDDD'),
            top=Side(style='thin', color='DDDDDD'),
            bottom=Side(style='thin', color='DDDDDD'),
        )

        # Adaptateur Excel pour le writer generique
        # / Excel adapter for the generic writer
        current_row = [1]
        max_cols_used = [1]

        class ExcelWriterAdapter:
            def append_title(self, titre):
                row = current_row[0]
                cell = ws.cell(row=row, column=1, value=titre)
                cell.font = section_font
                cell.fill = section_fill
                # Etendre le fond sur 10 colonnes pour l'effet visuel
                # / Extend background across 10 columns for visual effect
                for col in range(2, 11):
                    c = ws.cell(row=row, column=col)
                    c.fill = section_fill
                current_row[0] += 1

            def append_header(self, cols):
                row = current_row[0]
                for idx, col_val in enumerate(cols, 1):
                    cell = ws.cell(row=row, column=idx, value=col_val)
                    cell.font = header_font
                    cell.fill = header_fill
                    cell.border = thin_border
                max_cols_used[0] = max(max_cols_used[0], len(cols))
                current_row[0] += 1

            def append_row(self, cols):
                row = current_row[0]
                for idx, col_val in enumerate(cols, 1):
                    cell = ws.cell(row=row, column=idx, value=col_val)
                    cell.border = thin_border
                    # Aligner les nombres a droite
                    # / Right-align numbers
                    if isinstance(col_val, (int, float)):
                        cell.alignment = Alignment(horizontal='right')
                        cell.number_format = '#,##0.00'
                max_cols_used[0] = max(max_cols_used[0], len(cols))
                current_row[0] += 1

            def append_blank(self):
                current_row[0] += 1

        _ecrire_rapport_csv_excel(ExcelWriterAdapter(), cloture, rapport)

        # Auto-largeur des colonnes / Auto-width columns
        for col_idx in range(1, max_cols_used[0] + 1):
            max_length = 0
            for row in ws.iter_rows(min_col=col_idx, max_col=col_idx):
                for cell in row:
                    if cell.value:
                        max_length = max(max_length, len(str(cell.value)))
            ws.column_dimensions[get_column_letter(col_idx)].width = min(max_length + 3, 40)

        response = HttpResponse(
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        )
        filename = f"rapport_{cloture.get_niveau_display()}_{cloture.numero_sequentiel}.xlsx"
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        wb.save(response)
        return response

    def exporter_fec(self, request, object_id):
        """
        Exporte une seule cloture au format FEC (18 colonnes).
        Le fichier contient 1 ecriture comptable equilibree (debits = credits).
        / Exports a single closure as FEC format (18 columns).
        The file contains 1 balanced accounting entry (debits = credits).
        LOCALISATION : Administration/admin/laboutik.py
        """
        from django.db import connection
        from django.http import HttpResponse

        from laboutik.fec import generer_fec

        cloture = get_object_or_404(ClotureCaisse, pk=object_id)

        # Generer le FEC pour cette seule cloture
        # / Generate FEC for this single closure
        schema = connection.schema_name
        contenu_bytes, nom_fichier, avertissements = generer_fec(
            ClotureCaisse.objects.filter(pk=object_id),
            schema,
        )

        response = HttpResponse(contenu_bytes, content_type='text/plain; charset=utf-8')
        response['Content-Disposition'] = f'attachment; filename="{nom_fichier}"'
        return response

    def exporter_csv_comptable(self, request, object_id):
        """
        GET : mini-formulaire avec choix du profil comptable.
        POST : telecharge le CSV comptable pour cette cloture.
        / GET: mini form with accounting profile choice.
        POST: downloads the accounting CSV for this closure.
        LOCALISATION : Administration/admin/laboutik.py
        """
        from django.db import connection
        from django.http import HttpResponse

        from laboutik.csv_comptable import generer_csv_comptable
        from laboutik.profils_csv import PROFILS

        cloture = get_object_or_404(ClotureCaisse, pk=object_id)

        if request.method == "GET":
            # Renvoie un partial HTMX charge dans #detail-export-zone
            # Le formulaire POST pointe vers la meme URL admin
            # / Returns an HTMX partial loaded into #detail-export-zone
            from django.http import HttpResponse as HR
            from django.middleware.csrf import get_token
            profil_options = ''.join(
                f'<option value="{cle}">{p["nom"]}</option>'
                for cle, p in PROFILS.items()
            )
            csrf = get_token(request)
            html = f'''
            <div style="margin: 16px 0; padding: 16px; background: #f8f9fa; border-radius: 8px;
                        animation: fadeSlideIn 300ms ease both;" data-testid="detail-csv-comptable-form">
                <style>@keyframes fadeSlideIn {{ from {{ opacity: 0; transform: translateY(-6px); }} }}</style>
                <form method="post" style="display: flex; align-items: center; gap: 12px; flex-wrap: wrap;">
                    <input type="hidden" name="csrfmiddlewaretoken" value="{csrf}">
                    <label style="font-weight: 500; font-size: 0.85em; color: #333;">Profil :</label>
                    <select name="profil" style="padding: 6px 12px; border-radius: 4px; border: 1px solid #ccc; font-size: 0.85em;">
                        {profil_options}
                    </select>
                    <button type="submit" style="padding: 6px 16px; background: #8B5CF6; color: white;
                            border: none; border-radius: 6px; font-size: 0.85em; font-weight: 500; cursor: pointer;">
                        <i class="fas fa-download" aria-hidden="true"></i> Telecharger
                    </button>
                    <button type="button" onclick="document.getElementById(\'detail-export-zone\').innerHTML=\'\'"
                            style="padding: 6px 12px; background: none; border: none; color: #666;
                                   font-size: 0.85em; cursor: pointer;">
                        Annuler
                    </button>
                </form>
            </div>'''
            return HR(html)

        # --- POST : generation du CSV comptable ---
        # --- POST: accounting CSV generation ---
        profil_nom = request.POST.get('profil', '').strip()
        if profil_nom not in PROFILS:
            from django.http import HttpResponseBadRequest
            return HttpResponseBadRequest("Profil inconnu.")

        schema = connection.schema_name
        contenu_bytes, nom_fichier, avertissements = generer_csv_comptable(
            ClotureCaisse.objects.filter(pk=object_id),
            profil_nom,
            schema,
        )

        profil = PROFILS[profil_nom]
        content_type = 'text/csv; charset=' + profil["encodage"]
        response = HttpResponse(contenu_bytes, content_type=content_type)
        response['Content-Disposition'] = f'attachment; filename="{nom_fichier}"'
        return response

    @admin.display(description=_("Integrity"))
    def badge_integrite(self, obj):
        """
        Badge vert si hash_lignes est present, tiret si vide.
        Pour les clotures M/A, le hash n'est pas applicable.
        / Green badge if hash_lignes present, dash if empty.
        For M/A closures, hash is not applicable.
        """
        from django.utils.html import format_html
        if obj.niveau != ClotureCaisse.JOURNALIERE:
            return format_html('<span style="color: gray;">—</span>')
        if obj.hash_lignes:
            return format_html('<span style="color: green;">✓</span>')
        return format_html('<span style="color: orange;">—</span>')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


# --- Journal des impressions (conformite LNE exigence 9) ---
# --- Print audit log (LNE compliance req. 9) ---

@admin.register(ImpressionLog, site=staff_admin_site)
class ImpressionLogAdmin(ModelAdmin):
    """Admin lecture seule pour la tracabilite des impressions.
    Read-only admin for print tracking.
    LOCALISATION : Administration/admin/laboutik.py"""
    list_display = (
        'datetime', 'type_justificatif', 'is_duplicata',
        'uuid_transaction', 'printer', 'operateur', 'format_emission',
    )
    list_filter = ('type_justificatif', 'is_duplicata', 'format_emission')
    search_fields = ('uuid_transaction',)
    ordering = ('-datetime',)
    readonly_fields = (
        'uuid', 'datetime', 'ligne_article', 'uuid_transaction',
        'cloture', 'operateur', 'printer', 'type_justificatif',
        'is_duplicata', 'format_emission',
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


# --- Journal des operations techniques (conformite LNE) ---
# --- Technical operations log (LNE compliance) ---

@admin.register(JournalOperation, site=staff_admin_site)
class JournalOperationAdmin(ModelAdmin):
    """Admin lecture seule pour le journal des operations techniques.
    Read-only admin for the technical operations log.
    LOCALISATION : Administration/admin/laboutik.py"""
    list_display = ('datetime', 'type_operation', 'operateur')
    list_filter = ('type_operation',)
    search_fields = ('operateur__email',)
    ordering = ('-datetime',)
    readonly_fields = ('uuid', 'type_operation', 'datetime', 'operateur', 'details', 'hmac_hash')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


# --- Historique du fond de caisse ---
# --- Cash float history ---

# Helpers de formatage definis HORS de la classe pour eviter qu'Unfold les wrappe avec @action.
# / Formatting helpers defined OUTSIDE the class to prevent Unfold from wrapping them with @action.

def _euros_ancien(obj):
    """Formate l'ancien montant en euros. / Formats previous amount in euros."""
    return f"{obj.ancien_montant / 100:.2f} €"

_euros_ancien.short_description = _("Previous amount")


def _euros_nouveau(obj):
    """Formate le nouveau montant en euros. / Formats new amount in euros."""
    return f"{obj.nouveau_montant / 100:.2f} €"

_euros_nouveau.short_description = _("New amount")


@admin.register(HistoriqueFondDeCaisse, site=staff_admin_site)
class HistoriqueFondDeCaisseAdmin(ModelAdmin):
    """Admin lecture seule pour l'historique du fond de caisse.
    Read-only admin for cash float history.
    LOCALISATION : Administration/admin/laboutik.py"""
    list_display = ('datetime', _euros_ancien, _euros_nouveau, 'operateur')
    # Filtre en liste déroulante avec recherche (Unfold), envoyé par le bouton « Filtrer ».
    # Une liste de liens devient illisible dès qu'il y a beaucoup de choix.
    # / Searchable dropdown filter (Unfold), sent by the "Filter" button.
    list_filter = (('point_de_vente', RelatedDropdownFilter),)
    search_fields = ('operateur__email',)
    ordering = ('-datetime',)
    readonly_fields = ('uuid', 'point_de_vente', 'operateur', 'datetime', 'ancien_montant', 'nouveau_montant', 'raison')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


# --- Plan comptable (export comptable) ---
# --- Chart of accounts (accounting export) ---

# L'ordre des natures dans la liste du plan : celui des phrases d'aide de l'ecran
# (Administration/templates/admin/comptable/changelist_before.html), ventes d'abord.
# Les deux doivent rester dans le meme ordre.
# / Nature order in the plan list: the one of the screen's help sentences.
ORDRE_DES_NATURES_COMME_L_AIDE = [
    CompteComptable.VENTE,
    CompteComptable.TVA,
    CompteComptable.TRESORERIE,
    CompteComptable.TIERS,
    CompteComptable.CHARGE,
    CompteComptable.PRODUIT_EXCEPTIONNEL,
    CompteComptable.SPECIAL,
]

# Le rang de la nature d'un compte dans cet ordre, calcule par la base (Case/When).
# Une nature inconnue passe en dernier.
# / The rank of an account's nature in that order, computed by the database.
conditions_du_rang_de_la_nature = []
for rang_de_la_nature, nature_du_compte in enumerate(ORDRE_DES_NATURES_COMME_L_AIDE):
    conditions_du_rang_de_la_nature.append(
        When(nature_du_compte=nature_du_compte, then=Value(rang_de_la_nature))
    )
RANG_DE_LA_NATURE_COMME_L_AIDE = Case(
    *conditions_du_rang_de_la_nature,
    default=Value(len(ORDRE_DES_NATURES_COMME_L_AIDE)),
    output_field=IntegerField(),
)


def _date_du_parametre(texte_de_la_date, date_par_defaut):
    """
    Une date lue dans l'adresse (« 2026-10-31 », le format d'un <input type="date">),
    ou la date par défaut si le texte est vide ou faux.
    / A date read from the URL, or the default date if empty or wrong.
    """
    if not texte_de_la_date:
        return date_par_defaut
    try:
        return date.fromisoformat(texte_de_la_date)
    except ValueError:
        return date_par_defaut


def _periode_de_la_balance(request):
    """
    La période de la balance : les paramètres `debut` et `fin` de l'adresse ; par
    défaut, le mois en cours, du premier au dernier jour, dans le fuseau du lieu. Une
    période à l'envers (début après la fin) est remise à l'endroit.
    / The trial balance period: `debut` and `fin` from the URL; by default the current
    month, in the venue's time zone. A reversed period is put back in order.

    :return: (premier jour, dernier jour), deux dates incluses
    """
    fuseau_du_lieu = Configuration.get_solo().get_tzinfo()
    aujourd_hui = timezone.now().astimezone(fuseau_du_lieu).date()
    premier_jour_du_mois = aujourd_hui.replace(day=1)
    premier_jour_du_mois_suivant = (premier_jour_du_mois + timedelta(days=32)).replace(
        day=1
    )
    dernier_jour_du_mois = premier_jour_du_mois_suivant - timedelta(days=1)

    premier_jour = _date_du_parametre(request.GET.get("debut"), premier_jour_du_mois)
    dernier_jour = _date_du_parametre(request.GET.get("fin"), dernier_jour_du_mois)
    if premier_jour > dernier_jour:
        premier_jour, dernier_jour = dernier_jour, premier_jour
    return premier_jour, dernier_jour


@admin.register(CompteComptable, site=staff_admin_site)
class CompteComptableAdmin(ModelAdmin):
    """Admin CRUD pour les comptes du Plan Comptable General (PCG).
    En haut de la liste : « Plan complet ? », le bandeau « Charger le plan par
    defaut » et une phrase d'aide par nature de compte. Liste regroupee par nature.
    / CRUD admin for the chart of accounts. On top: "Complete plan?", the "Load the
    default plan" banner and one help sentence per account nature. Grouped by nature.
    LOCALISATION : Administration/admin/laboutik.py"""
    compressed_fields = True
    warn_unsaved_form = True

    list_display = ('numero_de_compte', 'libelle_du_compte', 'nature_du_compte', 'taux_de_tva', 'est_actif')
    list_filter = ('nature_du_compte', 'est_actif')
    search_fields = ('numero_de_compte', 'libelle_du_compte')
    # Regroupee par nature, dans l'ordre des phrases d'aide (ventes d'abord) : les
    # comptes d'une meme nature se suivent.
    # / Grouped by nature, in the help sentences' order (sales first).
    ordering = (RANG_DE_LA_NATURE_COMME_L_AIDE.asc(), 'numero_de_compte')

    list_before_template = "admin/comptable/changelist_before.html"

    def changelist_view(self, request, extra_context=None):
        """Charge le plan par defaut si le lieu n'a aucun compte (le filet), puis
        injecte l'URL pour charger le plan par defaut. Le calcul des manques de
        « Plan complet ? » n'est PAS fait ici : il relit tout l'historique du lieu, il
        part au clic sur « Verifier le plan » (`verifier_le_plan` ci-dessous).
        / Loads the default plan if the venue has no account (safety net), then
        injects the loading URL. The "Complete plan?" missing items are NOT computed
        here: they run when "Check the plan" is clicked."""
        s_assurer_que_le_plan_existe()
        extra_context = extra_context or {}
        extra_context['charger_plan_url'] = reverse(
            "staff_admin:laboutik_comptecomptable_charger_le_plan_par_defaut"
        )
        return super().changelist_view(request, extra_context)

    def get_urls(self):
        """
        Ajoute les routes du verdict de « Plan complet ? » et de la balance (onglet
        « Gérer ») AVANT les routes standard : sinon l'admin lirait « verifier-le-plan »
        ou « balance » comme la cle d'un compte.
        / Adds the "Complete plan?" verdict and trial balance routes BEFORE the
        standard routes.
        """
        routes_standard = super().get_urls()
        routes_du_plan = [
            path(
                "verifier-le-plan/",
                self.admin_site.admin_view(self.verifier_le_plan),
                name="laboutik_comptecomptable_verifier_le_plan",
            ),
            path(
                "charger-le-plan-par-defaut/",
                self.admin_site.admin_view(
                    csrf_protect(require_POST(self.charger_le_plan_par_defaut))
                ),
                name="laboutik_comptecomptable_charger_le_plan_par_defaut",
            ),
            path(
                "balance/",
                self.admin_site.admin_view(self.balance),
                name="laboutik_comptecomptable_balance",
            ),
            path(
                "balance/csv/",
                self.admin_site.admin_view(self.balance_csv),
                name="laboutik_comptecomptable_balance_csv",
            ),
        ]
        return routes_du_plan + routes_standard

    def balance(self, request):
        """
        La balance, onglet « Gérer » du plan comptable : le total de chaque compte sur
        une période (par défaut, le mois en cours). Lecture seule. Les chiffres
        viennent du code du FEC (`comptabilite/balance.py`) ; un refus du FEC (compte
        manquant, écriture déséquilibrée) s'affiche à la place du tableau, avec le
        même message.
        / The trial balance, "Manage" tab of the chart of accounts. Read only. Figures
        from the FEC code; a FEC refusal is shown instead of the table.

        :return: le gabarit `admin/comptable/balance.html`
        """
        if not TenantAdminPermissionWithRequest(request):
            raise PermissionDenied

        premier_jour, dernier_jour = _periode_de_la_balance(request)
        balance_calculee = None
        raison_du_refus = ""
        try:
            balance_calculee = balance_de_la_periode(premier_jour, dernier_jour)
        except (CompteComptableManquant, EcritureDesequilibree) as refus:
            raison_du_refus = str(refus)

        parametres_de_la_periode = (
            f"?debut={premier_jour.isoformat()}&fin={dernier_jour.isoformat()}"
        )
        contexte = {
            **self.admin_site.each_context(request),
            "title": _("Balance des comptes"),
            "balance": balance_calculee,
            "raison_du_refus": raison_du_refus,
            "premier_jour": premier_jour,
            "dernier_jour": dernier_jour,
            "adresse_du_csv": (
                reverse("staff_admin:laboutik_comptecomptable_balance_csv")
                + parametres_de_la_periode
            ),
        }
        return render(request, "admin/comptable/balance.html", contexte)

    def balance_csv(self, request):
        """
        Le bouton « Télécharger la balance (CSV) » : la même balance, même période,
        au format CSV des autres exports (BOM, « ; »). Un refus du FEC ramène à
        l'écran de la balance, qui l'affiche.
        / The CSV download of the same balance; a refusal goes back to the screen.
        """
        if not TenantAdminPermissionWithRequest(request):
            raise PermissionDenied

        premier_jour, dernier_jour = _periode_de_la_balance(request)
        try:
            balance_calculee = balance_de_la_periode(premier_jour, dernier_jour)
        except (CompteComptableManquant, EcritureDesequilibree):
            return redirect(
                reverse("staff_admin:laboutik_comptecomptable_balance")
                + f"?debut={premier_jour.isoformat()}&fin={dernier_jour.isoformat()}"
            )

        contenu, nom_du_fichier, type_du_contenu = generer_csv_de_la_balance(
            balance_calculee, premier_jour, dernier_jour
        )
        reponse = HttpResponse(contenu, content_type=type_du_contenu)
        reponse["Content-Disposition"] = f'attachment; filename="{nom_du_fichier}"'
        return reponse

    def verifier_le_plan(self, request):
        """
        Le verdict de « Plan complet ? » : ce qui manque au plan pour que l'export
        comptable passe, ou le message vert. Appele en HTMX par le bouton « Verifier
        le plan » des trois ecrans du plan
        (`Administration/templates/admin/comptable/plan_complet.html`).
        Cette vue PEUT ECRIRE : `ce_qui_manque_pour_exporter` appelle d'abord le filet
        `s_assurer_que_le_plan_existe`, qui charge le plan par defaut si le lieu n'a
        aucun compte.
        / The "Complete plan?" verdict, called through HTMX by the "Check the plan"
        button of the three plan screens. It may write (the safety net).

        :return: le gabarit `admin/comptable/plan_complet_verdict.html`
        """
        if not TenantAdminPermissionWithRequest(request):
            raise PermissionDenied

        manques_du_plan = ce_qui_manque_pour_exporter()
        return render(
            request,
            "admin/comptable/plan_complet_verdict.html",
            {"manques_du_plan": manques_du_plan},
        )

    def charger_le_plan_par_defaut(self, request):
        """
        POST : ajoute au lieu ce qui manque du plan comptable par défaut. N'efface
        rien : les comptes existants et les liens des catégories restent.
        / POST: adds what is missing from the default chart of accounts. Erases nothing.

        Appelée en HTMX par le bandeau « Charger le plan par défaut » de la liste des
        comptes (`Administration/templates/admin/comptable/changelist_before.html`).
        Le chargement lui-même : laboutik/plan_comptable.py.
        / Called through HTMX by the list banner. Loading: laboutik/plan_comptable.py.

        :return: le gabarit `laboutik/partial/hx_messages.html`
        """
        if not TenantAdminPermissionWithRequest(request):
            raise PermissionDenied

        from laboutik.plan_comptable import charger_le_plan_comptable_par_defaut

        nombre_de_comptes_avant = CompteComptable.objects.count()

        try:
            avertissements = charger_le_plan_comptable_par_defaut()
        except Exception as e:
            logger.error(f"Erreur chargement plan comptable : {e}")
            return render(
                request,
                "laboutik/partial/hx_messages.html",
                {
                    "msg_type": "warning",
                    "msg_content": str(e),
                },
                status=500,
            )

        nombre_de_comptes_ajoutes = (
            CompteComptable.objects.count() - nombre_de_comptes_avant
        )
        message = _(
            "%(nombre)s compte(s) ajouté(s) au plan comptable. Rien n'a été effacé."
        ) % {
            "nombre": nombre_de_comptes_ajoutes,
        }

        # Un avertissement (ex. numéro de TVA déjà pris) est montré au gestionnaire.
        # / A warning (e.g. VAT number already taken) is shown to the manager.
        type_du_message = "success"
        if avertissements:
            type_du_message = "warning"
            message = f"{message} {' '.join(avertissements)}"

        return render(
            request,
            "laboutik/partial/hx_messages.html",
            {
                "msg_type": type_du_message,
                "msg_content": message,
            },
        )

    def has_add_permission(self, request):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


# Helper module-level : libelle humain du moyen de paiement pour la liste admin
# Unfold wrappe les methodes du ModelAdmin — definir les helpers HORS de la classe.
# / Module-level helper: human label for payment method in admin list
def _display_moyen_paiement(obj):
    """Affiche le libelle humain du moyen de paiement (PaymentMethod.label).
    / Displays the human label of the payment method."""
    from BaseBillet.models import PaymentMethod
    # Chercher le label dans PaymentMethod.choices
    # / Look up the label in PaymentMethod.choices
    dict_labels = dict(PaymentMethod.choices)
    code = obj.moyen_de_paiement
    label = dict_labels.get(code, code)
    return f"{label} ({code})"
_display_moyen_paiement.short_description = _("Payment method")


@admin.register(MappingMoyenDePaiement, site=staff_admin_site)
class MappingMoyenDePaiementAdmin(ModelAdmin):
    """Admin CRUD pour le mapping moyen de paiement → compte de tresorerie.
    CRUD admin for payment method → treasury account mapping.
    LOCALISATION : Administration/admin/laboutik.py"""
    compressed_fields = True
    warn_unsaved_form = True

    list_display = (_display_moyen_paiement, 'libelle_moyen', 'compte_de_tresorerie')
    autocomplete_fields = ['compte_de_tresorerie']

    list_before_template = "admin/comptable/moyens_changelist_before.html"

    def changelist_view(self, request, extra_context=None):
        """Charge le plan par defaut si le lieu n'a aucun compte (le filet). Le
        calcul des manques de « Plan complet ? » part au clic sur « Verifier le
        plan ».
        / Loads the default plan if the venue has no account (safety net)."""
        s_assurer_que_le_plan_existe()
        return super().changelist_view(request, extra_context)

    def get_form(self, request, obj=None, **kwargs):
        """
        Remplace le champ texte libre 'moyen_de_paiement' par un menu deroulant
        avec les choix PaymentMethod (libelles humains).
        / Replaces the free text 'moyen_de_paiement' field with a dropdown
        using PaymentMethod choices (human labels).
        LOCALISATION : Administration/admin/laboutik.py
        """
        form = super().get_form(request, obj, **kwargs)
        from BaseBillet.models import PaymentMethod
        from laboutik.reports import MOYENS_HORS_ARGENT
        if 'moyen_de_paiement' in form.base_fields:
            from unfold.widgets import UnfoldAdminSelectWidget
            # Un moyen hors argent (offert, points ou temps) n'encaisse rien :
            # il n'a pas de compte de tresorerie a mapper.
            # / A non-money method collects nothing: no cash account to map.
            choix_des_moyens = [('', '---')]
            for code, libelle in PaymentMethod.choices:
                if code not in MOYENS_HORS_ARGENT:
                    choix_des_moyens.append((code, libelle))
            form.base_fields['moyen_de_paiement'].widget = UnfoldAdminSelectWidget(
                choices=choix_des_moyens,
            )
        return form

    def has_add_permission(self, request):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


# --- Comptes des monnaies (un compte par monnaie) ---
# --- Currency accounts (one account per currency) ---

# Les natures de compte qu'on peut donner a une monnaie : la ou l'argent arrive
# (tresorerie) ou ce que le lieu doit / ce qu'on lui doit (tiers).
# / Account natures a currency may take: treasury or third party.
NATURES_DU_COMPTE_D_UNE_MONNAIE = [CompteComptable.TRESORERIE, CompteComptable.TIERS]


def _nom_de_la_monnaie_de_la_correspondance(correspondance):
    """Le nom lisible de la monnaie d'une correspondance (deux moteurs).
    / The readable name of a mapping's currency."""
    return nom_de_la_monnaie(correspondance.asset_uuid)
_nom_de_la_monnaie_de_la_correspondance.short_description = _("Monnaie")


class MappingMonnaieForm(forms.ModelForm):
    """
    Formulaire du compte d'une monnaie : la monnaie se choisit dans la liste des
    monnaies acceptees par le lieu, pas en tapant son uuid.
    / Currency account form: the currency is picked among the venue's accepted
    currencies, not typed as a uuid.

    LOCALISATION : Administration/admin/laboutik.py
    """

    class Meta:
        model = MappingMonnaie
        fields = ['asset_uuid', 'compte_de_tresorerie']
        # Une monnaie n'a qu'un compte (`asset_uuid` unique) : le doublon recoit une
        # phrase pour un benevole, pas le message de Django.
        # / One account per currency: the duplicate gets a plain sentence.
        error_messages = {
            'asset_uuid': {
                'unique': _("Cette monnaie a déjà son compte : modifiez la ligne existante."),
            },
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        uuids_acceptes = []
        choix_des_monnaies = [('', '---')]
        for ligne_de_la_monnaie in monnaies_acceptees_par_le_lieu():
            uuid_en_texte = str(ligne_de_la_monnaie['uuid'])
            uuids_acceptes.append(uuid_en_texte)
            choix_des_monnaies.append((
                uuid_en_texte,
                f"{ligne_de_la_monnaie['nom']} ({ligne_de_la_monnaie['origine']})",
            ))

        # Une correspondance existante garde sa monnaie dans la liste, meme si le
        # lieu ne l'accepte plus : sinon elle ne pourrait plus etre modifiee.
        # / An existing mapping keeps its currency in the list, even if no longer
        # accepted: otherwise it could not be edited anymore.
        monnaie_actuelle = self.instance.asset_uuid
        if monnaie_actuelle is not None and str(monnaie_actuelle) not in uuids_acceptes:
            choix_des_monnaies.append(
                (str(monnaie_actuelle), nom_de_la_monnaie(monnaie_actuelle))
            )
            uuids_acceptes.append(str(monnaie_actuelle))

        self.uuids_acceptes = uuids_acceptes
        self.fields['asset_uuid'].widget = UnfoldAdminSelectWidget(
            choices=choix_des_monnaies,
        )
        self.fields['asset_uuid'].label = _("Monnaie")

    def clean_asset_uuid(self):
        """Refuse une monnaie que le lieu n'accepte pas.
        / Refuses a currency the venue does not accept."""
        monnaie_choisie = self.cleaned_data['asset_uuid']
        if str(monnaie_choisie) not in self.uuids_acceptes:
            raise ValidationError(_("Choisissez une monnaie acceptée par le lieu."))
        return monnaie_choisie


@admin.register(MappingMonnaie, site=staff_admin_site)
class MappingMonnaieAdmin(ModelAdmin):
    """
    Admin « Comptes des monnaies » : le compte de chaque monnaie.
    En haut de la liste : « Plan complet ? » et une ligne par monnaie acceptee par le
    lieu, avec son origine et son compte ; une monnaie sans compte est en orange.
    / "Currency accounts" admin. On top: "Complete plan?" and one row per accepted
    currency, with origin and account; a currency without account is flagged.

    LOCALISATION : Administration/admin/laboutik.py
    """
    form = MappingMonnaieForm
    compressed_fields = True
    warn_unsaved_form = True

    list_display = (_nom_de_la_monnaie_de_la_correspondance, 'compte_de_tresorerie')

    list_before_template = "admin/comptable/monnaies_changelist_before.html"

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        # INDISPENSABLE : c'est le queryset du champ qui VALIDE la valeur postee.
        # Seuls les comptes de tresorerie ou de tiers sont proposes et acceptes.
        # / The field queryset VALIDATES the posted value: treasury or third-party
        # accounts only.
        if db_field.name == 'compte_de_tresorerie':
            kwargs['queryset'] = CompteComptable.objects.filter(
                nature_du_compte__in=NATURES_DU_COMPTE_D_UNE_MONNAIE,
            )
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def changelist_view(self, request, extra_context=None):
        """Charge le plan par defaut si le lieu n'a aucun compte (le filet), puis
        injecte les monnaies acceptees par le lieu. Le calcul des manques de « Plan
        complet ? » part au clic sur « Verifier le plan »
        (CompteComptableAdmin.verifier_le_plan).
        / Safety net, then the accepted currencies. "Complete plan?" runs on "Check
        the plan"."""
        s_assurer_que_le_plan_existe()
        extra_context = extra_context or {}
        extra_context['lignes_des_monnaies'] = monnaies_acceptees_par_le_lieu()
        return super().changelist_view(request, extra_context)

    def has_add_permission(self, request):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)
