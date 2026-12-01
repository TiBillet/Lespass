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

AUCUN MODELE DEDIE. Tout tient dans les modeles existants :
- une part = un `Reglement` de la vente. Son uuid est la cle d'idempotence de la part ;
- les `LigneArticle` de l'addition sont deja dans la vente : elles sont ecrites a la
  commande (« Ajouter et envoyer », ou 1re part d'une addition du comptoir). Une part
  n'en ecrit aucune ;
- une part « articles » deplace ses unites dans une `CommandeSauvegarde` PAID de la
  meme vente, dont l'uuid est celui du reglement (prix fige garde dans `reste_a_payer`) ;
- une part « montant » n'ecrit qu'un reglement ;
- l'addition du service direct est une `CommandeSauvegarde` sans table.

UN PARTAGE COMMENCE PEUT ATTENDRE. On quitte la page de partage avec « Reprendre plus
tard », table ou comptoir. Une table se reprend depuis son bandeau. Une addition du
comptoir attend dans l'encadre « ventes en attente » de l'ecran Ventes
(`additions_partagees_en_cours`) : « Reprendre » rouvre sa page de partage. Elle ne
se supprime pas (de l'argent est encaisse) et bloque la cloture tant qu'elle n'est
pas terminee (`une_addition_est_en_cours_de_partage`).

Ce module ne contient que des regles et des ecritures de commandes. Les reglements
et l'encaissement sont ecrits par la vue (laboutik/views.py, PartageViewSet), qui
reutilise les briques des paiements.

Appele par / Called by : laboutik/views.py (PartageViewSet, point_de_vente, cloture).
"""

from django.utils.translation import gettext as _

from BaseBillet.models_vente import Vente
from laboutik.models import ArticleCommandeSauvegarde, CommandeSauvegarde
from laboutik.services_table import (
    STATUTS_DES_ARTICLES_A_PAYER,
    _prix_unitaire_fige_en_centimes,
    ajouter_le_panier_a_la_table,
    articles_a_payer_de_la_vente,
    articles_payes_par_des_parts,
    commandes_a_payer_de_la_vente,
    montants_du_partage_de_la_vente,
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
    La cle d'un groupe d'articles : un tarif a un prix fige.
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


def articles_du_partage_de_la_vente(vente):
    """
    Les articles d'une addition enregistree, groupes pour l'ecran de partage.
    / A saved bill's articles, grouped for the sharing screen.

    LOCALISATION : laboutik/services_addition_partagee.py

    Un groupe = un tarif a un prix fige. Il dit combien d'unites restent a payer et
    combien sont deja payees par une part « articles ».

    :param vente: `Vente` EN_ATTENTE de l'addition
    :return: liste de dicts (cle, nom, nom_du_tarif, prix_unitaire_centimes,
             quantite_restante, quantite_payee)
    """
    groupes_par_cle = {}
    for article_encore_du in articles_a_payer_de_la_vente(vente):
        _ajouter_au_groupe(
            groupes_par_cle,
            article_encore_du.product,
            article_encore_du.price,
            _prix_unitaire_fige_en_centimes(article_encore_du),
            article_encore_du.qty,
            "quantite_restante",
        )
    for article_paye in articles_payes_par_des_parts(vente):
        _ajouter_au_groupe(
            groupes_par_cle,
            article_paye.product,
            article_paye.price,
            _prix_unitaire_fige_en_centimes(article_paye),
            article_paye.qty,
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

    Une `Vente` EN_ATTENTE et une `CommandeSauvegarde` sans table, comme l'addition
    d'une table (services_table.ajouter_le_panier_a_la_table). A appeler DANS la
    transaction de la 1re part : si la part echoue, l'addition n'existe pas.
    L'appelant ecrit ensuite les lignes de la commande dans la vente
    (views.py:_ecrire_les_lignes_de_la_commande), comme « Ajouter et envoyer ».

    :return: la `CommandeSauvegarde` creee (sa vente : `commande.vente`)
    """
    return ajouter_le_panier_a_la_table(
        None, point_de_vente, articles_panier, operateur
    )


def scinder_les_unites_choisies(
    vente, quantites_par_cle, operateur, uuid_de_la_commande_payee
):
    """
    Deplace les unites payees par une part dans une commande PAID de la vente.
    / Moves the units paid by a part into a PAID order of the sale.

    LOCALISATION : laboutik/services_addition_partagee.py

    A appeler DANS la transaction de la part. Une ligne d'article dont on prend
    toutes les unites change de commande. Sinon elle est coupee en deux : les unites
    payees partent dans une nouvelle ligne, avec leur part du prix fige.
    Les articles payes restent dans la vente : ils comptent dans le total de
    l'addition (services_table.montants_du_partage_de_la_vente). Leurs lignes de
    vente existent deja (ecrites a la commande) : rien n'est ecrit ici en compta.
    La commande PAID prend l'uuid du reglement de la part : on retrouve ainsi les
    articles payes par chaque part.

    :param vente: `Vente` EN_ATTENTE de l'addition (deja verrouillee)
    :param quantites_par_cle: dict {cle: quantite}, deja verifie
    :param operateur: l'utilisateur de la caisse, ou None
    :param uuid_de_la_commande_payee: uuid a donner a la commande PAID (= cle de la part)
    :raises PartRefusee: si des unites ont disparu entre-temps
    """
    commande_des_unites_payees = None

    for cle, quantite_choisie in quantites_par_cle.items():
        if quantite_choisie <= 0:
            continue

        # Les lignes de ce groupe, verrouillees, dans un ordre stable
        # / This group's rows, locked, in a stable order
        lignes_du_groupe = []
        lignes_encore_dues = (
            ArticleCommandeSauvegarde.objects.select_for_update(of=("self",))
            .filter(
                commande__vente=vente,
                commande__statut__in=(
                    CommandeSauvegarde.OPEN,
                    CommandeSauvegarde.SERVED,
                ),
                statut__in=STATUTS_DES_ARTICLES_A_PAYER,
            )
            .select_related("commande", "product", "price")
            .order_by("pk")
        )
        for ligne in lignes_encore_dues:
            prix_unitaire = _prix_unitaire_fige_en_centimes(ligne)
            if cle_d_article(ligne.price_id, prix_unitaire) == cle:
                lignes_du_groupe.append(ligne)

        unites_a_prendre = quantite_choisie
        for ligne in lignes_du_groupe:
            if unites_a_prendre == 0:
                break
            prix_unitaire = _prix_unitaire_fige_en_centimes(ligne)

            if commande_des_unites_payees is None:
                commande_des_unites_payees = CommandeSauvegarde.objects.create(
                    uuid=uuid_de_la_commande_payee,
                    table=ligne.commande.table,
                    point_de_vente=ligne.commande.point_de_vente,
                    statut=CommandeSauvegarde.PAID,
                    responsable=operateur,
                    vente=vente,
                )

            unites_prises = min(ligne.qty, unites_a_prendre)
            if unites_prises == ligne.qty:
                ligne.commande = commande_des_unites_payees
                ligne.save(update_fields=["commande"])
            else:
                unites_a_servir_prises = min(unites_prises, ligne.reste_a_servir)
                ArticleCommandeSauvegarde.objects.create(
                    commande=commande_des_unites_payees,
                    product=ligne.product,
                    price=ligne.price,
                    qty=unites_prises,
                    reste_a_payer=prix_unitaire * unites_prises,
                    reste_a_servir=unites_a_servir_prises,
                    statut=ligne.statut,
                )
                ligne.qty = ligne.qty - unites_prises
                ligne.reste_a_payer = prix_unitaire * ligne.qty
                ligne.reste_a_servir = ligne.reste_a_servir - unites_a_servir_prises
                ligne.save(update_fields=["qty", "reste_a_payer", "reste_a_servir"])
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
    for article_encore_du in articles_a_payer_de_la_vente(vente):
        prix_unitaire = _prix_unitaire_fige_en_centimes(article_encore_du)
        cle = cle_d_article(article_encore_du.price_id, prix_unitaire)
        article_deja_vu = articles_par_cle.get(cle)
        if article_deja_vu is not None:
            article_deja_vu["quantite"] += article_encore_du.qty
            continue
        articles_par_cle[cle] = {
            "product": article_encore_du.product,
            "price": article_encore_du.price,
            "quantite": article_encore_du.qty,
            "prix_centimes": prix_unitaire,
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

    Meme effet que services_table.cloturer_l_addition, sans table a liberer :
    commandes PAID, articles SERVI, reste a payer 0.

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


def additions_partagees_en_cours():
    """
    Les additions du service direct dont le partage est commence, pour l'ecran Ventes.
    / Direct-service bills whose sharing has started, for the Sales screen.

    LOCALISATION : laboutik/services_addition_partagee.py

    Une vente EN_ATTENTE, avec au moins une part payee, dont la commande n'a pas de
    table. Elle attend dans l'encadre « ventes en attente »
    (partial/_ventes_en_pause.html) : « Reprendre » rouvre sa page de partage
    (views.py:point_de_vente, ?partage=<uuid>). De l'argent est deja encaisse : elle ne
    se supprime pas, elle se termine. La plus ancienne en premier.
    / A pending sale with a paid part and a table-less order, oldest first.

    :return: liste de dicts (vente, heure, point_de_vente, articles, nombre_d_articles,
             total_centimes, deja_paye_centimes, reste_centimes)
    """
    ventes_partagees = (
        Vente.objects.filter(
            statut=Vente.Statut.EN_ATTENTE,
            commandes_de_table__table__isnull=True,
            reglements__isnull=False,
        )
        .distinct()
        .order_by("datetime_creation")
    )

    additions = []
    for vente in ventes_partagees:
        commande_de_l_addition = (
            CommandeSauvegarde.objects.filter(vente=vente, table__isnull=True)
            .select_related("point_de_vente")
            .order_by("datetime")
            .first()
        )
        point_de_vente = None
        if commande_de_l_addition is not None:
            point_de_vente = commande_de_l_addition.point_de_vente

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
                "point_de_vente": point_de_vente,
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
