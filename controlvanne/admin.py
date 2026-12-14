"""
Admin du module tireuse connectee (controlvanne).
/ Admin for the connected tap module (controlvanne).

LOCALISATION : controlvanne/admin.py

Admins enregistres sur staff_admin_site :
- CarteMaintenanceAdmin
- TireuseBecAdmin
- RfidSessionAdmin
- HistoriqueTireuseAdmin
- HistoriqueCarteAdmin
- HistoriqueMaintenanceAdmin
- SessionCalibrationAdmin
- ConfigurationAdmin
"""

import csv
import datetime

from django import forms
from django.contrib import admin, messages
from django.contrib.admin import SimpleListFilter
from django.db import connection
from django.http import HttpResponse
from django.urls import reverse
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _
# ModelAdmin vient de Administration/admin/base.py : c'est le ModelAdmin
# d'Unfold plus le placeholder de recherche tire de search_fields.
# / Project ModelAdmin: Unfold's, plus the search placeholder.
from Administration.admin.base import ModelAdmin, SingletonAdmin
from unfold.contrib.filters.admin import RelatedDropdownFilter
from unfold.decorators import display

from Administration.admin.site import staff_admin_site
from ApiBillet.permissions import TenantAdminPermissionWithRequest
from QrcodeCashless.models import CarteCashless
from .models import (
    CarteMaintenance,
    ConfigurationTireuse,
    HistoriqueCarte,
    HistoriqueMaintenance,
    HistoriqueTireuse,
    RfidSession,
    SessionCalibration,
    TireuseBec,
)


# ──────────────────────────────────────────────────────────────────────
# Filtre plage de dates (inputs Du / Au)
# / Date range filter (From / To inputs)
# ──────────────────────────────────────────────────────────────────────


class DateRangeFilter(SimpleListFilter):
    """
    Filtre plage de dates avec inputs HTML date_from / date_to.
    Le template est dans controlvanne/templates/admin/date_range_filter.html.
    / Date range filter with HTML date_from / date_to inputs.
    Template is in controlvanne/templates/admin/date_range_filter.html.
    """

    title = _("Period")
    parameter_name = "date_from"
    template = "admin/date_range_filter.html"

    def expected_parameters(self):
        # Les deux parametres geres par ce filtre
        # / Both parameters managed by this filter
        return ["date_from", "date_to"]

    def lookups(self, request, model_admin):
        # Requis par SimpleListFilter meme si on ne l'utilise pas
        # / Required by SimpleListFilter even if unused
        return (("_", "—"),)

    def choices(self, changelist):
        yield {
            "selected": not (
                changelist.params.get("date_from") or changelist.params.get("date_to")
            ),
            "query_string": changelist.get_query_string(
                remove=["date_from", "date_to"]
            ),
            "display": _("All"),
        }

    def queryset(self, request, queryset):
        date_from = request.GET.get("date_from")
        date_to = request.GET.get("date_to")
        try:
            if date_from:
                queryset = queryset.filter(
                    started_at__date__gte=datetime.date.fromisoformat(date_from)
                )
            if date_to:
                queryset = queryset.filter(
                    started_at__date__lte=datetime.date.fromisoformat(date_to)
                )
        except ValueError:
            pass
        return queryset


# ──────────────────────────────────────────────────────────────────────
# CarteMaintenanceAdmin — cartes NFC de maintenance
# / CarteMaintenanceAdmin — maintenance NFC cards
# ──────────────────────────────────────────────────────────────────────


@admin.register(CarteMaintenance, site=staff_admin_site)
class CarteMaintenanceAdmin(ModelAdmin):
    """
    Admin pour les cartes NFC de maintenance des tireuses.
    / Admin for tap maintenance NFC cards.
    """

    # La colonne « carte » affiche le NUMERO IMPRIME (CarteCashless.__str__), soit
    # l'identifiant lisible a l'oeil sur la carte physique — le meme que celui
    # propose par l'autocompletion du formulaire. JAMAIS le Tag ID : il est secret,
    # qui le connait peut copier la puce.
    # / The "carte" column shows the PRINTED NUMBER (CarteCashless.__str__). NEVER
    # the Tag ID: it is secret (chip cloning).
    list_display = ("carte", "produit", "notes")

    # On cherche sur les DEUX identifiants : le numero imprime (lu sur la carte) et
    # le Tag ID (lu sur la puce). / Search on BOTH identifiers.
    search_fields = ("carte__tag_id", "carte__number", "produit", "notes")

    # Champ de recherche au lieu d'une saisie du pk numerique de la carte. On tape
    # le Tag ID lu sur la puce (ou le numero imprime) et les resultats arrivent en
    # direct. La recherche s'appuie sur les search_fields de
    # QrcodeCashless.admin.CarteCashlessAdmin (tag_id, number, user__email).
    # / Search field instead of typing the card's numeric pk. Type the NFC Tag ID
    # (or printed number) and results stream in. Relies on CarteCashlessAdmin's
    # search_fields.
    autocomplete_fields = ("carte",)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        """
        Restreint les cartes selectionnables a celles du lieu courant.
        / Restricts selectable cards to the current venue's.

        INDISPENSABLE meme avec autocomplete_fields : l'autocompletion ne pilote
        que l'affichage et la recherche. C'est le queryset du champ qui VALIDE la
        valeur postee. Sans ce filtre, un pk forge pointant vers la carte d'un
        autre lieu serait accepte — CarteCashless est en SHARED_APPS (schema
        public), il n'y a aucune isolation automatique.
        / REQUIRED even with autocomplete_fields: autocompletion only drives
        display and search. The field's queryset is what VALIDATES the posted
        value. Without this filter, a forged pk pointing at another venue's card
        would be accepted — CarteCashless lives in SHARED_APPS (public schema).
        """
        if db_field.name == "carte":
            kwargs["queryset"] = CarteCashless.objects.filter(
                detail__origine=connection.tenant,
            ).select_related("detail")
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_add_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


# ──────────────────────────────────────────────────────────────────────
# TireuseBecForm — refuse un nom deja pris par un autre point de vente ou terminal
# / TireuseBecForm — rejects a name already used by another POS or terminal
# ──────────────────────────────────────────────────────────────────────


class TireuseBecForm(forms.ModelForm):
    """
    Formulaire de la tireuse dans l'admin.
    / Tap form in the admin.

    LOCALISATION : controlvanne/admin.py

    A la creation, le signal tireusebec_post_save (controlvanne/signals.py) fabrique un
    point de vente et un terminal qui portent le nom de la tireuse. Ces deux noms sont
    uniques en base. Si l'un d'eux est deja pris, l'enregistrement planterait. On refuse
    donc ce nom ici, avec un message qui dit quoi faire.

    Cas frequent : une tireuse supprimee laisse son point de vente et son terminal en
    base (on_delete=SET_NULL). Ils gardent son nom. Le signal ne les reprend JAMAIS :
    le terminal peut etre celui d'un Raspberry Pi perdu ou vole, encore appaire.

    En modification, le nom de la tireuse ne renomme ni le point de vente ni le
    terminal : on ne verifie donc rien.
    """

    class Meta:
        model = TireuseBec
        fields = "__all__"

    def clean_nom_tireuse(self):
        from laboutik.models import PointDeVente, Terminal

        nom_tireuse = self.cleaned_data["nom_tireuse"]

        la_tireuse_est_en_creation = self.instance._state.adding
        if not la_tireuse_est_en_creation:
            return nom_tireuse

        nom_pris_par_un_point_de_vente = PointDeVente.objects.filter(
            name=nom_tireuse
        ).exists()
        if nom_pris_par_un_point_de_vente:
            raise forms.ValidationError(
                _(
                    "Un point de vente porte déjà ce nom. Choisissez un autre nom, "
                    "ou renommez l'ancien point de vente."
                )
            )

        nom_pris_par_un_terminal = Terminal.objects.filter(name=nom_tireuse).exists()
        if nom_pris_par_un_terminal:
            raise forms.ValidationError(
                _(
                    "Un terminal porte déjà ce nom. Choisissez un autre nom, "
                    "ou renommez l'ancien terminal."
                )
            )

        return nom_tireuse


# ──────────────────────────────────────────────────────────────────────
# TireuseBecAdmin — tireuse physique (admin principal)
# / TireuseBecAdmin — physical tap (main admin)
# ──────────────────────────────────────────────────────────────────────


@admin.register(TireuseBec, site=staff_admin_site)
class TireuseBecAdmin(ModelAdmin):
    """
    Admin principal pour les tireuses physiques.
    list_editable sur fut_actif, enabled pour modifier rapidement depuis la liste.
    Le change_form_before_template affiche un lien vers la vue kiosk de la tireuse.
    / Main admin for physical taps.
    list_editable on fut_actif, enabled for quick updates from the list.
    The change_form_before_template shows a link to the tap's kiosk view.
    """

    # Refuse a la creation un nom deja pris par un point de vente ou un terminal.
    # / Rejects on creation a name already used by a POS or a terminal.
    form = TireuseBecForm
    compressed_fields = True
    warn_unsaved_form = True

    # Template avant le formulaire : lien vers la vue kiosk de cette tireuse
    # / Template before the form: link to this tap's kiosk view
    change_form_before_template = "admin/controlvanne/tireusebec_before.html"

    # Le code PIN n'est PAS dans la liste : il n'a d'interet qu'au moment ou l'on installe
    # le Raspberry Pi de CETTE tireuse. On le lit donc en ouvrant la tireuse.
    # / The PIN is NOT in the list view: it only matters when installing THIS tap's Pi.
    # Le prix au litre n'est plus dans la liste : il se règle sur le fût
    # (Admin → Fûts → tarif « Prix au litre »).
    # / Price per liter is no longer in the list: it is set on the keg.
    list_display = (
        "nom_tireuse",
        "fut_actif",
        "etat_du_raspberry_pi",
        "volume_restant_cl",
        "enabled",
        "bouton_kiosk",
    )
    list_editable = ("fut_actif", "enabled")
    fields = (
        "nom_tireuse",
        "fut_actif",
        "enabled",
        "reservoir_illimite",
        "notes",
        # Débitmètre de cette tireuse : modèle du capteur et facteur.
        # Le facteur s'affine avec le bouton « Calibrer le débitmètre ».
        # / This tap's flow meter: sensor model and factor.
        "flow_meter_model",
        "flow_calibration_factor",
    )

    @display(description=_("Raspberry Pi appairé"), boolean=True)
    def etat_du_raspberry_pi(self, obj):
        """
        Le Pi de cette tireuse est-il appairé ? Unfold affiche une coche ou une croix.
        Pas encore appairé : ouvrir la tireuse pour lire le code PIN.
        / Is this tap's Pi paired? Unfold shows a check or a cross.
        """
        if obj.terminal is None:
            return False
        return obj.terminal.est_appaire()

    @display(description=_("Kiosk"))
    def bouton_kiosk(self, obj):
        """
        Bouton qui ouvre l'écran kiosk de cette tireuse dans un nouvel onglet.
        C'est la page affichée par le Raspberry Pi (kiosk_detail.html).
        Styles inline : Unfold n'embarque pas les classes Tailwind personnalisées.
        / Button opening this tap's kiosk screen in a new tab. Inline styles
        because Unfold does not ship custom Tailwind classes.
        """
        adresse_du_kiosk = reverse("controlvanne-kiosk-detail", args=[obj.uuid])
        return format_html(
            '<a href="{}" target="_blank" rel="noopener" '
            'data-testid="admin-tireuse-bouton-kiosk-{}" '
            'style="display: inline-flex; align-items: center; gap: 4px; '
            "padding: 4px 10px; border-radius: 6px; white-space: nowrap; "
            "background-color: var(--color-primary-600); color: white; "
            'font-weight: 600;">'
            '<span class="material-symbols-outlined" aria-hidden="true" '
            'style="font-size: 18px;">tv</span>{}</a>',
            adresse_du_kiosk,
            obj.uuid,
            _("Voir le kiosk"),
        )

    def get_readonly_fields(self, request, obj=None):
        """
        En edition, affiche le point de vente, le terminal et le code PIN en lecture seule :
        tous trois sont fabriques par le signal a la creation de la tireuse.
        Les adresses du Pi et l'heure du dernier ping sont ecrites par la vue ping.
        En creation, on ne les affiche pas — ils n'existent pas encore.
        / On edit, show point of sale, terminal, PIN and Pi addresses read-only.
        """
        if obj is not None:
            return (
                "uuid",
                "point_de_vente",
                "terminal",
                "pin_code_display",
                "ip_locale",
                "ip_publique",
                "dernier_ping",
            )
        return ("uuid",)

    def get_fields(self, request, obj=None):
        """
        En edition, ajoute le point de vente, le terminal et le code PIN apres le nom,
        et les adresses du Pi a la fin.
        / On edit, add point of sale, terminal and PIN after the name, Pi addresses at the end.
        """
        champs_de_base = list(self.fields)
        if obj is not None:
            champs_de_base.insert(1, "point_de_vente")
            champs_de_base.insert(2, "terminal")
            champs_de_base.insert(3, "pin_code_display")
            champs_de_base.extend(["ip_locale", "ip_publique", "dernier_ping"])
        return champs_de_base

    search_fields = ("nom_tireuse", "notes")

    def get_queryset(self, request):
        """Select_related terminal pour eviter une requete par ligne dans la liste.
        / select_related terminal to avoid one query per row in the list view."""
        # fut_actif aussi : la colonne « fût » l'affiche sur chaque ligne
        # / fut_actif too: the keg column shows it on each row
        return super().get_queryset(request).select_related("terminal", "fut_actif")

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        """
        Injecte l'URL kiosk dans le contexte du formulaire.
        / Injects the kiosk URL into the form context.
        """
        extra_context = extra_context or {}
        if object_id:
            extra_context["kiosk_url"] = f"/controlvanne/kiosk/{object_id}/"
            extra_context["calibration_url"] = f"/controlvanne/calibration/{object_id}/"
        return super().changeform_view(request, object_id, form_url, extra_context)

    @admin.display(description=_("Code PIN du Raspberry Pi"))
    def pin_code_display(self, obj):
        """
        Le code PIN a taper sur le Raspberry Pi pour l'appairer a cette tireuse.
        / The PIN to type on the Raspberry Pi to pair it to this tap.

        LOCALISATION : controlvanne/admin.py

        Le code appartient au TERMINAL de la tireuse (son Raspberry Pi), pas a la tireuse
        elle-meme. La tireuse est l'objet metier ; le terminal est le materiel, et c'est le
        materiel qu'on appaire.

        Quand le Pi est perdu ou grille : Terminaux > cocher > « Generer un nouveau code
        PIN ». La tireuse garde sa configuration et tout son historique.
        """
        if obj.terminal is None:
            return "—"

        if obj.terminal.est_appaire():
            return format_html(
                '<span style="color: #16a34a; font-weight: 600;">✓ {}</span>',
                _("Raspberry Pi appairé"),
            )

        code_pin = obj.terminal.code_pin_en_attente()
        if code_pin is None:
            return format_html(
                '<span style="color: #999;">{}</span>',
                _("Code PIN expiré — le régénérer depuis « Terminaux »"),
            )

        code_lisible = f"{str(code_pin)[:3]} {str(code_pin)[3:]}"
        return format_html(
            '<span style="font-size: 2em; font-weight: bold; letter-spacing: 0.15em; '
            'font-family: monospace;">{}</span>',
            code_lisible,
        )

    @admin.display(description=_("Remaining (cl)"), ordering="reservoir_ml")
    def volume_restant_cl(self, obj):
        """Volume restant en centilitres, ou ∞ si reservoir_illimite.
        / Remaining volume in centiliters, or ∞ if unlimited."""
        if obj.reservoir_illimite:
            return "∞"
        return f"{float(obj.reservoir_ml) / 10:.0f} cl"

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_add_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


# ──────────────────────────────────────────────────────────────────────
# RfidSessionAdmin — toutes les sessions RFID
# / RfidSessionAdmin — all RFID sessions
# ──────────────────────────────────────────────────────────────────────


def _session_peut_etre_supprimee(request, session):
    """
    Une session facturee (liee a une LigneArticle) ne se supprime pas :
    elle fait partie de la trace comptable.
    / A billed session (linked to a LigneArticle) cannot be deleted.

    LOCALISATION : controlvanne/admin.py

    Partagee par RfidSessionAdmin, HistoriqueTireuseAdmin et HistoriqueCarteAdmin :
    les trois affichent le meme modele RfidSession. Definie au niveau module,
    car Unfold intercepte les methodes helper d'un ModelAdmin.
    / Shared by the three admins showing RfidSession. Module-level: Unfold
    intercepts helper methods defined inside a ModelAdmin.

    :param request: objet Request Django
    :param session: la session, ou None (liste)
    :return: True si l'utilisateur peut supprimer
    """
    if session is not None and session.ligne_article_id:
        return False
    return TenantAdminPermissionWithRequest(request)


def _supprimer_les_sessions_non_facturees(request, queryset):
    """
    Suppression groupee depuis une liste : on ne supprime que les sessions
    non facturees, et on previent si certaines ont ete gardees.
    / Bulk delete: only non-billed sessions are deleted.

    LOCALISATION : controlvanne/admin.py

    :param request: objet Request Django
    :param queryset: les sessions cochees
    """
    sessions_facturees = queryset.filter(ligne_article__isnull=False)
    nombre_de_sessions_gardees = sessions_facturees.count()
    queryset.filter(ligne_article__isnull=True).delete()
    if nombre_de_sessions_gardees:
        messages.warning(
            request,
            _("%(nombre)s session(s) facturée(s) conservée(s) : elles font partie de la trace comptable.")
            % {"nombre": nombre_de_sessions_gardees},
        )


@admin.register(RfidSession, site=staff_admin_site)
class RfidSessionAdmin(ModelAdmin):
    """
    Vue en lecture seule de toutes les sessions RFID.
    / Read-only view of all RFID sessions.
    """

    list_display = (
        "tireuse_bec",
        "liquid_label_snapshot",
        "uid",
        "authorized",
        "started_at",
        "ended_at",
        "volume_servi_cl",
    )
    # Filtre en liste déroulante avec recherche (Unfold), envoyé par le bouton « Filtrer ».
    # Une liste de liens devient illisible dès qu'il y a beaucoup de choix.
    # / Searchable dropdown filter (Unfold), sent by the "Filter" button.
    list_filter = ("authorized", ("tireuse_bec", RelatedDropdownFilter))
    search_fields = ("uid", "label_snapshot")
    date_hierarchy = "started_at"

    # Lecture seule — pas de creation ni de modification
    # / Read-only — no creation or modification
    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_delete_permission(self, request, obj=None):
        return _session_peut_etre_supprimee(request, obj)

    def delete_queryset(self, request, queryset):
        _supprimer_les_sessions_non_facturees(request, queryset)

    @admin.display(description=_("Volume (cl)"), ordering="volume_delta_ml")
    def volume_servi_cl(self, obj):
        """Volume servi en centilitres.
        / Volume served in centiliters."""
        return f"{obj.volume_delta_ml / 10:.1f}"


# ──────────────────────────────────────────────────────────────────────
# Export CSV — fonctions partagees entre historiques
# / CSV export — shared functions between histories
# ──────────────────────────────────────────────────────────────────────


def _export_tireuse_csv(modeladmin, request, queryset):
    """
    Exporte les sessions de debit par tireuse au format CSV.
    / Exports tap volume sessions as CSV.
    """
    resp = HttpResponse(content_type="text/csv; charset=utf-8-sig")
    resp["Content-Disposition"] = 'attachment; filename="historique_tireuse.csv"'
    writer = csv.writer(resp, delimiter=";")
    writer.writerow(
        [
            _("Date"),
            _("Tap"),
            _("Card UID"),
            _("Card name"),
            _("Beverage"),
            _("Volume (cl)"),
            _("Duration (s)"),
            _("Sale line"),
        ]
    )
    for session in queryset.order_by("started_at"):
        writer.writerow(
            [
                session.started_at.strftime("%Y-%m-%d %H:%M"),
                session.tireuse_bec.nom_tireuse if session.tireuse_bec else "",
                session.uid,
                session.label_snapshot,
                session.liquid_label_snapshot,
                f"{float(session.volume_delta_ml / 10):.1f}",
                session.duration_seconds or "",
                session.ligne_article_id or "",
            ]
        )
    return resp


_export_tireuse_csv.short_description = _("Export CSV")


def _export_cartes_csv(modeladmin, request, queryset):
    """
    Exporte les sessions par carte au format CSV.
    / Exports card sessions as CSV.
    """
    resp = HttpResponse(content_type="text/csv; charset=utf-8-sig")
    resp["Content-Disposition"] = 'attachment; filename="historique_cartes.csv"'
    writer = csv.writer(resp, delimiter=";")
    writer.writerow(
        [
            _("Date"),
            _("Card UID"),
            _("Card name"),
            _("Tap"),
            _("Beverage"),
            _("Volume (cl)"),
            _("Duration (s)"),
            _("Sale line"),
        ]
    )
    for session in queryset.order_by("started_at"):
        writer.writerow(
            [
                session.started_at.strftime("%Y-%m-%d %H:%M"),
                session.uid,
                session.label_snapshot,
                session.tireuse_bec.nom_tireuse if session.tireuse_bec else "",
                session.liquid_label_snapshot,
                f"{float(session.volume_delta_ml / 10):.1f}",
                session.duration_seconds or "",
                session.ligne_article_id or "",
            ]
        )
    return resp


_export_cartes_csv.short_description = _("Export CSV")


# ──────────────────────────────────────────────────────────────────────
# HistoriqueTireuseAdmin — debits normaux par tireuse
# / HistoriqueTireuseAdmin — normal volumes per tap
# ──────────────────────────────────────────────────────────────────────


@admin.register(HistoriqueTireuse, site=staff_admin_site)
class HistoriqueTireuseAdmin(ModelAdmin):
    """
    Historique des tirages : les sessions de service normales
    (ni maintenance ni calibration). Filtre plage de dates et export CSV.
    / Pour history: normal service sessions. Date range filter and CSV export.

    C'est le SEUL historique de service dans la sidebar. Il remplace
    « Sessions » et « Historique cartes », qui montraient le meme modele.
    Pour suivre une carte : taper son UID ou son nom dans la recherche.
    / The ONLY service history in the sidebar. To follow a card, search it.
    """

    list_display = (
        "started_at",
        "tireuse_bec",
        "liquid_label_snapshot",
        "label_snapshot",
        "uid",
        "authorized",
        "volume_servi_cl",
    )
    # Filtre en liste déroulante avec recherche (Unfold), envoyé par le bouton « Filtrer ».
    # Une liste de liens devient illisible dès qu'il y a beaucoup de choix.
    # / Searchable dropdown filter (Unfold), sent by the "Filter" button.
    list_filter = (DateRangeFilter, ("tireuse_bec", RelatedDropdownFilter), "authorized")
    search_fields = ("uid", "label_snapshot", "liquid_label_snapshot")
    date_hierarchy = "started_at"
    actions = [_export_tireuse_csv]

    def get_queryset(self, request):
        # Exclure les sessions de maintenance et de calibration
        # / Exclude maintenance and calibration sessions
        return (
            super()
            .get_queryset(request)
            .filter(is_maintenance=False, is_calibration=False)
        )

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_delete_permission(self, request, obj=None):
        return _session_peut_etre_supprimee(request, obj)

    def delete_queryset(self, request, queryset):
        _supprimer_les_sessions_non_facturees(request, queryset)

    @admin.display(description=_("Volume (cl)"), ordering="volume_delta_ml")
    def volume_servi_cl(self, obj):
        """Volume servi en centilitres.
        / Volume served in centiliters."""
        return f"{obj.volume_delta_ml / 10:.1f}"


# ──────────────────────────────────────────────────────────────────────
# HistoriqueCarteAdmin — mouvements par carte NFC
# / HistoriqueCarteAdmin — movements per NFC card
# ──────────────────────────────────────────────────────────────────────


@admin.register(HistoriqueCarte, site=staff_admin_site)
class HistoriqueCarteAdmin(ModelAdmin):
    """
    Historique des sessions centrees sur la carte NFC utilisee.
    Inclut un filtre plage de dates et un export CSV.
    / History of sessions focused on the NFC card used.
    Includes date range filter and CSV export.
    """

    list_display = (
        "started_at",
        "label_snapshot",
        "uid",
        "tireuse_bec",
        "liquid_label_snapshot",
        "authorized",
        "volume_servi_cl",
    )
    # Filtre en liste déroulante avec recherche (Unfold), envoyé par le bouton « Filtrer ».
    # Une liste de liens devient illisible dès qu'il y a beaucoup de choix.
    # / Searchable dropdown filter (Unfold), sent by the "Filter" button.
    list_filter = (DateRangeFilter, ("tireuse_bec", RelatedDropdownFilter), "authorized")
    search_fields = ("uid", "label_snapshot")
    date_hierarchy = "started_at"
    actions = [_export_cartes_csv]

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_delete_permission(self, request, obj=None):
        return _session_peut_etre_supprimee(request, obj)

    def delete_queryset(self, request, queryset):
        _supprimer_les_sessions_non_facturees(request, queryset)

    @admin.display(description=_("Volume (cl)"), ordering="volume_delta_ml")
    def volume_servi_cl(self, obj):
        """Volume servi en centilitres.
        / Volume served in centiliters."""
        return f"{obj.volume_delta_ml / 10:.1f}"


# ──────────────────────────────────────────────────────────────────────
# HistoriqueMaintenanceAdmin — sessions de maintenance
# / HistoriqueMaintenanceAdmin — maintenance sessions
# ──────────────────────────────────────────────────────────────────────


def _export_maintenance_csv(modeladmin, request, queryset):
    """
    Exporte les sessions de maintenance au format CSV.
    / Exports maintenance sessions as CSV.
    """
    resp = HttpResponse(content_type="text/csv; charset=utf-8-sig")
    resp["Content-Disposition"] = 'attachment; filename="historique_maintenance.csv"'
    writer = csv.writer(resp, delimiter=";")
    writer.writerow(
        [
            _("Date"),
            _("Tap"),
            _("Card UID"),
            _("Maintenance card"),
            _("Cleaning product"),
            _("Volume (cl)"),
            _("Duration (s)"),
        ]
    )
    total_vol = 0
    for session in queryset.order_by("started_at"):
        vol_cl = float(session.volume_delta_ml / 10)
        total_vol += vol_cl
        writer.writerow(
            [
                session.started_at.strftime("%Y-%m-%d %H:%M"),
                session.tireuse_bec.nom_tireuse if session.tireuse_bec else "",
                session.uid,
                str(session.carte_maintenance) if session.carte_maintenance else "",
                session.produit_maintenance_snapshot,
                f"{vol_cl:.1f}",
                session.duration_seconds or "",
            ]
        )
    # Ligne de total en bas du CSV / Total row at the bottom
    writer.writerow([])
    writer.writerow([_("TOTAL"), "", "", "", "", f"{total_vol:.1f}", ""])
    return resp


_export_maintenance_csv.short_description = _("Export CSV")


@admin.register(HistoriqueMaintenance, site=staff_admin_site)
class HistoriqueMaintenanceAdmin(ModelAdmin):
    """
    Historique filtre sur les sessions de maintenance (is_maintenance=True).
    / History filtered on maintenance sessions (is_maintenance=True).
    """

    list_display = (
        "started_at",
        "tireuse_bec",
        "uid",
        "carte_maintenance",
        "produit_maintenance_snapshot",
        "volume_servi_cl",
        "duree_s",
    )
    # Filtre en liste déroulante avec recherche (Unfold), envoyé par le bouton « Filtrer ».
    # Une liste de liens devient illisible dès qu'il y a beaucoup de choix.
    # / Searchable dropdown filter (Unfold), sent by the "Filter" button.
    list_filter = (DateRangeFilter, ("tireuse_bec", RelatedDropdownFilter))
    search_fields = ("uid", "produit_maintenance_snapshot")
    date_hierarchy = "started_at"
    actions = [_export_maintenance_csv]

    def get_queryset(self, request):
        # Filtrer uniquement les sessions de maintenance
        # / Filter only maintenance sessions
        return super().get_queryset(request).filter(is_maintenance=True)

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    @admin.display(description=_("Volume (cl)"), ordering="volume_delta_ml")
    def volume_servi_cl(self, obj):
        """Volume servi en centilitres.
        / Volume served in centiliters."""
        return f"{obj.volume_delta_ml / 10:.1f}"

    @admin.display(description=_("Duration (s)"), ordering="ended_at")
    def duree_s(self, obj):
        """Duree de la session en secondes.
        / Session duration in seconds."""
        duree = obj.duration_seconds
        return int(duree) if duree is not None else "—"


# ──────────────────────────────────────────────────────────────────────
# SessionCalibrationAdmin — sessions de calibration du debitmetre
# / SessionCalibrationAdmin — flow meter calibration sessions
# ──────────────────────────────────────────────────────────────────────


@admin.register(SessionCalibration, site=staff_admin_site)
class SessionCalibrationAdmin(ModelAdmin):
    """
    Historique filtre sur les sessions de calibration (is_calibration=True).
    Affiche le volume mesure par Django vs le volume reel verse dans un verre gradue,
    et calcule l'ecart en pourcentage.
    / History filtered on calibration sessions (is_calibration=True).
    Shows the volume measured by Django vs the actual volume poured in a graduated glass,
    and calculates the percentage difference.
    """

    list_display = (
        "started_at",
        "tireuse_bec",
        "uid",
        "volume_servi_cl",
        "volume_reel_cl",
        "ecart_pct",
        "duree_s",
    )
    # Filtre en liste déroulante avec recherche (Unfold), envoyé par le bouton « Filtrer ».
    # Une liste de liens devient illisible dès qu'il y a beaucoup de choix.
    # / Searchable dropdown filter (Unfold), sent by the "Filter" button.
    list_filter = (DateRangeFilter, ("tireuse_bec", RelatedDropdownFilter))
    search_fields = ("uid",)
    date_hierarchy = "started_at"

    def get_queryset(self, request):
        # Filtrer uniquement les sessions de calibration
        # / Filter only calibration sessions
        return super().get_queryset(request).filter(is_calibration=True)

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    @admin.display(description=_("Django (cl)"), ordering="volume_delta_ml")
    def volume_servi_cl(self, obj):
        """Volume mesure par le debitmetre en centilitres.
        / Volume measured by the flow meter in centiliters."""
        return f"{obj.volume_delta_ml / 10:.1f}"

    @admin.display(description=_("Glass (cl)"), ordering="volume_reel_ml")
    def volume_reel_cl(self, obj):
        """Volume reel verse dans un verre gradue en centilitres.
        / Actual volume poured in a graduated glass in centiliters."""
        if obj.volume_reel_ml:
            return f"{obj.volume_reel_ml / 10:.1f}"
        return "—"

    @admin.display(description=_("Deviation"))
    def ecart_pct(self, obj):
        """Ecart entre le volume Django et le volume reel en pourcentage.
        / Deviation between Django volume and actual volume as a percentage."""
        if obj.volume_reel_ml and obj.volume_delta_ml:
            ecart = (
                (float(obj.volume_delta_ml) - float(obj.volume_reel_ml))
                / float(obj.volume_reel_ml)
                * 100
            )
            return f"{ecart:+.1f}%"
        return "—"

    @admin.display(description=_("Duration (s)"), ordering="ended_at")
    def duree_s(self, obj):
        """Duree de la session en secondes.
        / Session duration in seconds."""
        duree = obj.duration_seconds
        return int(duree) if duree is not None else "—"


# ──────────────────────────────────────────────────────────────────────
# ConfigurationAdmin — singleton de configuration
# / ConfigurationAdmin — configuration singleton
# ──────────────────────────────────────────────────────────────────────


@admin.register(ConfigurationTireuse, site=staff_admin_site)
class ConfigurationTireuseAdmin(SingletonAdmin):
    """
    Admin singleton : un seul objet possible (django-solo).
    SingletonModelAdmin affiche le formulaire directement à l'URL de liste,
    comme ConfigurationAdmin (Administration/admin_tenant.py). Avant, la liste
    redirigeait (302) vers le formulaire : la barre d'onglets du module ne
    trouvait pas la page (test_admin_configuration_onglets.py).
    / Singleton admin. SingletonModelAdmin renders the form at the list URL,
    like ConfigurationAdmin. The former 302 redirect broke the tab bar.
    """

    # Mis à None : sinon SingletonModelAdmin impose son template Django
    # et le template Unfold n'est pas utilisé (même réglage que ConfigurationAdmin).
    # / Set to None so the Unfold template is used (same as ConfigurationAdmin).
    change_form_template = None

    def has_add_permission(self, request, obj=None):
        # Bloquer l'ajout si l'objet existe deja
        # / Block addition if object already exists
        return not ConfigurationTireuse.objects.exists()

    def has_delete_permission(self, request, obj=None):
        # Le singleton ne doit pas etre supprime
        # / The singleton must not be deleted
        return False

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)
