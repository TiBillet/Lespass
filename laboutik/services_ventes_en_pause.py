"""
Ventes en pause : le panier de la caisse mis de cote, pour plus tard
/ Paused sales: the POS cart put aside, for later

LOCALISATION : laboutik/services_ventes_en_pause.py

UNE VENTE EN PAUSE = UN PANIER SAUVEGARDE. C'est une `CommandeSauvegarde` au statut
EN_PAUSE, sans table et sans `Vente`, avec un `ArticleCommandeSauvegarde` par ligne
du panier (produit, tarif, quantite, montant au moment de la pause).
Rien n'est ecrit en compta : aucune vente, aucune ligne de vente, aucun reglement,
aucun mouvement de stock. Supprimer une vente en pause l'efface sans trace.

CYCLE DE VIE :
1. Mettre en pause (caisse, sans table) : le panier devient une commande EN_PAUSE.
2. Ecran Ventes : la liste des ventes en pause (`ventes_en_pause`).
3. Reprendre : la caisse de son point de vente s'ouvre avec ?reprendre=<uuid>. Elle
   lit la commande sous verrou, remet ses lignes dans le panier, puis la supprime
   (`reprendre_la_vente_en_pause`). Les lignes y sont modifiables.
   Les prix sont recalcules a l'encaissement, comme pour tout panier.
4. Ou supprimer.
5. Cloture de caisse : elles sont listees avec les tables non encaissees ; une
   cloture forcee les supprime (`supprimer_toutes_les_ventes_en_pause`).

Appele par / Called by : laboutik/views.py (VentesEnPauseViewSet, recap_en_cours,
point_de_vente, cloturer).
"""

from django.db import transaction

from laboutik.models import ArticleCommandeSauvegarde, CommandeSauvegarde


def mettre_le_panier_en_pause(point_de_vente, articles_panier, operateur):
    """
    Enregistre le panier de la caisse comme une vente en pause.
    / Saves the POS cart as a paused sale.

    LOCALISATION : laboutik/services_ventes_en_pause.py

    L'appelant a deja verifie le panier : pas vide, et chaque article accepte
    (services_table.raison_du_refus_d_un_article_de_table). Le montant de chaque
    ligne est garde dans `reste_a_payer`, pour l'affichage de l'ecran Ventes.

    :param point_de_vente: `PointDeVente` de la caisse
    :param articles_panier: liste de dicts de `_extraire_articles_du_panier`
    :param operateur: l'utilisateur de la caisse, ou None
    :return: la `CommandeSauvegarde` EN_PAUSE creee
    """
    with transaction.atomic():
        commande_en_pause = CommandeSauvegarde.objects.create(
            table=None,
            vente=None,
            point_de_vente=point_de_vente,
            statut=CommandeSauvegarde.EN_PAUSE,
            responsable=operateur,
        )
        for article_du_panier in articles_panier:
            quantite = int(article_du_panier["quantite"])
            ArticleCommandeSauvegarde.objects.create(
                commande=commande_en_pause,
                product=article_du_panier["product"],
                price=article_du_panier["price"],
                qty=quantite,
                reste_a_payer=article_du_panier["prix_centimes"] * quantite,
                reste_a_servir=quantite,
                statut=ArticleCommandeSauvegarde.EN_ATTENTE,
            )
    return commande_en_pause


def commandes_en_pause():
    """
    Les commandes EN_PAUSE, la plus ancienne en premier.
    / The paused orders, oldest first.

    :return: QuerySet de `CommandeSauvegarde`
    """
    return (
        CommandeSauvegarde.objects.filter(statut=CommandeSauvegarde.EN_PAUSE)
        .select_related("point_de_vente")
        .order_by("datetime")
    )


def ventes_en_pause():
    """
    Les ventes en pause, pretes pour l'ecran Ventes et l'alerte de cloture.
    / Paused sales, ready for the Sales screen and the closure alert.

    LOCALISATION : laboutik/services_ventes_en_pause.py

    Le total est celui du moment de la pause (`reste_a_payer` des lignes). A la
    reprise, la caisse recalcule les prix du moment.
    / The total is the one at pause time; prices are recomputed on resume.

    :return: liste de dicts (commande, heure, point_de_vente, nombre_d_articles,
             total_centimes, articles : liste de dicts nom, quantite, total_centimes)
    """
    ventes = []
    for commande in commandes_en_pause().prefetch_related("articles__product"):
        articles = []
        nombre_d_articles = 0
        total_en_centimes = 0
        for article in commande.articles.all():
            articles.append(
                {
                    "nom": article.product.name,
                    "quantite": article.qty,
                    "total_centimes": article.reste_a_payer,
                }
            )
            nombre_d_articles += article.qty
            total_en_centimes += article.reste_a_payer
        ventes.append(
            {
                "commande": commande,
                "heure": commande.datetime,
                "point_de_vente": commande.point_de_vente,
                "nombre_d_articles": nombre_d_articles,
                "total_centimes": total_en_centimes,
                "articles": articles,
            }
        )
    return ventes


def lignes_pour_reprendre(commande, tarifs_vendables):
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

    :param commande: `CommandeSauvegarde` EN_PAUSE
    :param tarifs_vendables: QuerySet des tarifs que la caisse vend
                             (views.py:_tarifs_vendables_a_la_caisse)
    :return: tuple (lignes : liste de dicts, noms_ecartes : liste de str)
    """
    point_de_vente = commande.point_de_vente
    uuids_des_produits_du_point_de_vente = set()
    if point_de_vente is not None:
        for uuid_du_produit in point_de_vente.products.filter(publish=True).values_list(
            "uuid", flat=True
        ):
            uuids_des_produits_du_point_de_vente.add(uuid_du_produit)

    lignes = []
    noms_ecartes = []
    for article in commande.articles.select_related("product", "price"):
        produit = article.product
        tarifs_du_produit = list(tarifs_vendables.filter(product=produit))
        uuids_des_tarifs_du_produit = []
        for tarif in tarifs_du_produit:
            uuids_des_tarifs_du_produit.append(tarif.uuid)

        article_encore_vendable = (
            produit.uuid in uuids_des_produits_du_point_de_vente
            and article.price_id in uuids_des_tarifs_du_produit
        )
        if not article_encore_vendable:
            noms_ecartes.append(produit.name)
            continue

        produit_a_un_seul_tarif = len(tarifs_du_produit) == 1
        if produit_a_un_seul_tarif:
            line_id = str(produit.uuid)
        else:
            line_id = f"{produit.uuid}--{article.price_id}"

        lignes.append(
            {
                "line_id": line_id,
                "uuid": str(produit.uuid),
                "price_uuid": str(article.price_id),
                "un_seul_tarif": produit_a_un_seul_tarif,
                "quantite": article.qty,
                "nom": produit.name,
                "prix_centimes": int(round(article.price.prix * 100)),
            }
        )
    return lignes, noms_ecartes


def reprendre_la_vente_en_pause(uuid_de_la_commande, point_de_vente, tarifs_vendables):
    """
    Reprend une vente en pause : lit ses lignes, puis l'efface. Une seule fois.
    / Resumes a paused sale: reads its lines, then deletes it. Only once.

    LOCALISATION : laboutik/services_ventes_en_pause.py

    La commande est relue SOUS VERROU (select_for_update), dans la meme transaction
    que sa suppression. Deux caisses qui reprennent la meme vente en meme temps :
    la 2e attend la fin de la 1re, puis ne trouve plus rien (la ligne est effacee).
    Sans ce verrou, les deux recevraient les lignes, et le panier pourrait etre
    encaisse deux fois.
    / Re-read UNDER LOCK, in the same transaction as the deletion: a 2nd terminal
    waits, then finds nothing. Without it, the cart could be paid twice.

    Seulement une vente en pause de CE point de vente.

    Appele par / Called by : views.py:CaisseViewSet.point_de_vente (?reprendre=<uuid>)

    :param uuid_de_la_commande: uuid de la `CommandeSauvegarde` EN_PAUSE (str)
    :param point_de_vente: `PointDeVente` de la caisse
    :param tarifs_vendables: QuerySet des tarifs que la caisse vend
    :return: tuple (lignes, noms_ecartes), ou None si la vente n'existe plus
    """
    with transaction.atomic():
        commande_a_reprendre = (
            CommandeSauvegarde.objects.select_for_update()
            .filter(
                uuid=uuid_de_la_commande,
                statut=CommandeSauvegarde.EN_PAUSE,
                point_de_vente=point_de_vente,
            )
            .first()
        )
        if commande_a_reprendre is None:
            return None
        lignes_reprises, noms_ecartes = lignes_pour_reprendre(
            commande_a_reprendre, tarifs_vendables
        )
        supprimer_la_vente_en_pause(commande_a_reprendre)
    return lignes_reprises, noms_ecartes


def supprimer_la_vente_en_pause(commande):
    """
    Efface une vente en pause et ses articles. Rien d'autre n'existe a defaire.
    / Deletes a paused sale and its articles. Nothing else to undo.

    :param commande: `CommandeSauvegarde` EN_PAUSE
    """
    with transaction.atomic():
        commande.articles.all().delete()
        commande.delete()


def supprimer_toutes_les_ventes_en_pause():
    """
    Cloture forcee : toutes les ventes en pause sont effacees.
    / Forced closure: every paused sale is deleted.

    :return: nombre de ventes supprimees (int)
    """
    nombre_de_ventes_supprimees = 0
    with transaction.atomic():
        for commande in commandes_en_pause():
            supprimer_la_vente_en_pause(commande)
            nombre_de_ventes_supprimees += 1
    return nombre_de_ventes_supprimees
