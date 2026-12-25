import logging

from django.http import HttpResponseRedirect
from django.urls import reverse
from django.utils import timezone

# ModelAdmin vient de Administration/admin/base.py : c'est le ModelAdmin
# d'Unfold plus le placeholder de recherche tire de search_fields.
# / Project ModelAdmin: Unfold's, plus the search placeholder.
from Administration.admin.base import ModelAdmin

logger = logging.getLogger(__name__)


# Formats texte qui recoivent un BOM a l'export.
# / Text formats that get a BOM on export.
EXTENSIONS_EXPORTEES_AVEC_BOM = ("csv", "tsv")


class ExportCsvLisibleParExcelMixin:
    """
    Ajoute un BOM au debut des exports CSV et TSV.
    / Adds a BOM at the start of CSV and TSV exports.

    LOCALISATION : Administration/admin/mixins.py

    Le BOM est un petit caractere invisible (U+FEFF) en tete de fichier.
    Il dit au tableur : « ce fichier est en UTF-8 ».
    Sans lui, Excel lit le fichier en Windows-1252.
    Les accents sont alors casses : « é » devient « Ã© ».
    LibreOffice et Google Sheets lisent le fichier correctement, avec ou sans BOM.

    Pourquoi pas l'attribut `to_encoding = "utf-8-sig"` de django-import-export :
    il s'applique a TOUS les formats texte, y compris JSON et YAML.
    Or un JSON ne doit pas commencer par un BOM : JSON.parse() refuse le fichier.
    Les formats binaires (XLSX, XLS, ODS) ne sont pas concernes.

    UTILISATION : placer ce mixin AVANT ImportExportModelAdmin / ExportActionModelAdmin
    dans l'heritage, sinon sa methode get_export_data n'est jamais appelee.

    FLUX : clic « Exporter » -> ExportMixin._do_file_export (django-import-export)
    -> CETTE METHODE -> ExportMixin.get_export_data -> encode le texte en bytes.
    """

    def get_export_data(self, file_format, request, queryset, **kwargs):
        # Un CSV ou un TSV est encode en UTF-8 avec BOM.
        # Les autres formats gardent l'encodage choisi par django-import-export.
        # / CSV and TSV are encoded as UTF-8 with BOM, other formats are unchanged.
        extension_du_format = file_format.get_extension()
        if extension_du_format in EXTENSIONS_EXPORTEES_AVEC_BOM:
            kwargs["encoding"] = "utf-8-sig"

        return super().get_export_data(file_format, request, queryset, **kwargs)


class ExportToutSelectionnerParLesFiltresMixin:
    """
    « Tout sélectionner » puis l'action « Exporter » : l'export part des filtres de la
    liste, pas d'une liste d'identifiants.
    / "Select all" then the "Export" action: the export uses the list filters, not a
    list of ids.

    LOCALISATION : Administration/admin/mixins.py

    INDISPENSABLE : l'action d'export de django-import-export
    (`ExportActionMixin.export_admin_action`) écrit UN champ caché par objet coché dans
    le formulaire d'export. Au-delà de 1 000 objets, Django refuse le formulaire
    envoyé (`DATA_UPLOAD_MAX_NUMBER_FIELDS`) : l'utilisateur voit « Bad Request (400) ».

    Quand « tout sélectionner » est coché (`select_across` = "1"), on redirige donc
    vers la page d'export normale (bouton « Exporter » de la liste), avec les filtres
    de la liste dans l'adresse. Cette page lit les filtres (`get_export_queryset`) et
    n'écrit aucun identifiant dans le formulaire.

    Une sélection cochée à la main reste sur le chemin normal : elle ne dépasse pas
    une page de la liste.

    UTILISATION : placer ce mixin AVANT ExportActionModelAdmin dans l'héritage.

    FLUX : action « Exporter » -> CETTE METHODE
    - tout sélectionné -> redirection vers <admin>/<modele>/export/?<filtres>
    - sinon -> ExportActionMixin.export_admin_action (django-import-export)
    """

    def export_admin_action(self, request, queryset):
        tout_est_selectionne = request.POST.get("select_across") == "1"
        if not tout_est_selectionne:
            return super().export_admin_action(request, queryset)

        # L'action est envoyée à l'adresse de la liste : ses filtres sont dans
        # request.GET. Le numéro de page (`p`) est ignoré par l'export.
        # / The action is posted to the list URL: its filters are in request.GET.
        nom_de_l_url_d_export = (
            f"{self.admin_site.name}:"
            f"{self.model._meta.app_label}_{self.model._meta.model_name}_export"
        )
        url_d_export = reverse(nom_de_l_url_d_export)
        filtres_de_la_liste = request.GET.urlencode()
        if filtres_de_la_liste:
            url_d_export = f"{url_d_export}?{filtres_de_la_liste}"
        return HttpResponseRedirect(url_d_export)


class FondParJourMixin:
    """
    Colore les lignes qui partagent leur jour avec une autre ligne, dans une liste de l'admin.
    Une ligne seule dans sa journée n'est pas colorée ("seul").
    Deux pastels ("pastel_1", "pastel_2") se relaient d'un groupe au suivant : deux
    journées chargées qui se suivent restent distinctes.
    / Colours rows sharing their day with another row; a lone row stays plain.
    Two pastels take turns, so that consecutive busy days stay distinct.

    LOCALISATION : Administration/admin/mixins.py

    UTILISATION :
    1. Placer ce mixin AVANT ModelAdmin dans l'héritage.
    2. Donner `champ_du_jour` : le nom du champ date qui décide du jour.
    3. Dans la colonne de date, écrire l'attribut HTML
       data-fond-du-jour="{valeur}", avec getattr(objet, "fond_du_jour", "").

    FLUX : ouverture de la liste -> CETTE METHODE pose `fond_du_jour` sur chaque objet
    -> la colonne de date écrit data-fond-du-jour -> le CSS de
    admin/fond_par_jour/list_before.html colore la ligne entière.
    """

    champ_du_jour = ""
    list_before_template = "admin/fond_par_jour/list_before.html"

    def get_changelist_instance(self, request):
        liste = super().get_changelist_instance(request)

        # Triée par une autre colonne, la liste mélange les jours : pas de fond par jour.
        # / Sorted by another column, days are mixed: no background per day.
        tri_de_la_liste = liste.queryset.query.order_by
        premier_champ_du_tri = str(tri_de_la_liste[0]).lstrip("-") if tri_de_la_liste else ""
        if premier_champ_du_tri != self.champ_du_jour:
            return liste

        # 1. Ranger les lignes de la page par jour.
        # / 1. Group the page's rows by day.
        objets_par_jour = {}
        for objet in liste.result_list:
            # localtime, comme la colonne de date : le fond suit le jour AFFICHÉ,
            # pas le jour en UTC de la base.
            # / localtime, like the date column: the background follows the DISPLAYED day.
            jour_de_l_objet = timezone.localtime(getattr(objet, self.champ_du_jour)).date()
            objets_par_jour.setdefault(jour_de_l_objet, []).append(objet)

        # 2. Colorer seulement les jours qui ont plusieurs lignes.
        # / 2. Colour only the days holding several rows.
        prochain_pastel = "pastel_1"
        for objets_du_jour in objets_par_jour.values():
            if len(objets_du_jour) == 1:
                objets_du_jour[0].fond_du_jour = "seul"
                continue

            for objet in objets_du_jour:
                objet.fond_du_jour = prochain_pastel
            prochain_pastel = "pastel_2" if prochain_pastel == "pastel_1" else "pastel_1"

        return liste


class HelpDisplayMixin:
    """
    Display help before the templates.
    Must be placed before 'ModelAdmin' in the inheritance order.
    The template
    """

    #: template for change_list view
    # list_before_template = (
    #     "admin/help/help_display_before_template.html"
    # )
    list_help_text = ""
    list_help_url = ""

    changeform_help_text = ""
    changeform_help_url = ""
    change_form_template = 'admin/help/change_form_with_help.html'

    def check_configuration(self):
        if (not self.list_help_text or not self.list_help_url) and (not self.changeform_help_text or not self.changeform_help_url):
            raise Exception(f"L'aide a été mal configuré dans la classe : {self.__class__}. Quand vous implémentez 'HelpDisplayMixin', il faut définir 'list_help_text' et 'list_help_url' dans la classe parente.")


    def changelist_view(self, request, extra_context = None):
        if extra_context is None:
            extra_context = {}

        self.check_configuration()

        extra_context.update({
            "help_text":self.list_help_text,
            "help_url":self.list_help_url,
        })

        return super().changelist_view(request, extra_context=extra_context)

    def changeform_view(self, request, object_id= None, form_url = "",extra_context = None):
        if extra_context is None:
            extra_context = {}

        self.check_configuration()

        extra_context.update({
            "help_text":self.changeform_help_text,
            "help_url":self.changeform_help_url,
        })

        return super().changeform_view(request, object_id, form_url, extra_context=extra_context)
