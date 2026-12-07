"""
Addition d'une table du mode restaurant
/ Restaurant mode table bill

LOCALISATION : laboutik/services_table.py

Une table qui commande a UNE addition : une `Vente` EN_ATTENTE qui porte la table
(`Vente.table`). Ses articles sont ses `LigneArticle`, ecrites a chaque envoi
(« Ajouter a la table », laboutik/views.py:_ecrire_les_lignes_de_la_commande), au
statut O, avec `uuid_transaction` = l'identifiant de l'envoi. Leur stock est reserve,
et sort a l'encaissement (laboutik/validation_des_lignes.py).

C'EST LA VENTE ET SES LIGNES QUI DISENT CE QUE LA TABLE DOIT. Une ligne existe parce
qu'elle a ete envoyee : il n'y a pas d'article « a envoyer ». Une `CommandeSauvegarde`
est encore ecrite a chaque envoi, pour le partage par articles et les routes
historiques (CommandeViewSet), jusqu'a la suppression de ce modele.
/ The sale and its lines say what the table owes. A line exists because it was sent.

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

Le prix d'une addition est FIGE a l'envoi : c'est le prix unitaire de la ligne
(`LigneArticle.amount`). Un tarif modifie ensuite ne change pas ce que la table doit.

Une ligne part en preparation si la categorie de son produit a une imprimante POUR LE
POINT DE VENTE de la ligne (`ImprimanteDeCategorie`). Sans imprimante (boisson servie
au bar...), aucun ticket ne sort : c'est normal.

CYCLE DE VIE :
1. 1er envoi : ouverture de la Vente EN_ATTENTE (avec sa table), ses lignes O, table
   OCCUPEE. Le ticket de preparation part apres le commit.
2. Envois suivants : nouvelles lignes O dans la meme vente.
3. Paiement : reglements (et lignes du panier en cours) ecrits, vente REGLEE, lignes V.
4. `cloturer_l_addition` : table LIBRE si elle n'a plus de vente en attente.

Appele par / Called by : laboutik/views.py (point_de_vente, ajouter_a_la_table,
moyens_paiement, _executer_paiement, _ouvrir_la_vente_de_caisse...).
"""

from django.db import transaction
from django.db.models import Exists, OuterRef
from django.utils.translation import gettext as _

from BaseBillet.models import LigneArticle, Product, SaleOrigin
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
    Sous-requete : la ligne a-t-elle une imprimante de preparation ?
    / Subquery: does the line have a preparation printer?

    LOCALISATION : laboutik/services_table.py

    Oui s'il existe une `ImprimanteDeCategorie` pour la categorie du produit ET le
    point de vente de la ligne. A utiliser sur un queryset de `LigneArticle`, en
    filtre ou en annotation.

    Meme regle que l'impression (printing/tasks.py:imprimer_commande).
    Une imprimante desactivee compte : la preparation est attendue, mais son
    ticket ne sort pas. La vue le signale (`noms_des_imprimantes_desactivees`).

    :return: `Exists`
    """
    return Exists(
        ImprimanteDeCategorie.objects.filter(
            categorie=OuterRef("pricesold__productsold__product__categorie_pos"),
            point_de_vente=OuterRef("point_de_vente"),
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
    Le prix unitaire d'un article de commande, garde par `reste_a_payer`.
    Ne sert plus qu'a reconnaitre les unites payees par une part « articles »
    (`_articles_dus_de_l_addition`).
    / The unit price of an order article, kept by `reste_a_payer`.
    """
    return article_de_commande.reste_a_payer // article_de_commande.qty



def commandes_a_payer_de_la_table(table):
    """
    Les commandes de la table qui ne sont pas encore payees.
    / The table's orders not paid yet.

    Les commandes sont encore ecrites a chaque envoi (partage par articles, routes
    historiques). Cette fonction ne sert qu'a les tenir a jour (PAID, CANCEL) : ce que
    la table doit se lit dans sa vente (`vente_de_l_addition_de_la_table`).
    / Orders are still written; this only keeps them up to date.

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

    La vente porte sa table (`Vente.table`), posee a son ouverture
    (`ajouter_le_panier_a_la_table`). Une table n'a qu'une vente en attente : le
    verrou de la table, pris a chaque envoi, l'assure.

    :param table: `Table`
    :return: `Vente` ou None
    """
    return (
        Vente.objects.filter(table=table, statut=Vente.Statut.EN_ATTENTE)
        .order_by("datetime_creation")
        .first()
    )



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


def lignes_de_l_addition(vente):
    """
    Les lignes d'une addition en attente, avec leur produit et leur tarif.
    / The lines of a pending bill, with product and price.

    LOCALISATION : laboutik/services_table.py

    Seules les lignes O (creees) : ce sont celles d'une vente pas encore encaissee.
    Chaque ligne porte `demande_une_preparation` (bool) : la categorie de son produit
    a une imprimante pour le point de vente de la ligne. Une seule requete pour tout.
    Dans l'ordre des envois.
    / Only CREATED lines. Each carries `demande_une_preparation`. Ordered by send.

    :param vente: `Vente` EN_ATTENTE de l'addition
    :return: QuerySet de `LigneArticle`
    """
    return (
        LigneArticle.objects.filter(vente=vente, status=LigneArticle.CREATED)
        .select_related(
            "pricesold__productsold__product__categorie_pos",
            "pricesold__price",
        )
        .annotate(demande_une_preparation=_imprimante_de_preparation_prevue())
        .order_by("datetime", "uuid")
    )


def _articles_dus_de_l_addition(vente):
    """
    Ce que l'addition doit encore, article par article.
    / What the bill still owes, item by item.

    LOCALISATION : laboutik/services_table.py

    Les lignes de la vente, regroupees par tarif, prix unitaire et preparation, MOINS
    les unites deja payees par une part « articles ». Ces parts vivent encore dans les
    commandes PAID de la vente (`articles_payes_par_des_parts`) : les lignes, elles,
    ne sont jamais coupees.
    / The sale's lines grouped by price, unit price and preparation, minus the units
    already paid by an "articles" part.

    :param vente: `Vente` EN_ATTENTE, ou None
    :return: liste de dicts (produit, tarif, prix_unitaire_centimes, quantite,
             demande_une_preparation), dans l'ordre des envois
    """
    if vente is None:
        return []

    articles_par_cle = {}
    for ligne in lignes_de_l_addition(vente):
        tarif = ligne.pricesold.price
        demande_une_preparation = bool(ligne.demande_une_preparation)
        cle_de_l_article = (tarif.pk, ligne.amount, demande_une_preparation)
        article = articles_par_cle.get(cle_de_l_article)
        if article is None:
            article = {
                "produit": ligne.pricesold.productsold.product,
                "tarif": tarif,
                "prix_unitaire_centimes": ligne.amount,
                "quantite": 0,
                "demande_une_preparation": demande_une_preparation,
            }
            articles_par_cle[cle_de_l_article] = article
        # Une addition refuse les tarifs au poids : la quantite est entiere.
        # / A bill refuses weighed prices: the quantity is a whole number.
        article["quantite"] += int(ligne.qty)

    unites_payees_par_tarif_et_prix = {}
    for article_paye in articles_payes_par_des_parts(vente):
        cle_du_tarif_et_du_prix = (
            article_paye.price_id,
            _prix_unitaire_fige_en_centimes(article_paye),
        )
        unites_deja_comptees = unites_payees_par_tarif_et_prix.get(
            cle_du_tarif_et_du_prix, 0
        )
        unites_payees_par_tarif_et_prix[cle_du_tarif_et_du_prix] = (
            unites_deja_comptees + article_paye.qty
        )

    articles_dus = []
    for article in articles_par_cle.values():
        cle_du_tarif_et_du_prix = (
            article["tarif"].pk,
            article["prix_unitaire_centimes"],
        )
        unites_payees = unites_payees_par_tarif_et_prix.get(cle_du_tarif_et_du_prix, 0)
        unites_a_retirer = min(unites_payees, article["quantite"])
        article["quantite"] -= unites_a_retirer
        unites_payees_par_tarif_et_prix[cle_du_tarif_et_du_prix] = (
            unites_payees - unites_a_retirer
        )
        if article["quantite"] > 0:
            articles_dus.append(article)
    return articles_dus



def articles_panier_de_l_addition(table):
    """
    Les articles de l'addition, au format du panier de la caisse.
    / The bill's articles, in the POS cart format.

    LOCALISATION : laboutik/services_table.py

    Meme format que `_extraire_articles_du_panier` (laboutik/views.py) : les flux
    de paiement les traitent comme un panier ordinaire. Un meme tarif au meme prix,
    envoye en plusieurs fois, donne un seul article (quantites additionnees).

    Le prix unitaire est celui des lignes, fige a l'envoi, pas le prix actuel du tarif.
    `deja_commande` dit au paiement que les lignes existent deja
    (views.py:_lignes_deja_ecrites_de_l_article), et a la garde de stock de ne pas
    les bloquer.

    :param table: `Table`
    :return: liste de dicts (product, price, quantite, prix_centimes, ...)
    """
    vente_de_l_addition = vente_de_l_addition_de_la_table(table)
    articles_par_tarif = {}
    for article_du in _articles_dus_de_l_addition(vente_de_l_addition):
        cle_du_tarif = (article_du["tarif"].pk, article_du["prix_unitaire_centimes"])
        article_deja_vu = articles_par_tarif.get(cle_du_tarif)
        if article_deja_vu is not None:
            article_deja_vu["quantite"] += article_du["quantite"]
            continue

        articles_par_tarif[cle_du_tarif] = {
            "product": article_du["produit"],
            "price": article_du["tarif"],
            "quantite": article_du["quantite"],
            "prix_centimes": article_du["prix_unitaire_centimes"],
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

    Une ligne par tarif, par prix ET par preparation : les articles partis en
    preparation (coche) et ceux qui n'en ont pas (boisson servie au bar) ne sont
    jamais melanges.

    :param table: `Table`
    :return: dict (uuid, nom, statut_css, statut_libelle, ephemere, lignes, nombre_d_articles,
             articles_en_preparation, total_centimes, deja_paye_centimes, reste_centimes)
             total_centimes = articles encore dus ; reste_centimes = ce qu'il reste a
             encaisser une fois les parts deja payees retirees (addition partagee).
    """
    vente_de_l_addition = vente_de_l_addition_de_la_table(table)

    lignes_de_l_addition_affichees = []
    nombre_d_articles = 0
    articles_en_preparation = False
    total_en_centimes = 0
    for article_du in _articles_dus_de_l_addition(vente_de_l_addition):
        quantite = article_du["quantite"]
        prix_unitaire_en_centimes = article_du["prix_unitaire_centimes"]
        lignes_de_l_addition_affichees.append(
            {
                "nom": article_du["produit"].name,
                "nom_du_tarif": article_du["tarif"].name,
                "quantite": quantite,
                "prix_unitaire_centimes": prix_unitaire_en_centimes,
                "total_centimes": prix_unitaire_en_centimes * quantite,
                "envoye_en_preparation": article_du["demande_une_preparation"],
            }
        )
        nombre_d_articles += quantite
        total_en_centimes += prix_unitaire_en_centimes * quantite
        if article_du["demande_une_preparation"]:
            articles_en_preparation = True

    # Addition en cours de partage : des parts sont deja payees.
    # Le reste a encaisser n'est plus le total des articles encore dus.
    # / Bill being shared: some parts are paid, the remainder differs from the total.
    deja_paye_en_centimes = 0
    reste_en_centimes = total_en_centimes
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
        "lignes": lignes_de_l_addition_affichees,
        "nombre_d_articles": nombre_d_articles,
        "articles_en_preparation": articles_en_preparation,
        "total_centimes": total_en_centimes,
        "deja_paye_centimes": deja_paye_en_centimes,
        "reste_centimes": reste_en_centimes,
    }



def l_envoi_demande_une_preparation(uuid_de_l_envoi):
    """
    Une ligne de cet envoi part-elle en preparation ?
    / Does a line of this send go to preparation?

    :param uuid_de_l_envoi: `uuid_transaction` des lignes de l'envoi
    :return: bool
    """
    return (
        LigneArticle.objects.filter(uuid_transaction=uuid_de_l_envoi)
        .filter(_imprimante_de_preparation_prevue())
        .exists()
    )



def envois_a_reimprimer_de_la_table(table):
    """
    Les envois de l'addition qui ont au moins une ligne a preparer.
    / The bill's sends with at least one line to prepare.

    Un envoi = les lignes qui partagent un `uuid_transaction`. Chacun redonne ses
    tickets (printing/tasks.py:imprimer_commande).

    Appele par / Called by : views.py:CommandeViewSet.reimprimer

    :param table: `Table`
    :return: liste d'uuid (`uuid_transaction`), dans l'ordre des envois
    """
    vente_de_l_addition = vente_de_l_addition_de_la_table(table)
    if vente_de_l_addition is None:
        return []
    envois = []
    for ligne in lignes_de_l_addition(vente_de_l_addition):
        if not ligne.demande_une_preparation:
            continue
        if ligne.uuid_transaction not in envois:
            envois.append(ligne.uuid_transaction)
    return envois



def noms_des_imprimantes_desactivees(uuids_des_envois):
    """
    Les imprimantes desactivees qui devraient imprimer ces envois.
    / Disabled printers that should print these sends.

    Le ticket de ces imprimantes ne sort pas : le serveur doit le savoir tout de
    suite. Une categorie SANS imprimante n'est pas concernee : c'est normal.

    :param uuids_des_envois: liste des `uuid_transaction` des envois
    :return: liste triee de noms (str)
    """
    # Une imprimante desactivee est concernee si une ligne de ces envois a sa
    # categorie, ET si la ligne vient de son point de vente.
    # / A disabled printer matters if a line has its category and its point of sale.
    ligne_qui_passe_par_cette_imprimante = LigneArticle.objects.filter(
        uuid_transaction__in=uuids_des_envois,
        point_de_vente=OuterRef("point_de_vente"),
        pricesold__productsold__product__categorie_pos=OuterRef("categorie"),
    )
    noms_trouves = (
        ImprimanteDeCategorie.objects.filter(printer__active=False)
        .filter(Exists(ligne_qui_passe_par_cette_imprimante))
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

    - table → LIBRE, sauf si elle a encore une vente en attente : un envoi arrive
      pendant le paiement a attendu le verrou de la table, vu la vente reglee, et
      ouvert une nouvelle addition ;
    - commandes de cette vente → PAID, articles encore dus → SERVI (les commandes
      sont encore ecrites, pour le partage et les routes historiques).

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

        la_table_a_encore_une_addition = (
            vente_de_l_addition_de_la_table(table) is not None
        )
        if not la_table_a_encore_une_addition:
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

    Les ventes EN_ATTENTE qui portent une table. Leurs lignes sont deja ecrites et
    leur stock est reserve. La cloture de caisse les montre au caissier avant de clore
    (views.py:CaisseViewSet.cloturer).

    :return: liste de dicts (table, vente, reste_centimes), triee par nom de table
    """
    additions = []
    ventes_en_attente = (
        Vente.objects.filter(table__isnull=False, statut=Vente.Statut.EN_ATTENTE)
        .select_related("table")
        .order_by("table__name", "datetime_creation")
    )
    for vente in ventes_en_attente:
        montants = montants_du_partage_de_la_vente(vente)
        additions.append(
            {
                "table": vente.table,
                "vente": vente,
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

            la_table_a_encore_une_addition = (
                vente_de_l_addition_de_la_table(table) is not None
            )
            if not la_table_a_encore_une_addition:
                table.statut = Table.LIBRE
                table.save(update_fields=["statut"])
            nombre_d_additions_abandonnees += 1
    return {
        "abandonnees": nombre_d_additions_abandonnees,
        "epargnees": ventes_epargnees,
    }
