"""
Addition d'une table du mode restaurant
/ Restaurant mode table bill

LOCALISATION : laboutik/services_table.py

Une table qui commande a UNE addition : une `Vente` EN_ATTENTE, sans article ni
reglement. Chaque envoi (« Ajouter a la table ») cree une `CommandeSauvegarde`
rattachee a cette vente (`commande.vente`), avec ses `ArticleCommandeSauvegarde`.

Les `LigneArticle` de chaque envoi sont ecrites dans la vente de l'addition des
« Ajouter et envoyer » (laboutik/views.py:_ecrire_les_lignes_de_la_commande), avec
`uuid_transaction` = l'uuid de la commande. Les lignes naissent au statut O : leur
stock est reserve, et sort a l'encaissement (laboutik/validation_des_lignes.py).
Les `Reglement` s'ecrivent au paiement, qui reprend la vente de l'addition
(`reprendre_la_vente_de_l_addition`). Il n'ecrit des lignes que pour le panier en
cours : les articles de l'addition (`deja_commande`) sont sautes par
views.py:_creer_lignes_articles. Les rapports ne lisent que les ventes reglees : ils
ne voient rien avant le paiement.

UNE ADDITION DE TABLE SE PAIE PAR TOUS LES MOYENS DE LA CAISSE. La carte cashless et
OFFRIR posent des montants SUR les lignes deja ecrites, au paiement : la part en jetons
cadeau, ou la part offerte (BaseBillet/services_vente.py:appliquer_le_paiement_a_un_article).
C'est permis tant que la vente est en attente : elle n'a ni numero ni empreinte, et
c'est la vente qu'on chaine, pas les lignes (D18). Seule exception : une addition qui
contient un article en points ne se paie pas en cashless
(views.py:_refus_si_moyen_interdit_pour_une_table).

Le prix d'une addition est FIGE a la commande : `reste_a_payer` le garde. Un tarif
modifie ensuite ne change pas ce que la table doit.

Un article demande une preparation si sa categorie a une imprimante POUR LE POINT DE
VENTE de sa commande (`ImprimanteDeCategorie`, `_imprimante_de_preparation_prevue`).
Sans imprimante (boisson servie au bar...), il n'y a rien a envoyer, et il n'attend
aucun « Envoi prepa ».

CYCLE DE VIE :
1. 1er envoi : ouverture de la Vente EN_ATTENTE, commande OPEN, ses lignes, table OCCUPEE.
2. Envois suivants : nouvelle commande OPEN et ses lignes, meme vente.
3. Paiement : reglements (et lignes du panier en cours) ecrits, vente REGLEE.
4. `cloturer_l_addition` : commandes PAID, articles SERVI, table LIBRE.

Appele par / Called by : laboutik/views.py (point_de_vente, ajouter_a_la_table,
moyens_paiement, _executer_paiement, _ouvrir_la_vente_de_caisse...).
"""

from django.db import transaction
from django.db.models import Exists, OuterRef
from django.utils.translation import gettext as _

from BaseBillet.models import Product, SaleOrigin
from BaseBillet.models_vente import Reglement, Vente
from BaseBillet.services_vente import annuler_vente, ouvrir_vente
from laboutik.validation_des_lignes import prevenir_les_caisses_du_stock_libere
from laboutik.models import (
    ArticleCommandeSauvegarde,
    CommandeSauvegarde,
    ImprimanteDeCategorie,
    Table,
)

# Une commande dans ces statuts fait encore partie de l'addition a payer.
# / An order in these statuses is still part of the bill to pay.
STATUTS_DES_COMMANDES_A_PAYER = (
    CommandeSauvegarde.OPEN,
    CommandeSauvegarde.SERVED,
)

# Un article dans ces statuts est encore du. Un article ANNULE ne se paie pas.
# / An article in these statuses is still owed. A cancelled one is not paid.
STATUTS_DES_ARTICLES_A_PAYER = (
    ArticleCommandeSauvegarde.EN_ATTENTE,
    ArticleCommandeSauvegarde.EN_COURS,
    ArticleCommandeSauvegarde.PRET,
    ArticleCommandeSauvegarde.SERVI,
)

# Un article dans ces statuts est parti en preparation et n'est pas encore servi.
# / An article in these statuses went to preparation and is not served yet.
STATUTS_DES_ARTICLES_EN_PREPARATION = (
    ArticleCommandeSauvegarde.EN_COURS,
    ArticleCommandeSauvegarde.PRET,
)

# Methodes de caisse des recharges : elles demandent la carte du client.
# / Top-up methods: they need the customer's card.
METHODES_DE_RECHARGE = (
    Product.RECHARGE_EUROS,
    Product.RECHARGE_CADEAU,
    Product.RECHARGE_TEMPS,
)

# Classe CSS du statut de la table (restaurant_interface.css, .table-statut--*)
# / CSS class of the table status
CLASSES_CSS_DES_STATUTS = {
    Table.LIBRE: "libre",
    Table.OCCUPEE: "occupee",
    Table.SERVIE: "servie",
}


class AdditionDejaReglee(ValueError):
    """
    L'addition n'est plus en attente : un autre terminal vient de l'encaisser.
    / The bill is no longer pending: another terminal has just settled it.

    Interceptee par PaiementViewSet.payer() et payer_complementaire().
    """


class AdditionModifiee(ValueError):
    """
    L'addition a change pendant le paiement : le total lu n'est plus le bon.
    / The bill changed during the payment: the total read is no longer right.

    Interceptee par PaiementViewSet.payer() et payer_complementaire().
    """


class TableAvecUnSoldeDu(ValueError):
    """
    La table doit encore de l'argent : elle ne peut pas etre supprimee.
    / The table still owes money: it cannot be deleted.
    """


class TableDefinitive(ValueError):
    """
    La table est definitive (creee dans l'admin) : la caisse ne peut pas la supprimer.
    / The table is permanent (created in the admin): the POS cannot delete it.
    """


def _libelle_du_statut(statut_de_la_table):
    """
    Le statut ecrit en clair, avec les memes mots que la grille des tables
    (cotton/tables_definition.html). Les choix du modele ont des msgids anglais.
    / The status in plain words, same as the table grid legend.
    """
    if statut_de_la_table == Table.OCCUPEE:
        return _("Occupée")
    if statut_de_la_table == Table.SERVIE:
        return _("Servie")
    return _("Libre")


def raison_du_refus_d_un_article_de_table(article_du_panier):
    """
    Dit pourquoi un article du panier ne peut pas aller sur une addition de table.
    / Tells why a cart article cannot go on a table bill.

    LOCALISATION : laboutik/services_table.py

    Une addition est payee plus tard, sans la carte du client ni aucune saisie.
    On refuse donc ce qui ne se regle qu'au comptoir :
    - un tarif en points ou en temps (paye par la carte du client) ;
    - un retour de consigne (rend de l'argent, se regle seul) ;
    - un tarif au poids, au volume ou a prix libre (demande une saisie) ;
    - une recharge, une adhesion, un billet (demandent le client).

    :param article_du_panier: dict de `_extraire_articles_du_panier` (product, price...)
    :return: le message de refus (str), ou None si l'article est accepte
    """
    produit = article_du_panier["product"]
    tarif = article_du_panier["price"]

    tarif_en_points = tarif.asset_id is not None or tarif.non_fiduciaire
    if tarif_en_points:
        return _(
            "Un tarif en points ou en temps ne passe pas par une "
            "commande de table : encaissez-le au comptoir."
        )

    if produit.methode_caisse == Product.RETOUR_CONSIGNE:
        return _("Un retour de consigne se règle au comptoir, pas depuis une commande.")

    tarif_avec_saisie = (
        tarif.poids_mesure
        or tarif.free_price
        or article_du_panier.get("custom_amount_centimes") is not None
        or article_du_panier.get("weight_amount") is not None
    )
    if tarif_avec_saisie:
        return _(
            "Un tarif au poids, au volume ou à prix libre ne passe pas "
            "par une commande de table : encaissez-le au comptoir."
        )

    produit_qui_demande_le_client = (
        produit.methode_caisse in METHODES_DE_RECHARGE
        or produit.categorie_article == Product.ADHESION
        or article_du_panier.get("est_billet", False)
    )
    if produit_qui_demande_le_client:
        return _(
            "Une recharge, une adhésion ou un billet se règle au comptoir, "
            "pas depuis une commande de table."
        )

    return None


def _imprimante_de_preparation_prevue():
    """
    Sous-requete : l'article de commande a-t-il une imprimante de preparation ?
    / Subquery: does the order article have a preparation printer?

    LOCALISATION : laboutik/services_table.py

    Oui s'il existe une `ImprimanteDeCategorie` pour la categorie du produit ET le
    point de vente de la commande. A utiliser sur un queryset
    d'`ArticleCommandeSauvegarde`, en filtre ou en annotation.

    Meme regle que l'impression (printing/tasks.py:imprimer_commande).
    Une imprimante desactivee compte : la preparation est attendue, mais son
    ticket ne sort pas. La vue le signale (`noms_des_imprimantes_desactivees`).

    :return: `Exists`
    """
    return Exists(
        ImprimanteDeCategorie.objects.filter(
            categorie=OuterRef("product__categorie_pos"),
            point_de_vente=OuterRef("commande__point_de_vente"),
        )
    )


def imprimante_de_la_categorie(categorie, point_de_vente):
    """
    L'imprimante de preparation d'une categorie, pour un point de vente.
    / The preparation printer of a category, for one point of sale.

    :param categorie: `CategorieProduct` ou None
    :param point_de_vente: `PointDeVente` ou None
    :return: `Printer`, ou None si la categorie ne part pas en preparation ici
    """
    if categorie is None or point_de_vente is None:
        return None
    ligne_trouvee = (
        ImprimanteDeCategorie.objects.select_related("printer")
        .filter(categorie=categorie, point_de_vente=point_de_vente)
        .first()
    )
    if ligne_trouvee is None:
        return None
    return ligne_trouvee.printer


def produit_demande_une_preparation(produit, point_de_vente):
    """
    Le produit part-il en preparation depuis ce point de vente ?
    Oui si sa categorie a une imprimante pour ce point de vente.
    / Does the product go to preparation from this point of sale?

    :param produit: `Product`
    :param point_de_vente: `PointDeVente` de la caisse
    :return: bool
    """
    imprimante = imprimante_de_la_categorie(produit.categorie_pos, point_de_vente)
    return imprimante is not None


def _prix_unitaire_fige_en_centimes(article_de_commande):
    """
    Le prix unitaire de la commande, garde par `reste_a_payer`.
    / The unit price at order time, kept by `reste_a_payer`.
    """
    return article_de_commande.reste_a_payer // article_de_commande.qty


def commandes_a_payer_de_la_table(table):
    """
    Les commandes de la table qui ne sont pas encore payees.
    / The table's orders not paid yet.

    :param table: `Table`
    :return: QuerySet de `CommandeSauvegarde`
    """
    return CommandeSauvegarde.objects.filter(
        table=table,
        statut__in=STATUTS_DES_COMMANDES_A_PAYER,
    )


def commandes_a_payer_de_la_vente(vente):
    """
    Les commandes non payees rattachees a la vente d'une addition.
    / The unpaid orders attached to a bill's sale.

    LOCALISATION : laboutik/services_table.py

    Meme regle que `commandes_a_payer_de_la_table`, mais par vente : une addition du
    service direct n'a pas de table (`CommandeSauvegarde.table` vide).
    / Same rule as by table, but by sale: a direct-service bill has no table.

    :param vente: `Vente` de l'addition
    :return: QuerySet de `CommandeSauvegarde`
    """
    return CommandeSauvegarde.objects.filter(
        vente=vente,
        statut__in=STATUTS_DES_COMMANDES_A_PAYER,
    )


def articles_a_payer_de_la_vente(vente):
    """
    Les articles encore dus d'une addition, par sa vente.
    / The articles still owed on a bill, by its sale.

    :param vente: `Vente` de l'addition
    :return: QuerySet d'`ArticleCommandeSauvegarde` (produit et tarif joints)
    """
    return ArticleCommandeSauvegarde.objects.filter(
        commande__vente=vente,
        commande__statut__in=STATUTS_DES_COMMANDES_A_PAYER,
        statut__in=STATUTS_DES_ARTICLES_A_PAYER,
    ).select_related("product", "price")


def articles_payes_par_des_parts(vente):
    """
    Les articles d'une addition deja payes par une part « articles ».
    / The bill's articles already paid by an "articles" part.

    LOCALISATION : laboutik/services_table.py

    Une part « articles » deplace les unites choisies dans une commande PAID de la
    meme vente, la vente restant EN_ATTENTE (services_addition_partagee.py). Ces
    articles gardent leur prix fige dans `reste_a_payer`.
    / A part moves the chosen units into a PAID order of the same pending sale.

    :param vente: `Vente` EN_ATTENTE de l'addition
    :return: QuerySet d'`ArticleCommandeSauvegarde`
    """
    return (
        ArticleCommandeSauvegarde.objects.filter(
            commande__vente=vente,
            commande__statut=CommandeSauvegarde.PAID,
        )
        .exclude(statut=ArticleCommandeSauvegarde.ANNULE)
        .select_related("product", "price")
    )


def montants_du_partage_de_la_vente(vente):
    """
    Le total, le deja paye et le reste d'une addition en attente.
    / The total, the already-paid amount and the remainder of a pending bill.

    LOCALISATION : laboutik/services_table.py

    - total = articles encore dus + articles deja payes par une part « articles » ;
    - deja paye = somme des reglements deja poses sur la vente (une part = un reglement) ;
    - reste = total - deja paye.
    Sans partage, deja paye vaut 0 et le reste vaut le total.
    A ne lire que sur une vente EN_ATTENTE : une fois encaissee, les articles passent a 0.
    / Without sharing, already-paid is 0. Only meaningful on a pending sale.

    :param vente: `Vente` EN_ATTENTE de l'addition
    :return: dict (total_centimes, deja_paye_centimes, reste_centimes)
    """
    total_en_centimes = 0
    for article_encore_du in articles_a_payer_de_la_vente(vente):
        total_en_centimes += article_encore_du.reste_a_payer
    for article_paye in articles_payes_par_des_parts(vente):
        total_en_centimes += article_paye.reste_a_payer

    deja_paye_en_centimes = 0
    for reglement in Reglement.objects.filter(vente=vente):
        deja_paye_en_centimes += reglement.montant

    return {
        "total_centimes": total_en_centimes,
        "deja_paye_centimes": deja_paye_en_centimes,
        "reste_centimes": total_en_centimes - deja_paye_en_centimes,
    }


def vente_de_l_addition_de_la_table(table):
    """
    La Vente EN_ATTENTE de l'addition de la table, ou None.
    / The table bill's PENDING sale, or None.

    LOCALISATION : laboutik/services_table.py

    On la retrouve par les commandes non payees de la table : elles portent
    toutes la meme vente (`ajouter_le_panier_a_la_table`).

    :param table: `Table`
    :return: `Vente` ou None
    """
    commande_rattachee = (
        commandes_a_payer_de_la_table(table)
        .filter(vente__statut=Vente.Statut.EN_ATTENTE)
        .select_related("vente")
        .first()
    )
    if commande_rattachee is None:
        return None
    return commande_rattachee.vente


def ventes_reglees_de_l_addition_de_la_table(table):
    """
    Les ventes REGLEES de la table dont des commandes restent a payer.
    / The table's SETTLED sales that still have unpaid orders.

    LOCALISATION : laboutik/services_table.py

    Juste apres un paiement reussi, la vente est REGLEE mais les commandes ne
    sont pas encore marquees payees : c'est le signe qu'il faut cloturer
    l'addition (`cloturer_l_addition`). Une fois cloturee, plus rien a trouver.
    Il peut y en avoir plusieurs : une cloture interrompue (processus arrete entre
    le paiement et la cloture) laisse une ancienne vente reglee a cloturer.
    / There may be several: an interrupted closure leaves an older settled sale.

    Appele par / Called by : views.py:_cloturer_l_addition_payee

    :param table: `Table`
    :return: liste de `Vente` REGLEES, sans doublon
    """
    commandes_rattachees = (
        commandes_a_payer_de_la_table(table)
        .filter(vente__statut=Vente.Statut.REGLEE)
        .select_related("vente")
    )
    ventes_reglees = []
    cles_des_ventes_deja_vues = set()
    for commande in commandes_rattachees:
        if commande.vente_id in cles_des_ventes_deja_vues:
            continue
        cles_des_ventes_deja_vues.add(commande.vente_id)
        ventes_reglees.append(commande.vente)
    return ventes_reglees


def ajouter_le_panier_a_la_table(
    table, point_de_vente, articles_panier, operateur, vente_de_l_addition=None
):
    """
    Ajoute le panier a l'addition de la table : une nouvelle commande.
    / Adds the cart to the table bill: one new order.

    LOCALISATION : laboutik/services_table.py

    FLUX (une seule transaction) :
    1. La vente de l'addition : celle donnee, sinon celle de la table,
       sinon une Vente EN_ATTENTE ouverte ici (sans cle d'idempotence).
    2. Une `CommandeSauvegarde` OPEN, rattachee a la table et a la vente.
    3. Un `ArticleCommandeSauvegarde` par article du panier.
    4. La table passe OCCUPEE.

    L'appelant a deja verifie chaque article (raison_du_refus_d_un_article_de_table).
    L'appelant ecrit ensuite les lignes de la commande dans la vente, dans la meme
    transaction (views.py:_ecrire_les_lignes_de_la_commande).

    Sans table (`table=None`) : addition du service direct, le temps d'un partage
    (services_addition_partagee.ouvrir_l_addition_du_panier). Toujours une nouvelle
    vente, et aucun statut de table a changer.
    / Without a table: a direct-service bill for sharing. Always a new sale.

    :param table: `Table`, ou None
    :param point_de_vente: `PointDeVente` de la caisse
    :param articles_panier: liste de dicts (product, price, quantite, prix_centimes)
    :param operateur: l'utilisateur qui prend la commande, ou None
    :param vente_de_l_addition: vente a utiliser (paiement d'une table), ou None
    :return: la `CommandeSauvegarde` creee
    """
    with transaction.atomic():
        # Le verrou de la table garantit une seule vente d'addition, meme si deux
        # terminaux envoient la premiere commande en meme temps.
        # / The table lock guarantees a single bill sale across terminals.
        if table is not None:
            Table.objects.select_for_update().get(pk=table.pk)

        if vente_de_l_addition is None and table is not None:
            vente_de_l_addition = vente_de_l_addition_de_la_table(table)
        if vente_de_l_addition is None:
            vente_de_l_addition = ouvrir_vente(
                origine=SaleOrigin.LABOUTIK,
                nature=Vente.Nature.VENTE,
                point_de_vente=point_de_vente,
                operateur=operateur,
                table=table,
            )

        commande = CommandeSauvegarde.objects.create(
            table=table,
            point_de_vente=point_de_vente,
            statut=CommandeSauvegarde.OPEN,
            responsable=operateur,
            vente=vente_de_l_addition,
        )

        for article_du_panier in articles_panier:
            quantite = int(article_du_panier["quantite"])
            prix_unitaire_en_centimes = article_du_panier["prix_centimes"]
            ArticleCommandeSauvegarde.objects.create(
                commande=commande,
                product=article_du_panier["product"],
                price=article_du_panier["price"],
                qty=quantite,
                reste_a_payer=prix_unitaire_en_centimes * quantite,
                reste_a_servir=quantite,
                statut=ArticleCommandeSauvegarde.EN_ATTENTE,
            )

        if table is not None:
            table.statut = Table.OCCUPEE
            table.save(update_fields=["statut"])

    return commande


def _articles_a_payer_de_la_table(table):
    """
    Les articles encore dus de la table, avec leur produit et leur tarif.
    / The table's articles still owed, with product and price.

    Chaque article porte `demande_une_preparation` (bool) : sa categorie a une
    imprimante pour le point de vente de sa commande. Une seule requete pour tous.
    / Each article carries `demande_une_preparation` (bool), in a single query.

    Seules les commandes rattachees a une vente EN_ATTENTE font partie de l'addition.
    - Une commande sans vente (anciennes routes de CommandeViewSet) n'a aucune ligne
      dans la vente de l'addition : la compter ferait payer des articles sans ligne,
      et `encaisser_vente` refuserait le paiement (EgaliteDeVenteRompue).
    - Une commande d'une vente deja REGLEE (cloture interrompue) est payee : la
      compter la ferait payer une 2e fois. Le prochain paiement de la table la cloture
      (views.py:_cloturer_l_addition_payee).
    / Only orders of a PENDING sale belong to the bill: sale-less orders have no
    lines, and orders of a settled sale are already paid.
    """
    return (
        ArticleCommandeSauvegarde.objects.filter(
            commande__table=table,
            commande__vente__statut=Vente.Statut.EN_ATTENTE,
            commande__statut__in=STATUTS_DES_COMMANDES_A_PAYER,
            statut__in=STATUTS_DES_ARTICLES_A_PAYER,
        )
        .select_related("product__categorie_pos", "price")
        .annotate(demande_une_preparation=_imprimante_de_preparation_prevue())
    )


def articles_panier_de_l_addition(table):
    """
    Les articles de l'addition, au format du panier de la caisse.
    / The bill's articles, in the POS cart format.

    LOCALISATION : laboutik/services_table.py

    Meme format que `_extraire_articles_du_panier` (laboutik/views.py) : les flux
    de paiement les traitent comme un panier ordinaire. Un meme produit au meme
    tarif et au meme prix, envoye en plusieurs fois, donne une seule ligne (quantites
    additionnees).

    Le prix unitaire est celui de la COMMANDE, pas le prix actuel du tarif.
    `deja_commande` dit a la garde de stock de ne pas bloquer ces articles.

    :param table: `Table`
    :return: liste de dicts (product, price, quantite, prix_centimes, ...)
    """
    articles_par_tarif = {}
    for article_de_commande in _articles_a_payer_de_la_table(table):
        prix_unitaire_en_centimes = _prix_unitaire_fige_en_centimes(article_de_commande)
        cle_du_tarif = (article_de_commande.price_id, prix_unitaire_en_centimes)
        article_deja_vu = articles_par_tarif.get(cle_du_tarif)
        if article_deja_vu is not None:
            article_deja_vu["quantite"] += article_de_commande.qty
            continue

        articles_par_tarif[cle_du_tarif] = {
            "product": article_de_commande.product,
            "price": article_de_commande.price,
            "quantite": article_de_commande.qty,
            "prix_centimes": prix_unitaire_en_centimes,
            "custom_amount_centimes": None,
            "weight_amount": None,
            "est_billet": False,
            "event": None,
            "deja_commande": True,
        }

    articles_panier = []
    for article_du_panier in articles_par_tarif.values():
        articles_panier.append(article_du_panier)
    return articles_panier


def resume_de_l_addition(table):
    """
    Ce que le bandeau de table affiche dans le ticket.
    / What the table banner shows in the ticket.

    LOCALISATION : laboutik/services_table.py

    Utilise par partial/_addition_de_table.html.

    Une ligne par tarif, par prix ET par etat d'envoi : les articles deja partis en
    preparation, ceux qui attendent l'envoi (« Envoi prepa ») et ceux qui n'ont pas
    de preparation ne sont jamais melanges, le serveur voit ce qui reste a envoyer.

    `nombre_a_envoyer` pilote le badge « X a envoyer » et le blocage de l'encaissement.
    Il ne compte que les articles qui demandent une preparation.

    :param table: `Table`
    :return: dict (uuid, nom, statut_css, statut_libelle, ephemere, lignes, nombre_d_articles,
             nombre_a_envoyer, articles_en_preparation, total_centimes,
             deja_paye_centimes, reste_centimes)
             total_centimes = articles encore dus ; reste_centimes = ce qu'il reste a
             encaisser une fois les parts deja payees retirees (addition partagee).
    """
    lignes_par_tarif_et_envoi = {}
    nombre_d_articles = 0
    nombre_a_envoyer = 0
    articles_en_preparation = False
    total_en_centimes = 0
    for article_de_commande in _articles_a_payer_de_la_table(table):
        envoye_en_preparation = (
            article_de_commande.statut != ArticleCommandeSauvegarde.EN_ATTENTE
        )
        sans_preparation = (
            not envoye_en_preparation
            and not article_de_commande.demande_une_preparation
        )
        quantite = article_de_commande.qty
        prix_unitaire_en_centimes = _prix_unitaire_fige_en_centimes(article_de_commande)

        cle_de_la_ligne = (
            article_de_commande.price_id,
            prix_unitaire_en_centimes,
            envoye_en_preparation,
            sans_preparation,
        )
        ligne = lignes_par_tarif_et_envoi.get(cle_de_la_ligne)
        if ligne is None:
            ligne = {
                "nom": article_de_commande.product.name,
                "nom_du_tarif": article_de_commande.price.name,
                "quantite": 0,
                "prix_unitaire_centimes": prix_unitaire_en_centimes,
                "total_centimes": 0,
                "envoye_en_preparation": envoye_en_preparation,
                "sans_preparation": sans_preparation,
            }
            lignes_par_tarif_et_envoi[cle_de_la_ligne] = ligne
        ligne["quantite"] += quantite
        ligne["total_centimes"] += prix_unitaire_en_centimes * quantite

        nombre_d_articles += quantite
        total_en_centimes += prix_unitaire_en_centimes * quantite
        if not envoye_en_preparation and not sans_preparation:
            nombre_a_envoyer += quantite
        if article_de_commande.statut in STATUTS_DES_ARTICLES_EN_PREPARATION:
            articles_en_preparation = True

    lignes_de_l_addition = []
    for ligne in lignes_par_tarif_et_envoi.values():
        lignes_de_l_addition.append(ligne)

    # Addition en cours de partage : des parts sont deja payees.
    # Le reste a encaisser n'est plus le total des articles encore dus.
    # / Bill being shared: some parts are paid, the remainder differs from the total.
    deja_paye_en_centimes = 0
    reste_en_centimes = total_en_centimes
    vente_de_l_addition = vente_de_l_addition_de_la_table(table)
    if vente_de_l_addition is not None:
        montants_du_partage = montants_du_partage_de_la_vente(vente_de_l_addition)
        deja_paye_en_centimes = montants_du_partage["deja_paye_centimes"]
        reste_en_centimes = montants_du_partage["reste_centimes"]

    return {
        "uuid": str(table.uuid),
        "nom": table.name,
        "statut_css": CLASSES_CSS_DES_STATUTS.get(table.statut, "libre"),
        "statut_libelle": _libelle_du_statut(table.statut),
        "ephemere": table.ephemere,
        "lignes": lignes_de_l_addition,
        "nombre_d_articles": nombre_d_articles,
        "nombre_a_envoyer": nombre_a_envoyer,
        "articles_en_preparation": articles_en_preparation,
        "total_centimes": total_en_centimes,
        "deja_paye_centimes": deja_paye_en_centimes,
        "reste_centimes": reste_en_centimes,
    }


def envoyer_l_addition_en_preparation(table):
    """
    Envoie en preparation les articles de l'addition qui ne sont pas encore partis.
    / Sends to preparation the bill's articles not sent yet.

    LOCALISATION : laboutik/services_table.py

    Les articles EN_ATTENTE des commandes non payees, s'ils demandent une preparation,
    passent EN_COURS. L'appelant imprime ensuite le ticket de chaque commande renvoyee
    (laboutik/printing/tasks.py:imprimer_commande, une imprimante par categorie et
    par point de vente).
    Un 2e appui n'envoie rien de plus : les articles sont deja EN_COURS.

    Appele par / Called by : views.py:CommandeViewSet.envoyer_en_preparation

    :param table: `Table`
    :return: liste des `CommandeSauvegarde` dont des articles viennent de partir
    """
    with transaction.atomic():
        articles_a_envoyer = (
            # of=("self",) : on verrouille les articles seuls, pas les produits joints.
            # / Lock the articles only, not the joined products.
            ArticleCommandeSauvegarde.objects.select_for_update(of=("self",))
            .filter(
                commande__table=table,
                commande__statut__in=STATUTS_DES_COMMANDES_A_PAYER,
                statut=ArticleCommandeSauvegarde.EN_ATTENTE,
            )
            .filter(_imprimante_de_preparation_prevue())
        )
        uuids_des_commandes_envoyees = set()
        cles_des_articles_envoyes = []
        for article_a_envoyer in articles_a_envoyer:
            uuids_des_commandes_envoyees.add(article_a_envoyer.commande_id)
            cles_des_articles_envoyes.append(article_a_envoyer.pk)

        ArticleCommandeSauvegarde.objects.filter(
            pk__in=cles_des_articles_envoyes,
        ).update(statut=ArticleCommandeSauvegarde.EN_COURS)

    commandes_envoyees = list(
        CommandeSauvegarde.objects.filter(uuid__in=uuids_des_commandes_envoyees)
    )
    return commandes_envoyees


def commandes_a_reimprimer_de_la_table(table):
    """
    Les commandes non payees de la table qui ont des articles en preparation.
    / The table's unpaid orders with articles in preparation.

    Appele par / Called by : views.py:CommandeViewSet.reimprimer

    :param table: `Table`
    :return: liste de `CommandeSauvegarde`
    """
    return list(
        commandes_a_payer_de_la_table(table)
        .filter(articles__statut__in=STATUTS_DES_ARTICLES_EN_PREPARATION)
        .distinct()
    )


def noms_des_imprimantes_desactivees(commandes):
    """
    Les imprimantes desactivees qui devraient imprimer ces commandes.
    / Disabled printers that should print these orders.

    Le ticket de ces imprimantes ne sort pas : le serveur doit le savoir tout de
    suite. Une categorie SANS imprimante n'est pas concernee : c'est normal.

    :param commandes: liste de `CommandeSauvegarde`
    :return: liste triee de noms (str)
    """
    # Une imprimante desactivee est concernee si un article de ces commandes a sa
    # categorie, ET si la commande vient de son point de vente.
    # / A disabled printer matters if an article has its category and its point of sale.
    article_qui_passe_par_cette_imprimante = ArticleCommandeSauvegarde.objects.filter(
        commande__in=commandes,
        commande__point_de_vente=OuterRef("point_de_vente"),
        product__categorie_pos=OuterRef("categorie"),
    )
    noms_trouves = (
        ImprimanteDeCategorie.objects.filter(printer__active=False)
        .filter(Exists(article_qui_passe_par_cette_imprimante))
        .values_list("printer__name", flat=True)
    )
    return sorted(set(noms_trouves))


def reprendre_la_vente_de_l_addition(
    table,
    vente,
    total_de_l_addition_lu_centimes,
    idempotency_key,
    client=None,
    carte=None,
):
    """
    Prepare la vente de l'addition pour son paiement.
    / Prepares the bill's sale for its payment.

    LOCALISATION : laboutik/services_table.py

    Appelee par les flux de paiement a la place de `ouvrir_vente`, DANS leur
    transaction. La vente doit etre EN_ATTENTE (relue sous verrou), sinon
    AdditionDejaReglee.

    Le verrou de la table est garde jusqu'a la fin du paiement : une commande envoyee
    pendant ce temps attend, voit la vente reglee et ouvre sa propre vente. Une commande
    arrivee AVANT le verrou porte la meme vente, sans etre dans les articles encaisses :
    le total relu sous verrou doit donc valoir le total lu, sinon AdditionModifiee.
    Une vente qui a deja un reglement (une part payee) leve aussi AdditionModifiee :
    elle se termine par le partage, jamais par un paiement de toute l'addition.
    Ces verifications empechent de cloturer un article qui n'a pas ete paye, et
    d'encaisser deux fois une part.
    On pose ce que l'ouverture n'a pas pu connaitre : la cle d'idempotence du
    paiement (un rejeu retrouve cette vente, comme avec `ouvrir_vente`), le client
    et la carte du client.

    :param table: la `Table` de l'addition
    :param vente: la `Vente` EN_ATTENTE de l'addition
    :param total_de_l_addition_lu_centimes: le total des articles lus par le paiement
    :param idempotency_key: l'identifiant du paiement (str)
    :param client: l'acheteur, ou None
    :param carte: la `CarteCashless` du client, ou None
    :return: la `Vente` relue en base
    """
    with transaction.atomic():
        Table.objects.select_for_update().get(pk=table.pk)
        vente_verrouillee = Vente.objects.select_for_update().get(pk=vente.pk)
        if vente_verrouillee.statut != Vente.Statut.EN_ATTENTE:
            raise AdditionDejaReglee(
                f"L'addition {vente_verrouillee.uuid} n'est plus en attente "
                f"(statut {vente_verrouillee.statut})."
            )

        # Une part deja payee (addition partagee) : le paiement de toute l'addition
        # ajouterait un reglement du total complet, en plus de la part. On relit ici,
        # sous verrou : une part peut etre payee sur un autre terminal entre la
        # lecture de l'ecran et ce verrou. Le caissier doit continuer le partage.
        # / A part already paid: paying the full bill would add the full total on
        # top of it. Re-read under lock: a part may be paid on another terminal.
        une_part_est_deja_payee = Reglement.objects.filter(
            vente=vente_verrouillee
        ).exists()
        if une_part_est_deja_payee:
            raise AdditionModifiee(
                f"L'addition {vente_verrouillee.uuid} a deja des reglements "
                f"(partage en cours)."
            )

        total_de_l_addition_relu = resume_de_l_addition(table)["total_centimes"]
        if total_de_l_addition_relu != total_de_l_addition_lu_centimes:
            raise AdditionModifiee(
                f"L'addition {vente_verrouillee.uuid} vaut "
                f"{total_de_l_addition_relu} au lieu de "
                f"{total_de_l_addition_lu_centimes}."
            )

        champs_modifies = []
        if vente_verrouillee.idempotency_key != idempotency_key:
            vente_verrouillee.idempotency_key = idempotency_key
            champs_modifies.append("idempotency_key")
        if client is not None:
            vente_verrouillee.client = client
            champs_modifies.append("client")
        if carte is not None:
            vente_verrouillee.carte = carte
            champs_modifies.append("carte")
        if champs_modifies:
            vente_verrouillee.save(update_fields=champs_modifies)

    return vente_verrouillee


def cloturer_l_addition(table, vente):
    """
    Termine l'addition d'une table payee.
    / Closes the bill of a paid table.

    LOCALISATION : laboutik/services_table.py

    - commandes de cette vente → PAID (une commande sans vente n'est pas dans
      l'addition : elle se paie par CommandeViewSet.payer_commande) ;
    - articles encore dus → SERVI, reste a payer 0 (les annules restent annules) ;
    - table → LIBRE, sauf si une commande arrivee pendant le paiement reste a payer.

    Le filtre sur la vente est indispensable : une commande envoyee par un autre
    terminal pendant le paiement porte une autre vente, et elle n'a pas ete payee.

    :param table: `Table`
    :param vente: la `Vente` REGLEE du paiement
    """
    with transaction.atomic():
        Table.objects.select_for_update().get(pk=table.pk)

        commandes_payees = list(commandes_a_payer_de_la_table(table).filter(vente=vente))
        for commande in commandes_payees:
            ArticleCommandeSauvegarde.objects.filter(
                commande=commande,
                statut__in=STATUTS_DES_ARTICLES_A_PAYER,
            ).update(
                statut=ArticleCommandeSauvegarde.SERVI,
                reste_a_payer=0,
                reste_a_servir=0,
            )
            commande.statut = CommandeSauvegarde.PAID
            commande.save(update_fields=["statut"])

        reste_une_commande_a_payer = commandes_a_payer_de_la_table(table).exists()
        if not reste_une_commande_a_payer:
            table.statut = Table.LIBRE
            table.save(update_fields=["statut"])


def supprimer_la_table(table):
    """
    Retire une table de la salle, si elle ne doit rien.
    / Removes a table from the room, if it owes nothing.

    LOCALISATION : laboutik/services_table.py

    La table est archivee, pas effacee : ses commandes gardent leur historique, et
    `ajouter_table` la fait revenir si son nom est repris.

    Seule une table temporaire (ephemere=True, creee en caisse) peut etre retiree.
    Une table definitive se gere dans l'admin : elle est refusee (TableDefinitive).

    Une table qui doit de l'argent est refusee (TableAvecUnSoldeDu). Ses commandes
    restantes ne contiennent que des articles a 0 € : elles sont annulees, et la
    vente en attente de l'addition avec elles (ANNULEE, sans numero).

    Appele par / Called by : views.py:CommandeViewSet.supprimer_table

    :param table: `Table`
    :raises TableDefinitive: si la table n'est pas temporaire
    :raises TableAvecUnSoldeDu: si le total de l'addition n'est pas nul
    """
    with transaction.atomic():
        table_verrouillee = Table.objects.select_for_update().get(pk=table.pk)

        # Controle serveur indispensable : le bouton est deja cache pour une table
        # definitive, mais un POST force ne doit pas pouvoir l'archiver.
        # / Server-side check: a forged POST must not archive a permanent table.
        if not table_verrouillee.ephemere:
            raise TableDefinitive(f"La table {table.pk} est definitive.")

        if resume_de_l_addition(table)["total_centimes"] > 0:
            raise TableAvecUnSoldeDu(f"La table {table.pk} doit encore de l'argent.")

        vente_de_l_addition = vente_de_l_addition_de_la_table(table)

        for commande in commandes_a_payer_de_la_table(table):
            commande.articles.exclude(
                statut=ArticleCommandeSauvegarde.ANNULE,
            ).update(statut=ArticleCommandeSauvegarde.ANNULE)
            commande.statut = CommandeSauvegarde.CANCEL
            commande.save(update_fields=["statut"])

        if vente_de_l_addition is not None:
            annuler_vente(vente_de_l_addition)
            prevenir_les_caisses_du_stock_libere(vente_de_l_addition)

        table.statut = Table.LIBRE
        table.archive = True
        table.save(update_fields=["statut", "archive"])


def additions_de_tables_non_encaissees():
    """
    Les additions de table encore en attente : ce que la cloture laisserait derriere.
    / Table bills still pending: what the closure would leave behind.

    LOCALISATION : laboutik/services_table.py

    Leurs lignes sont deja ecrites et leur stock est reserve. La cloture de caisse les
    montre au caissier avant de clore (views.py:CaisseViewSet.cloturer).

    :return: liste de dicts (table, vente, reste_centimes), triee par nom de table
    """
    additions = []
    additions_deja_vues = set()
    commandes_en_attente = (
        CommandeSauvegarde.objects.filter(
            table__isnull=False,
            statut__in=STATUTS_DES_COMMANDES_A_PAYER,
            vente__statut=Vente.Statut.EN_ATTENTE,
        )
        .select_related("table", "vente")
        .order_by("table__name")
    )
    for commande in commandes_en_attente:
        cle_de_l_addition = (commande.table_id, commande.vente_id)
        if cle_de_l_addition in additions_deja_vues:
            continue
        additions_deja_vues.add(cle_de_l_addition)
        montants = montants_du_partage_de_la_vente(commande.vente)
        additions.append(
            {
                "table": commande.table,
                "vente": commande.vente,
                "reste_centimes": montants["reste_centimes"],
            }
        )
    return additions


def abandonner_les_additions_ouvertes():
    """
    Cloture forcee : les additions de table non encaissees sont abandonnees.
    / Forced closure: unpaid table bills are given up.

    LOCALISATION : laboutik/services_table.py

    Pour chaque addition : la vente est annulee (ses lignes restent dans une vente
    ANNULEE, que les rapports ne lisent pas), ses commandes passent CANCEL, la table
    redevient LIBRE si elle ne doit plus rien. Rien a remettre en stock : les lignes
    d'une vente non encaissee sont au statut O, leur stock n'est jamais sorti
    (laboutik/validation_des_lignes.py). Leur reservation disparait avec la vente.
    / Each bill: sale cancelled, orders CANCEL, table FREE if nothing else is due.
    Nothing to restore: an unsettled sale's lines never took their stock out.

    La vente est relue SOUS VERROU (table, puis vente : meme ordre que les paiements).
    La cloture a fait ses controles avant de creer la J, sans verrou : entre-temps, un
    autre terminal a pu encaisser l'addition ou en payer une part. Deux cas sont donc
    epargnes, jamais annules :
    - la vente n'est plus EN_ATTENTE (elle vient d'etre reglee) ;
    - la vente a deja un reglement (une part payee) : l'annuler ferait disparaitre de
      l'argent encaisse, qui n'apparaitrait dans aucun Z.
    / The sale is re-read UNDER LOCK. Two cases are spared, never cancelled: the sale
    is no longer pending, or it already has a payment (a paid part).

    Appele par / Called by : views.py:CaisseViewSet.cloturer (forcer=1)

    :return: dict (abandonnees: int, epargnees: liste des `Vente` epargnees)
    """
    nombre_d_additions_abandonnees = 0
    ventes_epargnees = []
    with transaction.atomic():
        for addition in additions_de_tables_non_encaissees():
            table = addition["table"]
            Table.objects.select_for_update().get(pk=table.pk)
            vente = Vente.objects.select_for_update().get(pk=addition["vente"].pk)

            vente_toujours_en_attente = vente.statut == Vente.Statut.EN_ATTENTE
            une_part_est_deja_payee = Reglement.objects.filter(vente=vente).exists()
            if not vente_toujours_en_attente or une_part_est_deja_payee:
                ventes_epargnees.append(vente)
                continue

            for commande in commandes_a_payer_de_la_vente(vente):
                commande.articles.exclude(
                    statut=ArticleCommandeSauvegarde.ANNULE,
                ).update(statut=ArticleCommandeSauvegarde.ANNULE)
                commande.statut = CommandeSauvegarde.CANCEL
                commande.save(update_fields=["statut"])
            annuler_vente(vente)
            prevenir_les_caisses_du_stock_libere(vente)

            la_table_doit_encore_quelque_chose = commandes_a_payer_de_la_table(
                table
            ).exists()
            if not la_table_doit_encore_quelque_chose:
                table.statut = Table.LIBRE
                table.save(update_fields=["statut"])
            nombre_d_additions_abandonnees += 1
    return {
        "abandonnees": nombre_d_additions_abandonnees,
        "epargnees": ventes_epargnees,
    }
