"""
Admin Unfold pour la gestion de stock (inventaire).
/ Unfold admin for stock management (inventory).

LOCALISATION : Administration/admin/inventaire.py

Les mouvements de stock peuvent être créés depuis l'admin (réception,
ajustement, perte, offert). Les types VENTE et DÉBIT MÈTRE sont exclus
car ils sont créés automatiquement (POS et capteur Pi).
La sauvegarde passe par StockService pour garantir l'update atomique
du stock et la cohérence du champ quantite_avant.
"""

import logging

from django.contrib import admin
from django.http import HttpRequest
from django.urls import path
from django.utils.translation import gettext_lazy as _
# ModelAdmin vient de Administration/admin/base.py : c'est le ModelAdmin
# d'Unfold plus le placeholder de recherche tire de search_fields.
# / Project ModelAdmin: Unfold's, plus the search placeholder.
from Administration.admin.base import ModelAdmin
from unfold.decorators import display

from Administration.admin.site import staff_admin_site
from ApiBillet.permissions import TenantAdminPermissionWithRequest
from inventaire.models import Stock, MouvementStock, TypeMouvement

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Helpers au niveau du module (Unfold wrappe les méthodes de classe)
# Module-level helpers (Unfold wraps class methods)
# ---------------------------------------------------------------------------


def _formater_quantite_lisible(quantite, unite):
    """
    Convertit une quantité en unité de base vers un affichage lisible.
    / Converts a base-unit quantity to human-readable display.

    CL : >= 100 → litres (ex: "1.5 L"), sinon centilitres (ex: "50 cl")
    GR : >= 1000 → kilogrammes (ex: "1.5 kg"), sinon grammes (ex: "800 g")
    UN : entier brut (ex: "3")
    """
    if unite == "CL":
        if abs(quantite) >= 100:
            return f"{quantite / 100:.1f} L"
        return f"{quantite} cl"
    if unite == "GR":
        if abs(quantite) >= 1000:
            return f"{quantite / 1000:.1f} kg"
        return f"{quantite} g"
    # UN ou autre
    return str(quantite)


# Couleurs de badge Unfold par type de mouvement.
# Les clés sont les codes courts (VE, RE...) retournés comme premier élément du tuple.
# Unfold @display(label=) attend un tuple (clé, texte_affiché).
# / Unfold badge colors per movement type.
# Keys are short codes returned as first element of the tuple.
LABELS_TYPE_MOUVEMENT = {
    TypeMouvement.VE: "danger",
    TypeMouvement.RE: "success",
    TypeMouvement.AJ: "warning",
    TypeMouvement.OF: "info",
    TypeMouvement.PE: "danger",
    TypeMouvement.DM: "primary",
}


# ---------------------------------------------------------------------------
# Admin Stock — liste et modification du seuil d'alerte / vente hors stock /
# affichage sur la tuile.
# Article, quantité et unité sont en lecture seule (modifiés par les mouvements).
# Aussi utilisé pour l'autocomplete dans MouvementStockAdmin.
# / Stock admin — list and edit alert threshold / out-of-stock sales flag.
# Article, quantity and unit are read-only (modified by movements).
# Also used for autocomplete in MouvementStockAdmin.
# ---------------------------------------------------------------------------


@display(description=_("Article"), ordering="product__name")
def display_stock_article(obj):
    return obj.product.name


@display(description=_("Quantité"))
def display_stock_quantite(obj):
    return _formater_quantite_lisible(obj.quantite, obj.unite)


@display(description=_("Type de stock"))
def display_stock_unite(obj):
    return obj.get_unite_display()


@admin.register(Stock, site=staff_admin_site)
class StockAdmin(ModelAdmin):
    """
    Admin des stocks produits.
    L'article, la quantité et l'unité sont en lecture seule.
    Le seuil d'alerte, la vente hors stock et l'affichage sur la tuile
    sont modifiables.
    / Product stock admin.
    Article, quantity and unit are read-only.
    Alert threshold, out-of-stock flag and tile display are editable.

    LOCALISATION : Administration/admin/inventaire.py
    """

    compressed_fields = True
    warn_unsaved_form = True
    list_before_template = "admin/inventaire/stock_list_before.html"

    search_fields = ["product__name"]
    autocomplete_fields = ["product"]

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "product":
            from BaseBillet.models import Product

            # Uniquement les articles de vente (VT) — pas les recharges,
            # adhésions, consignes, etc. qui n'ont pas de stock physique.
            # / Only sale articles (VT) — not top-ups, memberships,
            # deposits, etc. which have no physical stock.
            kwargs["queryset"] = Product.objects.filter(methode_caisse=Product.VENTE)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def get_form(self, request, obj=None, **kwargs):
        # Retirer tous les liens vers le produit (ajouter, modifier, afficher)
        # du widget autocomplete. Sans lien, Unfold n'affiche plus le menu « ⋮ ».
        # autocomplete_fields recrée le widget après formfield_for_foreignkey,
        # donc ces drapeaux doivent être mis ici, sur la form finale.
        # / Remove every product link (add, change, view) from the autocomplete
        # widget, so Unfold no longer shows the "⋮" menu.
        form = super().get_form(request, obj, **kwargs)
        if "product" in form.base_fields:
            form.base_fields["product"].widget.can_add_related = False
            form.base_fields["product"].widget.can_change_related = False
            form.base_fields["product"].widget.can_view_related = False
        return form

    list_display = [
        display_stock_article,
        display_stock_quantite,
        display_stock_unite,
        "seuil_alerte",
        "autoriser_vente_hors_stock",
        "afficher_en_caisse",
        "actif",
    ]
    # « Suivi actif » est en lecture seule : on le bascule dans le panneau
    # d'opérations (la reprise demande la quantité comptée).
    # / "Tracking on" is read-only here: toggled from the operations panel.
    list_filter = ["actif"]
    list_editable = [
        "seuil_alerte",
        "autoriser_vente_hors_stock",
        "afficher_en_caisse",
    ]
    list_display_links = [display_stock_article]

    fields = [
        "product",
        "quantite",
        "unite",
        "seuil_alerte",
        "autoriser_vente_hors_stock",
        "afficher_en_caisse",
    ]

    def lien_vers_pos_product(self, obj):
        """
        Affiche le nom du produit comme lien vers la section Stock de sa fiche.
        Un fût ouvre la fiche fût, les autres la fiche produit de caisse.
        / Displays product name as a link to its page's Stock section.
        """
        if not obj or not obj.product:
            return "-"
        from django.urls import reverse
        from django.utils.html import format_html

        from Administration.admin.stock_fiche_produit import ANCRE_SECTION_STOCK
        from BaseBillet.models import Product

        if obj.product.categorie_article == Product.FUT:
            nom_url_fiche = "staff_admin:BaseBillet_futproduct_change"
        else:
            nom_url_fiche = "staff_admin:BaseBillet_posproduct_change"
        url = reverse(nom_url_fiche, args=[obj.product.pk])
        return format_html(
            '<a href="{}#{}">{}</a>', url, ANCRE_SECTION_STOCK, obj.product.name
        )

    lien_vers_pos_product.short_description = _("Article")

    def get_fields(self, request, obj=None):
        # En mode change : remplacer "product" par le lien cliquable vers POSProduct
        # En mode add : garder "product" (autocomplete)
        # / In change mode: replace "product" with clickable link to POSProduct
        # In add mode: keep "product" (autocomplete)
        if obj is not None:
            return [
                "lien_vers_pos_product",
                "quantite",
                "unite",
                "seuil_alerte",
                "autoriser_vente_hors_stock",
                "afficher_en_caisse",
            ]
        return [
            "product",
            "quantite",
            "unite",
            "seuil_alerte",
            "autoriser_vente_hors_stock",
            "afficher_en_caisse",
        ]

    def get_readonly_fields(self, request, obj=None):
        # En mode change : article (lien) et quantité sont en lecture seule.
        # L'unité reste éditable (correction d'une erreur de saisie initiale).
        # En mode add : tout est éditable.
        # / In change mode: article (link) and quantity are read-only.
        # Unit remains editable (to correct an initial input error).
        # In add mode: everything is editable.
        if obj is not None:
            return ["lien_vers_pos_product", "quantite"]
        return []

    change_form_after_template = "admin/inventaire/stock_actions.html"
    add_form_template = "admin/inventaire/stock_add_help.html"

    def save_model(self, request, obj, form, change):
        """
        À la création d'un stock, crée automatiquement un mouvement de type
        réception pour tracer l'entrée initiale dans le journal.
        / On stock creation, automatically creates a reception movement
        to trace the initial entry in the movement log.

        Dans les deux cas, les caisses ouvertes sont prévenues par WebSocket
        (badge stock de la tuile) :
        - création : via StockService.creer_mouvement ;
        - modification (vente hors stock, seuil, unité, affichage) : directement ici.
        / In both cases open POS terminals are notified by WebSocket.
        """
        from django.db import transaction

        from inventaire.services import StockService
        from wsocket.broadcast import broadcast_etat_stock

        # --- Création : même logique que la section Stock de la fiche produit ---
        # StockService.creer_stock_initial crée le stock à 0,
        # puis un mouvement "Stock initial" apporte la quantité saisie.
        # / Creation: same logic as the product page Stock section.
        if not change:
            stock_cree = StockService.creer_stock_initial(
                product=obj.product,
                unite=obj.unite,
                quantite_initiale=obj.quantite,
                seuil_alerte=obj.seuil_alerte,
                autoriser_vente_hors_stock=obj.autoriser_vente_hors_stock,
                utilisateur=request.user,
                afficher_en_caisse=obj.afficher_en_caisse,
            )
            # L'admin redirige avec obj.pk : on reprend celui du stock créé
            # / The admin redirects using obj.pk: reuse the created stock's
            obj.pk = stock_cree.pk
            obj.quantite = stock_cree.quantite
            obj._state.adding = False
            return

        # --- Modification : pas de mouvement, mais l'état peut changer ---
        # Ex : "vente hors stock" autorisée → la tuile épuisée redevient cliquable.
        # / Change: no movement, but the blocking state may change.
        super().save_model(request, obj, form, change)
        transaction.on_commit(lambda: broadcast_etat_stock(obj))

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        """
        Injecte le contexte pour le template after (actions stock).
        / Injects context for the after template (stock actions).
        """
        extra_context = extra_context or {}
        if object_id:
            from django.shortcuts import get_object_or_404

            stock = get_object_or_404(Stock, pk=object_id)
            derniers_mouvements = (
                MouvementStock.objects.filter(stock=stock)
                .exclude(type_mouvement__in=TYPES_AUTOMATIQUES)
                .select_related("cree_par")
                .order_by("-cree_le")[:5]
            )
            extra_context["stock"] = stock
            extra_context["product_name"] = stock.product.name
            # Choix g/kg ou cl/L du champ quantité (aucun pour un stock à l'unité)
            # / g/kg or cl/L choice of the quantity field
            from laboutik.serializers import UNITES_DE_SAISIE_PAR_UNITE_DE_STOCK

            extra_context["choix_unites_saisie"] = list(
                UNITES_DE_SAISIE_PAR_UNITE_DE_STOCK.get(stock.unite, {})
            )
            extra_context["derniers_mouvements"] = derniers_mouvements
            from django.urls import reverse

            extra_context["stock_action_url"] = reverse(
                "staff_admin:inventaire_stock_action", args=[object_id]
            )
        return super().changeform_view(request, object_id, form_url, extra_context)

    def get_urls(self):
        """
        Ajoute les URLs du panneau d'opérations (HTMX partial) :
        actions manuelles, désactiver le suivi, reprendre le suivi.
        / Adds the operations panel URLs: manual actions, deactivate, resume.
        """
        from inventaire.views import (
            stock_action_view,
            stock_desactiver_suivi_view,
            stock_reprendre_suivi_view,
        )

        custom_urls = [
            path(
                "<uuid:stock_uuid>/action/",
                self.admin_site.admin_view(stock_action_view),
                name="inventaire_stock_action",
            ),
            path(
                "<uuid:stock_uuid>/desactiver-suivi/",
                self.admin_site.admin_view(stock_desactiver_suivi_view),
                name="inventaire_stock_desactiver_suivi",
            ),
            path(
                "<uuid:stock_uuid>/reprendre-suivi/",
                self.admin_site.admin_view(stock_reprendre_suivi_view),
                name="inventaire_stock_reprendre_suivi",
            ),
        ]
        return custom_urls + super().get_urls()

    def has_module_permission(self, request):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_add_permission(self, request):
        return TenantAdminPermissionWithRequest(request)

    def has_delete_permission(self, request, obj=None):
        return False


# ---------------------------------------------------------------------------
# Admin des mouvements de stock
# / Stock movements admin
# ---------------------------------------------------------------------------

# Fonctions d'affichage au niveau du module / Module-level display functions


@display(description=_("Date"), ordering="cree_le")
def display_cree_le(obj):
    return obj.cree_le


@display(description=_("Produit / Product"), ordering="stock__product__name")
def display_produit(obj):
    return obj.stock.product.name


@display(
    description=_("Type"),
    ordering="type_mouvement",
    label=LABELS_TYPE_MOUVEMENT,
)
def display_type_mouvement(obj):
    # Tuple (clé, texte) : la clé matche le dict LABELS_TYPE_MOUVEMENT,
    # le texte est le label complet affiché dans le badge.
    # / Tuple (key, text): key matches LABELS_TYPE_MOUVEMENT dict,
    # text is the full label displayed in the badge.
    return obj.type_mouvement, obj.get_type_mouvement_display()


@display(description=_("Quantité / Quantity"))
def display_quantite(obj):
    signe = "+" if obj.quantite >= 0 else ""
    return f"{signe}{_formater_quantite_lisible(obj.quantite, obj.stock.unite)}"


@display(description=_("Stock après / Stock after"))
def display_stock_apres(obj):
    stock_apres = obj.quantite_avant + obj.quantite
    return _formater_quantite_lisible(stock_apres, obj.stock.unite)


@display(description=_("Motif / Reason"))
def display_motif(obj):
    return obj.motif or "—"


@display(description=_("Auteur / Author"))
def display_auteur(obj):
    if obj.cree_par:
        return str(obj.cree_par)
    return _("Système / System")


# ---------------------------------------------------------------------------
# Filtre par type de mouvement avec défaut sur les types manuels
# Par défaut, on masque les types automatiques (VE, DM) pour ne montrer
# que les mouvements saisis manuellement.
# / Movement type filter with manual types as default.
# By default, auto types (VE, DM) are hidden.
# ---------------------------------------------------------------------------

# Types automatiques à masquer par défaut dans la liste
# / Auto types to hide by default in the list
TYPES_AUTOMATIQUES = [TypeMouvement.VE, TypeMouvement.DM]


class TypeMouvementFilter(admin.SimpleListFilter):
    title = _("Type de mouvement")
    parameter_name = "type_mvt"

    def lookups(self, request, model_admin):
        return [
            ("manuels", _("Manuels uniquement")),
            ("all", _("Tout afficher")),
            (TypeMouvement.RE, TypeMouvement.RE.label),
            (TypeMouvement.AJ, TypeMouvement.AJ.label),
            (TypeMouvement.OF, TypeMouvement.OF.label),
            (TypeMouvement.PE, TypeMouvement.PE.label),
            (TypeMouvement.DM, TypeMouvement.DM.label),
            (TypeMouvement.VE, TypeMouvement.VE.label),
        ]

    def queryset(self, request, queryset):
        value = self.value()

        # Par défaut : masquer les types automatiques (vente, débit mètre)
        # / Default: hide auto types (sale, meter debit)
        if value is None or value == "manuels":
            return queryset.exclude(type_mouvement__in=TYPES_AUTOMATIQUES)

        # Tout afficher
        # / Show everything
        if value == "all":
            return queryset

        # Filtre sur un type spécifique
        # / Filter on a specific type
        return queryset.filter(type_mouvement=value)


@admin.register(MouvementStock, site=staff_admin_site)
class MouvementStockAdmin(ModelAdmin):
    """
    Admin des mouvements de stock — lecture seule.
    L'ajout se fait via le formulaire HTMX sur la fiche Stock.
    / Stock movements admin — read-only.
    Adding is done via the HTMX form on the Stock detail page.

    LOCALISATION : Administration/admin/inventaire.py
    """

    compressed_fields = True
    warn_unsaved_form = True
    list_before_template = "admin/inventaire/mouvements_list_before.html"

    list_display = [
        display_cree_le,
        display_produit,
        display_type_mouvement,
        display_quantite,
        display_stock_apres,
        display_motif,
        display_auteur,
    ]

    list_filter = [TypeMouvementFilter, "cree_le"]
    search_fields = ["stock__product__name", "motif"]
    ordering = ["-cree_le"]

    fieldsets = (
        (
            None,
            {
                "fields": (
                    "stock",
                    "type_mouvement",
                    "quantite",
                    "quantite_avant",
                    "motif",
                    "ligne_article",
                    "cloture",
                    "cree_par",
                    "cree_le",
                ),
            },
        ),
    )

    readonly_fields = [
        "stock",
        "type_mouvement",
        "quantite",
        "quantite_avant",
        "motif",
        "ligne_article",
        "cloture",
        "cree_par",
        "cree_le",
    ]

    def has_add_permission(self, request: HttpRequest) -> bool:
        # L'ajout se fait via le formulaire HTMX sur la fiche Stock
        # / Adding is done via the HTMX form on the Stock detail page
        return False

    def has_change_permission(self, request: HttpRequest, obj=None) -> bool:
        return False

    def has_delete_permission(self, request: HttpRequest, obj=None) -> bool:
        return False

    def has_view_permission(self, request: HttpRequest, obj=None) -> bool:
        return TenantAdminPermissionWithRequest(request)
