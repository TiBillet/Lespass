"""
Modèles pour la gestion de stock des produits POS.
/ Models for POS product stock management.

LOCALISATION : inventaire/models.py
"""

import uuid as uuid_module

from django.db import models
from django.utils.translation import gettext_lazy as _


# Type de stock : à l'unité, au poids ou au volume. Le code donne l'unité de base
# du stock : pièces (UN), grammes (GR) ou centilitres (CL). Le libellé nomme le TYPE,
# pas l'unité : pour écrire une quantité, utiliser Stock.quantite_avec_unite().
# Le choix g/kg ou cl/L ne se fait qu'à la saisie d'une quantité
# (laboutik/serializers.py, SaisieQuantiteStockSerializer).
# / Stock type: per unit, by weight or by volume. The label names the TYPE, not the unit.
class UniteStock(models.TextChoices):
    UN = "UN", _("Unité")
    CL = "CL", _("Volume")
    GR = "GR", _("Poids")


# Symbole de l'unité de base, pour écrire une quantité : « 1250 g », « 33 cl », « 12 ».
# / Base unit symbol, to write a quantity.
SYMBOLE_DE_L_UNITE_DE_BASE = {
    UniteStock.UN: "",
    UniteStock.CL: "cl",
    UniteStock.GR: "g",
}


# Types de mouvement de stock / Stock movement types
class TypeMouvement(models.TextChoices):
    VE = "VE", _("Vente")
    RE = "RE", _("Réception")
    AJ = "AJ", _("Ajustement")
    OF = "OF", _("Offert")
    PE = "PE", _("Perte/casse")
    DM = "DM", _("Débit mètre")


class StockInsuffisant(Exception):
    """
    Levée quand on tente de vendre un produit en rupture de stock
    et que la vente hors stock n'est pas autorisée.
    / Raised when selling an out-of-stock product and out-of-stock sales are not allowed.
    """

    def __init__(self, product, quantite_demandee, stock_actuel):
        self.product = product
        self.quantite_demandee = quantite_demandee
        self.stock_actuel = stock_actuel
        super().__init__(
            f"Stock insuffisant pour {product.name} : "
            f"demandé={quantite_demandee}, disponible={stock_actuel}"
        )


class Stock(models.Model):
    """
    Stock d'un produit POS. Un seul enregistrement par produit (OneToOne).
    / POS product stock. One record per product (OneToOne).
    """

    uuid = models.UUIDField(
        primary_key=True,
        default=uuid_module.uuid4,
        editable=False,
        unique=True,
        db_index=True,
    )

    # Produit lié / Linked product
    product = models.OneToOneField(
        "BaseBillet.Product",
        on_delete=models.CASCADE,
        related_name="stock_inventaire",
        verbose_name=_("Produit"),
        help_text=_("Le produit POS associé à ce stock"),
    )

    # Quantité en stock, en unités choisies. Peut être négatif.
    # / Current stock quantity in chosen units. Can be negative.
    quantite = models.IntegerField(
        default=0,
        verbose_name=_("Quantité"),
        help_text=_("Quantité actuelle en stock (peut être négative)"),
    )

    # Type de stock (unité, poids, volume) : donne l'unité de base (pièces, g, cl)
    # / Stock type (unit, weight, volume): gives the base unit (pieces, g, cl)
    unite = models.CharField(
        max_length=2,
        choices=UniteStock.choices,
        default=UniteStock.UN,
        verbose_name=_("Type de stock"),
        help_text=_("Unité : compté en pièces. Poids : en grammes. Volume : en centilitres."),
    )

    # Seuil d'alerte. Si null, pas d'alerte.
    # / Alert threshold. If null, no alert.
    seuil_alerte = models.PositiveIntegerField(
        null=True,
        blank=True,
        verbose_name=_("Seuil d'alerte"),
        help_text=_(
            "Alerte quand le stock descend sous ce seuil (vide = pas d'alerte)"
        ),
    )

    # Autoriser la vente même si le stock est à 0 ou négatif
    # / Allow sales even when stock is 0 or negative
    autoriser_vente_hors_stock = models.BooleanField(
        default=True,
        verbose_name=_("Autoriser vente hors stock"),
        help_text=_("Si coché, la vente reste possible même en rupture de stock"),
    )

    # Afficher le stock sur la tuile de la caisse. Décoché : le stock est toujours
    # compté, mais la tuile n'affiche plus de pastille. Un article bloqué
    # (rupture + vente hors stock interdite) affiche quand même « Épuisé ».
    # / Show stock on the POS tile. Unchecked: still counted, no badge shown,
    # except "Épuisé" when the item is blocked.
    afficher_en_caisse = models.BooleanField(
        default=True,
        verbose_name=_("Afficher le stock sur la tuile"),
        help_text=_(
            "Décoché : la tuile n'affiche plus le stock restant. Le stock est toujours "
            "compté. Un article bloqué affiche quand même « Épuisé ». "
            "Le panel d'appui long et l'admin montrent toujours le stock."
        ),
    )

    # Suivi du stock actif. Faux = le produit se comporte comme un produit sans stock :
    # pas de décompte, pas de badge, pas de blocage. La ligne est gardée pour son
    # journal (MouvementStock en CASCADE) et pour son unité (ventes au poids/volume).
    # Basculer : StockService.desactiver_suivi / reprendre_suivi (inventaire/services.py).
    # / Stock tracking on. False = behaves like a product without stock; the row is
    # kept for its movement log and its unit.
    actif = models.BooleanField(
        default=True,
        verbose_name=_("Suivi actif"),
        help_text=_(
            "Décoché : le stock n'est plus compté, mais son journal est conservé"
        ),
    )

    class Meta:
        verbose_name = _("Stock")
        verbose_name_plural = _("Stocks")

    def est_en_alerte(self):
        """
        Vrai si le stock est sous le seuil d'alerte (mais pas en rupture).
        / True if stock is below alert threshold (but not at zero).
        """
        if self.seuil_alerte is None:
            return False
        return 0 < self.quantite <= self.seuil_alerte

    def est_en_rupture(self):
        """
        Vrai si le stock est à 0 ou négatif.
        / True if stock is at 0 or negative.
        """
        return self.quantite <= 0

    def quantite_avec_unite(self):
        """
        La quantité dans l'unité de base, avec son symbole : « 1250 g », « 33 cl »,
        « 12 » (pièces). Sert aux textes (journal, admin) : get_unite_display() donne
        le TYPE (Poids, Volume, Unité), pas l'unité.
        / Quantity in base unit with its symbol. get_unite_display() gives the type.
        """
        symbole = SYMBOLE_DE_L_UNITE_DE_BASE[self.unite]
        return f"{self.quantite} {symbole}".strip()

    def __str__(self):
        return f"{self.product.name} — {self.quantite_avec_unite()}"


def stock_suivi_du_produit_ou_none(produit):
    """
    Renvoie le Stock du produit s'il est suivi (actif), sinon None.
    / Returns the product's Stock if tracked (active), else None.

    LOCALISATION : inventaire/models.py

    À utiliser partout où l'on DÉCOMPTE, BLOQUE ou AFFICHE le stock.
    Ne pas l'utiliser pour lire l'UNITÉ d'une vente au poids : un stock
    inactif garde son unité (kg ou L). Les lecteurs d'unité lisent
    produit.stock_inventaire directement.
    / Use wherever stock is DECREMENTED, BLOCKS or is SHOWN. Not for reading the
    unit of a weight sale: an inactive stock keeps its unit.
    """
    try:
        stock_du_produit = produit.stock_inventaire
    except Stock.DoesNotExist:
        return None
    if not stock_du_produit.actif:
        return None
    return stock_du_produit


class MouvementStock(models.Model):
    """
    Trace chaque modification de stock : vente, réception, ajustement, etc.
    / Tracks every stock change: sale, reception, adjustment, etc.
    """

    uuid = models.UUIDField(
        primary_key=True,
        default=uuid_module.uuid4,
        editable=False,
        unique=True,
        db_index=True,
    )

    # Stock concerné / Related stock
    stock = models.ForeignKey(
        Stock,
        on_delete=models.CASCADE,
        related_name="mouvements",
        verbose_name=_("Stock"),
        help_text=_("Le stock concerné par ce mouvement"),
    )

    # Type de mouvement / Movement type
    type_mouvement = models.CharField(
        max_length=2,
        choices=TypeMouvement.choices,
        verbose_name=_("Type de mouvement"),
        help_text=_("Nature du mouvement de stock"),
    )

    # Delta signé : négatif pour les sorties, positif pour les entrées
    # / Signed delta: negative for outgoing, positive for incoming
    quantite = models.IntegerField(
        verbose_name=_("Quantité (delta)"),
        help_text=_("Variation signée du stock (négatif = sortie, positif = entrée)"),
    )

    # Quantité en stock AVANT ce mouvement / Stock quantity BEFORE this movement
    quantite_avant = models.IntegerField(
        verbose_name=_("Quantité avant"),
        help_text=_("Niveau de stock avant ce mouvement"),
    )

    # Motif libre / Free-text reason
    motif = models.CharField(
        max_length=200,
        blank=True,
        default="",
        verbose_name=_("Motif"),
        help_text=_("Raison du mouvement (optionnel)"),
    )

    # Liens optionnels / Optional links
    ligne_article = models.ForeignKey(
        "BaseBillet.LigneArticle",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="mouvements_stock",
        verbose_name=_("Ligne article"),
        help_text=_("Ligne de vente liée (si vente)"),
    )

    cloture = models.ForeignKey(
        "laboutik.ClotureCaisse",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="mouvements_stock",
        verbose_name=_("Clôture de caisse"),
        help_text=_("Clôture pendant laquelle ce mouvement a eu lieu"),
    )

    cree_par = models.ForeignKey(
        "AuthBillet.TibilletUser",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="mouvements_stock_crees",
        verbose_name=_("Créé par"),
        help_text=_("Utilisateur ayant effectué ce mouvement"),
    )

    cree_le = models.DateTimeField(
        auto_now_add=True,
        verbose_name=_("Créé le"),
        help_text=_("Date et heure de création du mouvement"),
    )

    class Meta:
        verbose_name = _("Mouvement de stock")
        verbose_name_plural = _("Mouvements de stock")
        ordering = ["-cree_le"]
        indexes = [
            models.Index(fields=["-cree_le"], name="idx_mvt_cree_le"),
            models.Index(fields=["type_mouvement"], name="idx_mvt_type"),
        ]

    def __str__(self):
        return (
            f"{self.get_type_mouvement_display()} "
            f"{self.quantite:+d} — "
            f"{self.stock.product.name}"
        )
