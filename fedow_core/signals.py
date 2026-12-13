"""
Signal post_save sur fedow_core.Asset.
Cree automatiquement un Product de recharge multi-tarif
quand un Asset TLF/TNF/TIM est cree.

/ post_save signal on fedow_core.Asset.
Auto-creates a multi-rate top-up Product
when a TLF/TNF/TIM Asset is created.

LOCALISATION : fedow_core/signals.py
"""

import logging
from decimal import Decimal

from django.db.models.signals import post_save
from django.dispatch import receiver

from fedow_core.models import Asset

logger = logging.getLogger(__name__)

# Mapping : Asset.category → (Product.methode_caisse, prefixe du nom)
# / Mapping: Asset.category → (Product.methode_caisse, name prefix)
CATEGORY_TO_RECHARGE = {
    Asset.TLF: ("RE", "Recharge"),
    Asset.TNF: ("RC", "Recharge cadeau"),
    # La recharge temps (TIM) est desactivee pour l'instant.
    # Si on creait le produit, la caisse le vendrait comme un article normal,
    # paye en euros, sans crediter de temps. A reactiver en meme temps que
    # Product.RECHARGE_TEMPS dans laboutik/views.py (METHODES_RECHARGE).
    # / Time top-up (TIM) is disabled for now: the POS would sell it as a
    # normal paid item. Re-enable together with METHODES_RECHARGE.
    # Asset.TIM: ("TM", "Recharge temps"),
}

# Tarifs par defaut pour les produits de recharge auto-crees
# / Default prices for auto-created top-up products
TARIFS_DEFAUT = [
    {"name": "1", "prix": Decimal("1.00"), "free_price": False, "order": 1},
    {"name": "5", "prix": Decimal("5.00"), "free_price": False, "order": 2},
    {"name": "10", "prix": Decimal("10.00"), "free_price": False, "order": 3},
    {"name": "Libre", "prix": Decimal("0"), "free_price": True, "order": 4},
]

# Couleurs par defaut pour les boutons POS selon la categorie
# / Default POS button colors by category
COULEURS_PAR_CATEGORIE = {
    Asset.TLF: {"fond": "#10B981", "texte": "#FFFFFF", "icon": "toll"},
    Asset.TNF: {"fond": "#EC4899", "texte": "#FFFFFF", "icon": "redeem"},
    Asset.TIM: {"fond": "#8B5CF6", "texte": "#FFFFFF", "icon": "schedule"},
}


@receiver(post_save, sender=Asset)
def creer_ou_mettre_a_jour_product_recharge(sender, instance, created, **kwargs):
    """
    Signal post_save sur Asset.
    - Creation (TLF/TNF/TIM) : cree un Product + 4 Prices. Le produit n'est
      rattache a aucun point de vente : le bouton « check carte » propose les
      recharges sur tous les points de vente (laboutik/views.py,
      _produits_de_recharge_du_lieu).
    - Modification : propage archivage et renommage.

    / post_save signal on Asset.
    - Creation (TLF/TNF/TIM): creates Product + 4 Prices, attached to no POS.
    - Modification: propagates archiving and renaming.
    """
    # Import ici pour eviter les imports circulaires
    # / Import here to avoid circular imports
    from django.db import connection

    from BaseBillet.models import CategorieProduct, Price, Product

    # Import en sommeil avec le rattachement aux points de vente Cashless (plus bas).
    # / Dormant import, with the Cashless POS attachment below.
    # from laboutik.models import PointDeVente

    # Les tables Product, Price, CategorieProduct, PointDeVente sont dans TENANT_APPS.
    # Elles n'existent pas dans le schema public.
    # Si on est dans le schema public (ex: tests fedow_core), on ne fait rien.
    # / Product, Price, CategorieProduct, PointDeVente are TENANT_APPS tables.
    # They don't exist in the public schema.
    # If we're in public schema (e.g. fedow_core tests), skip.
    schema_courant = connection.schema_name
    if schema_courant == "public":
        return

    categorie_asset = instance.category

    # Seuls TLF, TNF, TIM generent des produits de recharge
    # / Only TLF, TNF, TIM generate top-up products
    if categorie_asset not in CATEGORY_TO_RECHARGE:
        return

    methode_caisse, prefixe_nom = CATEGORY_TO_RECHARGE[categorie_asset]
    nom_produit = f"{prefixe_nom} {instance.name}"

    if created:
        # --- Creation : nouveau Product + Prices + PV ---
        # / Creation: new Product + Prices + POS

        # Trouver ou creer la CategorieProduct "Cashless"
        # / Find or create the "Cashless" CategorieProduct
        categorie_cashless, _ = CategorieProduct.objects.get_or_create(
            name="Cashless",
            defaults={
                "icon": "account_balance_wallet",
                "couleur_texte": "#FFFFFF",
                "couleur_fond": "#10B981",
            },
        )

        couleurs = COULEURS_PAR_CATEGORIE.get(categorie_asset, {})

        # get_or_create sur (name) : si un Product avec ce nom existe deja
        # (cas typique : Asset precedent supprime, Product reste orphelin
        # via SET_NULL sur Product.asset), on le reutilise. Cela evite la
        # UniqueViolation sur la contrainte (categorie_article, name).
        # Les valeurs custom (couleurs, icone) eventuellement modifiees par
        # l'admin sont preservees — on ne les ecrase pas avec les defaults.
        # / get_or_create on (name): if a Product with this name already
        # exists (typical case: previous Asset deleted, Product stayed as
        # orphan via SET_NULL on Product.asset), reuse it. Avoids the
        # UniqueViolation on (categorie_article, name). Admin-customized
        # values (colors, icon) are preserved — defaults not overwritten.
        produit, produit_nouveau = Product.objects.get_or_create(
            name=nom_produit,
            defaults={
                "methode_caisse": methode_caisse,
                "asset": instance,
                "categorie_pos": categorie_cashless,
                "couleur_fond_pos": couleurs.get("fond", "#10B981"),
                "couleur_texte_pos": couleurs.get("texte", "#FFFFFF"),
                "icon_pos": couleurs.get("icon", "toll"),
            },
        )

        # Si on a recupere un Product orphelin (Asset supprime anterieurement),
        # on le re-rattache au nouvel Asset. Les autres champs restent intacts.
        # / If we retrieved an orphan Product (previous Asset deleted),
        # re-link it to the new Asset. Other fields remain untouched.
        if not produit_nouveau and produit.asset is None:
            produit.asset = instance
            produit.save(update_fields=["asset"])

        # Les 4 tarifs par defaut (1, 5, 10, Libre) ne sont crees qu'a la
        # vraie creation du Product. Si on reutilise un Product existant,
        # ses Prices sont deja la (preserves par la compta via PROTECT).
        # / Default prices (1, 5, 10, Free) are only created on real Product
        # creation. If reusing existing Product, its Prices are already there.
        if produit_nouveau:
            for tarif in TARIFS_DEFAUT:
                Price.objects.create(
                    product=produit,
                    name=tarif["name"],
                    prix=tarif["prix"],
                    free_price=tarif["free_price"],
                    publish=True,
                    order=tarif["order"],
                )

        # EN SOMMEIL : rattachement du produit aux points de vente Cashless.
        # Le type Cashless n'est plus utilise : les recharges passent par le bouton
        # « check carte », sur tous les points de vente. Ce code est garde : il
        # pourra servir a vendre des recharges dans le panier, par exemple une
        # recharge et une adhesion ensemble.
        # / DORMANT: attaching the product to Cashless POS. Top-ups go through the
        #   "check card" button. Kept to sell top-ups in the cart later.
        #
        # Ajouter le Product a tous les PV CASHLESS du tenant.
        # .add() est idempotent sur un M2M : pas de doublon si deja attache.
        # / Add the Product to all CASHLESS POS of the tenant.
        # .add() is idempotent on M2M: no duplicate if already attached.
        # pvs_cashless = PointDeVente.objects.filter(
        #     comportement=PointDeVente.CASHLESS,
        # )
        # for pv in pvs_cashless:
        #     pv.products.add(produit)

        action_label = "cree" if produit_nouveau else "reutilise (orphelin)"
        logger.info(
            f"Product de recharge {action_label} : '{produit.name}' "
            f"(methode={methode_caisse}) pour Asset '{instance.name}' "
            f"({instance.category})"
        )

    else:
        # --- Modification : propager archivage et renommage ---
        # / Modification: propagate archiving and renaming
        produit = Product.objects.filter(asset=instance).first()
        if produit is None:
            return

        champs_a_mettre_a_jour = []

        # Propagation archivage (pas de propagation de `active` : le filtre POS
        # dans _construire_donnees_articles lit asset.active directement au query time,
        # donc pas besoin de dupliquer l'etat sur le Product)
        # / Archive propagation (no `active` propagation: the POS filter in
        # _construire_donnees_articles reads asset.active at query time directly)
        if produit.archive != instance.archive:
            produit.archive = instance.archive
            champs_a_mettre_a_jour.append("archive")

        # Propagation renommage
        # / Name propagation
        nom_attendu = f"{prefixe_nom} {instance.name}"
        if produit.name != nom_attendu:
            produit.name = nom_attendu
            champs_a_mettre_a_jour.append("name")

        if champs_a_mettre_a_jour:
            produit.save(update_fields=champs_a_mettre_a_jour)
            logger.info(
                f"Product '{produit.name}' mis a jour : {champs_a_mettre_a_jour}"
            )
