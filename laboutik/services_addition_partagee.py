"""
Addition partagee : plusieurs personnes paient chacune leur part
/ Shared bill: several people each pay their part

LOCALISATION : laboutik/services_addition_partagee.py

UNE ADDITION = UNE VENTE. L'addition reste une seule `Vente` EN_ATTENTE. Chaque part
ajoute un `Reglement` a cette vente. La vente est encaissee (numero, empreinte,
ticket) quand le reste tombe a 0, par la derniere part.

TROIS FACONS DE FAIRE UNE PART :
- « articles » : on choisit des unites d'articles encore non payees ;
- « montant » : on tape un montant ;
- « reste » : tout ce qui reste.

CE QUI EST ECRIT :
- une part = un `Reglement` de la vente. Son uuid est la cle d'idempotence de la part ;
- les `LigneArticle` de l'addition sont deja dans la vente : elles sont ecrites a la
  commande (« Ajouter et envoyer », ou 1re part d'une addition du comptoir). Une part
  n'en ecrit aucune, et n'en coupe aucune ;
- une part « articles » note les unites qu'elle paie : une `PartDesArticles`
  (BaseBillet/models_vente.py) par ligne touchee. Unites encore dues d'une ligne =
  `qty` − Σ de ses parts ;
- une part « montant » n'ecrit qu'un reglement ;
- l'addition du service direct est une `Vente` EN_ATTENTE sans table.

UN PARTAGE COMMENCE PEUT ATTENDRE. On quitte la page de partage avec « Reprendre plus
tard », table ou comptoir. Une table se reprend depuis son bandeau. Une addition du
comptoir attend dans l'encadre « ventes en attente » de l'ecran Ventes
(`additions_partagees_en_cours`) : « Reprendre » rouvre sa page de partage. Elle ne
se supprime pas (de l'argent est encaisse) et bloque la cloture tant qu'elle n'est
pas terminee (`une_addition_est_en_cours_de_partage`).

Ce module contient les regles et les ecritures des parts « articles ». Les reglements
et l'encaissement sont ecrits par la vue (laboutik/views.py, PartageViewSet), qui
reutilise les briques des paiements.

Appele par / Called by : laboutik/views.py (PartageViewSet, point_de_vente, cloture).
"""

from django.utils.translation import gettext as _

from BaseBillet.models import LigneArticle, SaleOrigin
from BaseBillet.models_vente import PartDesArticles, Vente
from laboutik.models import ArticleCommandeSauvegarde, CommandeSauvegarde
from laboutik.services_table import (
    STATUTS_DES_ARTICLES_A_PAYER,
    ajouter_le_panier_a_la_table,
    commandes_a_payer_de_la_vente,
    montants_du_partage_de_la_vente,
    unites_payees_par_ligne,
)

# Les moyens d'une part. Pas de cashless : la carte serait debitee sur une vente
# encore ouverte, qui pourrait ne jamais etre encaissee.
# TODO : ajouter le cashless ("nfc"), avec un plan pour une addition jamais terminee.
# / Methods of a part. No cashless: the card would be debited on a still-open sale.
MOYENS_D_UNE_PART = ("espece", "carte_bancaire", "CH")

FACON_ARTICLES = "articles"
FACON_MONTANT = "montant"
FACON_RESTE = "reste"
FACONS_D_UNE_PART = (FACON_ARTICLES, FACON_MONTANT, FACON_RESTE)


class PartRefusee(ValueError):
    """
    La part ne peut pas etre payee. Le message est pret pour l'ecran (traduit).
    / The part cannot be paid. The message is ready for the screen.
    """


def cle_d_article(uuid_du_tarif, prix_unitaire_en_centimes):
    """
    La cle d'un groupe d'articles : un tarif a un prix unitaire (celui de la ligne).
    Meme regroupement que l'addition de table (services_table.articles_panier_de_l_addition).
    / A group key: one price at one frozen unit price.

    :return: str, ex : "3f2a…_350"
    """
    return f"{uuid_du_tarif}_{prix_unitaire_en_centimes}"


def _ajouter_au_groupe(groupes_par_cle, produit, tarif, prix_unitaire, quantite, champ):
    """
    Ajoute une quantite a un groupe d'articles, en le creant au besoin.
    / Adds a quantity to an article group, creating it if needed.

    :param champ: "quantite_restante" ou "quantite_payee"
    """
    cle = cle_d_article(tarif.pk, prix_unitaire)
    groupe = groupes_par_cle.get(cle)
    if groupe is None:
        groupe = {
            "cle": cle,
            "nom": produit.name,
            "nom_du_tarif": tarif.name,
            "prix_unitaire_centimes": prix_unitaire,
            "quantite_restante": 0,
            "quantite_payee": 0,
        }
        groupes_par_cle[cle] = groupe
    groupe[champ] += quantite


def _groupes_tries(groupes_par_cle):
    """Les groupes, tries par nom d'article. / Groups sorted by article name."""
    groupes = []
    for groupe in groupes_par_cle.values():
        groupes.append(groupe)
    groupes.sort(key=lambda groupe: (groupe["nom"], groupe["prix_unitaire_centimes"]))
    return groupes


def _lignes_encore_dues_de_la_vente(vente, verrouiller=False):
    """
    Les lignes de l'addition, chacune avec ses unites encore dues.
    / The bill's lines, each with its units still owed.

    :param vente: `Vente` EN_ATTENTE de l'addition
    :param verrouiller: True = lignes verrouillees (select_for_update), dans la
        transaction d'une part
    :return: liste de tuples (ligne, unites_dues, unites_payees), dans l'ordre d'ecriture
    """
    lignes = LigneArticle.objects.filter(vente=vente, status=LigneArticle.CREATED)
    if verrouiller:
        # of=("self",) : on verrouille les lignes seules, pas les produits joints.
        # / Lock the lines only, not the joined products.
        lignes = lignes.select_for_update(of=("self",))
    # list() : les lignes sont lues (et verrouillees) AVANT de compter leurs parts.
    # / Lines are read (and locked) BEFORE counting their parts.
    lignes = list(
        lignes.select_related(
            "pricesold__productsold__product", "pricesold__price"
        ).order_by("datetime", "uuid")
    )

    unites_payees_par_uuid = unites_payees_par_ligne(vente)
    lignes_avec_leurs_unites = []
    for ligne in lignes:
        # Une addition refuse les tarifs au poids : la quantite est entiere.
        # / A bill refuses weighed prices: the quantity is a whole number.
        unites_payees = unites_payees_par_uuid.get(ligne.uuid, 0)
        unites_dues = int(ligne.qty) - unites_payees
        lignes_avec_leurs_unites.append((ligne, unites_dues, unites_payees))
    return lignes_avec_leurs_unites


def articles_du_partage_de_la_vente(vente):
    """
    Les articles d'une addition enregistree, groupes pour l'ecran de partage.
    / A saved bill's articles, grouped for the sharing screen.

    LOCALISATION : laboutik/services_addition_partagee.py

    Un groupe = un tarif a un prix unitaire. Il dit combien d'unites restent a payer
    et combien sont deja payees par une part « articles » (`PartDesArticles`).

    :param vente: `Vente` EN_ATTENTE de l'addition
    :return: liste de dicts (cle, nom, nom_du_tarif, prix_unitaire_centimes,
             quantite_restante, quantite_payee)
    """
    groupes_par_cle = {}
    for ligne, unites_dues, unites_payees in _lignes_encore_dues_de_la_vente(vente):
        produit = ligne.pricesold.productsold.product
        tarif = ligne.pricesold.price
        _ajouter_au_groupe(
            groupes_par_cle, produit, tarif, ligne.amount, unites_dues,
            "quantite_restante",
        )
        _ajouter_au_groupe(
            groupes_par_cle, produit, tarif, ligne.amount, unites_payees,
            "quantite_payee",
        )
    return _groupes_tries(groupes_par_cle)



def articles_du_partage_du_panier(articles_panier):
    """
    Les articles du panier de la caisse, groupes pour l'ecran de partage.
    Sert en service direct, avant la 1re part : l'addition n'existe pas encore.
    / The POS cart's articles, grouped for the sharing screen (before the 1st part).

    :param articles_panier: liste de dicts de `_extraire_articles_du_panier`
    :return: meme format que `articles_du_partage_de_la_vente`
    """
    groupes_par_cle = {}
    for article_du_panier in articles_panier:
        _ajouter_au_groupe(
            groupes_par_cle,
            article_du_panier["product"],
            article_du_panier["price"],
            article_du_panier["prix_centimes"],
            int(article_du_panier["quantite"]),
            "quantite_restante",
        )
    return _groupes_tries(groupes_par_cle)


def montant_des_unites_choisies(articles_du_partage, quantites_par_cle):
    """
    Le montant d'une part « articles », apres verification des quantites.
    / The amount of an "articles" part, after checking quantities.

    LOCALISATION : laboutik/services_addition_partagee.py

    :param articles_du_partage: liste de `articles_du_partage_de_la_vente`
    :param quantites_par_cle: dict {cle: quantite choisie (int)}
    :return: montant en centimes (int)
    :raises PartRefusee: cle inconnue, ou plus d'unites que celles qui restent
    """
    groupes_par_cle = {}
    for groupe in articles_du_partage:
        groupes_par_cle[groupe["cle"]] = groupe

    montant_en_centimes = 0
    for cle, quantite_choisie in quantites_par_cle.items():
        if quantite_choisie <= 0:
            continue
        groupe = groupes_par_cle.get(cle)
        if groupe is None:
            raise PartRefusee(_("Cet article n'est plus sur l'addition."))
        if quantite_choisie > groupe["quantite_restante"]:
            raise PartRefusee(
                _("%(article)s : il ne reste que %(nombre)s unité(s) à payer.")
                % {"article": groupe["nom"], "nombre": groupe["quantite_restante"]}
            )
        montant_en_centimes += groupe["prix_unitaire_centimes"] * quantite_choisie
    return montant_en_centimes


def ouvrir_l_addition_du_panier(point_de_vente, articles_panier, operateur):
    """
    Service direct : le panier devient une addition, le temps du partage.
    / Direct service: the cart becomes a bill while it is being shared.

    LOCALISATION : laboutik/services_addition_partagee.py

    Une `Vente` EN_ATTENTE sans table (et sa `CommandeSauvegarde`, encore ecrite), comme
    l'addition d'une table (services_table.ajouter_le_panier_a_la_table). A appeler DANS la
    transaction de la 1re part : si la part echoue, l'addition n'existe pas.
    L'appelant ecrit ensuite les lignes de la commande dans la vente
    (views.py:_ecrire_les_lignes_de_la_commande), comme « Ajouter et envoyer ».

    :return: la `CommandeSauvegarde` creee (sa vente : `commande.vente`)
    """
    return ajouter_le_panier_a_la_table(
        None, point_de_vente, articles_panier, operateur
    )


def enregistrer_les_unites_payees(vente, quantites_par_cle, reglement):
    """
    Note les unites payees par une part « articles » : des `PartDesArticles`.
    / Records the units paid by an "articles" part.

    LOCALISATION : laboutik/services_addition_partagee.py

    A appeler DANS la transaction de la part, APRES le reglement (la part le
    reference), la vente deja verrouillee. Les lignes sont verrouillees a leur tour
    (ordre des verrous : table, vente, lignes).
    Pour chaque groupe choisi, on prend les unites sur ses lignes, dans l'ordre
    d'ecriture : une `PartDesArticles` par ligne touchee. Les lignes ne sont jamais
    coupees ni modifiees : rien ne change en compta.
    / Takes the units on the group's lines in write order: one row per touched line.
    Lines are never split nor changed.

    :param vente: `Vente` EN_ATTENTE de l'addition (deja verrouillee)
    :param quantites_par_cle: dict {cle: quantite}, deja verifie
    :param reglement: le `Reglement` de la part
    :raises PartRefusee: si des unites ont disparu entre-temps
    """
    lignes_avec_leurs_unites = _lignes_encore_dues_de_la_vente(vente, verrouiller=True)

    for cle, quantite_choisie in quantites_par_cle.items():
        if quantite_choisie <= 0:
            continue

        unites_a_prendre = quantite_choisie
        for ligne, unites_dues, _unites_payees in lignes_avec_leurs_unites:
            if unites_a_prendre == 0:
                break
            if unites_dues <= 0:
                continue
            if cle_d_article(ligne.pricesold.price_id, ligne.amount) != cle:
                continue
            unites_prises = min(unites_dues, unites_a_prendre)
            PartDesArticles.objects.create(
                reglement=reglement,
                ligne=ligne,
                quantite=unites_prises,
            )
            unites_a_prendre = unites_a_prendre - unites_prises

        if unites_a_prendre > 0:
            raise PartRefusee(
                _("Des articles viennent d'être payés sur un autre terminal.")
            )



def articles_panier_de_la_vente(vente):
    """
    Les articles encore dus d'une addition, au format du panier de la caisse.
    Sert aux refus du partage et aux moyens proposes (PartageViewSet).
    / The bill's articles still owed, in POS cart format (sharing refusals, methods).

    Meme regroupement que services_table.articles_panier_de_l_addition, par vente.

    :param vente: `Vente` EN_ATTENTE de l'addition
    :return: liste de dicts au format du panier
    """
    articles_par_cle = {}
    for ligne, unites_dues, _unites_payees in _lignes_encore_dues_de_la_vente(vente):
        if unites_dues <= 0:
            continue
        cle = cle_d_article(ligne.pricesold.price_id, ligne.amount)
        article_deja_vu = articles_par_cle.get(cle)
        if article_deja_vu is not None:
            article_deja_vu["quantite"] += unites_dues
            continue
        articles_par_cle[cle] = {
            "product": ligne.pricesold.productsold.product,
            "price": ligne.pricesold.price,
            "quantite": unites_dues,
            "prix_centimes": ligne.amount,
            "custom_amount_centimes": None,
            "weight_amount": None,
            "est_billet": False,
            "event": None,
            "deja_commande": True,
        }
    articles_panier = []
    for article in articles_par_cle.values():
        articles_panier.append(article)
    return articles_panier



def cloturer_l_addition_sans_table(vente):
    """
    Termine l'addition du service direct, une fois sa vente encaissee.
    / Closes a direct-service bill once its sale is settled.

    Meme effet que services_table.cloturer_l_addition, sans table a liberer : les
    commandes (encore ecrites) passent PAID, articles SERVI, reste a payer 0.

    :param vente: la `Vente` REGLEE de l'addition
    """
    for commande in commandes_a_payer_de_la_vente(vente):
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


def ventes_partagees_du_comptoir():
    """
    Les additions du service direct dont le partage est commence.
    / Direct-service bills whose sharing has started.

    Une vente de caisse EN_ATTENTE, sans table, avec au moins une part payee
    (un reglement). La plus ancienne en premier.
    / A pending register sale, without a table, with a paid part. Oldest first.

    :return: QuerySet de `Vente`
    """
    return (
        Vente.objects.filter(
            origine=SaleOrigin.LABOUTIK,
            nature=Vente.Nature.VENTE,
            statut=Vente.Statut.EN_ATTENTE,
            table__isnull=True,
            reglements__isnull=False,
        )
        .select_related("point_de_vente")
        .distinct()
        .order_by("datetime_creation")
    )


def additions_partagees_en_cours():
    """
    Les additions du service direct dont le partage est commence, pour l'ecran Ventes.
    / Direct-service bills whose sharing has started, for the Sales screen.

    LOCALISATION : laboutik/services_addition_partagee.py

    Elles attendent dans l'encadre « ventes en attente » (partial/_ventes_en_pause.html) :
    « Reprendre » rouvre leur page de partage (views.py:point_de_vente, ?partage=<uuid>).
    De l'argent est deja encaisse : elles ne se suppriment pas, elles se terminent.
    / They wait in the "pending sales" box; money is already in, they cannot be deleted.

    :return: liste de dicts (vente, heure, point_de_vente, articles, nombre_d_articles,
             total_centimes, deja_paye_centimes, reste_centimes)
    """
    additions = []
    for vente in ventes_partagees_du_comptoir():
        articles = []
        nombre_d_articles = 0
        for groupe in articles_du_partage_de_la_vente(vente):
            quantite = groupe["quantite_restante"] + groupe["quantite_payee"]
            articles.append(
                {
                    "nom": groupe["nom"],
                    "quantite": quantite,
                    "total_centimes": groupe["prix_unitaire_centimes"] * quantite,
                }
            )
            nombre_d_articles += quantite

        montants = montants_du_partage_de_la_vente(vente)
        additions.append(
            {
                "vente": vente,
                "heure": vente.datetime_creation,
                "point_de_vente": vente.point_de_vente,
                "articles": articles,
                "nombre_d_articles": nombre_d_articles,
                "total_centimes": montants["total_centimes"],
                "deja_paye_centimes": montants["deja_paye_centimes"],
                "reste_centimes": montants["reste_centimes"],
            }
        )
    return additions



def une_addition_est_en_cours_de_partage():
    """
    Vrai si une vente EN_ATTENTE a deja recu une part.
    La cloture de caisse est alors refusee : cet argent n'apparaitrait dans aucun Z.
    / True if a pending sale already has a part: the closure is refused.

    :return: bool
    """
    return Vente.objects.filter(
        statut=Vente.Statut.EN_ATTENTE,
        reglements__isnull=False,
    ).exists()
