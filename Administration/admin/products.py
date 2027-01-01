import json
import logging
import re
from decimal import Decimal, InvalidOperation

from django import forms
from django.conf import settings
from django.contrib import admin, messages
from django.db import models
from django.forms import ModelForm
from django.http import HttpRequest, HttpResponse, HttpResponseForbidden
from django.shortcuts import redirect, get_object_or_404, render
from django.urls import path
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST
from django.template.loader import render_to_string
from django.utils.safestring import mark_safe
from django.utils.translation import gettext_lazy as _
# ModelAdmin vient de Administration/admin/base.py : c'est le ModelAdmin
# d'Unfold plus le placeholder de recherche tire de search_fields.
# / Project ModelAdmin: Unfold's, plus the search placeholder.
from Administration.admin.base import ModelAdmin
from Administration.admin.filtres import ArchiveFilter
from unfold.admin import StackedInline, TabularInline
from unfold.components import register_component, BaseComponent
from unfold.contrib.filters.admin import ChoicesDropdownFilter, RelatedDropdownFilter
from unfold.contrib.forms.widgets import WysiwygWidget
from unfold.decorators import action, display
from unfold.forms import PaginationInlineFormSet
from unfold.widgets import (
    UnfoldAdminSelectWidget,
    UnfoldAdminTextInputWidget,
    UnfoldAdminColorInputWidget,
)

from Administration.admin.help_messages_dictionnary import HELP_MESSAGES_DICT
# L'onglet « Badges » des fiches (app openbadge).
# / The "Badges" tab of the change pages (openbadge app).
from Administration.admin.openbadge import BadgesDuProduitInline, inlines_avec_l_onglet_badges
from Administration.admin.mixins import HelpDisplayMixin
from Administration.admin.site import staff_admin_site, sanitize_textfields
from inventaire.models import UniteStock
from Administration.admin.stock_fiche_produit import (
    CLE_REGLES_FORMULAIRE_PRINCIPAL,
    REGLES_CONDITIONNELLES_SECTION_STOCK,
    ChampsStockFicheProduitMixin,
    EtatStockFilter,
    display_stock_fut,
    display_stock_produit_caisse,
    enregistrer_section_stock,
    fieldset_section_stock,
    panneau_operations_stock,
    stock_du_produit_ou_none,
)
from ApiBillet.permissions import TenantAdminPermissionWithRequest
from BaseBillet.models import (
    Configuration,
    Product,
    TicketProduct,
    PassProduct,
    MembershipProduct,
    POSProduct,
    FutProduct,
    CategorieProduct,
    Price,
    ProductFormField,
    Tva,
    ResourceProduct,
    EvenementDuPass,
    Event,
)
from controlvanne.models import CaracteristiqueDuFut

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Palettes de couleurs prédéfinies pour les boutons POS
# Pre-defined color palettes for POS product buttons
# Format : (clé, libellé, couleur_texte_hex, couleur_fond_hex)
# Format : (key, label, text_color_hex, background_color_hex)
# ---------------------------------------------------------------------------

PALETTE_POS = [
    # Classiques N&B / Classic B&W
    ("blanc_classique", _("Blanc classique"), "#000000", "#FFFFFF"),
    ("nuit", _("Nuit"), "#FFFFFF", "#1F2937"),
    # Material — fonds satures, texte blanc (contraste > 4.5:1)
    # / Material — saturated backgrounds, white text (contrast > 4.5:1)
    ("marine", _("Marine"), "#FFFFFF", "#1E40AF"),
    ("emeraude", _("Emeraude"), "#FFFFFF", "#059669"),
    ("violet", _("Violet"), "#FFFFFF", "#7C3AED"),
    ("corail", _("Corail"), "#FFFFFF", "#EF4444"),
    ("ambre", _("Ambre"), "#FFFFFF", "#B45309"),
    ("ardoise", _("Ardoise"), "#FFFFFF", "#475569"),
    # Nouvelles — fonds satures, fort contraste
    # / New — saturated backgrounds, high contrast
    ("foret", _("Foret"), "#FFFFFF", "#166534"),  # Vert profond / Deep green
    ("bordeaux", _("Bordeaux"), "#FFFFFF", "#881337"),  # Rouge vin / Wine red
    ("indigo", _("Indigo"), "#FFFFFF", "#3730A3"),  # Bleu-violet / Blue-violet
    ("ocean", _("Ocean"), "#FFFFFF", "#0E7490"),  # Cyan fonce / Dark cyan
    ("brique", _("Brique"), "#FFFFFF", "#9A3412"),  # Orange brique / Brick orange
    ("prune", _("Prune"), "#FFFFFF", "#6B21A8"),  # Violet fonce / Dark purple
    ("charbon", _("Charbon"), "#F59E0B", "#18181B"),  # Ambre sur noir / Amber on black
    (
        "neon",
        _("Neon"),
        "#10B981",
        "#0F172A",
    ),  # Vert neon sur nuit / Neon green on dark
    # Pastels — fonds doux, texte sombre contraste (contraste > 7:1)
    # / Pastels — soft backgrounds, contrasted dark text (contrast > 7:1)
    ("lavande", _("Lavande"), "#312E81", "#EDE9FE"),
    ("menthe", _("Menthe"), "#064E3B", "#D1FAE5"),
    ("peche", _("Peche"), "#78350F", "#FEF3C7"),
    ("rose", _("Rose"), "#881337", "#FFE4E6"),
    # Nouveaux pastels / New pastels
    ("ciel", _("Ciel"), "#1E3A5F", "#DBEAFE"),  # Bleu ciel / Sky blue
    ("sable", _("Sable"), "#451A03", "#FEF9C3"),  # Jaune sable / Sand yellow
]

# Dictionnaire pour lookup rapide clé → (couleur_texte, couleur_fond)
# Quick lookup dict: key → (text_color, bg_color)
PALETTE_POS_MAP = {
    key: (text_hex, bg_hex) for key, _label, text_hex, bg_hex in PALETTE_POS
}


def _valider_couleur_hexadecimale(valeur):
    """
    Nettoie et valide une couleur saisie dans l'admin.
    La couleur est écrite dans du CSS (caisse, kiosk) : on n'accepte
    qu'un code hexadécimal #rrggbb, en minuscules. Vide est autorisé.
    / Cleans and validates an admin color: only #rrggbb (lowercase) or empty,
    because the value is written into CSS.
    LOCALISATION : Administration/admin/products.py
    """
    couleur = (valeur or "").strip().lower()
    if not couleur:
        return couleur
    if not re.fullmatch(r"#[0-9a-f]{6}", couleur):
        raise forms.ValidationError(
            _("Couleur invalide : utilisez le format #rrggbb.")
        )
    return couleur


# ---------------------------------------------------------------------------
# Palette pastel des boutons de caisse (articles et catégories)
# / Pastel palette for POS buttons (items and categories)
# ---------------------------------------------------------------------------

# Couleurs de fond proposées pour les boutons de la caisse.
# 11 teintes, 3 niveaux chacune : clair (100), moyen (200), soutenu (300).
# Design tokens : --color-{teinte}-{100|200|300}.
# On n'utilise QUE ces couleurs. On n'invente pas de nuance intermédiaire.
# Toutes ces couleurs sont claires : le texte posé dessus est foncé (#1a1a1a),
# jamais blanc. Le formulaire écrit lui-même cette couleur de texte.
# Les codes sont en minuscules : le widget compare la couleur en minuscules.
# / Pastel POS background colors: 11 hues x 3 levels. Use only these.
# All are light: text on them is dark (#1a1a1a), never white.
PALETTE_PASTEL_CAISSE = [
    (_("Bleu"), [
        ("#a1d9fe", _("Bleu clair")),
        ("#6bc4fe", _("Bleu")),
        ("#3dabf3", _("Bleu soutenu")),
    ]),
    (_("Cyan"), [
        ("#b7f7ff", _("Cyan clair")),
        ("#8df2ff", _("Cyan")),
        ("#42e9ff", _("Cyan soutenu")),
    ]),
    (_("Violet"), [
        ("#d2bcff", _("Violet clair")),
        ("#b996fe", _("Violet")),
        ("#b18aff", _("Violet soutenu")),
    ]),
    (_("Menthe"), [
        ("#b5ffd7", _("Menthe claire")),
        ("#8effc2", _("Menthe")),
        ("#63ffab", _("Menthe soutenue")),
    ]),
    (_("Rose"), [
        ("#f9aece", _("Rose clair")),
        ("#ff88bb", _("Rose")),
        ("#ff589f", _("Rose soutenu")),
    ]),
    (_("Jaune"), [
        ("#fff7b8", _("Jaune clair")),
        ("#feef78", _("Jaune")),
        ("#ffe833", _("Jaune soutenu")),
    ]),
    (_("Ambre"), [
        ("#fbd99c", _("Ambre clair")),
        ("#fbc86f", _("Ambre")),
        ("#feb940", _("Ambre soutenu")),
    ]),
    (_("Orange"), [
        ("#ffcaa9", _("Orange clair")),
        ("#ffb181", _("Orange")),
        ("#ff9655", _("Orange soutenu")),
    ]),
    (_("Corail"), [
        ("#feb1b2", _("Corail clair")),
        ("#fe8c8e", _("Corail")),
        ("#fd686b", _("Corail soutenu")),
    ]),
    (_("Citron vert"), [
        ("#c4fbb0", _("Citron vert clair")),
        ("#a9fe8a", _("Citron vert")),
        ("#8fff67", _("Citron vert soutenu")),
    ]),
    (_("Indigo"), [
        ("#adadf9", _("Indigo clair")),
        ("#9292fb", _("Indigo")),
        ("#7676ff", _("Indigo soutenu")),
    ]),
]

# Couleur du texte posé sur une couleur de la palette pastel.
# / Text color on a pastel palette color.
COULEUR_TEXTE_SUR_PASTEL = "#1a1a1a"


def codes_de_la_palette_pastel_caisse():
    """
    Liste à plat des 33 codes de la palette pastel, dans l'ordre.
    / Flat list of the 33 pastel palette codes, in order.
    LOCALISATION : Administration/admin/products.py
    """
    codes_des_couleurs = []
    for _nom_teinte, couleurs_de_la_teinte in PALETTE_PASTEL_CAISSE:
        for code_couleur, _nom_couleur in couleurs_de_la_teinte:
            codes_des_couleurs.append(code_couleur)
    return codes_des_couleurs


def couleur_de_texte_pour_un_fond_pastel(couleur_de_fond, couleur_de_texte_actuelle):
    """
    Choisit la couleur de texte d'un bouton de caisse selon son fond.
    - Fond de la palette pastel : texte foncé (#1a1a1a).
    - Pas de fond : pas de texte non plus (la caisse prend la valeur par défaut).
    - Ancien fond hors palette, conservé : le texte ne change pas.
    / Picks the POS button text color from its background: dark on pastel,
    None when no background, unchanged for a kept out-of-palette background.
    LOCALISATION : Administration/admin/products.py
    """
    if not couleur_de_fond:
        return None
    if couleur_de_fond in codes_de_la_palette_pastel_caisse():
        return COULEUR_TEXTE_SUR_PASTEL
    return couleur_de_texte_actuelle


class CouleurFondPastelWidget(forms.Widget):
    """Choix de la couleur de fond d'un bouton de caisse, en pastilles.
    Une colonne par teinte, côte à côte (de haut en bas : clair, moyen, soutenu).
    Chaque pastille est un bouton radio : pas de JS, et la pastille choisie
    est mise en évidence en CSS (:checked). Pas de sélecteur libre.
    Si l'objet a déjà une couleur hors de la palette, elle est gardée et
    proposée en premier (« Couleur actuelle »), pour ne rien perdre.
    / POS button background as radio swatches, one column per hue. No JS.
    A current color outside the palette is kept and offered first.
    LOCALISATION : Administration/admin/products.py
    Template : Administration/templates/admin/product/widget_couleur_fond_pastel.html

    :param libelle_aucune: texte de la pastille « Aucune » (ce qui s'affiche sans couleur)
    """

    template_name = "admin/product/widget_couleur_fond_pastel.html"

    def __init__(self, *args, libelle_aucune="", **kwargs):
        super().__init__(*args, **kwargs)
        self.libelle_aucune = libelle_aucune

    def get_context(self, name, value, attrs):
        context = super().get_context(name, value, attrs)

        # Couleur actuelle, en minuscules pour la comparer à la palette
        # / Current color, lowercased to compare with the palette
        couleur_actuelle = (value or "").strip().lower()

        couleur_actuelle_hors_liste = ""
        if couleur_actuelle and couleur_actuelle not in codes_de_la_palette_pastel_caisse():
            couleur_actuelle_hors_liste = couleur_actuelle

        context["couleur_actuelle"] = couleur_actuelle
        context["couleur_actuelle_hors_liste"] = couleur_actuelle_hors_liste
        context["groupes_de_couleurs"] = PALETTE_PASTEL_CAISSE
        context["libelle_aucune"] = self.libelle_aucune or _("Aucune")
        return context


# ---------------------------------------------------------------------------
# Icones Material Symbols (Outlined) pour les articles et points de vente POS
# / Material Symbols (Outlined) icons for POS items and points of sale
# La cle est le nom de l'icone Material (ligature) : la caisse l'affiche tel quel
# avec <span class="material-symbols-outlined">nom</span>, police locale fournie
# par django-unfold. Chaque nom doit exister dans cette police
# (verifie par tests/pytest/test_laboutik_icones.py).
# Licence : Apache 2.0. Liste : https://fonts.google.com/icons
# Les anciens noms FontAwesome deja en base sont convertis par la migration
# laboutik/migrations/*_icones_fontawesome_vers_material.py
# / The key is the Material icon name, shown as-is by the POS. Stored FontAwesome
#   names are converted by a data migration.
# ---------------------------------------------------------------------------

ICON_POS = [
    # Boissons / Drinks
    ("sports_bar", _("Biere")),
    ("wine_bar", _("Vin rouge / rose")),
    ("glass_cup", _("Vin blanc")),
    ("liquor", _("Bouteille vin")),
    ("local_bar", _("Cocktail / bar")),
    ("local_drink", _("Spiritueux / soda")),
    ("celebration", _("Champagne / fete")),
    ("nightlife", _("Martini / apero")),
    ("coffee", _("Cafe")),
    ("emoji_food_beverage", _("The / boisson chaude")),
    ("water_drop", _("Eau")),
    ("water_full", _("Jus / limonade")),
    ("blender", _("Smoothie / milkshake")),
    ("science", _("Biere artisanale")),
    ("medication_liquid", _("Shot / fiole")),
    ("water", _("Eau minerale / source")),
    # Nourriture / Food
    ("restaurant", _("Restaurant / plat")),
    ("local_pizza", _("Pizza")),
    ("lunch_dining", _("Burger")),
    ("fastfood", _("Hot-dog / foodtruck")),
    ("bakery_dining", _("Sandwich / boulangerie")),
    ("tapas", _("Fromage / plateau")),
    ("egg", _("Brunch / petit-dej")),
    ("nutrition", _("Fruit / bio")),
    ("eco", _("Salade / vegetal")),
    ("potted_plant", _("Bio / vegan")),
    ("cookie", _("Dessert / gouter")),
    ("donut_small", _("Snack")),
    ("icecream", _("Glace")),
    ("outdoor_grill", _("Grill / BBQ")),
    ("set_meal", _("Poisson / fruits de mer")),
    ("grass", _("Legume / veggie")),
    ("whatshot", _("Epice / piment")),
    ("donut_large", _("Confiserie / sucre")),
    ("breakfast_dining", _("Gaufre / crepe")),
    ("kebab_dining", _("Charcuterie / bacon")),
    ("cake", _("Gateau d'anniversaire")),
    # Cashless / Monnaie
    ("toll", _("Recharge euros")),
    ("account_balance_wallet", _("Wallet / solde")),
    ("payments", _("Especes")),
    ("credit_card", _("Carte bancaire")),
    ("checkbook", _("Cheque")),
    ("euro", _("Euro")),
    ("attach_money", _("Dollar")),
    ("currency_pound", _("Livre sterling")),
    ("currency_ruble", _("Rouble")),
    ("currency_lira", _("Lire / livre turque")),
    ("currency_rupee", _("Roupie")),
    ("currency_yen", _("Yen / yuan")),
    ("universal_currency_alt", _("Shekel")),
    ("currency_exchange", _("Won")),
    ("redeem", _("Recharge cadeau")),
    ("diamond", _("Jeton premium")),
    ("schedule", _("Recharge temps")),
    # Adhesion / Abonnement
    ("badge", _("Adhesion / membre")),
    ("person_add", _("Nouvel adherent")),
    ("group", _("Communaute / asso")),
    ("handshake", _("Partenariat / cooperative")),
    ("favorite", _("Don / soutien")),
    ("star", _("Premium / fidelite")),
    # Spectacle / Festival
    ("confirmation_number", _("Billetterie")),
    ("calendar_month", _("Agenda / evenement")),
    ("music_note", _("Concert / musique")),
    ("queue_music", _("Live / scene")),
    ("mic", _("Spectacle / conference")),
    ("theater_comedy", _("Theatre")),
    ("camping", _("Festival / camping")),
    ("directions_bus", _("Navette / transport")),
    ("apparel", _("T-shirt / vetement")),
    ("auto_fix_high", _("Chapeau / coiffe")),
    ("checkroom", _("Chaussettes / accessoire")),
    ("shopping_bag", _("Sac / tote bag")),
    ("menu_book", _("Livre / fanzine")),
    ("album", _("CD / vinyle")),
    ("palette", _("Art / serigraphie")),
    ("stylus_fountain_pen", _("Stylo / papeterie")),
    ("inventory_2", _("Coffret / lot")),
    ("sell", _("Article / divers")),
    ("category", _("Categorie / autre")),
    # Lieux / Points de vente
    ("point_of_sale", _("Caisse / point de vente")),
    ("apps", _("Tous les articles")),
    ("beach_access", _("Terrasse / plage")),
    ("store", _("Boutique / stand")),
    ("storefront", _("Echoppe / marche")),
    ("door_open", _("Entree / accueil")),
    ("location_on", _("Lieu / emplacement")),
    ("home", _("Maison / local")),
    ("warehouse", _("Hangar / entrepot")),
    ("local_shipping", _("Foodtruck / camion")),
    ("airport_shuttle", _("Navette / van")),
    ("rv_hookup", _("Caravane / roulotte")),
    ("park", _("Jardin / exterieur")),
    ("local_fire_department", _("Feu / barbecue")),
    ("sunny", _("Plein air / ete")),
    # Actions / Danger
    ("warning", _("Danger / attention")),
    ("delete", _("Vider / supprimer")),
    ("undo", _("Annuler / remboursement")),
    ("swap_horiz", _("Consigne / echange")),
    ("recycling", _("Consigne retour")),
    ("block", _("Bloquer / desactiver")),
    ("lock", _("Verrouille")),
    ("check_circle", _("Valide / succes")),
    ("ink_eraser", _("Effacer / vider la carte")),
    ("image", _("Image / photo")),
]


# ---------------------------------------------------------------------------
# Widget visuel : sélecteur de palette de couleurs
# Visual widget: color palette picker
# ---------------------------------------------------------------------------


class PalettePickerWidget(forms.Widget):
    """Widget radio visuel qui affiche des swatches de couleur cliquables.
    Visual radio widget displaying clickable color swatches.

    Paramètres / Parameters:
      texte_field : nom du champ HTML couleur texte à mettre à jour au clic
                    name of the HTML text color field to update on click
      fond_field  : nom du champ HTML couleur fond à mettre à jour au clic
                    name of the HTML background color field to update on click

    LOCALISATION : Administration/admin/products.py"""

    def __init__(
        self,
        *args,
        texte_field="couleur_texte_pos",
        fond_field="couleur_fond_pos",
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        # Noms des champs couleur à piloter (différent selon le formulaire parent)
        # Names of the color fields to drive (differ depending on the parent form)
        self.texte_field = texte_field
        self.fond_field = fond_field

    def render(self, name, value, attrs=None, renderer=None):
        # Valeur actuelle (peut être None ou une chaîne vide)
        # Current value (can be None or empty string)
        valeur_actuelle = value or ""

        # Rendu via template dédié (résolu via APP_DIRS de Django)
        # Render via dedicated template (resolved via Django's APP_DIRS)
        return mark_safe(
            render_to_string(
                "admin/widgets/palette_picker.html",
                {
                    "widget_name": name,
                    "current_value": valeur_actuelle,
                    "palettes": PALETTE_POS,
                    "texte_field": self.texte_field,
                    "fond_field": self.fond_field,
                },
            )
        )


# ---------------------------------------------------------------------------
# Widget visuel : sélecteur d'icône Material Symbols
# Visual widget: Material Symbols icon picker
# ---------------------------------------------------------------------------


class IconPickerWidget(forms.Widget):
    """Widget radio visuel qui affiche une grille d'icônes cliquables.
    Visual radio widget displaying a clickable icon grid.
    LOCALISATION : Administration/admin/products.py"""

    def render(self, name, value, attrs=None, renderer=None):
        # Valeur actuelle (peut être None ou une chaîne vide)
        # Current value (can be None or empty string)
        valeur_actuelle = value or ""

        # La valeur actuelle est-elle dans la liste ICON_POS ?
        # Si non, le template l'affiche comme option cochee en plus.
        # Ainsi, un enregistrement ne l'efface jamais sans prevenir.
        # / Is the current value in ICON_POS? If not, the template shows it
        # as an extra checked option so saving never wipes it silently.
        noms_des_icones_de_la_liste = []
        for nom_icone, _libelle in ICON_POS:
            noms_des_icones_de_la_liste.append(nom_icone)
        valeur_hors_liste = bool(valeur_actuelle) and (
            valeur_actuelle not in noms_des_icones_de_la_liste
        )

        # Rendu via template dédié
        # Render via dedicated template
        return mark_safe(
            render_to_string(
                "admin/widgets/icon_picker.html",
                {
                    "widget_name": name,
                    "current_value": valeur_actuelle,
                    "valeur_hors_liste": valeur_hors_liste,
                    "icons": ICON_POS,
                },
            )
        )


class BasePriceInlineForm(ModelForm):
    """Formulaire de base pour les tarifs inline (TabularInline).
    Validation commune : prix entre 0 et 1 EUR interdit. C'est un minimum de
    Stripe : il ne vaut que pour un produit vendu en ligne. Les inlines des
    billets, adhésions, ressources et pass le gardent ; ceux de la caisse
    (POSPriceInlineForm) et des fûts (FutPriceInlineForm) le lèvent ou le
    jugent selon le produit (Product.est_vendu_en_ligne).
    / Base form for inline prices. "Not between 0 and 1 €" is a Stripe minimum:
    online products only."""

    class Meta:
        model = Price
        # Champs exclus : ceux geres automatiquement ou non pertinents dans les inlines
        # / Excluded fields: auto-managed or not relevant in inlines
        exclude = ("short_description", "long_description", "vat")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # On interdit d'ajouter, modifier ou supprimer un asset depuis ce dropdown.
        # L'admin choisit un asset existant ; sa creation/edition se fait ailleurs
        # (vue Asset dediee). On retire donc les boutons +, crayon et corbeille.
        # / Forbid add / change / delete of an asset from this dropdown.
        # The admin picks an existing asset; managing it happens elsewhere.
        if "fedow_reward_asset" in self.fields:
            widget = self.fields["fedow_reward_asset"].widget
            widget.can_add_related = False
            widget.can_change_related = False
            widget.can_delete_related = False
            # On retire aussi le bouton "voir" (oeil) : aucun acces a la fiche
            # asset depuis ce dropdown, ni creation, ni edition, ni consultation.
            # / Also remove the "view" (eye) button: no access to the asset page.
            widget.can_view_related = False

    def clean_prix(self):
        prix = self.cleaned_data.get("prix")
        if 0 < prix < 1:
            raise forms.ValidationError(
                _("A rate cannot be between 0€ and 1€"), code="invalid"
            )
        return prix

    def clean(self):
        cleaned = super().clean()
        poids_mesure = cleaned.get("poids_mesure", False)
        free_price = cleaned.get("free_price", False)
        contenance = cleaned.get("contenance")

        # Exclusion prix libre / poids_mesure : mutuellement exclusifs
        # / Mutual exclusion: free price and weight-based sales
        if poids_mesure and free_price:
            raise forms.ValidationError(
                _("A price cannot be both free price and weight/volume-based."),
                code="invalid",
            )

        # Exclusion contenance / poids_mesure : mutuellement exclusifs
        # / Mutual exclusion: contenance and weight-based sales
        if poids_mesure and contenance:
            raise forms.ValidationError(
                _(
                    "Contenance is incompatible with weight/volume sales "
                    "(quantity is entered at each sale)."
                ),
                code="invalid",
            )

        return cleaned


class BasePriceInline(StackedInline):
    """Inline de base pour les tarifs (StackedInline Unfold).
    Champs communs a tous les types de produit. Chaque tarif = un bloc vertical.
    / Base inline for prices (Unfold StackedInline).
    Common fields for all product types. Each price = a vertical block."""

    model = Price
    fk_name = "product"
    form = BasePriceInlineForm
    extra = 0
    show_change_link = False
    fields = ("name", ("prix", "free_price"), ("publish", "order"))

    class Media:
        css = {"all": ("admin/css/price_inline.css",)}

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        """
        Filtre le dropdown du jeton de recompense (fedow_reward_asset) :
        uniquement les assets locaux, temps et fidelite du lieu courant.
        Meme logique que PriceChangeForm dans prices.py (modele V1 fedow_public).
        / Filter the reward asset dropdown: only local, time and loyalty
        assets of the current place. Same logic as PriceChangeForm (V1 fedow_public).
        """
        if db_field.name == "fedow_reward_asset":
            from django.db import connection

            from fedow_public.models import AssetFedowPublic

            kwargs["queryset"] = AssetFedowPublic.objects.filter(
                category__in=[
                    AssetFedowPublic.TOKEN_LOCAL_FIAT,
                    AssetFedowPublic.TOKEN_LOCAL_NOT_FIAT,
                    AssetFedowPublic.TIME,
                    AssetFedowPublic.FIDELITY,
                ],
                archive=False,
                origin=connection.tenant,
            )
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def get_queryset(self, request):
        # Un tarif archivé (« supprimé ») n'est plus jamais affiché dans le produit.
        # / An archived ("deleted") price is never shown in the product again.
        return super().get_queryset(request).filter(archived=False)

    def get_formset(self, request, obj=None, **kwargs):
        """
        Autorise la case « Supprimer » sur un tarif déjà vendu.
        / Allows the "Delete" checkbox on a price that was already sold.

        LOCALISATION : Administration/admin/products.py

        Par défaut, l'admin Django refuse de supprimer un objet si d'autres objets
        protégés pointent vers lui (ici : PriceSold, Membership, en PROTECT).
        Ce contrôle est fait par la méthode hand_clean_DELETE du formulaire.

        Pour un tarif, ce contrôle est inutile : Price.delete() n'efface rien.
        Il archive le tarif (voir BaseBillet/models.py). Les ventes passées restent intactes.
        On remplace donc ce contrôle par une méthode qui ne fait rien.

        FLUX :
        1. L'admin coche « Supprimer » sur un tarif et enregistre le produit
        2. Le formset appelle tarif.delete()
        3. Price.delete() passe archived=True et publish=False
        4. get_queryset() ci-dessus ne renvoie plus ce tarif : il disparaît de la page
        """
        classe_du_formset = super().get_formset(request, obj, **kwargs)

        class FormulaireDeTarifQuiArchive(classe_du_formset.form):
            def hand_clean_DELETE(self):
                # Rien à vérifier : la suppression d'un tarif est un archivage.
                # / Nothing to check: deleting a price is an archiving.
                return

        classe_du_formset.form = FormulaireDeTarifQuiArchive
        return classe_du_formset

    def has_delete_permission(self, request, obj=None):
        # « Supprimer » un tarif l'archive. Voir Price.delete() dans BaseBillet/models.py.
        # / "Deleting" a price archives it. See Price.delete().
        return TenantAdminPermissionWithRequest(request)

    def has_add_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


class MembershipPriceInlineForm(BasePriceInlineForm):
    """Formulaire inline specifique aux tarifs adhesion.
    Labels adaptes au contexte adhesion + validation duree et paiement recurrent.
    / Inline form specific to membership prices.
    Labels adapted to membership context + duration and recurring payment validation."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Labels et help_text adaptes au contexte adhesion
        # / Labels and help_text adapted to membership context
        if "stock" in self.fields:
            self.fields["stock"].label = _("Maximum total quantity")
            self.fields["stock"].help_text = _(
                "Maximum number of valid memberships allowed simultaneously for this price. "
                "Leave blank for unlimited."
            )
        if "max_per_user" in self.fields:
            self.fields["max_per_user"].label = _("Max per member")
            self.fields["max_per_user"].help_text = _(
                "Maximum number of active memberships a single user can hold for this price. "
                "Leave blank for unlimited."
            )

    def clean_subscription_type(self):
        subscription_type = self.cleaned_data.get("subscription_type")
        # Get the categorie_article of the product
        categorie_article = self.data.get("categorie_article")
        if categorie_article == Product.ADHESION:
            if subscription_type == Price.NA:
                raise forms.ValidationError(
                    _("A subscription must have a duration"), code="invalid"
                )
        return subscription_type

    def clean_recurring_payment(self):
        recurring_payment = self.cleaned_data.get("recurring_payment")
        if not recurring_payment:
            return recurring_payment

        # Verifier que le produit est bien une adhesion
        # / Verify the product is indeed a membership

        categorie_product = self.data.get("categorie_article", None)
        if categorie_product is None:
            raise forms.ValidationError(_("No product ?"), code="invalid")

        if categorie_product and categorie_product != Product.ADHESION:
            raise forms.ValidationError(
                _("A recurring payment plan must have a membership-type product."),
                code="invalid",
            )

        # Verifier que subscription_type est defini
        # / Verify subscription_type is set
        if self.cleaned_data.get("subscription_type") not in [
            Price.DAY,
            Price.WEEK,
            Price.MONTH,
            Price.CAL_MONTH,
            Price.YEAR,
        ]:
            raise forms.ValidationError(
                _(
                    "A recurring payment must have a membership term. Re-enter the term just above."
                ),
                code="invalid",
            )

        return recurring_payment


class TicketPriceInlineForm(BasePriceInlineForm):
    """Formulaire inline specifique aux tarifs billetterie.
    Labels adaptes au contexte evenementiel + retire le bouton "+" sur adhesions_obligatoires.
    / Inline form specific to ticket prices.
    Labels adapted to event context + removes "add" button on adhesions_obligatoires."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Labels et help_text adaptes au contexte billetterie
        # / Labels and help_text adapted to ticketing context
        if "stock" in self.fields:
            self.fields["stock"].label = _("Event capacity")
            self.fields["stock"].help_text = _(
                "Maximum number of tickets available per event for this price. "
                "Leave blank for unlimited."
            )
        if "max_per_user" in self.fields:
            self.fields["max_per_user"].label = _("Max tickets per user")
            self.fields["max_per_user"].help_text = _(
                "Maximum number of tickets a single user can book for this price. "
                "Leave blank for unlimited."
            )
        # Pas de bouton "+" pour creer un produit depuis ce champ
        # / No "add" button to create a product from this field
        if "adhesions_obligatoires" in self.fields:
            self.fields["adhesions_obligatoires"].widget.can_add_related = False


class TicketPriceInline(BasePriceInline):
    """Inline tarifs pour les produits billetterie.
    Ajoute stock (jauge par evenement), max_per_user et adhesions_obligatoires.
    / Price inline for ticket products.
    Adds stock (capacity per event), max_per_user and adhesions_obligatoires."""

    form = TicketPriceInlineForm
    autocomplete_fields = ["adhesions_obligatoires"]
    fields = (
        "name",
        ("prix", "free_price"),
        ("stock", "max_per_user"),
        "adhesions_obligatoires",
        "vendu_seulement_accompagne",
        "instruction_au_scan",
        ("publish", "order"),
        # Trigger billet : recompense le wallet de l'acheteur au scan du billet
        # (champ reward_on_ticket_scanned, consomme dans signals.py:check_reward
        # puis tasks.py:refill_..._from_ticket_scanned)
        # / Ticket trigger: reward the buyer wallet when the ticket is scanned
        "reward_on_ticket_scanned",
        ("fedow_reward_asset", "fedow_reward_amount"),
    )

    # Jeton et montant visibles seulement si la recompense au scan est activee
    # / Asset and amount visible only when the scan reward is enabled
    inline_conditional_fields = {
        "fedow_reward_asset": "reward_on_ticket_scanned == true",
        "fedow_reward_amount": "reward_on_ticket_scanned == true",
    }

    class Media:
        js = ("admin/js/inline_conditional_fields.js",)


class MembershipPriceInline(BasePriceInline):
    """Inline tarifs pour les produits adhesion.
    Ajoute les champs abonnement : duree, recurrence, engagement, jauge, max par user.
    Champs conditionnels via JS (Unfold ne supporte pas conditional_fields dans les inlines) :
      - iteration visible si recurring_payment coche
      - commitment visible si iteration > 0
    / Price inline for membership products.
    Adds subscription fields: duration, recurrence, commitment, capacity, max per user.
    Conditional fields via JS (Unfold doesn't support conditional_fields in inlines)."""

    form = MembershipPriceInlineForm
    fields = (
        "name",
        ("prix", "free_price"),
        ("subscription_type", "recurring_payment"),
        ("iteration", "commitment"),
        ("stock", "max_per_user"),
        ("publish", "order"),
        "manual_validation",
        # Trigger adhesion : recharge le wallet du membre a l'achat de l'adhesion
        # (champ fedow_reward_enabled, consomme dans tasks.py:refill_..._from_price_solded)
        # / Membership trigger: top up the member wallet when the membership is purchased
        "fedow_reward_enabled",
        ("fedow_reward_asset", "fedow_reward_amount"),
    )

    # Regles de visibilite conditionnelle, meme syntaxe que Unfold conditional_fields.
    # Injectees en JSON dans le template, lues par le JS generique.
    # / Conditional visibility rules, same syntax as Unfold conditional_fields.
    # Injected as JSON in the template, read by the generic JS.
    inline_conditional_fields = {
        "iteration": "recurring_payment == true",
        "commitment": "iteration > 0",
        # Jeton et montant visibles seulement si la recharge est activee
        # / Asset and amount visible only when the top-up is enabled
        "fedow_reward_asset": "fedow_reward_enabled == true",
        "fedow_reward_amount": "fedow_reward_enabled == true",
    }

    class Media:
        js = ("admin/js/inline_conditional_fields.js",)


class POSPriceInlineForm(BasePriceInlineForm):
    """Formulaire d'un tarif de caisse : euros, ou points / temps.
    / POS price form: euros, or points / time.

    LOCALISATION : Administration/admin/products.py

    Un tarif « non fiduciaire » (en points ou en temps) :
    - a obligatoirement une monnaie (sinon il n'est ni en euros ni en points) ;
    - n'est ni a prix libre ni au poids ;
    - peut valoir moins de 1 (0,50 heure).
    Un tarif en euros n'a pas de monnaie : si la case est decochee, la monnaie
    est videe (le champ cache par l'admin envoie encore sa valeur).
    / A points price needs a currency, is neither free nor by weight, and may be
      below 1. A euro price has no currency: unchecking the box clears it.
    """

    def clean_prix(self):
        # La regle « pas entre 0 et 1 € » est un minimum de Stripe : elle ne vaut
        # que pour un produit vendu en ligne, et seul le formset connait le
        # produit (POSPriceInlineFormSet.clean). Un article de caisse peut donc
        # valoir 0,50 €.
        # / The "not between 0 and 1 €" Stripe rule is judged by the formset.
        return self.cleaned_data.get("prix")

    def clean(self):
        cleaned = super().clean()
        tarif_en_points = cleaned.get("non_fiduciaire", False)
        prix = cleaned.get("prix")

        if not tarif_en_points:
            cleaned["asset"] = None
            return cleaned

        if cleaned.get("asset") is None:
            self.add_error(
                "asset", _("Choisissez la monnaie d'un tarif en points ou en temps.")
            )
        # Un panier a 0 point serait « gratuit » : la caisse proposerait VALIDER
        # (paiement « offert »), refuse pour un panier en points.
        # / A 0-point cart would be "free", which a points cart refuses.
        if prix is not None and prix <= 0:
            self.add_error(
                "prix", _("Un tarif en points ou en temps vaut plus de 0.")
            )
        if cleaned.get("free_price"):
            self.add_error(
                "free_price", _("Un tarif en points ou en temps n'est pas à prix libre.")
            )
        if cleaned.get("poids_mesure"):
            self.add_error(
                "poids_mesure", _("Un tarif en points ou en temps n'est pas vendu au poids.")
            )
        return cleaned


class POSPriceInlineFormSet(PaginationInlineFormSet):
    """Formset des tarifs de caisse : ou un tarif en points est permis.
    / POS prices formset: where a points price is allowed.

    LOCALISATION : Administration/admin/products.py

    La caisse vend un tarif en points ou en temps (case « non_fiduciaire »)
    seulement sur un article de vente ou une adhesion. Sur une recharge, un
    billet ou un retour de consigne, le tarif ne serait jamais vendable.

    `self.instance` est le produit avec les valeurs du formulaire parent (l'admin
    construit les formsets apres avoir lu ce formulaire) : on juge donc la
    methode de caisse choisie dans le meme envoi, pas celle en base.
    / self.instance holds the parent form's values: we check the submitted method.
    """

    def clean(self):
        super().clean()

        produit = self.instance

        # Un produit aussi vendu en ligne (adhésion vendue en caisse) : pas de
        # tarif en euros entre 0 et 1 €, minimum imposé par Stripe. Un article
        # vendu seulement en caisse n'a pas cette limite.
        # / Product also sold online: no euro price between 0 and 1 € (Stripe).
        if produit.est_vendu_en_ligne():
            for formulaire_du_tarif in self.forms:
                if not hasattr(formulaire_du_tarif, "cleaned_data"):
                    continue
                if formulaire_du_tarif.cleaned_data.get("DELETE"):
                    continue
                if formulaire_du_tarif.cleaned_data.get("non_fiduciaire"):
                    continue
                prix = formulaire_du_tarif.cleaned_data.get("prix")
                if prix is not None and 0 < prix < 1:
                    formulaire_du_tarif.add_error(
                        "prix", _("A rate cannot be between 0€ and 1€")
                    )

        produit_est_une_vente = produit.methode_caisse == Product.VENTE
        produit_est_une_adhesion = produit.categorie_article == Product.ADHESION
        if produit_est_une_vente or produit_est_une_adhesion:
            return

        for formulaire_du_tarif in self.forms:
            if not hasattr(formulaire_du_tarif, "cleaned_data"):
                continue
            if formulaire_du_tarif.cleaned_data.get("DELETE"):
                continue
            if formulaire_du_tarif.cleaned_data.get("non_fiduciaire"):
                formulaire_du_tarif.add_error(
                    "non_fiduciaire",
                    _(
                        "Un tarif en points n'est possible que sur un article "
                        "de vente ou une adhésion."
                    ),
                )


class POSPriceInline(BasePriceInline):
    """Inline tarifs pour les produits de caisse (POS).
    Ajoute contenance, poids_mesure, et non_fiduciaire (tarif en tokens).
    / POS product price inline.
    Adds contenance, weight/measure, and non-fiduciary (token pricing)."""

    form = POSPriceInlineForm
    formset = POSPriceInlineFormSet
    fields = (
        "name",
        ("prix", "free_price"),
        "poids_mesure",
        "contenance",
        "non_fiduciaire",
        "asset",
        ("publish", "order"),
    )

    # Champs conditionnels :
    # - contenance cache si poids_mesure coche
    #   (la quantite est saisie a chaque vente, pas fixe)
    # - asset cache si non_fiduciaire decoche
    #   (le dropdown asset n'apparait que pour un tarif en tokens)
    # / Conditional fields:
    # - contenance hidden if poids_mesure checked
    #   (quantity is entered at each sale, not fixed)
    # - asset hidden if non_fiduciaire unchecked
    #   (asset dropdown only appears for token pricing)
    inline_conditional_fields = {
        "contenance": "poids_mesure == false",
        "asset": "non_fiduciaire == true",
    }

    class Media:
        js = ("admin/js/inline_conditional_fields.js",)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        """
        Filtre les assets dans le dropdown : uniquement TIM et FID du tenant.
        Les fiduciaires (TLF/TNF/FED) passent par la cascade, pas ici.
        / Filter assets in dropdown: only TIM and FID for this tenant.
        Fiduciary assets (TLF/TNF/FED) use the cascade, not direct pricing.
        """
        if db_field.name == "asset":
            from django.db import connection

            from fedow_core.models import Asset as FedowAsset

            # TIM = monnaie temps, FID = fidelite — les seuls usables en tarif direct
            # / TIM = time currency, FID = loyalty — the only ones usable for direct pricing
            categories_non_fiduciaires = (FedowAsset.TIM, FedowAsset.FID)
            kwargs["queryset"] = FedowAsset.objects.filter(
                tenant_origin=connection.tenant,
                category__in=categories_non_fiduciaires,
                active=True,
            )
        return super().formfield_for_foreignkey(db_field, request, **kwargs)


class ProductFormFieldInlineForm(ModelForm):
    """
    Inline form that exposes a user-friendly CSV input for options on
    RADIO_SELECT and MULTI_SELECT field types, while storing a JSON list
    in the underlying `options` JSONField.
    """

    options_csv = forms.CharField(
        required=False,
        label=_("Choices"),
        help_text=_(
            "For Single select (menu), Radio or Multiple select, enter choices separated by commas. Example: Rock, Electro, Jazz"
        ),
        widget=UnfoldAdminTextInputWidget(attrs={"placeholder": "Rock, Electro, Jazz"}),
    )

    class Meta:
        model = ProductFormField
        # Exclude the real `options` field from the rendered form; it will be
        # set from `options_csv` in `clean()`/`save()`.
        fields = ("label", "field_type", "required", "help_text", "order")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Initialize CSV proxy from existing JSON list
        try:
            opts = self.instance.options if getattr(self, "instance", None) else None
            if isinstance(opts, list) and all(isinstance(x, str) for x in opts):
                self.fields["options_csv"].initial = ", ".join(opts)
        except Exception:
            pass

    @staticmethod
    def _parse_csv_or_json(value: str):
        """Parse a CSV string or JSON array into a list of non-empty strings."""
        if value is None:
            return []
        s = str(value).strip()
        if not s:
            return []
        # If JSON-looking, try to parse first
        if s.startswith("[") or s.startswith("{"):
            try:
                data = json.loads(s)
                if isinstance(data, list):
                    res = []
                    for v in data:
                        if v is None:
                            continue
                        sv = str(v).strip()
                        if sv:
                            # Collapse internal multiple spaces
                            sv = re.sub(r"\s+", " ", sv)
                            if sv not in res:
                                res.append(sv)
                    return res
            except Exception:
                # fall back to CSV parsing
                pass
        # CSV path
        parts = [re.sub(r"\s+", " ", p.strip()) for p in s.split(",")]
        res = []
        for p in parts:
            if p and p not in res:
                res.append(p)
        return res

    def clean(self):
        cleaned = super().clean()
        ftype = cleaned.get("field_type")
        csv_val = cleaned.get("options_csv")
        # Manage options list for Single select, Radio and Multi select
        if ftype in (
            ProductFormField.FieldType.SINGLE_SELECT,
            ProductFormField.FieldType.RADIO_SELECT,
            ProductFormField.FieldType.MULTI_SELECT,
        ):
            options_list = self._parse_csv_or_json(csv_val)
            cleaned["options"] = options_list if options_list else None
        else:
            # For non-choice types, clear options to avoid stale data
            cleaned["options"] = None
        return cleaned

    def save(self, commit=True):
        """Ensure the cleaned options are written to the instance even if the
        underlying model field `options` is not rendered in the form/inline.
        """
        instance = super().save(commit=False)
        # Use cleaned_data computed in clean()
        if "options" in self.cleaned_data:
            instance.options = self.cleaned_data.get("options")
        if commit:
            instance.save()
        return instance


class ProductFormFieldInline(TabularInline):
    """Sortable inline for dynamic membership form fields (ProductFormField)."""

    model = ProductFormField
    fk_name = "product"
    extra = 0
    show_change_link = True

    # Unfold sortable inline settings
    ordering_field = "order"
    hide_ordering_field = True

    # Put inline in its own tab in the Product admin change view
    tab = True

    # Columns in the inline rows (Unfold supports list_display for inlines)
    list_display = ["label", "field_type", "required", "order"]

    # Use custom form with CSV proxy field
    form = ProductFormFieldInlineForm

    # Fields displayed in the inline form (key is auto-generated from label)
    fields = (
        "label",
        "field_type",
        "required",
        "options_csv",
        "help_text",
        "order",
    )

    # Keep JSON widget small for advanced/legacy editing
    formfield_overrides = {
        models.JSONField: {"widget": forms.Textarea(attrs={"rows": 3})}
    }

    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_add_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


class ProductAdminCustomForm(ModelForm):
    class Meta:
        model = Product
        fields = (
            "name",
            "categorie_article",
            "tva",
            "short_description",
            "long_description",
            "img",
            "poids",
            # "option_generale_radio",
            # "option_generale_checkbox",
            "validate_button_text",
            "legal_link",
            "publish",
            "archive",
        )
        help_texts = {
            "img": _("Product image is displayed at a 16/9 ratio."),
        }

    categorie_article = forms.ChoiceField(
        required=False,
        choices=[
            (Product.NONE, _("Select a category")),
            (Product.BILLET, _("Ticket booking")),
            (Product.FREERES, _("Free booking")),
            (Product.ADHESION, _("Subscription or membership")),
            (Product.RESOURCE, _("Ressource")),
            (Product.FUT, _("Article pour tireuse connectée")),
        ],
        widget=UnfoldAdminSelectWidget(),  # attrs={"placeholder": "Entrez l'adresse email"}
        label=_("Product type"),
    )

    def clean(self):
        categorie = self.data.get("categorie_article")

        # On cherche un tarif payant parmi les tarifs envoyés par l'inline.
        # Un tarif est payant s'il coûte plus de 0 €, ou s'il est à prix libre.
        # Un tarif coché « supprimer » ne compte pas.
        # Le prix est lu brut dans self.data : l'inline des tarifs est validé
        # après ce formulaire, ses cleaned_data n'existent pas encore.
        # / Look for a paid price among the prices sent by the inline.
        nombre_de_tarifs_envoyes = int(self.data.get("prices-TOTAL_FORMS") or 0)
        le_produit_a_un_tarif_payant = False
        for numero_du_tarif in range(nombre_de_tarifs_envoyes):
            prefixe = f"prices-{numero_du_tarif}"
            tarif_a_supprimer = self.data.get(f"{prefixe}-DELETE") == "on"
            if tarif_a_supprimer:
                continue

            tarif_a_prix_libre = self.data.get(f"{prefixe}-free_price") == "on"
            if tarif_a_prix_libre:
                le_produit_a_un_tarif_payant = True
                break

            # Un prix illisible est refusé plus tard par l'inline : on l'ignore ici.
            # / An unreadable price is refused later by the inline: ignored here.
            prix_saisi = (self.data.get(f"{prefixe}-prix") or "0").replace(",", ".")
            try:
                prix_du_tarif = Decimal(prix_saisi)
            except InvalidOperation:
                continue
            if prix_du_tarif > 0:
                le_produit_a_un_tarif_payant = True
                break

        # Vérification que la clé Stripe est opérationnelle, seulement si un
        # tarif est payant. Un produit gratuit ne passe jamais par Stripe.
        # / Stripe check, only when a price is paid. A free product never uses Stripe.
        if categorie != Product.FREERES and le_produit_a_un_tarif_payant:
            config = Configuration.get_solo()
            if not config.stripe_payouts_enabled:
                raise forms.ValidationError(
                    _(
                        "Your Stripe account is not activated. To create paid items, please go to Settings/Stripe/Onboard."
                    )
                )

        # Il doit rester au moins un tarif, sans compter les tarifs cochés « supprimer »
        # (voir verifier_qu_il_reste_un_tarif). Un badge n'a pas de tarif.
        # Les formulaires caisse (POSProductForm) et fût (FutProductForm) sautent cette
        # méthode exprès : la caisse masque un article sans tarif, la tireuse refuse un
        # fût sans prix au litre.
        # / At least one non-deleted price must remain. Badges have no price. POS and
        #   keg forms skip this method on purpose.
        if categorie != Product.BADGE:
            verifier_qu_il_reste_un_tarif(compter_les_tarifs_envoyes(self.data), categorie)
        return super().clean()

class ResourcePriceInlineForm(BasePriceInlineForm):
    """Formulaire inline specifique aux tarifs ressource.
    Labels adaptes au contexte de réservation de ressource + retire le bouton "+" sur adhesions_obligatoires.
    / Inline form specific to resource prices.
    Labels adapted to booking resource context + removes "add" button on adhesions_obligatoires."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Le texte d'aide du modèle parle d'adhésion : on le remplace ici, sans toucher
        # au modèle (un help_text changé dans le modèle fabrique une migration).
        # / The model help text talks about memberships: replaced here, not in the model.
        if "manual_validation" in self.fields:
            self.fields["manual_validation"].label = _("Validation manuelle")
            self.fields["manual_validation"].help_text = _(
                "Si coché, un clic sur un créneau envoie une demande à l'équipe. "
                "Le créneau est retenu jusqu'à la validation ou au refus par un administrateur. "
                "La personne reçoit ensuite une confirmation ou un lien de paiement par mail."
            )
        # Le prix d'un tarif de ressource est horaire (booking/montants.py). Le site
        # affiche, lui, le prix d'un créneau : sans cette aide, le gérant croit saisir
        # le prix d'un créneau.
        # / A resource price is hourly; the website shows the price of one slot.
        if "prix" in self.fields:
            self.fields["prix"].help_text = _(
                "Prix à l'heure. Le site affiche le prix d'un créneau : prix × durée du "
                "créneau. Si prix libre : le minimum accepté, à l'heure."
            )
        # Pas de bouton "+" pour creer un produit depuis ce champ
        # / No "add" button to create a product from this field
        if "adhesions_obligatoires" in self.fields:
            self.fields["adhesions_obligatoires"].widget.can_add_related = False
            self.fields["adhesions_obligatoires"].queryset = Product.objects.filter(
                categorie_article=Product.ADHESION,
                archive=False,
            )


class ResourcePriceInline(BasePriceInline):
    """Inline tarifs pour les produits ressources.
    Ajoute adhesions_obligatoires et manual_validation.
    / Price inline for resource products: adds required memberships and manual validation.

    Pas de stock ni de max_per_user : le moteur de réservation ne les lit pas.
    Les places d'un créneau viennent de Resource.capacity et du calendrier.
    / No stock nor max_per_user: the booking engine ignores them. Slot seats come
    from Resource.capacity and the calendar."""

    form = ResourcePriceInlineForm
    autocomplete_fields = ["adhesions_obligatoires"]
    fields = (
        "name",
        ("prix", "free_price"),
        "adhesions_obligatoires",
        "manual_validation",
        ("publish", "order"),
    )

    # # Jeton et montant visibles seulement si la recompense au scan est activee
    # # / Asset and amount visible only when the scan reward is enabled
    # inline_conditional_fields = {
    #     "fedow_reward_asset": "reward_on_ticket_scanned == true",
    #     "fedow_reward_amount": "reward_on_ticket_scanned == true",
    # }
    #
    # class Media:
    #     js = ("admin/js/inline_conditional_fields.js",)


@register_component
class CheckStripeComponent(BaseComponent):
    def get_context_data(self, **kwargs):
        config = Configuration.get_solo()
        context = super().get_context_data(**kwargs)
        context["children"] = render_to_string(
            "admin/product/checkstripe_component.html",
            {
                "stripe_payouts_enabled": config.stripe_payouts_enabled,
                # Rendu sans requete : le context processor ne tourne pas ici.
                # / Rendered without the request: no context processor here.
                "DOCUMENTATION_URL": settings.DOCUMENTATION_URL,
            },
        )
        return context


@admin.register(Tva, site=staff_admin_site)
class TvaAdmin(ModelAdmin):
    def has_delete_permission(self, request, obj=None):
        return False

    def has_add_permission(self, request):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return False

    def has_view_permission(self, request, obj=None):
        return False


def un_autre_produit_non_archive_porte_ce_nom(produit):
    """
    Vrai si un AUTRE produit non archivé a le même nom et la même catégorie.
    / True when ANOTHER non-archived product has the same name and category.

    LOCALISATION : Administration/admin/products.py

    Sert avant de désarchiver un produit : deux produits non archivés ne peuvent pas
    avoir le même nom dans la même catégorie (contrainte de Product, BaseBillet/models.py).
    Fonction au niveau module, pas dans le ModelAdmin : Unfold enveloppe les méthodes
    des ModelAdmin.
    """
    autres_produits_non_archives_du_meme_nom = Product.objects.filter(
        name=produit.name,
        categorie_article=produit.categorie_article,
        archive=False,
    ).exclude(pk=produit.pk)
    return autres_produits_non_archives_du_meme_nom.exists()


@admin.register(Product, site=staff_admin_site)
class ProductAdmin(ModelAdmin):
    compressed_fields = True  # Default: False
    warn_unsaved_form = True  # Default: False
    inlines = [BasePriceInline, ProductFormFieldInline]

    list_before_template = "admin/product/product_list_before.html"  # appelle le component CheckStripe plus haut pour le contexte

    # Injecte les regles de champs conditionnels des inlines (voir changeform_view).
    # Rendu par le JS generique inline_conditional_fields.js. Herite par les proxies.
    # / Injects inline conditional field rules (see changeform_view).
    # Rendered by the generic JS. Inherited by proxy admins.
    change_form_after_template = "admin/product/inline_conditional_fields.html"

    form = ProductAdminCustomForm

    # Sans le texte du bouton d'adhésion ni le lien vers les mentions légales : seules les
    # pages d'adhésion les lisent. MembershipProductAdmin les ajoute dans sa propre copie.
    # / Without the membership button text and the terms link: only membership pages read
    # them. MembershipProductAdmin adds them in its own copy.
    fieldsets = (
        (
            _("General"),
            {
                "fields": (
                    "name",
                    "categorie_article",
                    "tva",
                    "img",
                    "poids",
                    "short_description",
                    "long_description",
                    "max_per_user",
                    "publish",
                    "archive",
                ),
            },
        ),
    )

    list_display = (
        "name",
        "categorie_article",
        "publish",
        "poids",
    )

    ordering = (
        "categorie_article",
        "poids",
    )
    list_filter = ["publish", "categorie_article", ArchiveFilter]
    search_fields = ["name"]

    # Pour les bouton en haut de la vue change
    # chaque decorateur @action génère une nouvelle route
    actions_row = [
        "duplicate_product",
        "archive",
        "desarchive"
   ] # Now handled in 'get_actions_row' (see below) BUT action must be added here too, else it will crash

    formfield_overrides = {
        models.TextField: {
            "widget": WysiwygWidget,
        }
    }

    @action(
        description=_("Duplicate product"),
        url_path="duplicate_product",
        permissions=["changelist_row_action"],
    )
    def duplicate_product(self, request, object_id):
        """
        Action d'administration pour dupliquer un produit.
        Admin action to duplicate a product.
        """
        # Récupération du produit original depuis la base de données
        # Retrieve the original product from the database
        produit_original = get_object_or_404(Product, pk=object_id)

        try:
            # Appel de la méthode de duplication profonde
            # Call the deep duplication method
            produit_duplique = self._duplicate_product(produit_original)

            # Message de succès à l'utilisateur
            # Success message to the user
            # Placeholders %(...)s : la traduction doit voir le texte fixe,
            # pas la chaine deja interpolee (sinon gettext ne trouve jamais le msgid).
            # / Use %(...)s placeholders so gettext sees the fixed text, not the
            # already-interpolated string.
            messages.success(
                request,
                _("Le produit '%(source)s' a été dupliqué avec succès sous le nom '%(copie)s'")
                % {"source": produit_original.name, "copie": produit_duplique.name},
            )
        except Exception as erreur:
            # En cas d'erreur, on logue et on informe l'utilisateur
            # In case of error, log it and inform the user
            logger.error(
                f"Erreur lors de la duplication du produit {object_id}: {str(erreur)}"
            )
            messages.error(
                request,
                _("Erreur lors de la duplication : %(err)s") % {"err": str(erreur)},
            )

        # Redirection vers la page précédente (la liste des produits)
        # Redirect back to the previous page (product list)
        referer = request.META.get("HTTP_REFERER")
        if referer:
            return redirect(referer)
        else:
            # Fallback to product list if no referer
            return redirect("admin:BaseBillet_product_changelist")

    def _duplicate_product(self, produit_source: Product):
        """
        Méthode d'aide pour réaliser une duplication profonde d'un produit.
        Cela inclut le produit lui-même, ses tarifs, ses champs de formulaires et ses relations.

        Helper method to perform a deep duplication of a product.
        This includes the product itself, its prices, form fields, and relationships.

        Le code est conçu pour être FALC (Facile À Lire et à Comprendre).
        The code is designed to be easy to read and understand (FALC).
        """

        # 1. DUPLICATION DE L'OBJET PRODUIT LUI-MÊME
        # 1. DUPLICATION OF THE PRODUCT OBJECT ITSELF

        # On récupère une instance propre du produit source
        # We fetch a fresh instance of the source product
        nouveau_produit = Product.objects.get(pk=produit_source.pk)

        # En mettant la clé primaire (pk) à None, Django créera un nouvel enregistrement lors du .save()
        # By setting the primary key (pk) to None, Django will create a new record upon .save()
        nouveau_produit.pk = None

        # On change le nom pour indiquer que c'est un duplicata
        # Change the name to indicate it is a duplicate
        nouveau_produit.name = f"{produit_source.name} [DUPLICATA]"

        # Le duplicata ne doit pas être publié par défaut
        # The duplicate should not be published by default
        nouveau_produit.publish = False

        # On s'assure que le duplicata n'est pas archivé
        # Ensure the duplicate is not archived
        nouveau_produit.archive = False

        # Sauvegarde initiale pour générer un nouvel UUID/PK
        # Initial save to generate a new UUID/PK
        nouveau_produit.save()

        # 2. DUPLICATION DES RELATIONS MANY-TO-MANY (M2M)
        # 2. DUPLICATION OF MANY-TO-MANY (M2M) RELATIONSHIPS

        # Duplication des tags
        # Duplicate tags
        nouveau_produit.tag.set(produit_source.tag.all())

        # Duplication des options générales (boutons radio)
        # Duplicate general options (radio buttons)
        nouveau_produit.option_generale_radio.set(
            produit_source.option_generale_radio.all()
        )

        # Duplication des options générales (cases à cocher)
        # Duplicate general options (checkboxes)
        nouveau_produit.option_generale_checkbox.set(
            produit_source.option_generale_checkbox.all()
        )

        # 3. DUPLICATION DES TARIFS (Price)
        # 3. DUPLICATION OF PRICES (Price)

        # Un tarif archivé (« supprimé ») n'est pas copié.
        # / An archived ("deleted") price is not copied.
        tarifs_a_copier = list(produit_source.prices.filter(archived=False))

        # Pour un produit « réservation gratuite », l'enregistrement du nouveau produit
        # (étape 1) a déjà créé un tarif gratuit automatique : c'est le signal
        # post_save_Product de BaseBillet/models.py.
        # Si on copie ensuite les tarifs du produit source, ce tarif automatique est en trop.
        # On l'efface vraiment (hard_delete) : il vient d'être créé, il n'a jamais été vendu.
        # Voir l'issue GitHub #459.
        # / For a "free booking" product, saving the new product already auto-created a
        #   free price (post_save_Product signal). It would be one price too many: really
        #   delete it before copying the source prices (GitHub issue #459).
        if tarifs_a_copier:
            for tarif_cree_automatiquement in nouveau_produit.prices.all():
                tarif_cree_automatiquement.hard_delete()

        # On parcourt tous les tarifs associés au produit source
        # Loop through all prices associated with the source product
        for tarif_original in tarifs_a_copier:
            # Création d'une copie du tarif
            # Creating a copy of the price
            nouveau_tarif = Price.objects.get(pk=tarif_original.pk)
            nouveau_tarif.pk = (
                None  # Prêt pour une nouvelle insertion / Ready for new insertion
            )
            nouveau_tarif.product = (
                nouveau_produit  # Liaison au nouveau produit / Link to new product
            )
            nouveau_tarif.save()

            # Les adhésions obligatoires (« Abonnements requis ») : une relation M2M que la
            # copie par pk=None ne reprend pas.
            # / Required memberships: an M2M relation that the pk=None copy does not carry.
            nouveau_tarif.adhesions_obligatoires.set(tarif_original.adhesions_obligatoires.all())

        # 4. DUPLICATION DES FORMULAIRES DYNAMIQUES (ProductFormField)
        # 4. DUPLICATION OF DYNAMIC FORM FIELDS (ProductFormField)

        # Ces champs sont utilisés pour les formulaires personnalisés lors de l'adhésion
        # These fields are used for custom forms during subscription
        for champ_original in produit_source.form_fields.all():
            nouveau_champ = ProductFormField.objects.get(pk=champ_original.pk)
            nouveau_champ.pk = None
            nouveau_champ.product = nouveau_produit
            nouveau_champ.save()

        # 5. PASS : SES ÉVÉNEMENTS ET LEUR PRIX (EvenementDuPass)
        # 5. PASS: ITS EVENTS AND THEIR PRICE

        # Puis la même synchronisation qu'à l'enregistrement d'un pass : prix du tarif et
        # rattachement aux événements (la copie n'est pas publiée, elle n'est pas vendue).
        # / Then the same sync as when saving a pass (the copy is unpublished).
        if produit_source.est_un_pass:
            for ligne_originale in produit_source.evenements_du_pass.all():
                EvenementDuPass.objects.create(
                    produit=nouveau_produit,
                    evenement=ligne_originale.evenement,
                    prix=ligne_originale.prix,
                )
            synchroniser_le_produit_pass(nouveau_produit)

        # Retourne le produit nouvellement créé
        # Returns the newly created product
        return nouveau_produit

    @action(
        description=_("Archive"),
        url_path="archive",
        permissions=["changelist_row_action"],
    )
    def archive(self, request, object_id):
        obj = get_object_or_404(Product, pk=object_id)
        obj.archive = True
        obj.save()
        messages.success(request, _("%(name)s archived") % {"name": obj.name})
        return redirect(request.META["HTTP_REFERER"])

    @action(
        description=_("Desarchive"),
        url_path="desarchive",
        permissions=["changelist_row_action"],
    )
    def desarchive(self, request, object_id):
        obj = get_object_or_404(Product, pk=object_id)

        # Un produit archivé ne bloque pas son nom : un autre produit du même nom a pu
        # être créé depuis. Deux produits non archivés ne peuvent pas avoir le même nom
        # dans la même catégorie (contrainte de Product). On refuse donc avec un message.
        # / An archived product does not reserve its name: refuse to unarchive it when a
        #   non-archived product with the same name and category exists.
        un_produit_actif_porte_deja_ce_nom = un_autre_produit_non_archive_porte_ce_nom(obj)
        if un_produit_actif_porte_deja_ce_nom:
            messages.error(
                request,
                _(
                    "A product named « %(name)s » already exists. "
                    "Rename one of them before unarchiving."
                )
                % {"name": obj.name},
            )
            return redirect(request.META["HTTP_REFERER"])

        obj.archive = False
        obj.save()
        messages.success(request, _("%(name)s unarchived") % {"name": obj.name})
        return redirect(request.META["HTTP_REFERER"])

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        # Collecte les regles conditionnelles de chaque inline qui en declare.
        # Injectees en JSON pour le JS generique (inline_conditional_fields.js).
        # Definie sur la base : TicketProductAdmin et MembershipProductAdmin en heritent.
        # / Collect conditional rules from each inline that declares them.
        # Injected as JSON for the generic JS. Defined on the base so proxies inherit it.
        extra_context = extra_context or {}
        regles_conditionnelles = {}
        for inline_class in self.inlines:
            regles_inline = getattr(inline_class, "inline_conditional_fields", None)
            if regles_inline:
                # Cle = prefixe du formset inline (model._meta.model_name + "s" = "prices")
                # / Key = inline formset prefix
                prefixe = inline_class.model._meta.model_name + "s"
                regles_conditionnelles[prefixe] = regles_inline
        # Une sous-classe (POSProductAdmin, FutProductAdmin) a pu préparer ses
        # propres règles avant d'appeler super() : on ne les écrase pas.
        # / A subclass may have prepared its own rules before super(): keep them.
        regles_deja_fournies = "inline_conditional_rules" in extra_context
        if regles_conditionnelles and not regles_deja_fournies:
            extra_context["inline_conditional_rules"] = json.dumps(
                regles_conditionnelles
            )
        return super().changeform_view(request, object_id, form_url, extra_context)

    def get_queryset(self, request):
        # On retire les recharges cashless et l'article Don
        # Pas besoin de les afficher, ils se créent automatiquement.
        qs = super().get_queryset(request)
        return qs.exclude(
            categorie_article__in=[Product.RECHARGE_CASHLESS, Product.DON]
        )

    def get_search_results(self, request, queryset, search_term):
        """
        Recherche de produit pour les champs autocomplete de l'admin.
        / Product search for admin autocomplete fields.

        La categorie ne se filtre PLUS ici. Django le fait tout seul avant cette
        methode (AutocompleteJsonView applique le limit_choices_to du champ) :
        - Event.products -> limit_choices_to BILLET / FREERES ;
        - Price.adhesions_obligatoires -> limit_choices_to ADHESION ;
        - booking.Resource.product -> FK vers le proxy ResourceProduct
          (autocomplete servi par ResourceProductAdmin, deja filtre).
        / Category is no longer filtered here: Django applies the field's
        limit_choices_to (or the proxy admin) before this method.

        Il reste ici :
        - les produits archives ne sont jamais proposes ;
        - Stock : uniquement les articles de vente (VT) qui n'ont pas encore de
          stock. Pas de limit_choices_to sur Stock.product, car les futs
          (categorie U) ont aussi un stock.
        / Remaining: archived products are never offered; Stock autocomplete
        offers sale articles without a stock yet (no limit_choices_to: kegs
        have stock too).
        """
        queryset, use_distinct = super().get_search_results(
            request, queryset, search_term
        )
        requete_autocomplete = "admin/autocomplete" in request.path
        if not requete_autocomplete:
            return queryset, use_distinct

        queryset = queryset.exclude(archive=True)

        # Django nomme le champ source dans les paramètres GET de l'autocomplétion.
        # / Django names the source field in the autocomplete GET parameters.
        champ_source_de_l_autocompletion = (
            request.GET.get("app_label"),
            request.GET.get("model_name"),
            request.GET.get("field_name"),
        )
        demande_par_le_champ_produit_du_stock = (
            champ_source_de_l_autocompletion == ("inventaire", "stock", "product")
        )
        if demande_par_le_champ_produit_du_stock:
            # Uniquement les articles de vente (VT) : pas les recharges,
            # adhésions, consignes, etc.
            # On retire aussi les articles qui ont déjà un stock : un produit
            # n'a qu'un seul stock (OneToOne).
            # Ce filtre ne pilote que l'affichage. La validation est faite par
            # StockAdmin.formfield_for_foreignkey et par la contrainte OneToOne.
            # / Sale articles without a stock yet. Display only: validation is
            # done by StockAdmin.formfield_for_foreignkey and the OneToOne.
            queryset = queryset.filter(
                methode_caisse=Product.VENTE,
                stock_inventaire__isnull=True,
            )

        return queryset, use_distinct

    def save_model(self, request, obj: Product, form, change):
        # Sanitize all TextField inputs to avoid XSS via WysiwYG/TextField
        sanitize_textfields(obj)
        super().save_model(request, obj, form, change)

    def get_actions_row(self, request):
        """
        Create the "actions_row" dynamically. The action MUST also be added to the "actions_row" above else it will crash
        """
        default_action_row = [
            "duplicate_product",
        ]

        # Get the archived filter value
        filter_param = request.GET.get(ArchiveFilter.parameter_name, None)

        # Check the archived filter status
        if filter_param == "yes":
            default_action_row.append("desarchive")
        elif filter_param == "all":
            default_action_row.append("desarchive")
            default_action_row.append("archive")
        else:
            default_action_row.append("archive")

        # Set actions_row to our dynamic actions
        self.actions_row = default_action_row

        # And return super res
        return super().get_actions_row(request)

    def has_changelist_row_action_permission(
        self, request: HttpRequest, *args, **kwargs
    ):
        return TenantAdminPermissionWithRequest(request)

    def has_delete_permission(self, request, obj=None):
        return False

    def has_add_permission(self, request):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


# ---------------------------------------------------------------------------
# Proxy admins : vues filtrees par type de produit
# Proxy admins: filtered views per product type
#
# Le ProductAdmin original reste enregistre (autocomplete EventAdmin, URLs
# existantes, tests Playwright). Ces proxy admins ajoutent des vues dediees
# dans les sections Billetterie et Adhesion de la sidebar.
# ---------------------------------------------------------------------------


class EvenementDuPassInline(TabularInline):
    """
    Les événements d'un pass et leur prix (page admin « Pass », PassProductAdmin).
    Le gabarit template_before retire des choix les événements déjà pris.
    / The pass events and their price; the template hides already chosen events.

    LOCALISATION : Administration/admin/products.py
    """

    model = EvenementDuPass
    template_before = "admin/product/evenements_du_pass_before.html"
    fk_name = "produit"
    extra = 0
    fields = ("evenement", "prix")
    autocomplete_fields = ["evenement"]
    verbose_name = _("Événement du pass")
    verbose_name_plural = _("Événements du pass")

    def get_extra(self, request, obj=None, **kwargs):
        # Lignes vierges jusqu'à 2, le minimum d'un pass : 2 sur un nouveau pass.
        # / Blank rows up to 2, a pass minimum: 2 on a new pass.
        nombre_d_evenements_enregistres = 0
        if obj is not None:
            nombre_d_evenements_enregistres = obj.evenements_du_pass.count()
        return max(0, 2 - nombre_d_evenements_enregistres)

    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_add_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


def synchroniser_le_produit_pass(produit_pass):
    """
    Aligne un pass enregistré sur ses événements : le tarif prend la somme des prix (le
    minimum, s'il est à prix libre), et le produit n'est rattaché qu'aux événements du pass.
    / Aligns a saved pass: price = sum, attached to its events only.

    LOCALISATION : Administration/admin/products.py

    Hors de la classe admin : Unfold enveloppe les méthodes d'un ModelAdmin.
    / Module-level: Unfold wraps ModelAdmin methods.

    :return: dict avec "prix_du_pass", "evenements_ajoutes", "evenements_retires"
    """
    prix_du_pass = produit_pass.prix_total_du_pass()

    # update() : écrit le prix sans repasser par la validation du formulaire de tarif.
    # / update(): writes the price without the price form validation.
    produit_pass.prices.filter(archived=False).update(prix=prix_du_pass)

    evenements_du_pass = []
    for ligne_du_pass in produit_pass.lignes_du_pass():
        evenements_du_pass.append(ligne_du_pass.evenement)

    evenements_ajoutes = []
    for evenement in evenements_du_pass:
        if not evenement.products.filter(pk=produit_pass.pk).exists():
            evenement.products.add(produit_pass)
            evenements_ajoutes.append(evenement)

    evenements_retires = []
    for evenement in Event.objects.filter(products=produit_pass):
        if evenement not in evenements_du_pass:
            evenement.products.remove(produit_pass)
            evenements_retires.append(evenement)

    return {
        "prix_du_pass": prix_du_pass,
        "evenements_ajoutes": evenements_ajoutes,
        "evenements_retires": evenements_retires,
    }


def compter_les_tarifs_envoyes(donnees_du_formulaire):
    """
    Compte les tarifs de l'inline envoyé qui ne sont pas cochés « supprimer ».
    / Counts the submitted inline prices not marked for deletion.

    LOCALISATION : Administration/admin/products.py

    :return: dict avec "gardes" (tarifs non supprimés), "nouveaux" et "a_prix_libre" (parmi
        eux, ceux pas encore enregistrés et ceux à prix libre), "deja_enregistres" (INITIAL_FORMS)
    """
    nombre_de_tarifs_deja_enregistres = int(donnees_du_formulaire.get("prices-INITIAL_FORMS", 0))
    nombre_de_formulaires_de_tarif = int(donnees_du_formulaire.get("prices-TOTAL_FORMS", 0))
    nombre_de_tarifs_gardes = 0
    nombre_de_nouveaux_tarifs = 0
    nombre_de_tarifs_a_prix_libre = 0
    for numero_du_tarif in range(nombre_de_formulaires_de_tarif):
        nom_du_tarif = donnees_du_formulaire.get(f"prices-{numero_du_tarif}-name", "")
        tarif_a_supprimer = donnees_du_formulaire.get(f"prices-{numero_du_tarif}-DELETE") == "on"
        if nom_du_tarif and not tarif_a_supprimer:
            nombre_de_tarifs_gardes += 1
            if numero_du_tarif >= nombre_de_tarifs_deja_enregistres:
                nombre_de_nouveaux_tarifs += 1
            if donnees_du_formulaire.get(f"prices-{numero_du_tarif}-free_price") == "on":
                nombre_de_tarifs_a_prix_libre += 1
    return {
        "gardes": nombre_de_tarifs_gardes,
        "nouveaux": nombre_de_nouveaux_tarifs,
        "a_prix_libre": nombre_de_tarifs_a_prix_libre,
        "deja_enregistres": nombre_de_tarifs_deja_enregistres,
    }


def verifier_qu_il_reste_un_tarif(tarifs_envoyes, categorie):
    """
    Refuse d'enregistrer un produit sans tarif. Un tarif coché « supprimer » ne compte
    pas : sinon on pourrait enregistrer un produit en supprimant son dernier tarif.
    Exception : un produit gratuit qu'on crée, dont le tarif à 0 € est créé par le signal
    post_save_Product.
    / Refuses a product without a non-deleted price (except a new free product).

    LOCALISATION : Administration/admin/products.py
    Appelée par ProductAdminCustomForm.clean (billets, pass, ressources, adhésions).
    """
    nouveau_produit_gratuit = categorie == Product.FREERES and tarifs_envoyes["deja_enregistres"] == 0
    if tarifs_envoyes["gardes"] == 0 and not nouveau_produit_gratuit:
        raise forms.ValidationError(_("Please add at least one rate to this product."))


class TicketProductForm(ProductAdminCustomForm):
    """Formulaire produit restreint aux types billetterie.
    Product form restricted to ticket types."""

    class Meta(ProductAdminCustomForm.Meta):
        model = TicketProduct

    categorie_article = forms.ChoiceField(
        choices=[
            (Product.BILLET, _("Ticket booking")),
            (Product.FREERES, _("Free booking")),
        ],
        widget=UnfoldAdminSelectWidget(),
        label=_("Product type"),
    )


class PassPriceInlineForm(TicketPriceInlineForm):
    """
    Tarif d'un pass : libellés adaptés à un pass, et prix posé par le serveur.
    / Pass price: pass labels, price set by the server.

    LOCALISATION : Administration/admin/products.py
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if "stock" in self.fields:
            self.fields["stock"].label = _("Nombre maximum de pass")
            self.fields["stock"].help_text = _(
                "Tous événements confondus. Vide : pas de limite, en dehors des places "
                "de chaque événement."
            )
        if "max_per_user" in self.fields:
            self.fields["max_per_user"].label = _("Maximum de pass par personne")
            self.fields["max_per_user"].help_text = _("Vide : pas de limite.")
        if "free_price" in self.fields:
            self.fields["free_price"].help_text = _(
                "Le prix ci-contre est le minimum. Chaque événement reçoit son prix dans le "
                "pass, puis le reste du montant payé est partagé à parts égales."
            )
        if "reward_on_ticket_scanned" in self.fields:
            self.fields["reward_on_ticket_scanned"].help_text = _(
                "Le portefeuille est crédité à chaque billet scanné : un pass de 2 "
                "événements crédite 2 fois."
            )

    def save(self, commit=True):
        # Le prix n'est pas dans le formulaire : synchroniser_le_produit_pass le pose
        # après l'enregistrement. La base exige une valeur pour un nouveau tarif.
        # / The price is not in the form; the sync sets it. The DB needs a value now.
        if self.instance.prix is None:
            self.instance.prix = Decimal("0")
        return super().save(commit=commit)


class PassPriceInline(TicketPriceInline):
    """
    Le tarif unique d'un pass. Le prix est la somme des prix par événement : affiché, pas
    saisi (c'est le minimum si le tarif est à prix libre). Pas d'ordre. Pour un tarif
    adhérent, on crée un second pass.
    / The single pass price: shown, not typed (the minimum for a free price).

    LOCALISATION : Administration/admin/products.py
    """

    form = PassPriceInlineForm
    readonly_fields = ("prix",)
    # Un seul tarif : le lien d'ajout disparaît dès qu'il existe. PassProductForm.clean
    # refuse aussi un second tarif envoyé quand même.
    # / One price: the add link disappears once it exists; the form also refuses a second.
    max_num = 1

    def get_extra(self, request, obj=None, **kwargs):
        # Une ligne vierge tant que le pass n'a pas de tarif.
        # / One blank row while the pass has no price.
        if obj is not None and obj.prices.filter(archived=False).exists():
            return 0
        return 1

    fields = (
        "name",
        ("prix", "free_price"),
        ("stock", "max_per_user"),
        "adhesions_obligatoires",
        "vendu_seulement_accompagne",
        "instruction_au_scan",
        "publish",
        "reward_on_ticket_scanned",
        ("fedow_reward_asset", "fedow_reward_amount"),
    )


class PassProductForm(ProductAdminCustomForm):
    """
    Formulaire d'un pass : payant (billet) ou gratuit (réservation gratuite).
    Règles : un seul tarif, et au moins 2 événements avec leur prix.
    / Pass form: one price, at least 2 events with their price.

    LOCALISATION : Administration/admin/products.py
    """

    class Meta(ProductAdminCustomForm.Meta):
        model = PassProduct

    categorie_article = forms.ChoiceField(
        choices=[
            (Product.BILLET, _("Ticket booking")),
            (Product.FREERES, _("Free booking")),
        ],
        widget=UnfoldAdminSelectWidget(),
        label=_("Product type"),
    )

    def clean(self):
        # Les événements d'abord, avant super().clean() qui vérifie déjà un tarif : le
        # formulaire s'arrête au premier refus. On lit l'inline envoyé, pas la base : il
        # contient les lignes ajoutées ou supprimées dans ce même enregistrement.
        # / Events first (first refusal wins), read from the submitted inline, not the DB.
        nombre_d_evenements_du_pass = 0
        nombre_de_formulaires_d_evenement = int(self.data.get("evenements_du_pass-TOTAL_FORMS", 0))
        for numero_de_la_ligne in range(nombre_de_formulaires_d_evenement):
            evenement_de_la_ligne = self.data.get(f"evenements_du_pass-{numero_de_la_ligne}-evenement", "")
            prix_de_la_ligne = self.data.get(f"evenements_du_pass-{numero_de_la_ligne}-prix", "")
            ligne_a_supprimer = self.data.get(f"evenements_du_pass-{numero_de_la_ligne}-DELETE") == "on"
            if evenement_de_la_ligne and prix_de_la_ligne != "" and not ligne_a_supprimer:
                nombre_d_evenements_du_pass += 1
        if nombre_d_evenements_du_pass < 2:
            raise forms.ValidationError(
                _("Un pass doit couvrir au moins 2 événements, chacun avec son prix dans le pass.")
            )

        resultat_du_formulaire_de_base = super().clean()

        categorie = self.cleaned_data.get("categorie_article")
        tarifs_envoyes = compter_les_tarifs_envoyes(self.data)
        if tarifs_envoyes["gardes"] > 1:
            raise forms.ValidationError(
                _("Un pass n'a qu'un seul tarif : son prix est la somme des prix par événement.")
            )

        if categorie == Product.FREERES and tarifs_envoyes["a_prix_libre"] > 0:
            raise forms.ValidationError(_("Un pass gratuit ne peut pas être à prix libre."))

        # Pass gratuit : le signal post_save_Product lui crée son tarif à 0 €. Un tarif
        # ajouté ici en ferait un second.
        # / Free pass: the Product signal creates its 0 € price; another would be a second.
        if categorie == Product.FREERES and tarifs_envoyes["nouveaux"] > 0:
            raise forms.ValidationError(
                _("Un pass gratuit reçoit son tarif à 0 € automatiquement : n'en ajoutez pas.")
            )

        return resultat_du_formulaire_de_base


class MembershipProductForm(ProductAdminCustomForm):
    """Formulaire produit force en mode adhesion.
    Product form forced to membership mode.
    Le champ categorie_article est cache et pre-rempli."""

    class Meta(ProductAdminCustomForm.Meta):
        model = MembershipProduct

    categorie_article = forms.ChoiceField(
        choices=[
            (Product.ADHESION, _("Subscription or membership")),
        ],
        widget=forms.HiddenInput(),
        label=_("Product type"),
        initial=Product.ADHESION,
    )

    def clean(self):
        # Récupère le nombre de formulaires de prix dans l'inline
        prices_form_number = int(self.data.get("prices-TOTAL_FORMS"))

        # Itère sur ces formulaires, et vérifie s'il y a au moins un prix publié.
        product_has_published_price = False
        for i in range(0, prices_form_number):

            # Vérifie si le prix est publié, et qu'il n'est pas en train de se faire supprimer.
            # Un prix publié, mais qui se fait supprimer n'aurait pas d'intéret
            price_is_publish = self.data.get(f"prices-{i}-publish", None)
            price_must_be_deleted = self.data.get(f"prices-{i}-DELETE", None)
            if price_is_publish == 'on' and not price_must_be_deleted == 'on':
                product_has_published_price = True
                break

        # S'il n'y a pas de prix publié, raise une erreur
        if not product_has_published_price:
            raise forms.ValidationError(_("Votre produit d'adhésion doit avoir au moins un tarif publié (un tarif gratuit fonctionne)."))

        return super().clean()


@admin.register(TicketProduct, site=staff_admin_site)
class TicketProductAdmin(ProductAdmin):
    """Vue admin filtree : uniquement les produits billetterie (Billet, Reservation gratuite).
    Filtered admin view: only ticket products (Ticket booking, Free booking)."""

    form = TicketProductForm
    inlines = [TicketPriceInline, ProductFormFieldInline]

    list_filter = ["publish", ArchiveFilter]  # categorie_article inutile, deja filtre

    # Onglet « Badges » (app openbadge), seulement si le module est actif.
    # / "Badges" tab (openbadge app), only when the module is on.
    def get_inlines(self, request, obj):
        return inlines_avec_l_onglet_badges(
            super().get_inlines(request, obj), BadgesDuProduitInline
        )


@admin.register(PassProduct, site=staff_admin_site)
class PassProductAdmin(ProductAdmin):
    """
    Page admin « Pass » : un produit billet qui couvre plusieurs événements.
    / "Pass" admin page: a ticket product covering several events.

    LOCALISATION : Administration/admin/products.py
    """

    form = PassProductForm
    # Les événements d'abord : le prix du tarif en découle.
    # / Events first: the price derives from them.
    inlines = [EvenementDuPassInline, PassPriceInline, ProductFormFieldInline]

    list_filter = ["publish", ArchiveFilter]

    # Sans les champs réservés aux adhésions : descriptions, texte du bouton d'adhésion,
    # lien vers les mentions légales. Sans le maximum par personne du produit : celui du
    # tarif unique dit la même chose. L'image sert à la tuile de caisse et à Stripe.
    # / Without membership-only fields nor the product max per person (the price one says
    # the same). The image is used by the POS tile and Stripe.
    fieldsets = (
        (
            _("General"),
            {
                "fields": (
                    "name",
                    "categorie_article",
                    "tva",
                    "img",
                    "poids",
                    "publish",
                    "archive",
                ),
            },
        ),
    )

    # Onglet « Badges » (app openbadge), seulement si le module est actif.
    # / "Badges" tab (openbadge app), only when the module is on.
    def get_inlines(self, request, obj):
        return inlines_avec_l_onglet_badges(
            super().get_inlines(request, obj), BadgesDuProduitInline
        )

    def save_model(self, request, obj, form, change):
        # Le formulaire n'a pas de case : un produit enregistré ici est toujours un pass.
        # Le maximum par personne vit sur le tarif : on vide celui du produit, qui ne
        # s'affiche plus et limiterait sans qu'on le voie.
        # / Always a pass. The max per person lives on the price: clear the hidden product one.
        obj.est_un_pass = True
        obj.max_per_user = None
        super().save_model(request, obj, form, change)

    def save_related(self, request, form, formsets, change):
        """
        Aligne le pass (synchroniser_le_produit_pass) APRÈS super() : Django réécrit les
        M2M et les inlines pendant super().save_related().
        / Align the pass AFTER super(): Django rewrites M2M and inlines there.
        """
        super().save_related(request, form, formsets, change)

        resultat = synchroniser_le_produit_pass(form.instance)
        messages.info(
            request,
            _("Prix du pass : %(prix)s € (somme des prix par événement).")
            % {"prix": resultat["prix_du_pass"]},
        )
        for evenement in resultat["evenements_ajoutes"]:
            messages.info(
                request,
                _("Le pass est maintenant proposé sur « %(evenement)s ».") % {"evenement": evenement},
            )
        for evenement in resultat["evenements_retires"]:
            messages.warning(
                request,
                _("Le pass n'est plus proposé sur « %(evenement)s ».") % {"evenement": evenement},
            )


@admin.register(MembershipProduct, site=staff_admin_site)
class MembershipProductAdmin(HelpDisplayMixin, ProductAdmin):
    """Vue admin filtree : uniquement les produits adhesion.
    Filtered admin view: only membership products."""

    form = MembershipProductForm
    inlines = [MembershipPriceInline, ProductFormFieldInline]
    # Copie des fieldsets de ProductAdmin, plus trois champs qui ne servent qu'aux
    # adhésions : le texte du mail d'adhésion, le texte du bouton d'adhésion et le lien
    # vers les mentions légales. Une modification de ProductAdmin.fieldsets n'arrive donc
    # PAS ici toute seule : la reporter à la main.
    # Le formulaire est construit à partir de ces fieldsets : pas besoin d'ajouter les
    # champs dans MembershipProductForm.Meta.fields.
    # / Copy of ProductAdmin.fieldsets plus three membership-only fields.
    # A change to ProductAdmin.fieldsets must be copied here by hand.
    fieldsets = (
        (
            _("General"),
            {
                "fields": (
                    "name",
                    "categorie_article",
                    "tva",
                    "img",
                    "poids",
                    "short_description",
                    "long_description",
                    "additional_text_in_membership_mail",
                    "max_per_user",
                    "validate_button_text",
                    "legal_link",
                    "publish",
                    "archive",
                ),
            },
        ),
    )
    # change_form_after_template + changeform_view : herites de ProductAdmin (base)
    # / change_form_after_template + changeform_view: inherited from ProductAdmin (base)

    list_help_text = HELP_MESSAGES_DICT["ADHESION_PRODUIT"]["list_help_text"]
    list_help_url = HELP_MESSAGES_DICT["ADHESION_PRODUIT"]["list_help_url"]

    changeform_help_text = HELP_MESSAGES_DICT["ADHESION_PRODUIT"]["changeform_help_text"]
    changeform_help_url = HELP_MESSAGES_DICT["ADHESION_PRODUIT"]["changeform_help_url"]

    list_filter = ["publish", ArchiveFilter]  # categorie_article inutile, deja filtre

    # Onglet « Badges » (app openbadge), seulement si le module est actif.
    # / "Badges" tab (openbadge app), only when the module is on.
    def get_inlines(self, request, obj):
        return inlines_avec_l_onglet_badges(
            super().get_inlines(request, obj), BadgesDuProduitInline
        )


class ResourceProductForm(ProductAdminCustomForm):
    """Formulaire produit force en mode Ressource.
    Product form forced to resource mode.
    Le champ categorie_article est cache et pre-rempli."""

    class Meta(ProductAdminCustomForm.Meta):
        model = ResourceProduct

    categorie_article = forms.ChoiceField(
        choices=[
            (Product.RESOURCE, _("Ressources")),
        ],
        widget=forms.HiddenInput(),
        label=_("Product type"),
        initial=Product.RESOURCE,
    )


@admin.register(ResourceProduct, site=staff_admin_site)
class ResourceProductAdmin(ProductAdmin):
    """Vue admin filtree : uniquement les produits resources.
    Filtered admin view: only resources products."""

    form = ResourceProductForm
    inlines = [ResourcePriceInline, ProductFormFieldInline]
    # change_form_after_template + changeform_view : herites de ProductAdmin (base)
    # / change_form_after_template + changeform_view: inherited from ProductAdmin (base)

    # Seuls les champs que la réservation lit. Le nom, la description et l'image
    # affichés au public sont ceux de la ressource (booking.Resource), pas du produit.
    # Publié, poids, max par utilisateur, texte du bouton, lien légal : rien ne les lit.
    # categorie_article reste dans le formulaire (champ caché) : il fixe RESOURCE.
    # / Only the fields booking reads. Public name, description and image come from
    # the Resource. categorie_article stays as a hidden field: it sets RESOURCE.
    fieldsets = (
        (
            _("General"),
            {
                "fields": (
                    "name",
                    "categorie_article",
                    "tva",
                    "archive",
                ),
            },
        ),
    )
    list_display = ("name",)
    ordering = ("name",)
    list_filter = [ArchiveFilter]  # categorie_article inutile, deja filtre
    # Pas de get_queryset : ResourceProduct.objects (ResourceProductManager) filtre deja.
    # / No get_queryset: ResourceProduct.objects (ResourceProductManager) already filters.


# ---------------------------------------------------------------------------
# POSProduct — proxy pour les produits de caisse (methode_caisse IS NOT NULL)
# Meme pattern que TicketProductAdmin / MembershipProductAdmin.
# / POS products proxy admin. Same pattern as Ticket/Membership proxy admins.
# ---------------------------------------------------------------------------

# FROM V2 : TO ADD WHEN POS AND LABOUTIK
#
def _ecrire_les_aides_categorie_tva_et_prix_d_achat(formulaire):
    """
    Écrit les textes d'aide communs à un article de caisse et à un article pour
    tireuse connectée : catégorie, TVA, prix d'achat.
    / Writes the help texts shared by POS items and connected-tap items.

    LOCALISATION : Administration/admin/products.py
    Appelée par POSProductForm.__init__ et FutProductForm.__init__.

    Écrites ici et pas dans le modèle : changer un help_text du modèle créerait une
    migration. Un champ n'existe que si le fieldset de l'admin le demande.
    / Written here, not in the model, to avoid a migration.
    """
    if "categorie_pos" in formulaire.fields:
        formulaire.fields["categorie_pos"].help_text = _(
            "Range l'article dans la caisse et dans les rapports de vente. Si vous "
            "tenez une comptabilité, la catégorie donne aussi son compte comptable "
            "à l'article."
        )

    if "tva" in formulaire.fields:
        formulaire.fields["tva"].help_text = _(
            "TVA appliquée à la vente de cet article. Vide : l'article prend la TVA de "
            "sa catégorie quand vous enregistrez. Si la catégorie n'en a pas : TVA par "
            "défaut du lieu. Pour changer d'un coup la TVA de tous les articles d'une "
            "catégorie : bouton « Synchroniser la TVA » sur la fiche de la catégorie."
        )

    if "prix_achat" in formulaire.fields:
        formulaire.fields["prix_achat"].help_text = _(
            "Prix auquel vous achetez cet article, en centimes, par unité de "
            "vente (kg, litre, pièce). Il sert à calculer le bénéfice. "
            "0 = inconnu. Le prix de vente se règle plus bas, dans les tarifs."
        )


def _prendre_la_tva_de_la_categorie_si_vide(request, article):
    """
    Un article sans TVA prend celle de sa catégorie. Une TVA déjà choisie n'est jamais
    remplacée. À appeler AVANT l'enregistrement de l'article.
    / An item without VAT takes its category's. A chosen VAT is never replaced.
    Call BEFORE saving the item.

    LOCALISATION : Administration/admin/products.py
    Appelée par POSProductAdmin.save_model et FutProductAdmin.save_model.
    Hors des classes admin : Unfold enveloppe les méthodes d'un ModelAdmin.

    La vente ne lit jamais la TVA de la catégorie (taux_de_tva_du_produit,
    laboutik/plan_comptable.py) : il faut donc l'écrire sur l'article.
    / A sale never reads the category's VAT, so it must be written on the item.
    """
    if article.tva is not None:
        return
    if article.categorie_pos is None or article.categorie_pos.tva is None:
        return

    article.tva = article.categorie_pos.tva
    messages.info(
        request,
        _("TVA de %(taux)s %% reprise de la catégorie « %(categorie)s ».")
        % {
            "taux": article.tva.tva_rate,
            "categorie": article.categorie_pos.name,
        },
    )


class POSProductForm(ChampsStockFicheProduitMixin, ProductAdminCustomForm):
    """Formulaire produit pour les articles de caisse.
    Product form for POS items.
    Le champ categorie_article est cache (pas pertinent en caisse).
    Les champs stock_* de la section Stock viennent de ChampsStockFicheProduitMixin
    (Administration/admin/stock_fiche_produit.py).
    LOCALISATION : Administration/admin/products.py"""

    class Meta(ProductAdminCustomForm.Meta):
        model = POSProduct

    # En caisse, pas de categorie_article billetterie/adhesion :
    # on cache le champ et on met NONE par defaut.
    # / At POS, no ticket/membership category: hide the field, default to NONE.
    categorie_article = forms.ChoiceField(
        choices=[
            (Product.NONE, _("Select a category")),
        ],
        widget=forms.HiddenInput(),
        label=_("Product type"),
        initial=Product.NONE,
        required=False,
    )

    # Méthode de caisse : champ caché. Pour l'instant, l'admin ne crée que des
    # articles « Vente ». La valeur envoyée par le navigateur est ignorée :
    # clean_methode_caisse() décide seul. Le champ reste dans le formulaire
    # (caché) car Alpine.js lit sa valeur pour afficher « Rembourse la consigne »
    # (voir conditional_fields de POSProductAdmin).
    # / POS method: hidden field. The admin only creates "Sale" items for now.
    #   The posted value is ignored: clean_methode_caisse() decides.
    methode_caisse = forms.ChoiceField(
        choices=Product.METHODE_CAISSE_CHOICES,
        widget=forms.HiddenInput(),
        label=_("POS method"),
        initial=Product.VENTE,
        required=False,
    )

    # --- Champs d'affichage POS / POS display fields ---

    # Couleur du fond : pastilles de la palette pastel uniquement.
    # La couleur du texte n'est pas un champ : clean() l'écrit (foncé sur pastel).
    # / Background: pastel palette swatches only. Text color is not a field:
    # clean() writes it (dark on pastel).
    couleur_fond_pos = forms.CharField(
        max_length=7,
        required=False,
        label=_("POS background color"),
        help_text=_(
            "Couleur du bouton en caisse. Le texte s'affiche en foncé. "
            "Aucune : le bouton prend la couleur de sa catégorie."
        ),
        widget=CouleurFondPastelWidget(
            libelle_aucune=_("Aucune (couleur de la catégorie)")
        ),
    )

    # Icône avec sélecteur visuel Material Symbols
    # Icon with visual Material Symbols picker
    icon_pos = forms.ChoiceField(
        choices=[("", _("— Aucune icône —"))] + list(ICON_POS),
        required=False,
        label=_("POS icon"),
        help_text=_(
            "Si une image produit est définie ci-dessous, elle sera affichée à la place de cette icône. / If a product image is set below, it will be displayed instead of this icon."
        ),
        widget=IconPickerWidget(),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        _ecrire_les_aides_categorie_tva_et_prix_d_achat(self)

        # « Rembourse la consigne » : seuls les articles de caisse ordinaires (méthode
        # « Vente ») peuvent être une consigne remboursée. INDISPENSABLE : le queryset
        # du champ VALIDE la valeur postée, la liste affichée n'est qu'un confort.
        # Le champ n'existe que si le fieldset de l'admin le demande.
        # / Only ordinary sale items can be the refunded deposit. The queryset VALIDATES
        #   the posted value.
        if "consigne_remboursee" in self.fields:
            self.fields["consigne_remboursee"].queryset = Product.objects.filter(
                methode_caisse=Product.VENTE,
            ).order_by("name")

    def clean_categorie_article(self):
        """Pas de validation de categorie pour les produits POS.
        No category validation for POS products."""
        return self.cleaned_data.get("categorie_article", Product.NONE)

    def clean_methode_caisse(self):
        """La méthode de caisse ne vient jamais du navigateur.
        Nouvel article : toujours « Vente ». Article existant : sa méthode reste
        celle enregistrée en base, elle ne peut pas changer depuis l'admin.
        / The POS method never comes from the browser. New item: always "Sale".
        Existing item: keeps its stored method."""
        # _state.adding et pas « not self.instance.pk » : la clé UUID a une
        # valeur par défaut, elle existe donc déjà avant l'enregistrement.
        # / _state.adding, not "not pk": the UUID pk has a default value.
        article_en_creation = self.instance._state.adding
        if article_en_creation:
            return Product.VENTE
        return self.instance.methode_caisse

    def clean_couleur_fond_pos(self):
        """Le fond est écrit dans le CSS de la caisse : #rrggbb ou vide.
        / The background is written into the POS CSS: #rrggbb or empty."""
        return _valider_couleur_hexadecimale(self.cleaned_data.get("couleur_fond_pos"))

    def clean(self):
        """Valide, puis écrit la couleur du texte d'après le fond choisi.
        / Validates, then writes the text color from the chosen background."""

        # On saute la validation de ProductAdminCustomForm (pas de tarif obligatoire en caisse)
        # Skip ProductAdminCustomForm validation (no mandatory price at POS)
        cleaned = super(ProductAdminCustomForm, self).clean()

        # couleur_texte_pos n'est pas un champ du formulaire : on l'écrit
        # directement sur l'instance, qui sera enregistrée avec le reste.
        # / couleur_texte_pos is not a form field: write it on the instance.
        self.instance.couleur_texte_pos = couleur_de_texte_pour_un_fond_pastel(
            cleaned.get("couleur_fond_pos"),
            self.instance.couleur_texte_pos,
        )

        # Un « Retour de consigne » rend le prix du gobelet qu'il rembourse. Sans
        # gobelet relié, ou avec un gobelet qui n'a aucun tarif en euros vendable en
        # caisse, la caisse ne sait pas quel prix rendre : on refuse d'enregistrer.
        # La caisse masque aussi la tuile d'un tel retour et refuse de l'encaisser.
        # Le champ n'existe que si le fieldset de l'admin le demande.
        # / A deposit return gives back its cup's price. Without a cup, or with a cup
        #   without a POS-sellable euro price, the product is refused.
        methode_est_un_retour_de_consigne = (
            cleaned.get("methode_caisse") == Product.RETOUR_CONSIGNE
        )
        if methode_est_un_retour_de_consigne and "consigne_remboursee" in self.fields:
            gobelet_rembourse = cleaned.get("consigne_remboursee")
            if gobelet_rembourse is None:
                self.add_error(
                    "consigne_remboursee",
                    _(
                        "Choisissez la consigne que ce retour rembourse (par exemple "
                        "le gobelet). Sans elle, la caisse ne sait pas quel prix rendre."
                    ),
                )
            else:
                # Import local : la règle « tarif en euros vendable » est celle de la
                # caisse (laboutik/views.py), lue au même endroit par les deux.
                # / Local import: the "sellable euro price" rule is the register's.
                from laboutik.views import _tarifs_en_euros_vendables_a_la_caisse

                gobelet_a_un_tarif_en_euros_vendable = (
                    _tarifs_en_euros_vendables_a_la_caisse(gobelet_rembourse).exists()
                )
                if not gobelet_a_un_tarif_en_euros_vendable:
                    self.add_error(
                        "consigne_remboursee",
                        _(
                            "La consigne « %(nom)s » n'a pas de tarif en euros publié "
                            "pour la caisse. Ajoutez-lui un tarif en euros, ou "
                            "choisissez une autre consigne : sinon la caisse ne sait "
                            "pas quel prix rendre."
                        )
                        % {"nom": gobelet_rembourse.name},
                    )

        return cleaned


@admin.register(POSProduct, site=staff_admin_site)
class POSProductAdmin(ProductAdmin):
    """Vue admin filtree : uniquement les produits de caisse (methode_caisse IS NOT NULL).
    Filtered admin view: only POS products (methode_caisse IS NOT NULL).
    LOCALISATION : Administration/admin/products.py"""

    form = POSProductForm
    inlines = [POSPriceInline]
    change_form_after_template = "admin/product/inline_conditional_fields.html"

    # « Rembourse la consigne » n'a de sens que pour un « Retour de consigne » (CR) :
    # le champ est caché pour toute autre méthode de caisse (expression Alpine.js).
    # / "Refunds the deposit" only makes sense for a deposit return (CR).
    conditional_fields = {
        "consigne_remboursee": f"methode_caisse == '{Product.RETOUR_CONSIGNE}'",
    }

    class Media:
        # Champs conditionnels de la section Stock (formulaire principal)
        # / Stock section conditional fields (main form)
        js = ("admin/js/inline_conditional_fields.js",)

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        # Collecte les regles conditionnelles de chaque inline qui en declare
        # / Collect conditional rules from each inline that declares them
        extra_context = extra_context or {}
        regles_conditionnelles = {}
        for inline_class in self.get_inlines(request, None):
            regles_inline = getattr(inline_class, "inline_conditional_fields", None)
            if regles_inline:
                prefixe = inline_class.model._meta.model_name + "s"
                regles_conditionnelles[prefixe] = regles_inline
        # Section Stock : champs cachés tant que « Suivre le stock » n'est pas coché
        # (formulaire principal, pas un inline)
        # / Stock section: fields hidden until "Track stock" is checked (main form)
        regles_conditionnelles[CLE_REGLES_FORMULAIRE_PRINCIPAL] = (
            REGLES_CONDITIONNELLES_SECTION_STOCK
        )
        extra_context["inline_conditional_rules"] = json.dumps(regles_conditionnelles)
        return super().changeform_view(request, object_id, form_url, extra_context)

    def save_related(self, request, form, formsets, change):
        """Apres sauvegarde des inlines : si un tarif a poids_mesure=True
        et que le produit n'a pas de Stock, en creer un vide et NON SUIVI
        (actif=False) : il ne sert qu'a porter l'unite (g).
        Si le Stock existe mais est en unite UN (pieces), avertir.
        / After saving inlines: if a price has poids_mesure=True
        and the product has no Stock, create an empty, untracked one.
        If Stock exists but uses UN (pieces), warn."""
        super().save_related(request, form, formsets, change)
        produit = form.instance

        # Verifier si un tarif poids_mesure existe pour ce produit
        # / Check if a weight-based price exists for this product
        a_tarif_poids = produit.prices.filter(poids_mesure=True).exists()
        if not a_tarif_poids:
            return

        # Verifier si le produit a deja un Stock
        # / Check if the product already has a Stock
        from inventaire.models import Stock, UniteStock

        try:
            stock_existant = produit.stock_inventaire
            # Verifier que l'unite n'est pas UN (pieces)
            # / Check that the unit is not UN (pieces)
            if stock_existant.unite == UniteStock.UN:
                messages.warning(
                    request,
                    _(
                        "Warning: the stock unit is 'Pieces' (UN). "
                        "Weight/volume sales require grams (GR) or centiliters (CL). "
                        "Please change the unit in the stock settings."
                    ),
                )
        except Exception:
            # Pas de stock → en creer un vide en grammes
            # / No stock → create an empty one in grams
            # Le stock créé ici n'est PAS suivi (actif=False) : il porte l'unité
            # (g ou cl) des ventes au poids/volume, sans décompte. Si « Suivre le
            # stock » était coché, enregistrer_section_stock (save_model, avant
            # save_related) a déjà créé un stock suivi et on n'arrive pas ici.
            # / The stock created here is NOT tracked: it carries the weight/volume
            # unit only. A checked "Track stock" already created a tracked one.
            Stock.objects.create(
                product=produit,
                quantite=0,
                unite=UniteStock.GR,
                seuil_alerte=0,
                autoriser_vente_hors_stock=True,
                actif=False,
            )
            messages.info(
                request,
                _(
                    "Unité de vente enregistrée en grammes. Le stock n'est pas "
                    "suivi : pour le compter, utilisez « Suivre le stock » dans "
                    "la section Stock."
                ),
            )

    fieldsets = (
        (
            _("General"),
            {
                "fields": (
                    "name",
                    "categorie_article",
                    "methode_caisse",
                    "consigne_remboursee",
                    "categorie_pos",
                    "tva",
                    "prix_achat",
                ),
            },
        ),
        (
            _("POS display"),
            {
                "fields": (
                    "couleur_fond_pos",
                    "icon_pos",
                    "img",
                    "poids",
                ),
            },
        ),
        # (_('POS options'), {
        #     'fields': (
        #         'fractionne',
        #         'besoin_tag_id',
        #     ),
        # }),
        (
            _("Publication"),
            {
                "fields": (
                    "publish",
                    "archive",
                ),
            },
        ),
    )

    # Colonne Stock : badge coloré, clic = section Stock de la fiche
    # (Administration/admin/stock_fiche_produit.py)
    # / Stock column: colored badge, click = product Stock section
    list_display = (
        "name",
        "methode_caisse",
        "categorie_pos",
        display_stock_produit_caisse,
        "publish",
        "poids",
    )

    # Filtre en liste déroulante avec recherche (Unfold), envoyé par le bouton « Filtrer ».
    # Une liste de liens devient illisible dès qu'il y a beaucoup de choix.
    # / Searchable dropdown filter (Unfold), sent by the "Filter" button.
    list_filter = [
        # Cache les articles archivés, sauf si on les demande dans le filtre.
        # / Hides archived products unless the filter asks for them.
        ArchiveFilter,
        "publish",
        ("methode_caisse", ChoicesDropdownFilter),
        ("categorie_pos", RelatedDropdownFilter),
        EtatStockFilter,
    ]
    search_fields = ["name"]

    def get_fieldsets(self, request, obj=None):
        # Ajoute la section Stock à la fin (réglages + opérations)
        # / Appends the Stock section (settings + operations)
        return self.fieldsets + (fieldset_section_stock(obj),)

    def get_readonly_fields(self, request, obj=None):
        # Le panneau d'opérations n'existe que si le produit a déjà un stock
        # / The operations panel only exists when the product already has a stock
        champs_lecture_seule = list(super().get_readonly_fields(request, obj))
        if stock_du_produit_ou_none(obj) is not None:
            champs_lecture_seule.append(panneau_operations_stock)
        return champs_lecture_seule

    def save_model(self, request, obj, form, change):
        # 1. TVA vide : celle de la catégorie  2. Enregistre le produit
        # 3. Applique la section Stock
        # / 1. Empty VAT: the category's  2. Save  3. Apply the Stock section
        _prendre_la_tva_de_la_categorie_si_vide(request, obj)
        super().save_model(request, obj, form, change)
        enregistrer_section_stock(request, obj, form.cleaned_data)

    def get_queryset(self, request):
        # Uniquement les produits avec une methode de caisse definie.
        # select_related : la colonne Stock ne fait pas une requête par ligne.
        # / Only products with a POS method set. select_related avoids N+1.
        qs = super().get_queryset(request)
        return qs.select_related(
            "stock_inventaire"
        )


# ---------------------------------------------------------------------------
# FutProduct — proxy pour les produits de type fut (tireuses connectees)
# Meme pattern que POSProductAdmin avec couleurs, icone, image.
# / Keg products proxy admin. Same pattern as POS proxy admin.
# ---------------------------------------------------------------------------


# Couleurs proposées pour l'accent de l'écran de la tireuse.
# C'est la palette « Létireuz » : 11 couleurs vives, un seul niveau chacune.
# On n'utilise QUE ces couleurs. On n'invente pas de variante.
# Le nom du design token est noté à droite de chaque couleur.
# Cette palette n'a aucun lien avec la palette pastel (--color-{teinte}-{100|200|300}).
# Les codes sont en minuscules : le widget compare la couleur du fût en minuscules.
#
# Contraste du texte blanc sur ces couleurs : entre 2,9:1 et 5:1.
# Le blanc n'est bien lisible qu'en gros caractères gras (≥ 18,66 px gras ou ≥ 24 px).
# Seuls violet, brown et indigo dépassent 4,5:1 avec le blanc.
# / "Létireuz" palette: 11 vivid colors, use only these. Token name on the right.
# White text contrast is 2.9–5:1: white is only readable as large bold text.
COULEURS_ACCENT = [
    ("#0f96f0", _("Bleu")),
    ("#009eb3", _("Sarcelle")),
    ("#884dff", _("Violet")),
    ("#00a84c", _("Vert")),
    ("#ff589f", _("Rose")),
    ("#a89500", _("Olive")),
    ("#9d6401", _("Brun")),
    ("#fa6000", _("Orange")),
    ("#fd2629", _("Rouge")),
    ("#2ca300", _("Citron vert")),
    ("#5757ff", _("Indigo")),
]


class CouleurAccentTireuseWidget(forms.Widget):
    """Choix de la couleur d'accent de l'écran de la tireuse, en pastilles.
    Chaque pastille est un bouton radio : pas de JS, et la pastille choisie
    est mise en évidence en CSS (:checked). Pas de sélecteur libre.
    Si le fût a déjà une couleur hors de la liste, elle est gardée et
    proposée en premier (« Couleur actuelle »), pour ne rien perdre.
    / Tap screen accent color as radio swatches: no JS, CSS :checked shows
    the selection. A current color outside the list is kept and offered first.
    LOCALISATION : Administration/admin/products.py
    Template : Administration/templates/admin/product/widget_couleur_accent.html"""

    template_name = "admin/product/widget_couleur_accent.html"

    def get_context(self, name, value, attrs):
        context = super().get_context(name, value, attrs)

        # Couleur actuelle du fût, en minuscules pour la comparer à la liste
        # / Current keg color, lowercased to compare with the list
        couleur_actuelle = (value or "").strip().lower()

        codes_des_couleurs_proposees = []
        for code_couleur, _nom in COULEURS_ACCENT:
            codes_des_couleurs_proposees.append(code_couleur)

        couleur_actuelle_hors_liste = ""
        if couleur_actuelle and couleur_actuelle not in codes_des_couleurs_proposees:
            couleur_actuelle_hors_liste = couleur_actuelle

        context["couleur_actuelle"] = couleur_actuelle
        context["couleur_actuelle_hors_liste"] = couleur_actuelle_hors_liste
        context["couleurs_proposees"] = COULEURS_ACCENT
        return context


class FutProductForm(ChampsStockFicheProduitMixin, ProductAdminCustomForm):
    """Formulaire produit pour les futs de tireuse.
    Le champ categorie_article est cache et force a FUT.
    Memes champs visuels que POSProductForm (palette, couleurs, icone).
    / Product form for beer kegs.
    categorie_article is hidden and forced to FUT.
    Same visual fields as POSProductForm (palette, colors, icon).
    Section Stock : voir ChampsStockFicheProduitMixin. Un fût se compte en centilitres.
    LOCALISATION : Administration/admin/products.py"""

    # Un fût se compte en centilitres / A keg is counted in centiliters
    unite_stock_par_defaut = UniteStock.CL

    class Meta(ProductAdminCustomForm.Meta):
        model = FutProduct

    # Categorie forcee a FUT — cachee dans le formulaire
    # / Category forced to FUT — hidden in the form
    categorie_article = forms.ChoiceField(
        choices=[
            (Product.FUT, _("Keg (connected tap)")),
        ],
        widget=forms.HiddenInput(),
        label=_("Product type"),
        initial=Product.FUT,
    )

    # --- Champs d'affichage POS / POS display fields ---

    # Palette de couleurs predefinie (champ formulaire uniquement, non sauvegarde directement)
    # / Pre-defined color palette (form-only field, not saved directly to the model)
    palette_pos = forms.ChoiceField(
        choices=[("", _("— Aucune palette —"))]
        + [(key, label) for key, label, _t, _b in PALETTE_POS],
        required=False,
        label=_("Color palette"),
        help_text=_(
            "Choisissez une combinaison de couleurs prête à l'emploi. "
            "Elle remplacera les champs couleur ci-dessous. "
            "/ Choose a ready-to-use color combination. It will override the color fields below."
        ),
        widget=PalettePickerWidget(),
    )

    # Couleur du texte avec selecteur natif
    # / Text color with native picker
    couleur_texte_pos = forms.CharField(
        max_length=7,
        required=False,
        label=_("POS text color"),
        help_text=_("Par défaut, couleur de la catégorie. / Default: category color."),
        widget=UnfoldAdminColorInputWidget(),
    )

    # Couleur du fond avec selecteur natif
    # / Background color with native picker
    couleur_fond_pos = forms.CharField(
        max_length=7,
        required=False,
        label=_("POS background color"),
        help_text=_("Par défaut, couleur de la catégorie. / Default: category color."),
        # Pastilles de couleurs pour l'accent du kiosk (boutons radio)
        # / Color swatches for the kiosk accent (radio buttons)
        widget=CouleurAccentTireuseWidget(),
    )

    # Icone avec selecteur visuel Material Symbols
    # / Icon with visual Material Symbols picker
    icon_pos = forms.ChoiceField(
        choices=[("", _("— Aucune icône —"))] + list(ICON_POS),
        required=False,
        label=_("POS icon"),
        help_text=_(
            "Si une image produit est définie ci-dessous, elle sera affichée à la place de cette icône. "
            "/ If a product image is set below, it will be displayed instead of this icon."
        ),
        widget=IconPickerWidget(),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Libellés adaptés à l'écran de la tireuse.
        # On change seulement le formulaire, pas le verbose_name du modèle :
        # un verbose_name créerait une migration appliquée sur chaque tenant.
        # / Labels matching the tap screen. Form only, not the model's
        # verbose_name (that would create a migration on every tenant).
        libelles_ecran_tireuse = {
            "name": (
                _("Nom de la bière"),
                _("Grand titre de l'écran de la tireuse."),
            ),
            "short_description": (
                _("Brasserie"),
                _("Exemple : « Brasserie de la Loire (42) ». Affiché sous l'étiquette."),
            ),
            "long_description": (
                _("Description de la bière"),
                _("Texte affiché sur l'écran de la tireuse, quand personne ne se sert."),
            ),
            "img": (
                _("Étiquette de la bière"),
                _("Image affichée sur l'écran de la tireuse et en caisse."),
            ),
            "couleur_fond_pos": (
                _("Couleur principale de l'article"),
                _("Couleur principale sur l'écran kiosk de la tireuse."),
            ),
        }
        for nom_du_champ, (libelle, aide) in libelles_ecran_tireuse.items():
            if nom_du_champ in self.fields:
                self.fields[nom_du_champ].label = libelle
                self.fields[nom_du_champ].help_text = aide

        _ecrire_les_aides_categorie_tva_et_prix_d_achat(self)

        # La catégorie est obligatoire sur un article pour tireuse connectée.
        # Son compte comptable ne l'est pas : un lieu peut ne pas tenir de
        # comptabilité.
        # / The category is required here; its accounting code is not.
        if "categorie_pos" in self.fields:
            self.fields["categorie_pos"].required = True
            # Un article de tireuse n'est pas vendu en caisse : l'aide commune
            # parle de la caisse, elle est donc remplacée ici.
            # / Tap items are not sold at the POS: replace the shared help text.
            self.fields["categorie_pos"].help_text = _(
                "Range l'article dans les rapports de vente. Si vous tenez une "
                "comptabilité, la catégorie donne aussi son compte comptable à "
                "l'article."
            )

        instance = kwargs.get("instance")

        # Pre-selection de la palette si les couleurs actuelles correspondent a un preset
        # / Pre-select the palette if the current colors match a preset
        if instance and instance.couleur_texte_pos and instance.couleur_fond_pos:
            for key, _label, text_hex, bg_hex in PALETTE_POS:
                couleurs_correspondent = (
                    instance.couleur_texte_pos.upper() == text_hex.upper()
                    and instance.couleur_fond_pos.upper() == bg_hex.upper()
                )
                if couleurs_correspondent:
                    self.fields["palette_pos"].initial = key
                    break

    def clean_categorie_article(self):
        """Pas de validation de categorie pour les futs.
        No category validation for keg products."""
        return self.cleaned_data.get("categorie_article", Product.FUT)

    def clean_couleur_fond_pos(self):
        """
        La couleur d'accent est écrite dans le CSS du kiosk : on n'accepte
        qu'un code hexadécimal #rrggbb (ou vide = cyan par défaut).
        / The accent color is written into the kiosk CSS: only #rrggbb
        (or empty = default cyan) is accepted.
        """
        return _valider_couleur_hexadecimale(self.cleaned_data.get("couleur_fond_pos"))

    def clean(self):
        """Applique la palette selectionnee sur les champs couleur, puis valide.
        Applies the selected palette to the color fields, then validates."""

        # On saute la validation de ProductAdminCustomForm (pas de tarif obligatoire)
        # / Skip ProductAdminCustomForm validation (no mandatory price)
        cleaned = super(ProductAdminCustomForm, self).clean()

        # Decodage de la palette : si une palette est choisie, elle ecrase les couleurs
        # / Decode palette: if a palette is chosen, it overrides the color fields
        palette_key = cleaned.get("palette_pos")
        if palette_key and palette_key in PALETTE_POS_MAP:
            text_hex, bg_hex = PALETTE_POS_MAP[palette_key]
            cleaned["couleur_texte_pos"] = text_hex
            cleaned["couleur_fond_pos"] = bg_hex

        return cleaned


class FutPriceInlineForm(BasePriceInlineForm):
    """Formulaire d'un tarif de fût : le prix saisi est un prix au litre.
    / Keg price form: the price entered is a price per liter.
    LOCALISATION : Administration/admin/products.py"""

    def clean_prix(self):
        # Un fût n'est vendu qu'en caisse : pas de minimum Stripe (0 à 1 €).
        # / A keg is POS-only: no Stripe minimum.
        return self.cleaned_data.get("prix")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Un fût est toujours vendu au volume : le prix est donc au litre.
        # / A keg is always sold by volume: the price is per liter.
        if "prix" in self.fields:
            self.fields["prix"].label = _("Prix au litre")
            self.fields["prix"].help_text = _(
                "Le client paie le volume réellement servi. "
                "Exemple : 15 € le litre = 3,75 € les 25 cl."
            )


class FutPriceInline(BasePriceInline):
    """Inline tarifs pour les produits fut.
    Un fût est toujours vendu au volume : « vente au poids/volume »
    (poids_mesure) n'est pas affiché, il est forcé à True par
    FutProductAdmin.save_related. La contenance ne sert donc pas non plus.
    / Price inline for keg products. poids_mesure is not shown: it is
    forced to True by FutProductAdmin.save_related. No contenance either.
    LOCALISATION : Administration/admin/products.py"""

    form = FutPriceInlineForm
    fields = ("name", "prix", ("publish", "order"))


class CaracteristiqueDuFutInlineForm(ModelForm):
    """Une ligne du tableau des caractéristiques d'un fût.
    / One row of the keg characteristics table.
    LOCALISATION : Administration/admin/products.py"""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Le champ « ordre » est masqué. Il est rempli par le glisser-déposer.
        # Une ligne neuve le laisse vide : vide veut dire « jamais déplacée ».
        # Avec la valeur 0 du modèle, on la confondrait avec une ligne mise en tête.
        # / A new row leaves "ordre" empty, meaning "never dragged". The model's
        # default 0 would look like a row dragged to the top.
        self.fields["ordre"].required = False
        if self.instance._state.adding:
            self.initial["ordre"] = None


class CaracteristiqueDuFutFormSet(PaginationInlineFormSet):
    """Range les lignes jamais déplacées à la suite des autres.
    / Puts rows that were never dragged after the others.
    LOCALISATION : Administration/admin/products.py"""

    def clean(self):
        super().clean()

        lignes_jamais_deplacees = []
        plus_grand_ordre = -1
        for formulaire in self.forms:
            ordre = getattr(formulaire, "cleaned_data", {}).get("ordre")
            if ordre is None:
                lignes_jamais_deplacees.append(formulaire)
            elif ordre > plus_grand_ordre:
                plus_grand_ordre = ordre

        # self.forms suit l'ordre d'ajout des lignes dans la page
        # / self.forms follows the order in which rows were added
        for formulaire in lignes_jamais_deplacees:
            plus_grand_ordre = plus_grand_ordre + 1
            formulaire.instance.ordre = plus_grand_ordre


class CaracteristiqueDuFutInline(TabularInline):
    """Tableau des textes affichés en pastilles sur l'écran de la tireuse.
    Une ligne = une pastille. L'ordre se règle par glisser-déposer.
    La première pastille est mise en couleur (tireuse.css).
    / Table of texts shown as chips on the tap screen. One row = one chip.
    LOCALISATION : Administration/admin/products.py"""

    model = CaracteristiqueDuFut
    form = CaracteristiqueDuFutInlineForm
    formset = CaracteristiqueDuFutFormSet
    fk_name = "fut"
    extra = 0

    # Glisser-déposer d'Unfold : la poignée remplace le champ « ordre »
    # / Unfold drag and drop: the handle replaces the "ordre" field
    ordering_field = "ordre"
    hide_ordering_field = True
    fields = ("texte", "ordre")

    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_add_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)


@display(description=_("Brasserie"))
def fut_brasserie(obj):
    """Colonne « Brasserie » de la liste des fûts (champ short_description).
    Définie au niveau module : Unfold intercepte les méthodes du ModelAdmin.
    / "Brewery" column of the keg list. Module level: Unfold wraps ModelAdmin methods."""
    return obj.short_description or "—"


@admin.register(FutProduct, site=staff_admin_site)
class FutProductAdmin(ProductAdmin):
    """Vue admin filtree : uniquement les produits de type fut (tireuses).
    Filtered admin view: only keg products (connected taps).
    LOCALISATION : Administration/admin/products.py"""

    compressed_fields = True
    warn_unsaved_form = True
    form = FutProductForm
    inlines = [CaracteristiqueDuFutInline, FutPriceInline]
    change_form_after_template = "admin/product/inline_conditional_fields.html"

    class Media:
        # Champs conditionnels de la section Stock (formulaire principal)
        # / Stock section conditional fields (main form)
        js = ("admin/js/inline_conditional_fields.js",)

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        # Collecte les regles conditionnelles de chaque inline qui en declare
        # / Collect conditional rules from each inline that declares them
        extra_context = extra_context or {}
        regles_conditionnelles = {}
        for inline_class in self.get_inlines(request, None):
            regles_inline = getattr(inline_class, "inline_conditional_fields", None)
            if regles_inline:
                prefixe = inline_class.model._meta.model_name + "s"
                regles_conditionnelles[prefixe] = regles_inline
        # Section Stock : champs cachés tant que « Suivre le stock » n'est pas coché
        # (formulaire principal, pas un inline)
        # / Stock section: fields hidden until "Track stock" is checked (main form)
        regles_conditionnelles[CLE_REGLES_FORMULAIRE_PRINCIPAL] = (
            REGLES_CONDITIONNELLES_SECTION_STOCK
        )
        extra_context["inline_conditional_rules"] = json.dumps(regles_conditionnelles)
        return super().changeform_view(request, object_id, form_url, extra_context)

    def _duplicate_product(self, produit_source):
        """Duplique le fût, puis copie les textes affichés sur la tireuse.
        / Duplicates the keg, then copies the texts shown on the tap."""
        nouveau_fut = super()._duplicate_product(produit_source)

        for caracteristique in produit_source.caracteristiques_du_fut.all():
            CaracteristiqueDuFut.objects.create(
                fut=nouveau_fut,
                texte=caracteristique.texte,
                ordre=caracteristique.ordre,
            )

        return nouveau_fut

    def save_related(self, request, form, formsets, change):
        """Apres sauvegarde des inlines : si un tarif a poids_mesure=True
        et que le produit n'a pas de Stock, en creer un vide en centilitres.
        Si le Stock existe mais est en unite UN (pieces), avertir.
        / After saving inlines: if a price has poids_mesure=True
        and the product has no Stock, create an empty one in centiliters.
        If Stock exists but uses UN (pieces), warn."""
        super().save_related(request, form, formsets, change)
        produit = form.instance

        # Un fût est TOUJOURS vendu au volume : on force « vente au
        # poids/volume » sur tous ses tarifs, y compris les anciens.
        # (Django ne sauvegarde que les lignes modifiées d'un inline :
        # on ne peut pas compter sur le formulaire pour les anciens tarifs.)
        # TireuseBec.prix_litre ne lit que les tarifs poids_mesure=True.
        # / A keg is ALWAYS sold by volume: force poids_mesure on all its
        # prices, old ones included. TireuseBec.prix_litre only reads those.
        produit.prices.filter(poids_mesure=False).update(
            poids_mesure=True,
            contenance=None,
        )

        # Verifier si un tarif poids_mesure existe pour ce produit
        # / Check if a weight-based price exists for this product
        a_tarif_poids = produit.prices.filter(poids_mesure=True).exists()
        if not a_tarif_poids:
            return

        # Verifier si le produit a deja un Stock
        # / Check if the product already has a Stock
        from inventaire.models import Stock, UniteStock

        try:
            stock_existant = produit.stock_inventaire
            # Verifier que l'unite n'est pas UN (pieces)
            # / Check that the unit is not UN (pieces)
            if stock_existant.unite == UniteStock.UN:
                messages.warning(
                    request,
                    _(
                        "Warning: the stock unit is 'Pieces' (UN). "
                        "Weight/volume sales require grams (GR) or centiliters (CL). "
                        "Please change the unit in the stock settings."
                    ),
                )
        except Exception:
            # Pas de stock → en creer un vide en centilitres (futs = liquides)
            # / No stock → create an empty one in centiliters (kegs = liquids)
            # Le stock créé ici n'est PAS suivi (actif=False) : il porte l'unité
            # (g ou cl) des ventes au poids/volume, sans décompte. Si « Suivre le
            # stock » était coché, enregistrer_section_stock (save_model, avant
            # save_related) a déjà créé un stock suivi et on n'arrive pas ici.
            # / The stock created here is NOT tracked: it carries the weight/volume
            # unit only. A checked "Track stock" already created a tracked one.
            Stock.objects.create(
                product=produit,
                quantite=0,
                unite=UniteStock.CL,
                seuil_alerte=0,
                autoriser_vente_hors_stock=True,
                actif=False,
            )
            messages.info(
                request,
                _(
                    "Unité de vente enregistrée en centilitres. Le stock n'est pas "
                    "suivi : pour le compter, utilisez « Suivre le stock » dans "
                    "la section Stock."
                ),
            )

    fieldsets = (
        (
            # Tout ce qui s'affiche sur l'écran du Pi posé sur la tireuse
            # (controlvanne/templates/controlvanne/partial/etapes/veille.html)
            # / Everything shown on the tap's Pi screen
            _("Écran de la tireuse"),
            {
                "fields": (
                    "name",
                    "categorie_article",
                    "short_description",
                    "long_description",
                    "img",
                    "couleur_fond_pos",
                ),
            },
        ),
        (
            # Les mêmes champs que la fiche d'un article de caisse (POSProductAdmin)
            # / Same fields as the POS item page
            _("Catégorie et TVA"),
            {
                "fields": (
                    "categorie_pos",
                    "tva",
                    "prix_achat",
                ),
            },
        ),
        (
            _("Publication"),
            {
                "fields": (
                    "publish",
                    "archive",
                ),
            },
        ),
    )

    list_display = (
        "name",
        fut_brasserie,
        "categorie_pos",
        display_stock_fut,
        "publish",
    )

    # ArchiveFilter cache les fûts archivés, sauf si on les demande dans le filtre.
    # / ArchiveFilter hides archived kegs unless the filter asks for them.
    list_filter = [
        "publish",
        ("categorie_pos", RelatedDropdownFilter),
        EtatStockFilter,
        ArchiveFilter,
    ]
    search_fields = ["name"]

    def get_fieldsets(self, request, obj=None):
        # Ajoute la section Stock à la fin (réglages + opérations)
        # / Appends the Stock section (settings + operations)
        return self.fieldsets + (fieldset_section_stock(obj),)

    def get_readonly_fields(self, request, obj=None):
        # Le panneau d'opérations n'existe que si le fût a déjà un stock
        # / The operations panel only exists when the keg already has a stock
        champs_lecture_seule = list(super().get_readonly_fields(request, obj))
        if stock_du_produit_ou_none(obj) is not None:
            champs_lecture_seule.append(panneau_operations_stock)
        return champs_lecture_seule

    def save_model(self, request, obj, form, change):
        # 1. TVA vide : celle de la catégorie  2. Enregistre le fût
        # 3. Applique la section Stock
        # / 1. Empty VAT: the category's  2. Save  3. Apply the Stock section
        _prendre_la_tva_de_la_categorie_si_vide(request, obj)
        super().save_model(request, obj, form, change)
        enregistrer_section_stock(request, obj, form.cleaned_data)

    def get_queryset(self, request):
        # Uniquement les produits de type FUT.
        # select_related : les colonnes Stock et Catégorie ne font pas une requête
        # par ligne. / Only keg products. select_related avoids N+1.
        qs = super().get_queryset(request)
        return qs.select_related("stock_inventaire", "categorie_pos")


# ---------------------------------------------------------------------------
# CategorieProduct — categories de produits POS (boissons, nourriture, etc.)
# / POS product categories (drinks, food, etc.)
# ---------------------------------------------------------------------------


class CategorieProductForm(forms.ModelForm):
    """Formulaire pour les catégories de produits POS.
    Couleur de fond en pastilles pastel et sélecteur d'icône visuel,
    identiques à ceux du formulaire POSProduct.
    / Form for POS product categories.
    Pastel background swatches and visual icon picker, identical to POSProductForm.
    LOCALISATION : Administration/admin/products.py"""

    class Meta:
        model = CategorieProduct
        fields = (
            "name",
            "couleur_fond",
            "icon",
            "poid_liste",
            "tva",
            "cashless",
        )

    # Couleur du fond : pastilles de la palette pastel uniquement.
    # La couleur du texte n'est pas un champ : clean() l'écrit (foncé sur pastel).
    # / Background: pastel palette swatches only. Text color is not a field:
    # clean() writes it (dark on pastel).
    couleur_fond = forms.CharField(
        max_length=7,
        required=False,
        label=_("Background color"),
        help_text=_(
            "Couleur du bouton de la catégorie, et des articles qui n'ont pas "
            "leur propre couleur. Le texte s'affiche en foncé."
        ),
        widget=CouleurFondPastelWidget(
            libelle_aucune=_("Aucune (couleur par défaut)")
        ),
    )

    # Icône avec sélecteur visuel Material Symbols
    # Icon with visual Material Symbols picker
    icon = forms.ChoiceField(
        choices=[("", _("— Aucune icône —"))] + list(ICON_POS),
        required=False,
        label=_("Icon"),
        help_text=_(
            "Icône affichée sur le bouton de catégorie dans l'interface caisse. / Icon displayed on the category button in the POS interface."
        ),
        widget=IconPickerWidget(),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Aides écrites ici et pas dans le modèle : pas de migration.
        # / Help texts written here, not in the model: no migration.
        self.fields["tva"].help_text = _(
            "Un raccourci pour remplir la TVA des articles. Un article enregistré "
            "sans TVA prend celle-ci. Un article qui a déjà une TVA garde la sienne. "
            "Modifier ce taux ne change pas les articles déjà créés : enregistrez la "
            "catégorie, puis utilisez le bouton « Synchroniser la TVA » qui s'affiche "
            "sous ce champ."
        )
        if "compte_comptable" in self.fields:
            self.fields["compte_comptable"].help_text = _(
                "Facultatif. Utile seulement si vous exportez votre comptabilité (FEC, "
                "CSV). Il s'applique à tous les articles de la catégorie."
            )

    def clean_couleur_fond(self):
        """Le fond est écrit dans le CSS de la caisse : #rrggbb ou vide.
        / The background is written into the POS CSS: #rrggbb or empty."""
        return _valider_couleur_hexadecimale(self.cleaned_data.get("couleur_fond"))

    def clean(self):
        """Valide, puis écrit la couleur du texte d'après le fond choisi.
        / Validates, then writes the text color from the chosen background."""
        cleaned = super().clean()

        # couleur_texte n'est pas un champ du formulaire : on l'écrit
        # directement sur l'instance, qui sera enregistrée avec le reste.
        # / couleur_texte is not a form field: write it on the instance.
        self.instance.couleur_texte = couleur_de_texte_pour_un_fond_pastel(
            cleaned.get("couleur_fond"),
            self.instance.couleur_texte,
        )

        return cleaned


def _articles_dont_la_tva_va_changer(categorie):
    """
    Les articles de la categorie dont la TVA n'est pas deja celle de la categorie
    (TVA differente ou vide).
    / The category's items whose VAT differs from the category's (or is empty).

    LOCALISATION : Administration/admin/products.py
    Hors de la classe admin : Unfold enveloppe les methodes d'un ModelAdmin.
    / Outside the admin class: Unfold wraps ModelAdmin methods.
    """
    return (
        Product.objects.filter(categorie_pos=categorie)
        .exclude(tva=categorie.tva)
        .select_related("tva")
        .order_by("name")
    )


@display(description=_("Appliquer aux articles"))
def bouton_synchroniser_la_tva(categorie):
    """
    Le bouton « Synchroniser la TVA », affiché sous le champ TVA de la catégorie.
    / The "Synchronize VAT" button, shown under the category's VAT field.

    LOCALISATION : Administration/admin/products.py
    Champ en lecture seule de CategorieProductAdmin (catégorie existante avec une TVA).

    Le jeton CSRF n'est pas disponible ici (pas de request). htmx envoie les champs du
    formulaire qui entoure le bouton, dont csrfmiddlewaretoken : Django l'accepte.
    / No request here: the CSRF token comes from the enclosing form.
    """
    return mark_safe(
        render_to_string(
            "admin/categorie_product/synchroniser_tva_bouton.html",
            {"original": categorie},
        )
    )


@admin.register(CategorieProduct, site=staff_admin_site)
class CategorieProductAdmin(ModelAdmin):
    """Admin pour les categories de produits POS.
    Admin for POS product categories.
    LOCALISATION : Administration/admin/products.py

    Bouton « Synchroniser la TVA » (fiche d'une categorie qui a une TVA) :
    1. le bouton, sous le champ TVA (bouton_synchroniser_la_tva), charge
       en HTMX la confirmation (confirmer_synchronisation_tva) ;
    2. « Confirmer » envoie un POST (synchroniser_tva) : tous les articles de la
       categorie prennent sa TVA, puis la page se recharge avec un message.
    / "Synchronize VAT" button: HTMX confirmation, then a POST updates all items.

    L'imprimante qui recoit les commandes de cette categorie se choisit sur la fiche de
    l'imprimante (Administration/admin/laboutik.py:ImprimanteDeCategorieInline).
    / The printer receiving this category's orders is set on the printer's page.
    """

    compressed_fields = True
    warn_unsaved_form = True
    form = CategorieProductForm

    list_display = ("name", "icon", "tva", "poid_liste", "cashless")
    search_fields = ["name"]
    ordering = ("poid_liste", "name")

    fieldsets = (
        (
            None,
            {
                "fields": (
                    "name",
                    "poid_liste",
                    "tva",
                    "cashless",
                ),
            },
        ),
        (
            _("Apparence / Appearance"),
            {
                "fields": (
                    "couleur_fond",
                    "icon",
                ),
            },
        ),
        (
            _("Accounting / Comptabilite"),
            {
                "fields": ("compte_comptable",),
            },
        ),
    )
    autocomplete_fields = ["compte_comptable"]

    def get_readonly_fields(self, request, obj=None):
        # Le bouton n'a de sens que pour une catégorie enregistrée qui a une TVA.
        # / The button only makes sense for a saved category with a VAT.
        champs_lecture_seule = list(super().get_readonly_fields(request, obj))
        if obj is not None and obj.tva is not None:
            champs_lecture_seule.append(bouton_synchroniser_la_tva)
        return champs_lecture_seule

    def get_fieldsets(self, request, obj=None):
        # Glisse le bouton juste après le champ TVA (même condition que
        # get_readonly_fields). / Puts the button right after the VAT field.
        if obj is None or obj.tva is None:
            return self.fieldsets
        champs_principaux = []
        for nom_du_champ in self.fieldsets[0][1]["fields"]:
            champs_principaux.append(nom_du_champ)
            if nom_du_champ == "tva":
                champs_principaux.append(bouton_synchroniser_la_tva)
        premier_bloc = (self.fieldsets[0][0], {"fields": tuple(champs_principaux)})
        return (premier_bloc,) + self.fieldsets[1:]

    def get_urls(self):
        urls = super().get_urls()
        urls_de_la_synchronisation_tva = [
            path(
                "<path:object_id>/synchroniser-tva/confirmer/",
                self.admin_site.admin_view(self.confirmer_synchronisation_tva),
                name="BaseBillet_categorieproduct_synchroniser_tva_confirmer",
            ),
            path(
                "<path:object_id>/synchroniser-tva/",
                self.admin_site.admin_view(
                    csrf_protect(require_POST(self.synchroniser_tva))
                ),
                name="BaseBillet_categorieproduct_synchroniser_tva",
            ),
        ]
        return urls_de_la_synchronisation_tva + urls

    def confirmer_synchronisation_tva(self, request, object_id):
        """
        GET : la confirmation, avec l'effet explique et les articles qui changent.
        / GET: the confirmation, explaining the effect and listing changing items.
        """
        if not TenantAdminPermissionWithRequest(request):
            return HttpResponseForbidden()
        categorie = get_object_or_404(CategorieProduct.objects.select_related("tva"), pk=object_id)
        contexte = {
            "categorie": categorie,
            "nombre_d_articles": Product.objects.filter(categorie_pos=categorie).count(),
            "articles_qui_changent": list(_articles_dont_la_tva_va_changer(categorie)),
        }
        return render(
            request,
            "admin/categorie_product/partials/synchroniser_tva_confirmation.html",
            contexte,
        )

    def synchroniser_tva(self, request, object_id):
        """
        POST : tous les articles de la categorie prennent sa TVA. Les ventes deja
        enregistrees gardent la leur (chaque ligne de vente stocke sa TVA).
        / POST: every item of the category takes its VAT; past sales keep theirs.
        """
        if not TenantAdminPermissionWithRequest(request):
            return HttpResponseForbidden()
        categorie = get_object_or_404(CategorieProduct.objects.select_related("tva"), pk=object_id)
        if categorie.tva is None:
            messages.warning(request, _("Cette catégorie n'a pas de TVA à synchroniser."))
        else:
            nombre_d_articles_mis_a_jour = Product.objects.filter(
                categorie_pos=categorie
            ).update(tva=categorie.tva)
            messages.success(
                request,
                _("TVA de %(taux)s %% appliquée aux %(nombre)s articles de la catégorie.")
                % {"taux": categorie.tva.tva_rate, "nombre": nombre_d_articles_mis_a_jour},
            )
        reponse = HttpResponse("")
        reponse["HX-Refresh"] = "true"
        return reponse

    def has_add_permission(self, request):
        return TenantAdminPermissionWithRequest(request)

    def has_change_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_delete_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)

    def has_view_permission(self, request, obj=None):
        return TenantAdminPermissionWithRequest(request)
