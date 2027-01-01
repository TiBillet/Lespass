"""
Admin du module tireuse connectee (controlvanne).
/ Admin for the connected tap module (controlvanne).

LOCALISATION : controlvanne/admin.py

Admins enregistres sur staff_admin_site :
- TireuseBecAdmin
- RfidSessionAdmin
- HistoriqueTireuseAdmin
- HistoriqueCarteAdmin
"""

import csv
import datetime

from django import forms
from django.contrib import admin, messages
from django.contrib.admin import SimpleListFilter
from django.http import HttpResponse
from django.urls import reverse
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _
# ModelAdmin vient de Administration/admin/base.py : c'est le ModelAdmin
# d'Unfold plus le placeholder de recherche tire de search_fields.
# / Project ModelAdmin: Unfold's, plus the search placeholder.
from Administration.admin.base import ModelAdmin
from unfold.contrib.filters.admin import RelatedDropdownFilter
from unfold.decorators import display

from Administration.admin.site import staff_admin_site
from ApiBillet.permissions import TenantAdminPermissionWithRequest
from .models import (
    HistoriqueCarte,
    HistoriqueTireuse,
    RfidSession,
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
    list_editable sur fut_actif et etat pour modifier rapidement depuis la liste.
    Au-dessus de la liste, un bouton ouvre /controlvanne/kiosk/ : état, rinçage,
    maintenance et étalonnage de toutes les tireuses, sur une seule page.
    Le change_form_before_template affiche un lien vers la vue kiosk de la tireuse.
    / Main admin for physical taps. list_editable on fut_actif and etat. A button
    above the list opens /controlvanne/kiosk/ (state and calibration).
    """

    # Refuse a la creation un nom deja pris par un point de vente ou un terminal.
    # / Rejects on creation a name already used by a POS or a terminal.
    form = TireuseBecForm
    compressed_fields = True
    warn_unsaved_form = True

    # Template avant le formulaire : lien vers la vue kiosk de cette tireuse
    # / Template before the form: link to this tap's kiosk view
    change_form_before_template = "admin/controlvanne/tireusebec_before.html"

    # Template avant la liste : bouton vers la page de gestion des tireuses
    # / Template before the list: button to the taps management page
    list_before_template = "admin/controlvanne/tireusebec_list_before.html"

    # Le code PIN n'est PAS dans la liste : il n'a d'interet qu'au moment ou l'on installe
    # le Raspberry Pi de CETTE tireuse. On le lit donc en ouvrant la tireuse.
    # / The PIN is NOT in the list view: it only matters when installing THIS tap's Pi.
    # Le prix au litre n'est plus dans la liste : il se règle sur le fût
    # (Admin → Articles pour tireuses connectées → tarif « Prix au litre »).
    # / Price per liter is no longer in the list: it is set on the keg.
    list_display = (
        "nom_tireuse",
        "fut_actif",
        "etat_du_raspberry_pi",
        "volume_restant_cl",
        "etat",
        "bouton_kiosk",
    )
    list_editable = ("fut_actif", "etat")
    list_filter = ("etat",)
    fields = (
        "nom_tireuse",
        "fut_actif",
        "etat",
        "reservoir_illimite",
        "notes",
        # Débitmètre de cette tireuse : modèle du capteur et facteur.
        # Le facteur s'affine par l'étalonnage de /controlvanne/kiosk/.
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
        "mode",
        "authorized",
        "started_at",
        "ended_at",
        "volume_servi_cl",
    )
    # Filtre en liste déroulante avec recherche (Unfold), envoyé par le bouton « Filtrer ».
    # Une liste de liens devient illisible dès qu'il y a beaucoup de choix.
    # / Searchable dropdown filter (Unfold), sent by the "Filter" button.
    list_filter = ("mode", "authorized", ("tireuse_bec", RelatedDropdownFilter))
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
    Historique des tirages : toutes les sessions, avec leur mode (client,
    offert, rinçage, étalonnage). C'est la seule trace des rinçages : ils ne
    font ni vente ni stock. Filtre plage de dates et export CSV.
    / Pour history: all sessions with their mode. The only trace of rinses.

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
        "mode",
        "authorized",
        "volume_servi_cl",
    )
    # Filtre en liste déroulante avec recherche (Unfold), envoyé par le bouton « Filtrer ».
    # Une liste de liens devient illisible dès qu'il y a beaucoup de choix.
    # / Searchable dropdown filter (Unfold), sent by the "Filter" button.
    list_filter = (
        DateRangeFilter,
        ("tireuse_bec", RelatedDropdownFilter),
        "mode",
        "authorized",
    )
    search_fields = ("uid", "label_snapshot", "liquid_label_snapshot")
    date_hierarchy = "started_at"
    actions = [_export_tireuse_csv]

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
