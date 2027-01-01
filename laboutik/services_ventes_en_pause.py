"""
Ventes en pause : le panier de la caisse mis de cote, pour plus tard
/ Paused sales: the POS cart put aside, for later

LOCALISATION : laboutik/services_ventes_en_pause.py

UNE VENTE EN PAUSE = UNE VENTE EN ATTENTE, SANS TABLE ET SANS REGLEMENT. C'est une
`Vente` de caisse EN_ATTENTE, avec une `LigneArticle` O par article du panier, au prix
du moment de la pause. Les lignes reservent leur stock (laboutik/validation_des_lignes.py) :
une autre caisse ne peut pas vendre ce qui est mis de cote. Rien n'est encaisse : pas
de numero, pas d'empreinte, pas de reglement, aucun stock sorti. Les rapports ne lisent
que les ventes reglees : ils ne la voient pas.
/ A paused sale = a pending register sale, without table nor payment. Its CREATED lines
reserve their stock. Nothing is settled.

LA REGLE QUI RECONNAIT UNE PAUSE (`ventes_en_pause_du_lieu`) : une vente de caisse
(LABOUTIK), de nature VENTE, EN_ATTENTE, sans table, sans reglement, avec au moins une
ligne. Les autres ventes en attente de la caisse ne la remplissent pas :
- l'addition d'une table porte sa table (`Vente.table`) ;
- une addition partagee du comptoir a deja un reglement (sa 1re part est ecrite dans la
  meme transaction que la vente) ;
- un paiement ouvre sa vente et l'encaisse dans la meme transaction : apres le commit,
  elle est reglee ;
- un vidage de carte est de nature VIDAGE_CARTE.
/ The deduced rule. Table bills carry their table, shared bills have a payment, a
payment opens and settles its sale in one transaction, a card emptying is not a VENTE.

CYCLE DE VIE :
1. Mettre en pause (caisse, sans table) : une Vente EN_ATTENTE et ses lignes O
   (views.py:VentesEnPauseViewSet.mettre_en_pause).
2. Ecran Ventes : la liste des ventes en pause (`ventes_en_pause`).
3. Reprendre : la caisse de son point de vente s'ouvre avec ?reprendre=<uuid>. Elle
   lit la vente sous verrou, remet ses lignes dans le panier, puis l'efface
   (`reprendre_la_vente_en_pause`). Le panier est un panier ordinaire : ses lignes y
   sont modifiables, et ses prix sont recalcules a l'encaissement, qui ecrit une
   nouvelle vente.
4. Ou supprimer (`supprimer_la_vente_en_pause`).
5. Cloture de caisse : elles sont listees avec les tables non encaissees ; une
   cloture forcee les supprime (`supprimer_toutes_les_ventes_en_pause`).

EFFACER UNE PAUSE est permis : elle n'a ni numero, ni empreinte, ni reglement, et son
stock n'est jamais sorti. Ses lignes puis la vente sont supprimees ; les pastilles de
stock des caisses remontent.
/ Deleting a pause is allowed: no number, no fingerprint, no payment, no stock out.

Appele par / Called by : laboutik/views.py (VentesEnPauseViewSet, recap_en_cours,
point_de_vente, cloturer).
"""

from django.db import transaction

from BaseBillet.models import LigneArticle, SaleOrigin
from BaseBillet.models_vente import Vente
from BaseBillet.services_vente import ouvrir_vente
from laboutik.validation_des_lignes import prevenir_les_caisses_du_stock_reserve


def ventes_en_pause_du_lieu():
    """
    Les ventes en pause, la plus ancienne en premier : la regle qui les reconnait.
    / Paused sales, oldest first: the rule that recognises them.

    LOCALISATION : laboutik/services_ventes_en_pause.py

    Une vente de caisse, de nature VENTE, EN_ATTENTE, sans table, sans reglement, avec
    au moins une ligne. Voir l'en-tete du module pour les ventes qu'elle ecarte.

    :return: QuerySet de `Vente`
    """
    return (
        Vente.objects.filter(
            origine=SaleOrigin.LABOUTIK,
            nature=Vente.Nature.VENTE,
            statut=Vente.Statut.EN_ATTENTE,
            table__isnull=True,
            reglements__isnull=True,
            articles__isnull=False,
        )
        .select_related("point_de_vente")
        .distinct()
        .order_by("datetime_creation")
    )


def ouvrir_la_vente_en_pause(point_de_vente, operateur, commentaire=""):
    """
    Ouvre la vente d'une pause : une Vente EN_ATTENTE, sans table.
    / Opens a pause's sale: a pending sale without a table.

    LOCALISATION : laboutik/services_ventes_en_pause.py

    A appeler DANS la transaction qui ecrit ensuite ses lignes
    (views.py:VentesEnPauseViewSet.mettre_en_pause) : une vente sans ligne n'est pas
    une pause.

    :param point_de_vente: `PointDeVente` de la caisse
    :param operateur: l'utilisateur de la caisse, ou None
    :param commentaire: commentaire du panier (prénom, bipper, consigne), ou ""
    :return: la `Vente` ouverte
    """
    return ouvrir_vente(
        origine=SaleOrigin.LABOUTIK,
        nature=Vente.Nature.VENTE,
        point_de_vente=point_de_vente,
        operateur=operateur,
        commentaire=commentaire,
    )


def _lignes_de_la_vente(vente):
    """Les lignes d'une vente en pause, avec produit et tarif, dans l'ordre d'ecriture.
    / A paused sale's lines, with product and price, in write order."""
    return (
        LigneArticle.objects.filter(vente=vente)
        .select_related("pricesold__productsold__product", "pricesold__price")
        .order_by("datetime", "uuid")
    )


def ventes_en_pause():
    """
    Les ventes en pause, pretes pour l'ecran Ventes et l'alerte de cloture.
    / Paused sales, ready for the Sales screen and the closure alert.

    LOCALISATION : laboutik/services_ventes_en_pause.py

    Le total est celui du moment de la pause (total catalogue des lignes). A la
    reprise, la caisse recalcule les prix du moment.
    / The total is the one at pause time; prices are recomputed on resume.

    :return: liste de dicts (vente, heure, point_de_vente, commentaire, nombre_d_articles,
             total_centimes, articles : liste de dicts nom, quantite, total_centimes)
    """
    ventes = []
    for vente in ventes_en_pause_du_lieu():
        articles = []
        nombre_d_articles = 0
        total_en_centimes = 0
        for ligne in _lignes_de_la_vente(vente):
            # Une pause refuse les tarifs au poids : la quantite est entiere.
            # / A pause refuses weighed prices: the quantity is a whole number.
            quantite = int(ligne.qty)
            articles.append(
                {
                    "nom": ligne.pricesold.productsold.product.name,
                    "quantite": quantite,
                    "total_centimes": ligne.total_catalogue,
                }
            )
            nombre_d_articles += quantite
            total_en_centimes += ligne.total_catalogue
        ventes.append(
            {
                "vente": vente,
                "heure": vente.datetime_creation,
                "point_de_vente": vente.point_de_vente,
                "commentaire": vente.commentaire,
                "nombre_d_articles": nombre_d_articles,
                "total_centimes": total_en_centimes,
                "articles": articles,
            }
        )
    return ventes


def lignes_pour_reprendre(vente, tarifs_vendables):
    """
    Les lignes d'une vente en pause, pretes a repartir dans le panier de la caisse.
    / A paused sale's lines, ready to go back into the POS cart.

    LOCALISATION : laboutik/services_ventes_en_pause.py

    Chaque ligne porte ce que le panier attend d'un clic sur une tuile
    (static/js/addition.js:additionInsertArticle) :
    - `line_id` : l'uuid du produit s'il n'a qu'un tarif vendable (tuile simple),
      sinon « produit--tarif » (tuile a plusieurs tarifs). Meme regle que les tuiles
      (views.py:_construire_donnees_articles, `multi_tarif`) : ainsi un clic sur la
      tuile apres la reprise ajoute a la meme ligne ;
    - le prix du moment (le tarif peut avoir change depuis la pause).
    Un article qui n'est plus vendable sur ce point de vente (produit retire, tarif
    depublie) est ecarte et rendu a part, pour le signaler au caissier.
    Deux lignes du meme tarif (deux pauses reprises puis remises en pause, par exemple)
    redonnent une seule ligne du panier, quantites additionnees.

    :param vente: `Vente` en pause
    :param tarifs_vendables: QuerySet des tarifs que la caisse vend
                             (views.py:_tarifs_vendables_a_la_caisse)
    :return: tuple (lignes : liste de dicts, noms_ecartes : liste de str)
    """
    point_de_vente = vente.point_de_vente
    uuids_des_produits_du_point_de_vente = set()
    if point_de_vente is not None:
        for uuid_du_produit in point_de_vente.products.filter(publish=True).values_list(
            "uuid", flat=True
        ):
            uuids_des_produits_du_point_de_vente.add(uuid_du_produit)

    lignes_par_line_id = {}
    noms_ecartes = []
    for ligne_de_la_vente in _lignes_de_la_vente(vente):
        produit = ligne_de_la_vente.pricesold.productsold.product
        tarif = ligne_de_la_vente.pricesold.price
        tarifs_du_produit = list(tarifs_vendables.filter(product=produit))
        uuids_des_tarifs_du_produit = []
        for tarif_vendable in tarifs_du_produit:
            uuids_des_tarifs_du_produit.append(tarif_vendable.uuid)

        article_encore_vendable = (
            produit.uuid in uuids_des_produits_du_point_de_vente
            and tarif.uuid in uuids_des_tarifs_du_produit
        )
        if not article_encore_vendable:
            if produit.name not in noms_ecartes:
                noms_ecartes.append(produit.name)
            continue

        produit_a_un_seul_tarif = len(tarifs_du_produit) == 1
        if produit_a_un_seul_tarif:
            line_id = str(produit.uuid)
        else:
            line_id = f"{produit.uuid}--{tarif.uuid}"

        quantite = int(ligne_de_la_vente.qty)
        ligne_deja_vue = lignes_par_line_id.get(line_id)
        if ligne_deja_vue is not None:
            ligne_deja_vue["quantite"] += quantite
            continue
        lignes_par_line_id[line_id] = {
            "line_id": line_id,
            "uuid": str(produit.uuid),
            "price_uuid": str(tarif.uuid),
            "un_seul_tarif": produit_a_un_seul_tarif,
            "quantite": quantite,
            "nom": produit.name,
            "prix_centimes": int(round(tarif.prix * 100)),
        }

    lignes = []
    for ligne in lignes_par_line_id.values():
        lignes.append(ligne)
    return lignes, noms_ecartes


def reprendre_la_vente_en_pause(uuid_de_la_vente, point_de_vente, tarifs_vendables):
    """
    Reprend une vente en pause : lit ses lignes et son commentaire, puis l'efface. Une
    seule fois.
    / Resumes a paused sale: reads its lines and comment, then deletes it. Only once.

    LOCALISATION : laboutik/services_ventes_en_pause.py

    La vente est relue SOUS VERROU (select_for_update), dans la meme transaction
    que sa suppression. Deux caisses qui reprennent la meme vente en meme temps :
    la 2e attend la fin de la 1re, puis ne trouve plus rien (la vente est effacee).
    Sans ce verrou, les deux recevraient les lignes, et le panier pourrait etre
    encaisse deux fois.
    / Re-read UNDER LOCK, in the same transaction as the deletion: a 2nd terminal
    waits, then finds nothing. Without it, the cart could be paid twice.

    Seulement une vente en pause de CE point de vente.

    Appele par / Called by : views.py:CaisseViewSet.point_de_vente (?reprendre=<uuid>)

    :param uuid_de_la_vente: uuid de la `Vente` en pause (str)
    :param point_de_vente: `PointDeVente` de la caisse
    :param tarifs_vendables: QuerySet des tarifs que la caisse vend
    :return: tuple (lignes, noms_ecartes, commentaire), ou None si la vente n'est plus en pause
    """
    with transaction.atomic():
        vente_a_reprendre = _vente_en_pause_verrouillee(
            uuid_de_la_vente, point_de_vente=point_de_vente
        )
        if vente_a_reprendre is None:
            return None
        lignes_reprises, noms_ecartes = lignes_pour_reprendre(
            vente_a_reprendre, tarifs_vendables
        )
        commentaire = vente_a_reprendre.commentaire
        _effacer_la_vente_en_pause(vente_a_reprendre)
    return lignes_reprises, noms_ecartes, commentaire


def _vente_en_pause_verrouillee(uuid_de_la_vente, point_de_vente=None):
    """
    La vente en pause relue sous verrou, ou None si elle n'est plus en pause.
    / The paused sale re-read under lock, or None if it is no longer paused.

    La regle est relue APRES le verrou : entre la lecture de l'ecran et ce verrou, la
    vente a pu etre reprise ou supprimee par une autre caisse.
    / The rule is re-read after the lock.

    :param uuid_de_la_vente: uuid (str)
    :param point_de_vente: `PointDeVente`, ou None pour tout point de vente
    :return: `Vente` verrouillee, ou None
    """
    ventes = Vente.objects.select_for_update().filter(uuid=uuid_de_la_vente)
    if point_de_vente is not None:
        ventes = ventes.filter(point_de_vente=point_de_vente)
    vente_verrouillee = ventes.first()
    if vente_verrouillee is None:
        return None
    la_vente_est_toujours_en_pause = ventes_en_pause_du_lieu().filter(
        pk=vente_verrouillee.pk
    ).exists()
    if not la_vente_est_toujours_en_pause:
        return None
    return vente_verrouillee


def _effacer_la_vente_en_pause(vente):
    """
    Efface les lignes puis la vente d'une pause, et previent les caisses.
    / Deletes a pause's lines then its sale, and tells the terminals.

    A appeler sous le verrou de la vente, la regle de la pause deja verifiee : la vente
    n'a ni reglement, ni numero, ni stock sorti. Les pastilles de stock remontent
    apres le commit.
    / Call under the sale's lock, once the pause rule is checked.
    """
    lignes = list(_lignes_de_la_vente(vente))
    produits_de_la_vente = []
    for ligne in lignes:
        produits_de_la_vente.append(ligne.pricesold.productsold.product)
    LigneArticle.objects.filter(vente=vente).delete()
    vente.delete()
    prevenir_les_caisses_du_stock_reserve(produits_de_la_vente)


def supprimer_la_vente_en_pause(uuid_de_la_vente):
    """
    Efface une vente en pause. Rien d'autre n'existe a defaire.
    / Deletes a paused sale. Nothing else to undo.

    :param uuid_de_la_vente: uuid de la `Vente` en pause (str)
    :return: True si elle a ete effacee, False si elle n'etait plus en pause
    """
    with transaction.atomic():
        vente_a_effacer = _vente_en_pause_verrouillee(uuid_de_la_vente)
        if vente_a_effacer is None:
            return False
        _effacer_la_vente_en_pause(vente_a_effacer)
    return True


def supprimer_toutes_les_ventes_en_pause():
    """
    Cloture forcee : toutes les ventes en pause sont effacees.
    / Forced closure: every paused sale is deleted.

    :return: nombre de ventes supprimees (int)
    """
    nombre_de_ventes_supprimees = 0
    with transaction.atomic():
        uuids_des_ventes = list(ventes_en_pause_du_lieu().values_list("uuid", flat=True))
        for uuid_de_la_vente in uuids_des_ventes:
            if supprimer_la_vente_en_pause(uuid_de_la_vente):
                nombre_de_ventes_supprimees += 1
    return nombre_de_ventes_supprimees
