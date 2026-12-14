"""
Validation des lignes d'une vente de caisse, et sortie du stock
/ Validating the lines of a register sale, and taking stock out

LOCALISATION : laboutik/validation_des_lignes.py

LA REGLE :
Une ligne d'une vente de la caisse nait « creee » (statut O, `LigneArticle.CREATED`).
Elle ne sort RIEN du stock. Elle devient « validee » (statut V, `LigneArticle.VALID`)
quand la vente est encaissee, et c'est a ce moment-la, et a ce moment seulement, que
son stock sort (`valider_les_lignes_de_la_vente`).

Pourquoi : une addition de table ou une vente en pause reste ouverte longtemps. Ses
articles ne sont ni payes ni forcement servis. Si l'addition est abandonnee, ou si un
article est retire, il n'y a rien a remettre en stock : il n'est jamais sorti.

En attendant l'encaissement, le stock est RESERVE : le controle de stock de la caisse
et les pastilles des tuiles retirent du stock les quantites des lignes O des ventes en
attente (`quantite_disponible_a_la_caisse`). Deux tables ne peuvent donc pas commander
la derniere biere si la vente hors stock est interdite.

Tout encaissement de la caisse passe par `encaisser_et_valider` : jamais une vente
reglee ne garde une ligne O.

/ A register line is born CREATED and takes nothing out of stock. It becomes VALID when
the sale is settled, and only then does its stock go out. Meanwhile the stock is
reserved: the register's stock check and tile badges subtract the CREATED lines of
pending sales. Every register settlement goes through `encaisser_et_valider`.

Appele par / Called by : laboutik/views.py (tous les encaissements de la caisse,
_valider_stock_panier, les tuiles), wsocket/broadcast.py (donnees_badge_stock).
"""

import logging

from django.db import transaction

from BaseBillet.models import LigneArticle, Product, SaleOrigin
from BaseBillet.models_vente import Vente
from BaseBillet.services_vente import encaisser_vente
from inventaire.models import Stock, stock_suivi_du_produit_ou_none
from inventaire.services import StockService
from laboutik.integrity import calculer_hmac
from laboutik.models import LaboutikConfiguration

logger = logging.getLogger(__name__)


def quantite_de_stock_d_une_ligne(ligne, contenance_du_tarif):
    """
    La quantite de stock qu'une ligne sort (ou reserve), dans l'unite du stock.
    / The stock quantity a line takes out (or reserves), in the stock's unit.

    LOCALISATION : laboutik/validation_des_lignes.py

    - pesee ou mesure : le poids ou le volume saisi par le caissier (`weight_quantity`,
      ex. 350 g) ;
    - sinon : le nombre d'articles x la contenance du tarif (ex. 2 pintes de 50 cl).

    :param ligne: LigneArticle (ou dict avec "weight_quantity" et "qty")
    :param contenance_du_tarif: int ou None (None vaut 1)
    :return: int
    """
    if isinstance(ligne, dict):
        poids_saisi = ligne["weight_quantity"]
        quantite_de_la_ligne = ligne["qty"]
    else:
        poids_saisi = ligne.weight_quantity
        quantite_de_la_ligne = ligne.qty

    if poids_saisi:
        return int(poids_saisi)

    contenance_effective = contenance_du_tarif or 1
    return int(quantite_de_la_ligne) * contenance_effective


def _lignes_qui_reservent_du_stock():
    """
    Les lignes O des ventes de caisse en attente : elles reservent leur stock.
    / CREATED lines of pending register sales: they reserve their stock.
    """
    return LigneArticle.objects.filter(
        status=LigneArticle.CREATED,
        sale_origin=SaleOrigin.LABOUTIK,
        vente__statut=Vente.Statut.EN_ATTENTE,
    ).exclude(
        pricesold__productsold__product__methode_caisse=Product.RETOUR_CONSIGNE,
    )


def quantites_reservees_par_produit(uuids_des_produits=None):
    """
    Le stock reserve par les ventes en attente, produit par produit.
    / Stock reserved by pending sales, product by product.

    LOCALISATION : laboutik/validation_des_lignes.py

    Une seule requete pour toute la caisse (les tuiles d'un point de vente).
    / One query for the whole register (a point of sale's tiles).

    :param uuids_des_produits: liste d'uuid pour limiter la requete, ou None (tous)
    :return: dict {uuid du produit: quantite reservee (int)}
    """
    lignes = _lignes_qui_reservent_du_stock()
    if uuids_des_produits is not None:
        lignes = lignes.filter(
            pricesold__productsold__product__uuid__in=uuids_des_produits
        )

    valeurs_des_lignes = lignes.values(
        "pricesold__productsold__product__uuid",
        "pricesold__price__contenance",
        "weight_quantity",
        "qty",
    )

    quantites_reservees = {}
    for valeur in valeurs_des_lignes:
        uuid_du_produit = valeur["pricesold__productsold__product__uuid"]
        quantite_de_la_ligne = quantite_de_stock_d_une_ligne(
            valeur, valeur["pricesold__price__contenance"]
        )
        quantites_reservees[uuid_du_produit] = (
            quantites_reservees.get(uuid_du_produit, 0) + quantite_de_la_ligne
        )
    return quantites_reservees


def quantite_disponible_a_la_caisse(stock, quantites_reservees=None):
    """
    Le stock que la caisse peut encore vendre : le stock reel moins le stock reserve.
    / The stock the register can still sell: real stock minus reserved stock.

    LOCALISATION : laboutik/validation_des_lignes.py

    :param stock: inventaire.models.Stock
    :param quantites_reservees: dict deja calcule (quantites_reservees_par_produit),
        ou None pour le calculer pour ce seul produit
    :return: int
    """
    if quantites_reservees is None:
        quantites_reservees = quantites_reservees_par_produit([stock.product_id])
    quantite_reservee = quantites_reservees.get(stock.product_id, 0)
    return stock.quantite - quantite_reservee


def etat_du_stock_a_la_caisse(stock, quantites_reservees=None):
    """
    L'etat d'un stock tel que la caisse le montre : calcule sur le stock disponible
    (stock reel moins stock reserve), pas sur le stock reel.
    / A stock's state as the register shows it: computed on available stock.

    LOCALISATION : laboutik/validation_des_lignes.py

    Memes regles que `Stock.est_en_alerte` et `Stock.est_en_rupture`
    (inventaire/models.py), appliquees au stock disponible.

    :param stock: inventaire.models.Stock
    :param quantites_reservees: dict deja calcule, ou None
    :return: dict {quantite, en_alerte, en_rupture, bloquant}
    """
    quantite_disponible = quantite_disponible_a_la_caisse(stock, quantites_reservees)

    en_rupture = quantite_disponible <= 0
    en_alerte = False
    if stock.seuil_alerte is not None:
        en_alerte = 0 < quantite_disponible <= stock.seuil_alerte

    return {
        "quantite": quantite_disponible,
        "en_alerte": en_alerte,
        "en_rupture": en_rupture,
        "bloquant": en_rupture and not stock.autoriser_vente_hors_stock,
    }


def prevenir_les_caisses_du_stock_reserve(produits):
    """
    Apres le commit, envoie aux caisses les pastilles de stock de ces produits.
    / After commit, sends these products' stock badges to the registers.

    LOCALISATION : laboutik/validation_des_lignes.py

    A appeler quand des lignes O sont ecrites ou effacees : le stock reel ne bouge pas,
    mais le stock disponible change. Les pastilles sont calculees au moment du commit,
    donc avec les lignes deja visibles.
    / Call when CREATED lines are written or removed: available stock changes.

    :param produits: liste de Product (doublons et produits sans stock acceptes)
    """
    # Import local : wsocket.broadcast importe laboutik.views (import circulaire)
    # / Local import: wsocket.broadcast imports laboutik.views (circular import)
    from wsocket.broadcast import broadcast_stock_update, donnees_badge_stock

    uuids_des_produits = sorted({produit.uuid for produit in produits}, key=str)
    if not uuids_des_produits:
        return

    def envoyer_les_pastilles():
        # Un stock non suivi (actif=False) envoie un badge vide :
        # donnees_badge_stock() s'en charge (wsocket/broadcast.py).
        # / An untracked stock sends an empty badge (donnees_badge_stock).
        stocks = list(Stock.objects.filter(product__uuid__in=uuids_des_produits))
        if not stocks:
            return
        broadcast_stock_update([donnees_badge_stock(stock) for stock in stocks])

    transaction.on_commit(envoyer_les_pastilles, robust=True)


def prevenir_les_caisses_du_stock_libere(vente):
    """
    Apres l'annulation d'une vente en attente, met a jour les pastilles de ses produits.
    / After a pending sale is cancelled, refreshes its products' badges.

    LOCALISATION : laboutik/validation_des_lignes.py

    Une vente ANNULEE ne reserve plus rien : le stock disponible de ses produits remonte.
    / A cancelled sale reserves nothing any more: available stock goes back up.

    :param vente: la Vente annulee
    """
    produits_de_la_vente = [
        ligne.pricesold.productsold.product
        for ligne in LigneArticle.objects.filter(vente=vente).select_related(
            "pricesold__productsold__product"
        )
    ]
    prevenir_les_caisses_du_stock_reserve(produits_de_la_vente)


def valider_les_lignes_de_la_vente(vente):
    """
    Passe les lignes O d'une vente encaissee en V, et sort leur stock.
    / Moves a settled sale's CREATED lines to VALID and takes their stock out.

    LOCALISATION : laboutik/validation_des_lignes.py

    FLUX :
    1. Verrouille les lignes O de la vente (un rejeu concurrent attend, puis n'en
       trouve plus aucune : rien ne sort deux fois).
    2. Pour chaque ligne : sortie de stock (si le produit a un stock, et sauf retour
       de consigne : le gobelet revient), statut V, empreinte de la ligne recalculee
       (le statut en fait partie, `laboutik/integrity.py:calculer_hmac`).
    3. Apres le commit : les pastilles de stock des caisses sont mises a jour.

    Le statut passe par `.update()`, jamais par `save()` : la machine a etats des
    lignes (`BaseBillet/signals.py`) ne doit pas tourner pour une ligne de caisse.

    :param vente: la Vente, deja encaissee (REGLEE)
    :return: liste de dicts {name, quantite, unite}, un par produit dont le stock est
             devenu negatif (affiche sur l'ecran de fin de paiement)
    """
    # Import local : wsocket.broadcast importe laboutik.views (import circulaire)
    # / Local import: wsocket.broadcast imports laboutik.views (circular import)
    from wsocket.broadcast import broadcast_stock_update, donnees_badge_stock

    lignes_a_valider = list(
        LigneArticle.objects.select_for_update(of=("self",))
        .filter(vente=vente, status=LigneArticle.CREATED)
        .select_related("pricesold__price", "pricesold__productsold__product")
        .order_by("datetime", "uuid")
    )
    if not lignes_a_valider:
        return []

    cle_hmac = LaboutikConfiguration.get_solo().get_or_create_hmac_key()

    produits_stock_negatif = []
    donnees_des_badges_par_produit = {}

    for ligne in lignes_a_valider:
        produit = ligne.pricesold.productsold.product

        # --- Sortie du stock ---
        # Seul un stock SUIVI sort (actif=True). Un stock non suivi garde seulement
        # son unite (kg ou L) pour la vente au poids : il ne decompte rien.
        # / Taking the stock out. Only a tracked stock (actif=True) is decremented.
        stock_du_produit = None
        if produit.methode_caisse != Product.RETOUR_CONSIGNE:
            stock_du_produit = stock_suivi_du_produit_ou_none(produit)

        if stock_du_produit is not None:
            quantite_a_sortir = quantite_de_stock_d_une_ligne(
                ligne, ligne.pricesold.price.contenance
            )
            stock_devenu_negatif = StockService.decrementer_pour_vente(
                stock=stock_du_produit,
                contenance=quantite_a_sortir,
                qty=1,
                ligne_article=ligne,
            )
            stock_du_produit.refresh_from_db()
            # Pas d'alerte « stock negatif » si le stock est masque en caisse.
            # / No negative-stock alert when the stock is hidden at the register.
            if stock_devenu_negatif and stock_du_produit.afficher_en_caisse:
                produits_stock_negatif.append(
                    {
                        "name": produit.name,
                        "quantite": stock_du_produit.quantite,
                        "unite": stock_du_produit.unite,
                    }
                )
            donnees_des_badges_par_produit[produit.uuid] = stock_du_produit

        # --- Statut V et empreinte de la ligne ---
        # L'empreinte garde son maillon precedent : seule la ligne change de statut.
        # / The fingerprint keeps its previous link: only the status changes.
        ligne.status = LigneArticle.VALID
        nouvelle_empreinte = calculer_hmac(ligne, cle_hmac, ligne.previous_hmac or "")
        LigneArticle.objects.filter(pk=ligne.pk).update(
            status=LigneArticle.VALID,
            hmac_hash=nouvelle_empreinte,
        )

    # --- Pastilles de stock des caisses, apres le commit ---
    # Calculees apres la boucle : le stock reserve de la vente vient de disparaitre.
    # / Badges after commit, computed after the loop.
    if donnees_des_badges_par_produit:
        donnees_a_envoyer = [
            donnees_badge_stock(stock)
            for stock in donnees_des_badges_par_produit.values()
        ]
        transaction.on_commit(lambda: broadcast_stock_update(donnees_a_envoyer))

    logger.info(
        f"Vente {vente.uuid} : {len(lignes_a_valider)} ligne(s) validee(s)"
    )
    return produits_stock_negatif


def encaisser_et_valider(vente):
    """
    Encaisse une vente de la caisse, puis valide ses lignes (statut V, stock sorti).
    / Settles a register sale, then validates its lines (VALID, stock out).

    LOCALISATION : laboutik/validation_des_lignes.py

    LE SEUL point d'encaissement de la caisse : jamais une vente reglee ne garde une
    ligne O. Les deux pas sont dans la meme transaction : si la validation echoue,
    l'encaissement est annule aussi.
    Rejouer est sans effet : `encaisser_vente` rend une vente deja reglee telle
    quelle, et ses lignes sont deja en V.
    / The register's only settlement point. Both steps share one transaction.

    :param vente: la Vente EN_ATTENTE
    :return: tuple (la Vente encaissee, produits dont le stock est devenu negatif)
    """
    with transaction.atomic():
        vente_encaissee = encaisser_vente(vente)
        produits_stock_negatif = valider_les_lignes_de_la_vente(vente_encaissee)
    return vente_encaissee, produits_stock_negatif
