"""
Service de vente : le seul point d'entrée pour écrire l'argent d'une vente.
/ Sale service: the only entry point to write the money of a sale.

LOCALISATION : BaseBillet/services_vente.py

Ce module porte LA formule d'argent du projet : `calculer_montants_article`. Toute ligne
d'article vendu reçoit ses montants de cette fonction, et de nulle part ailleurs.
/ This module holds THE money formula of the project.

LA RÈGLE D'OR
L'argent n'est jamais recalculé. Il est écrit une seule fois, en centimes entiers, au
moment de la vente, puis il est seulement additionné. Jamais `amount × qty` dans un
rapport, jamais `round()` (arrondi au pair), jamais `int()` (troncature).
/ Money is never recomputed: written once in whole cents, then only summed.

FLUX D'UNE VENTE / FLOW OF A SALE :
1. `ouvrir_vente(...)` : la vente naît EN_ATTENTE, sans numéro ;
2. `ajouter_article(vente, ...)` pour chaque article : appelle
   `calculer_montants_article`, puis crée la `LigneArticle` en un seul INSERT ;
3. `ajouter_reglement(vente, ...)` pour chaque règlement (montant copié de sa source) ;
4. `encaisser_vente(vente)` : sous verrou, vérifie les deux égalités, pose le numéro,
   les totaux et l'empreinte chaînée, passe la vente à REGLEE. Ou
   `annuler_vente(vente)` : ANNULEE.
/ open, add items, add payments, then settle (or cancel).

Les modèles sont dans BaseBillet/models_vente.py (`Vente`, `Reglement`) et
BaseBillet/models.py (`LigneArticle`). Une fois la vente REGLEE, leurs `save()`
refusent toute modification de l'argent (garde d'immutabilité).
/ Models live in models_vente.py and models.py; their save() guard a settled sale.

Spécification : TECH_DOC/SESSIONS/COMPTABILITE/CHANTIER-05-montants-entiers.md (§2)
et CHANTIER-05-A-vente-reglement.md (§3).
"""

import json
import logging
from datetime import datetime
from datetime import timezone as fuseau_horaire
from decimal import ROUND_HALF_UP, Decimal

from django.db import connection, transaction
from django.db.models import Max
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from BaseBillet.models import (
    CategorieProduct,
    LigneArticle,
    Paiement_stripe,
    PaymentMethod,
    Price,
    PriceSold,
    Product,
    ProductSold,
    SaleOrigin,
)
from BaseBillet.models_vente import Reglement, Vente
from BaseBillet.services_refund import (
    get_or_create_pricesold_refund,
    get_or_create_product_virement_recu,
)
from fedow_connect.utils import dround
from fedow_public.models import AssetFedowPublic
from laboutik.integrity import calculer_hmac_vente
from laboutik.models import LaboutikConfiguration

logger = logging.getLogger(__name__)

# Les moyens « offerts » : ils gardent la trace d'un cadeau (bouton OFFRIR, recharge
# cadeau), mais ce n'est pas de l'argent encaissé. Un règlement « offert » compte dans
# « Σ règlements = Σ totaux catalogue », pas dans « Σ règlements = Σ nets vendus ».
# FREE vaut "NA" en base.
# Les jetons cadeau (LG) n'en font PAS partie : un jeton dépensé solde la dette du lieu
# envers le porteur (D8 bis). Son règlement est un vrai règlement, il compte dans les
# deux égalités.
# / "Offered" payment methods: a trace of a gift, not collected money. Gift tokens (LG)
# are NOT offered: a spent token settles the venue's debt (D8 bis).
MOYENS_OFFERTS = [PaymentMethod.FREE]

# Les moyens qui ne sont pas des encaissements, pour les rapports : les moyens offerts,
# et les points ou le temps (NM), qui ne sont pas de l'argent.
# TODO fiche H : aucun lecteur, à retirer.
# / Payment methods that are not collections. TODO sheet H: no reader, to remove.
MOYENS_HORS_ENCAISSEMENT = MOYENS_OFFERTS + [PaymentMethod.NON_MONETAIRE]

# Les méthodes de caisse d'un produit dont la vente est hors chiffre d'affaires :
# recharges (euros, cadeau, temps), virement du pot central, fidélité. Hors chiffre
# d'affaires ne veut pas dire invisible : ces articles restent dans le Z et le FEC.
# Les catégories RECHARGE_CASHLESS et RECHARGE_CASHLESS_FED (recharges en ligne, sans
# méthode de caisse) sont aussi hors chiffre d'affaires : voir `ajouter_article`.
# / POS methods whose sale is off revenue (still visible in the Z report and the FEC).
METHODES_CAISSE_HORS_CHIFFRE_AFFAIRES = [
    Product.RECHARGE_EUROS,
    Product.RECHARGE_CADEAU,
    Product.RECHARGE_TEMPS,
    Product.VIREMENT_RECU,
    Product.FIDELITE,
]

# Les natures de vente qui peuvent n'avoir aucun article : leurs règlements s'annulent.
# / Sale natures that may have no item: their payments cancel each other out.
NATURES_SANS_ARTICLE_ACCEPTEES = [Vente.Nature.VIDAGE_CARTE, Vente.Nature.CORRECTION]

# Les noms des deux produits système « Écart d'encaissement » (et de leurs catégories).
# Ce sont des DONNÉES en base, comme tout nom de produit : jamais `_()`. Traduits, ils
# changeraient avec la langue active, et `get_or_create` créerait un second produit
# par langue (la fiche E relie chaque catégorie à un compte : 758 / 658).
# / Names of the two "collection gap" system products: database DATA, never `_()`,
# otherwise `get_or_create` would create one product per language.
NOM_ECART_RECU_EN_PLUS = "Écart d'encaissement — reçu en plus"
NOM_ECART_RECU_EN_MOINS = "Écart d'encaissement — reçu en moins"

# Le nom du produit système des jetons cadeau repris au vidage d'une carte (et de sa
# catégorie). Une DONNÉE, jamais `_()`, pour la même raison que les écarts. Le plan
# comptable le reconnaît par ce nom (623400 : la dette des jetons perdus est annulée,
# D8 bis) ; `laboutik/plan_comptable_par_defaut.py` en garde une copie.
# / Name of the "gift tokens taken back at card emptying" system product: DATA, never
# `_()`. The chart of accounts recognises it by this name (623400).
NOM_JETONS_CADEAU_REPRIS_AU_VIDAGE = "Jetons cadeau repris au vidage"


class EgaliteDeVenteRompue(Exception):
    """
    Les règlements d'une vente ne couvrent pas exactement ses articles : la vente ne
    peut pas être encaissée. Le message donne les deux sommes comparées.
    / The payments of a sale do not exactly match its items: it cannot be settled.

    LOCALISATION : BaseBillet/services_vente.py (levée par `encaisser_vente`)
    """


def arrondir_au_centime_demi_haut(montant_exact):
    """
    Arrondit un montant exact (Decimal) au centime entier, 0,5 vers le haut.
    / Rounds an exact amount to a whole cent, 0.5 going up.

    LOCALISATION : BaseBillet/services_vente.py

    451,5 → 452 ; 92,5 → 93 ; −833,3 → −833. Sur un nombre négatif, 0,5 s'éloigne de
    zéro (−0,5 → −1) : un avoir est l'exact opposé de la vente.
    / On negatives, 0.5 goes away from zero: a credit note mirrors the sale.
    """
    montant_arrondi = montant_exact.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    # Ce `int()` ne tronque rien : le `Decimal` est déjà arrondi au centime entier.
    # / This int() truncates nothing: the Decimal is already rounded to a whole cent.
    return int(montant_arrondi)


def calculer_montants_article(
    prix_unitaire,
    quantite,
    taux_tva,
    part_offerte=0,
    prix_achat=0,
    total_catalogue_impose=None,
    part_en_jetons=0,
):
    """
    Calcule les montants d'un article vendu, en centimes entiers.
    C'est la SEULE formule d'argent du projet.
    / Computes the amounts of a sold item, in whole cents. The ONLY money formula.

    LOCALISATION : BaseBillet/services_vente.py

    LA FORMULE :
        total_catalogue = arrondi_demi_haut(prix_unitaire × quantite)
        net_vendu       = total_catalogue − part_offerte
        total_ht        = part_en_jetons
                          + arrondi_demi_haut((net_vendu − part_en_jetons) × 100 / (100 + taux_tva))
        total_tva       = net_vendu − total_ht
        cout_achat      = arrondi_demi_haut(quantite × prix_achat), vide si prix_achat = 0

    La TVA est la DIFFÉRENCE entre le net et le HT : HT + TVA = net, toujours.
    La part payée en jetons cadeau est vendue hors TVA (D8 bis) : son HT vaut son TTC.
    La TVA ne porte que sur le reste du net.
    / VAT is the DIFFERENCE between net and excl. tax: HT + VAT = net, always. The part
    paid in gift tokens has no VAT: VAT is only on the remainder of the net.

    LES TYPES REÇUS (sinon ValueError, avant tout calcul) :
    - les centimes (`prix_unitaire`, `part_offerte`, `prix_achat`, `part_en_jetons`,
      `total_catalogue_impose`) sont des `int`, et rien d'autre ;
    - `quantite` et `taux_tva` sont des `Decimal` ou des `int`, jamais des `float`.
    / Cents are int only; quantities and VAT rate are Decimal or int, never float.

    :param prix_unitaire: prix unitaire TTC en centimes (int), comme `LigneArticle.amount`
    :param quantite: la quantité vendue (Decimal ou int) ; négative pour un avoir
    :param taux_tva: le taux de TVA en pour cent (Decimal ou int, ex. Decimal("5.5"))
    :param part_offerte: les centimes offerts (int), entre 0 et le total catalogue (même
        signe que lui pour un avoir) ; sinon ValueError
    :param prix_achat: prix d'achat du produit en centimes (int), dans l'unité de vente
        (pièce, kg, L) ; 0 veut dire « inconnu ». Le coût porte sur `quantite`, qui est
        toujours la quantité réellement vendue dans cette unité (D15).
    :param total_catalogue_impose: le total catalogue (int) repris tel quel au lieu de
        prix × quantité. Aucun producteur ne le passe : seul l'avoir « miroir » d'une
        ligne historique coupée en « parts » (reprise des anciennes ventes, Q-R10) s'en
        sert, pour rendre exactement l'argent de la part. None → la formule.
    :param part_en_jetons: les centimes du net payés en jetons cadeau (int), entre 0 et
        le net vendu (entre le net et 0 pour un avoir) ; sinon ValueError
    :return: dict d'entiers : total_catalogue, part_offerte, total_ttc, total_ht,
        total_tva, cout_achat (None si le prix d'achat est inconnu). La part en jetons
        n'y est pas : elle est reçue telle quelle, jamais recalculée.
    """
    # 0. Les centimes reçus sont des `int`. Un `Decimal` ou un `float` serait un montant
    # recalculé ailleurs, qu'on refuse au lieu de l'arrondir ici en silence.
    # `type(...) is int` et non `isinstance` : un booléen est aussi un `int` en Python.
    # / 0. Received cents are int only (a bool is also an int in Python: refused).
    centimes_recus = {
        "prix_unitaire": prix_unitaire,
        "part_offerte": part_offerte,
        "prix_achat": prix_achat,
        "part_en_jetons": part_en_jetons,
    }
    for nom_du_montant, montant_recu in centimes_recus.items():
        if type(montant_recu) is not int:
            raise ValueError(
                f"Le montant « {nom_du_montant} » doit être un entier en centimes, "
                f"reçu : {montant_recu!r}"
            )

    # 0 bis. La quantité et le taux de TVA sont exacts : des `Decimal` ou des `int`. Un
    # `float` n'est pas exact : `Decimal(0.35)` vaut 0,34999…, et 1290 × 0,35 donnerait
    # 451 au lieu de 452.
    # / 0 bis. Quantity and VAT rate must be exact (Decimal or int), never float.
    valeurs_exactes_recues = {
        "quantite": quantite,
        "taux_tva": taux_tva,
    }
    for nom_de_la_valeur, valeur_recue in valeurs_exactes_recues.items():
        valeur_exacte = type(valeur_recue) is int or type(valeur_recue) is Decimal
        if not valeur_exacte:
            raise ValueError(
                f"« {nom_de_la_valeur} » doit être un Decimal ou un int, reçu : "
                f"{valeur_recue!r}. Un float n'est pas exact : passer par exemple "
                f'Decimal("0.35").'
            )

    # 1. Total catalogue : imposé par le producteur (part), sinon prix × quantité.
    # / 1. Catalogue total: imposed by the producer (a part), otherwise price × quantity.
    if total_catalogue_impose is None:
        montant_exact_du_catalogue = Decimal(prix_unitaire) * Decimal(quantite)
        total_catalogue = arrondir_au_centime_demi_haut(montant_exact_du_catalogue)
    else:
        # L'argent réel est déjà en centimes entiers : un autre type serait un
        # montant recalculé, qu'on refuse au lieu de l'arrondir en silence.
        # / Real money is already whole cents: any other type is refused.
        if type(total_catalogue_impose) is not int:
            raise ValueError(
                f"Le total catalogue imposé doit être un entier en centimes, "
                f"reçu : {total_catalogue_impose!r}"
            )
        total_catalogue = total_catalogue_impose

    # 2. La part offerte reste entre 0 et le total catalogue (même signe pour un avoir).
    # / 2. The offered part stays between 0 and the catalogue total (same sign).
    if total_catalogue >= 0:
        part_offerte_minimum = 0
        part_offerte_maximum = total_catalogue
    else:
        part_offerte_minimum = total_catalogue
        part_offerte_maximum = 0
    part_offerte_hors_bornes = (
        part_offerte < part_offerte_minimum or part_offerte > part_offerte_maximum
    )
    if part_offerte_hors_bornes:
        raise ValueError(
            f"La part offerte ({part_offerte}) doit être comprise entre "
            f"{part_offerte_minimum} et {part_offerte_maximum} centimes."
        )

    # 3. Net vendu.
    # / 3. Net sold.
    net_vendu = total_catalogue - part_offerte

    # 3 bis. La part en jetons reste entre 0 et le net vendu (même signe pour un avoir).
    # / 3 bis. The token part stays between 0 and the net sold (same sign).
    if net_vendu >= 0:
        part_en_jetons_minimum = 0
        part_en_jetons_maximum = net_vendu
    else:
        part_en_jetons_minimum = net_vendu
        part_en_jetons_maximum = 0
    part_en_jetons_hors_bornes = (
        part_en_jetons < part_en_jetons_minimum
        or part_en_jetons > part_en_jetons_maximum
    )
    if part_en_jetons_hors_bornes:
        raise ValueError(
            f"La part payée en jetons ({part_en_jetons}) doit être comprise entre "
            f"{part_en_jetons_minimum} et {part_en_jetons_maximum} centimes."
        )

    # 3 ter. HT : la part en jetons (hors TVA), plus le HT du reste arrondi une fois.
    # Puis la TVA par différence.
    # / 3 ter. HT: the token part (no VAT) plus the remainder's HT rounded once. Then
    # VAT by difference.
    reste_soumis_a_la_tva = net_vendu - part_en_jetons
    montant_exact_hors_taxes_du_reste = (
        Decimal(reste_soumis_a_la_tva)
        * Decimal("100")
        / (Decimal("100") + Decimal(taux_tva))
    )
    total_ht = part_en_jetons + arrondir_au_centime_demi_haut(
        montant_exact_hors_taxes_du_reste
    )
    total_tva = net_vendu - total_ht

    # 4. Coût d'achat, sur la quantité vendue (kg, L ou pièces). Prix d'achat 0 =
    # inconnu.
    # / 4. Purchase cost, on the quantity sold. Purchase price 0 = unknown.
    prix_d_achat_inconnu = prix_achat == 0
    if prix_d_achat_inconnu:
        cout_achat = None
    else:
        montant_exact_du_cout = Decimal(quantite) * Decimal(prix_achat)
        cout_achat = arrondir_au_centime_demi_haut(montant_exact_du_cout)

    return {
        "total_catalogue": total_catalogue,
        "part_offerte": part_offerte,
        "total_ttc": net_vendu,
        "total_ht": total_ht,
        "total_tva": total_tva,
        "cout_achat": cout_achat,
    }


def ouvrir_vente(
    origine,
    nature,
    unite="EUR",
    point_de_vente=None,
    operateur=None,
    client=None,
    carte=None,
    vente_liee=None,
    idempotency_key=None,
    table=None,
):
    """
    Ouvre une vente EN_ATTENTE, sans numéro. Première étape de toute vente.
    / Opens a PENDING sale, without number. First step of every sale.

    LOCALISATION : BaseBillet/services_vente.py

    Anti double clic : si une vente porte déjà la même clé d'idempotence, c'est elle
    qui est rendue, et aucune vente n'est créée.
    / Anti double-click: a known idempotency key returns the existing sale.

    Refuse (ValueError) une origine hors de `SaleOrigin` et une nature hors de
    `Vente.Nature`.
    / Refuses an origin or a nature outside their choices.

    :param origine: `SaleOrigin` (caisse, tireuse, en ligne, admin, API…)
    :param nature: `Vente.Nature` (VENTE, AVOIR, VIDAGE_CARTE, CORRECTION)
    :param unite: "EUR", ou l'uuid (texte) de la monnaie de points de la vente
    :param point_de_vente: `laboutik.PointDeVente`, ou None
    :param operateur: l'utilisateur de la carte primaire, ou None
    :param client: l'utilisateur acheteur, ou None
    :param carte: la `CarteCashless` de la vente, ou None
    :param vente_liee: la vente d'origine d'un avoir ou d'une correction, ou None
    :param idempotency_key: clé anti double clic, ou None
    :param table: la `laboutik.Table` dont la vente est l'addition, ou None
    :return: la `Vente` ouverte (ou déjà ouverte avec cette clé)
    """
    # La base ne vérifie pas les choix d'un champ texte : sans ce refus, une valeur
    # inconnue serait écrite telle quelle, puis scellée dans l'empreinte de la vente.
    # / The database does not check a text field's choices: refused here.
    if origine not in SaleOrigin.values:
        raise ValueError(
            f"Origine de vente inconnue : {origine!r}. Attendu : une valeur de "
            f"SaleOrigin ({', '.join(SaleOrigin.values)})."
        )
    if nature not in Vente.Nature.values:
        raise ValueError(
            f"Nature de vente inconnue : {nature!r}. Attendu : une valeur de "
            f"Vente.Nature ({', '.join(Vente.Nature.values)})."
        )

    champs_de_la_vente = {
        "origine": origine,
        "nature": nature,
        "unite": unite,
        "point_de_vente": point_de_vente,
        "operateur": operateur,
        "client": client,
        "carte": carte,
        "vente_liee": vente_liee,
        "table": table,
    }

    if idempotency_key is None:
        vente = Vente.objects.create(**champs_de_la_vente)
        return vente

    # `get_or_create` relit la vente si un autre clic l'a créée au même instant
    # (contrainte d'unicité sur la clé) : deux clics simultanés rendent la même vente.
    # / get_or_create reads the sale back if another click created it at the same time.
    vente, _vente_creee = Vente.objects.get_or_create(
        idempotency_key=idempotency_key,
        defaults=champs_de_la_vente,
    )
    return vente


def ajouter_article(
    vente,
    pricesold,
    quantite,
    prix_unitaire,
    taux_tva,
    part_offerte=0,
    source_offert="",
    prix_achat=0,
    offert_en_totalite=False,
    total_catalogue_impose=None,
    hors_chiffre_affaires=False,
    cout_achat_impose=None,
    part_en_jetons=0,
    **champs_de_la_ligne,
):
    """
    Ajoute un article vendu à la vente : une `LigneArticle` écrite en UN SEUL INSERT,
    avec tous ses montants entiers et sa TVA.
    / Adds a sold item to the sale: one LigneArticle, written in ONE INSERT.

    LOCALISATION : BaseBillet/services_vente.py

    FLUX :
    0. La vente, relue en base, doit être EN_ATTENTE : une vente réglée ou annulée ne
       reçoit plus rien (ValueError).
    1. Vente en points (`unite` ≠ "EUR") : la TVA doit valoir 0 et la part en jetons
       aussi, sinon refus.
    2. Montants par `calculer_montants_article` (la seule formule d'argent).
    3. Règle « offert à montant non nul » : si l'article est entièrement offert et que
       son total catalogue n'est pas 0, alors part offerte = total catalogue,
       source OFFRIR, et un règlement FREE du même montant est ajouté.
    3b. Coût d'achat : celui imposé par l'appelant (un avoir reprend le coût figé de la
       ligne qu'il annule), sinon celui de la formule.
    4. `hors_chiffre_affaires` calculé depuis le produit, ou forcé par l'appelant.
    5. Création de la ligne, avec le marqueur `_tva_explicite` : `LigneArticle.save()`
       garde alors la TVA passée, même 0. La ligne porte l'origine de la vente
       (`sale_origin`), sauf si le producteur en passe une.

    La ligne est CRÉÉE, jamais modifiée ensuite par le service. Les déclencheurs
    (Fedow, e-mails, ancien LaBoutik) partent sur une TRANSITION de statut faite par
    un `save()` (BaseBillet/signals.py) : le producteur garde la sienne. Un `save()` de
    plus ici relancerait ces déclencheurs.
    / The line is created, never saved again by the service: a second save() would
    run the status machine triggers again.

    :param vente: la `Vente` EN_ATTENTE (sinon ValueError)
    :param pricesold: le `PriceSold` vendu
    :param quantite: la quantité (Decimal), négative pour un avoir
    :param prix_unitaire: prix unitaire TTC en centimes (int), écrit dans `amount`
    :param taux_tva: taux de TVA en pour cent (Decimal), écrit dans `vat`
    :param part_offerte: centimes offerts sur l'article (voir `calculer_montants_article`)
    :param source_offert: `LigneArticle.SourceOffert` (OFFRIR, JETONS), vide sinon
    :param prix_achat: prix d'achat du produit en centimes ; 0 = inconnu
    :param offert_en_totalite: True pour un article entièrement offert (règle ci-dessus)
    :param total_catalogue_impose: le total catalogue repris tel quel (int) ; seul
        l'avoir « miroir » d'une ligne historique en « parts » le passe (voir
        `calculer_montants_article`) ; aucun producteur
    :param hors_chiffre_affaires: True pour forcer l'article hors chiffre d'affaires
        (écart d'encaissement) ; sinon calculé depuis le produit
    :param cout_achat_impose: le coût d'achat de l'article en centimes (int), repris
        tel quel au lieu de la formule (article d'avoir) ; None = la formule
    :param part_en_jetons: les centimes du net payés en jetons cadeau (int), vendus hors
        TVA (voir `calculer_montants_article`) ; jamais sur un article hors chiffre
        d'affaires (ValueError)
    :param champs_de_la_ligne: champs historiques de la ligne posés pendant la
        transition (`payment_method`, `asset`, `status`, `reservation`…)
    :return: la `LigneArticle` créée
    """
    # 0. Une vente encaissée ne se modifie plus (D14), une vente annulée non plus.
    # On lit le statut EN BASE : l'objet reçu peut être ancien.
    # / 0. A settled or cancelled sale takes nothing more. Status read in the database.
    statut_de_la_vente_en_base = (
        Vente.objects.filter(pk=vente.pk).values_list("statut", flat=True).first()
    )
    if statut_de_la_vente_en_base != Vente.Statut.EN_ATTENTE:
        raise ValueError(
            f"La vente {vente.uuid} n'est plus en attente (statut "
            f"{statut_de_la_vente_en_base}) : on ne peut plus lui ajouter d'article."
        )

    # 1. Une vente en points n'est pas de l'argent : pas de TVA (D9).
    # / 1. A points sale is not money: no VAT.
    vente_en_points = vente.unite != "EUR"
    if vente_en_points and Decimal(taux_tva) != Decimal("0"):
        raise ValueError(
            f"Une vente en points n'a pas de TVA : taux reçu {taux_tva} %, attendu 0."
        )
    # Une vente en points n'est pas payée en jetons cadeau (des euros offerts) : une
    # seule unité par vente (D4 du chantier 04).
    # / A points sale is never paid in gift tokens: one unit per sale.
    if vente_en_points and part_en_jetons != 0:
        raise ValueError(
            f"Une vente en points n'a pas de part payée en jetons (reçu : "
            f"{part_en_jetons})."
        )

    # 2. Les montants, par la seule formule d'argent du projet.
    # / 2. The amounts, by the only money formula of the project.
    montants = calculer_montants_article(
        prix_unitaire=prix_unitaire,
        quantite=quantite,
        taux_tva=taux_tva,
        part_offerte=part_offerte,
        prix_achat=prix_achat,
        total_catalogue_impose=total_catalogue_impose,
        part_en_jetons=part_en_jetons,
    )

    # 3. Règle « offert à montant non nul ». Pendant la transition, le moyen historique
    # FREE sur la ligne la déclenche aussi (retiré en H-2).
    # / 3. "Offered at a non-zero price" rule. FREE on the line also triggers it
    # (removed in H-2).
    moyen_historique_de_la_ligne = champs_de_la_ligne.get("payment_method")
    ligne_offerte_par_le_moyen_historique = (
        moyen_historique_de_la_ligne == PaymentMethod.FREE
    )
    article_entierement_offert = (
        offert_en_totalite or ligne_offerte_par_le_moyen_historique
    )
    reglement_offert_a_ajouter = (
        article_entierement_offert and montants["total_catalogue"] != 0
    )
    if reglement_offert_a_ajouter:
        montants = calculer_montants_article(
            prix_unitaire=prix_unitaire,
            quantite=quantite,
            taux_tva=taux_tva,
            part_offerte=montants["total_catalogue"],
            prix_achat=prix_achat,
            total_catalogue_impose=total_catalogue_impose,
            part_en_jetons=part_en_jetons,
        )
        source_offert = LigneArticle.SourceOffert.OFFRIR

    # 3b. Le coût d'achat : imposé par l'appelant, sinon celui de la formule. Un coût
    # imposé est déjà en centimes entiers : un autre type serait un montant recalculé,
    # qu'on refuse au lieu de l'arrondir en silence.
    # / 3b. The purchase cost: imposed by the caller, else the formula's. Int only.
    if cout_achat_impose is None:
        cout_achat_de_l_article = montants["cout_achat"]
    else:
        if type(cout_achat_impose) is not int:
            raise ValueError(
                f"Le coût d'achat imposé doit être un entier en centimes, "
                f"reçu : {cout_achat_impose!r}"
            )
        cout_achat_de_l_article = cout_achat_impose

    # 4. Hors chiffre d'affaires : figé ici, depuis le produit tel qu'il est
    # maintenant. Un changement ultérieur du produit ne change pas la ligne.
    # / 4. Off revenue: frozen now, from the product as it is today.
    # Une recharge n'est jamais une vente : les deux recharges en ligne (`R` cashless,
    # `E` FED) sont hors chiffre d'affaires, comme les recharges de caisse.
    # / A top-up is never a sale: both online top-ups (R, E) are off revenue.
    produit_vendu = pricesold.productsold.product
    produit_hors_chiffre_affaires = (
        produit_vendu.methode_caisse in METHODES_CAISSE_HORS_CHIFFRE_AFFAIRES
        or produit_vendu.categorie_article
        in [Product.RECHARGE_CASHLESS, Product.RECHARGE_CASHLESS_FED]
    )
    ligne_hors_chiffre_affaires = hors_chiffre_affaires or produit_hors_chiffre_affaires

    # Une part en jetons est une vente (D8 bis) : un article hors chiffre d'affaires
    # n'en a jamais. La base le refuse aussi (contrainte de `LigneArticle`).
    # / A token part is a sale: an off-revenue item never has one.
    if ligne_hors_chiffre_affaires and part_en_jetons != 0:
        raise ValueError(
            f"Un article hors chiffre d'affaires n'a pas de part payée en jetons "
            f"(reçu : {part_en_jetons})."
        )

    # La ligne porte l'origine de sa vente, sauf si le producteur en passe une : sans
    # cela, le défaut du champ (« en ligne ») marquerait à tort une vente de caisse.
    # / The line carries its sale's origin unless the producer passes one.
    origine_passee_par_le_producteur = "sale_origin" in champs_de_la_ligne
    if not origine_passee_par_le_producteur:
        champs_de_la_ligne["sale_origin"] = vente.origine

    # 5. La ligne et son éventuel règlement FREE sont écrits ensemble, ou pas du tout.
    # / 5. The line and its possible FREE payment are written together, or not at all.
    with transaction.atomic():
        ligne = LigneArticle(
            vente=vente,
            pricesold=pricesold,
            qty=quantite,
            amount=prix_unitaire,
            vat=taux_tva,
            total_catalogue=montants["total_catalogue"],
            part_offerte=montants["part_offerte"],
            source_offert=source_offert,
            part_en_jetons=part_en_jetons,
            total_ttc=montants["total_ttc"],
            total_ht=montants["total_ht"],
            total_tva=montants["total_tva"],
            cout_achat=cout_achat_de_l_article,
            hors_chiffre_affaires=ligne_hors_chiffre_affaires,
            **champs_de_la_ligne,
        )
        # La TVA passée ici est voulue, même 0 : `LigneArticle.save()` la garde.
        # / The VAT given here is intended, even 0: LigneArticle.save() keeps it.
        ligne._tva_explicite = True
        ligne.save()

        if reglement_offert_a_ajouter:
            ajouter_reglement(
                vente,
                moyen=PaymentMethod.FREE,
                montant=montants["total_catalogue"],
            )

    return ligne


def appliquer_le_paiement_a_un_article(
    ligne,
    taux_tva,
    part_en_jetons=0,
    offert_en_totalite=False,
    part_offerte=None,
):
    """
    Recalcule les montants d'un article DEJA ECRIT, selon la facon dont il est paye.
    / Recomputes the amounts of an ALREADY WRITTEN item, from how it is paid.

    LOCALISATION : BaseBillet/services_vente.py

    POURQUOI : une addition de table ou une vente en pause ecrit ses articles a la
    commande, au prix catalogue, sans savoir comment ils seront payes. Trois facons
    de payer changent les montants de l'article lui-meme, pas seulement les reglements :
    - les jetons cadeau (D8 bis) : leur part est vendue hors TVA (`part_en_jetons`) ;
    - OFFRIR : l'article est entierement offert (`part_offerte`, TVA 0, reglement FREE) ;
    - « Offrir le reste » d'une addition partagee : une partie de l'article (ou tout
      l'article) est offerte (`part_offerte`), et le reglement FREE est ecrit par
      l'appelant, une seule fois pour tout le reste.
    Ces montants sont donc poses au paiement, sur l'article deja ecrit.

    POURQUOI C'EST PERMIS : une vente en attente n'a ni numero ni empreinte. Son
    empreinte, qui couvre ses articles et ses reglements, est posee a l'encaissement
    (D18 : on chaine la vente, pas les lignes). Une vente REGLEE, elle, ne se modifie
    jamais (D14) : refus.

    FLUX :
    1. Verrouille la vente : elle doit etre EN_ATTENTE (relue en base), sinon ValueError.
    2. Memes refus que `ajouter_article` : pas de TVA ni de jetons dans une vente en
       points, pas de jetons sur un article hors chiffre d'affaires.
    3. Montants par la seule formule (`calculer_montants_article`). Le total catalogue
       de l'article ne change jamais (`total_catalogue_impose`) : le prix est fige a la
       commande. Le cout d'achat ne change pas non plus.
    4. Article offert a montant non nul : part offerte = total catalogue, source
       OFFRIR, et un reglement FREE du meme montant (meme regle que `ajouter_article`).
       Part offerte donnee par l'appelant (`part_offerte`, non nulle) : source OFFRIR,
       et AUCUN reglement FREE ici : l'appelant l'ecrit lui-meme.
    5. Ecriture par `.update()`, jamais par `save()` : la machine a statuts des lignes
       ne doit pas tourner (voir `ajouter_article`).

    Les montants sont recalcules depuis zero a chaque appel : un article deja offert
    ou deja en jetons repart du prix catalogue.
    / Amounts are recomputed from scratch on each call.

    :param ligne: la `LigneArticle` de la vente
    :param taux_tva: le taux de TVA en pour cent (Decimal), ecrit dans `vat`
    :param part_en_jetons: les centimes payes en jetons cadeau (int)
    :param offert_en_totalite: True pour un article entierement offert (avec son
        reglement FREE)
    :param part_offerte: les centimes offerts sur l'article (int, entre 0 et son total
        catalogue), sans reglement FREE ; None = rien d'offert. Exclusif avec
        `offert_en_totalite` (ValueError si les deux)
    :return: la `LigneArticle` relue en base
    """
    # Deux facons d'offrir qui ne se cumulent pas : l'une ecrit son reglement FREE,
    # l'autre le laisse a l'appelant.
    # / Two ways of offering that cannot be combined.
    if part_offerte is not None and offert_en_totalite:
        raise ValueError(
            "« part_offerte » et « offert_en_totalite » sont exclusifs : "
            "choisir l'un ou l'autre."
        )

    with transaction.atomic():
        # 1. La vente verrouillee : un paiement concurrent attend son tour.
        # / 1. The locked sale: a concurrent payment waits.
        vente = Vente.objects.select_for_update().get(pk=ligne.vente_id)
        if vente.statut != Vente.Statut.EN_ATTENTE:
            raise ValueError(
                f"La vente {vente.uuid} n'est plus en attente (statut {vente.statut}) : "
                f"ses articles ne changent plus."
            )

        # 2. Memes refus que l'ecriture d'un article.
        # / 2. Same refusals as writing an item.
        vente_en_points = vente.unite != "EUR"
        if vente_en_points and Decimal(taux_tva) != Decimal("0"):
            raise ValueError(
                f"Une vente en points n'a pas de TVA : taux recu {taux_tva} %, attendu 0."
            )
        if vente_en_points and part_en_jetons != 0:
            raise ValueError(
                f"Une vente en points n'a pas de part payee en jetons (recu : "
                f"{part_en_jetons})."
            )
        ligne = LigneArticle.objects.select_for_update().get(pk=ligne.pk)
        if ligne.hors_chiffre_affaires and part_en_jetons != 0:
            raise ValueError(
                f"Un article hors chiffre d'affaires n'a pas de part payee en jetons "
                f"(recu : {part_en_jetons})."
            )

        # 3. et 4. Les montants, par la seule formule, prix fige.
        # / 3. and 4. The amounts, by the only formula, price frozen.
        part_offerte_de_l_article = 0
        source_offert = ""
        reglement_offert_a_ajouter = (
            offert_en_totalite and ligne.total_catalogue != 0
        )
        if reglement_offert_a_ajouter:
            part_offerte_de_l_article = ligne.total_catalogue
            source_offert = LigneArticle.SourceOffert.OFFRIR
        elif part_offerte is not None:
            # Les bornes (entre 0 et le total catalogue) et le type (int) sont
            # verifies par `calculer_montants_article`.
            # / Bounds and type are checked by calculer_montants_article.
            part_offerte_de_l_article = part_offerte
            if part_offerte != 0:
                source_offert = LigneArticle.SourceOffert.OFFRIR

        montants = calculer_montants_article(
            prix_unitaire=ligne.amount,
            quantite=ligne.qty,
            taux_tva=taux_tva,
            part_offerte=part_offerte_de_l_article,
            total_catalogue_impose=ligne.total_catalogue,
            part_en_jetons=part_en_jetons,
        )

        # 5. Ecriture sans `save()`.
        # / 5. Written without save().
        LigneArticle.objects.filter(pk=ligne.pk).update(
            vat=taux_tva,
            part_offerte=montants["part_offerte"],
            source_offert=source_offert,
            part_en_jetons=part_en_jetons,
            total_ttc=montants["total_ttc"],
            total_ht=montants["total_ht"],
            total_tva=montants["total_tva"],
        )

        if reglement_offert_a_ajouter:
            ajouter_reglement(
                vente,
                moyen=PaymentMethod.FREE,
                montant=montants["total_catalogue"],
            )

    ligne.refresh_from_db()
    return ligne


def _montants_imposes_d_un_avoir(ligne_d_origine, quantite):
    """
    Le total catalogue imposé, la part offerte et la part en jetons de l'article qui
    annule `quantite` unités d'une ligne vendue. La règle des montants d'un avoir,
    écrite une seule fois : lue par `ajouter_l_article_d_avoir` (qui écrit l'article)
    et par `apercu_des_montants_d_un_avoir` (l'écran qui annonce la somme rendue).
    / The imposed catalogue total, offered part and token part of a credit note item:
    the single rule, read by the writer and by the screen preview.

    LOCALISATION : BaseBillet/services_vente.py

    - toute la quantité rendue, ligne écrite par le service : les totaux sont recopiés
      en négatif (une « part » rend exactement ce qui a été vendu), part en jetons
      comprise ;
    - une partie d'une ligne ENTIÈREMENT offerte : prix × −quantité, et part offerte =
      ce total (entièrement offerte elle aussi) ;
    - une partie d'une ligne ENTIÈREMENT payée en jetons (part en jetons = net, non
      nul) : prix × −quantité, et part en jetons = ce total (entièrement en jetons
      elle aussi) ;
    - sinon : prix × −quantité (total catalogue non imposé), rien d'offert, rien en
      jetons.
    Refuse (ValueError) une partie de la quantité d'une ligne EN PARTIE offerte, ou EN
    PARTIE payée en jetons : le projet ne fait aucun prorata.
    / Full return: mirrored; part of a fully offered (or fully token-paid) line: fully
    offered (or fully in tokens); else computed. Refuses a partial return of a partly
    offered or partly token-paid line.

    :param ligne_d_origine: la `LigneArticle` vendue
    :param quantite: la quantité rendue (Decimal), positive
    :return: dict {"total_catalogue_impose": int ou None, "part_offerte": int,
        "part_en_jetons": int}
    """
    quantite_vendue = ligne_d_origine.qty
    toute_la_quantite_rendue = quantite == quantite_vendue
    ligne_avec_une_part_offerte = ligne_d_origine.part_offerte != 0
    ligne_ecrite_par_le_service = ligne_d_origine.total_catalogue != 0
    ligne_entierement_offerte_par_ses_montants = (
        ligne_ecrite_par_le_service
        and ligne_d_origine.part_offerte == ligne_d_origine.total_catalogue
    )
    ligne_en_partie_offerte = (
        ligne_avec_une_part_offerte and not ligne_entierement_offerte_par_ses_montants
    )
    if ligne_en_partie_offerte and not toute_la_quantite_rendue:
        raise ValueError(
            "Cet article a une part offerte : il faut rembourser l'article entier "
            "(pas de remboursement d'une partie de la quantité)."
        )

    ligne_avec_une_part_en_jetons = ligne_d_origine.part_en_jetons != 0
    ligne_entierement_en_jetons = (
        ligne_avec_une_part_en_jetons
        and ligne_d_origine.part_en_jetons == ligne_d_origine.total_ttc
    )
    ligne_en_partie_en_jetons = (
        ligne_avec_une_part_en_jetons and not ligne_entierement_en_jetons
    )
    if ligne_en_partie_en_jetons and not toute_la_quantite_rendue:
        raise ValueError(
            "Cet article a une part payée en jetons : il faut rembourser l'article "
            "entier (pas de remboursement d'une partie de la quantité)."
        )

    # Les montants : recopiés en négatif quand toute la ligne est rendue et que le
    # service l'a écrite ; sinon calculés par la formule (prix × −quantité). Une partie
    # d'une ligne entièrement offerte reste entièrement offerte : part offerte = total.
    # Une partie d'une ligne entièrement en jetons reste entièrement en jetons : part
    # en jetons = total (une telle ligne n'a rien d'offert, sinon elle serait refusée
    # plus haut comme « en partie offerte »).
    # / Amounts: mirrored for a full return of a service-written line, else computed;
    # a part of a fully offered (or fully token-paid) line stays so.
    total_catalogue_de_l_avoir = None
    part_offerte_de_l_avoir = 0
    part_en_jetons_de_l_avoir = 0
    if toute_la_quantite_rendue and ligne_ecrite_par_le_service:
        total_catalogue_de_l_avoir = -ligne_d_origine.total_catalogue
        part_offerte_de_l_avoir = -ligne_d_origine.part_offerte
        part_en_jetons_de_l_avoir = -ligne_d_origine.part_en_jetons
    elif ligne_entierement_offerte_par_ses_montants:
        montants_de_la_partie_rendue = calculer_montants_article(
            prix_unitaire=ligne_d_origine.amount,
            quantite=-quantite,
            taux_tva=ligne_d_origine.vat,
        )
        part_offerte_de_l_avoir = montants_de_la_partie_rendue["total_catalogue"]
    elif ligne_entierement_en_jetons:
        montants_de_la_partie_rendue = calculer_montants_article(
            prix_unitaire=ligne_d_origine.amount,
            quantite=-quantite,
            taux_tva=ligne_d_origine.vat,
        )
        part_en_jetons_de_l_avoir = montants_de_la_partie_rendue["total_ttc"]
    return {
        "total_catalogue_impose": total_catalogue_de_l_avoir,
        "part_offerte": part_offerte_de_l_avoir,
        "part_en_jetons": part_en_jetons_de_l_avoir,
    }


def apercu_des_montants_d_un_avoir(ligne_d_origine, quantite):
    """
    Les montants qu'aurait l'article d'avoir de `quantite` unités d'une ligne, SANS
    rien écrire : pour l'écran qui annonce la somme rendue avant de confirmer. Même
    règle que l'article écrit (`_montants_imposes_d_un_avoir`), même formule
    (`calculer_montants_article`).
    Limite : une ligne d'avant le chantier au moyen « offert » (montants à 0) n'est pas
    vue offerte ici ; ces lignes passent par la reprise des ventes.
    / The amounts the credit note item would have, without writing anything (screen
    preview). Same rule and formula as the written item.

    LOCALISATION : BaseBillet/services_vente.py
    LU PAR : Administration/admin_tenant.py `VenteAdmin.avoir_total` (écran).

    :param ligne_d_origine: la `LigneArticle` vendue
    :param quantite: la quantité rendue (Decimal), positive
    :return: dict de `calculer_montants_article`, plus `part_en_jetons` (montants
        NÉGATIFS : total_ttc, part_offerte, part_en_jetons…)
    """
    montants_imposes = _montants_imposes_d_un_avoir(ligne_d_origine, quantite)
    montants_de_l_avoir = calculer_montants_article(
        prix_unitaire=ligne_d_origine.amount,
        quantite=-quantite,
        taux_tva=ligne_d_origine.vat,
        part_offerte=montants_imposes["part_offerte"],
        total_catalogue_impose=montants_imposes["total_catalogue_impose"],
        part_en_jetons=montants_imposes["part_en_jetons"],
    )
    montants_de_l_avoir["part_en_jetons"] = montants_imposes["part_en_jetons"]
    return montants_de_l_avoir


def ajouter_l_article_d_avoir(vente_avoir, ligne_d_origine, quantite):
    """
    Ajoute à une vente AVOIR l'article qui annule `quantite` unités d'une ligne vendue :
    le miroir négatif de la ligne d'origine.
    / Adds to an AVOIR sale the item that cancels `quantite` units of a sold line: the
    negative mirror of the original line.

    LOCALISATION : BaseBillet/services_vente.py

    L'ARTICLE ÉCRIT (par `ajouter_article`) :
    - même tarif vendu, même prix unitaire, même taux de TVA ;
    - quantité NÉGATIVE (−quantite) ;
    - toute la quantité rendue, ligne écrite par le service (total catalogue non nul) :
      total catalogue = −total d'origine, part offerte = −part offerte d'origine et
      part en jetons = −part en jetons d'origine, recopiés tels quels. Une « part »
      d'article (caisse en cascade) a un total imposé que prix × quantité ne redonne
      pas toujours au centime : on rend exactement ce qui a été vendu ;
    - ligne écrite avant le chantier (total catalogue 0) : calculé prix × −quantité ;
    - une partie de la quantité d'une ligne ENTIÈREMENT offerte (part offerte = total
      catalogue, non nul) : calculé prix × −quantité, et part offerte = ce total
      (entièrement offert lui aussi, sans prorata) ;
    - une partie de la quantité d'une ligne ENTIÈREMENT payée en jetons (part en
      jetons = net, non nul) : calculé prix × −quantité, et part en jetons = ce total ;
    - coût d'achat : le coût FIGÉ de la ligne d'origine, en négatif, au prorata de la
      quantité rendue : arrondi_demi_haut(coût d'origine × −quantité / quantité
      vendue). Ligne sans coût (inconnu) : avoir sans coût. Le coût n'est jamais
      recalculé depuis le produit : son prix d'achat a pu changer, et le coût d'un
      article au poids ou d'une part porte sur la quantité réellement servie, que la
      ligne ne garde pas. Limite : plusieurs avoirs partiels d'une même ligne peuvent
      s'écarter d'un centime de son coût total (chacun est arrondi) ;
    - statut CREATED : l'appelant fait la transition (CREDIT_NOTE, REFUNDED) par un
      `save()`, après l'encaissement.
    Champs recopiés : `credit_note_for` (la ligne d'origine), `payment_method`,
    `asset`, `wallet`, `carte`, `paiement_stripe`, `membership`, `reservation`,
    `booking`, `metadata` (avec `original_lignearticle_uuid`), `hors_chiffre_affaires`.
    / Same sold price, unit price and VAT, negative quantity; a full return of a line
    written by the service mirrors its totals exactly; status CREATED.

    RÈGLEMENTS : cette fonction n'en écrit AUCUN, c'est l'appelant. Seule exception :
    la règle « offert à montant non nul » d'`ajouter_article` (moyen historique FREE)
    écrit déjà le règlement FREE de l'article. L'appelant ne l'écrit donc pas une
    seconde fois.
    / Writes NO payment (the caller does), except the FREE one written by the
    "offered" rule of ajouter_article: the caller must not write it twice.

    Refuse (ValueError) :
    - une vente qui n'est pas de nature AVOIR ;
    - une ligne payée en points ou en temps (`ligne_payee_en_points`) : l'avoir est
      une vente en euros, il rendrait de l'argent pour des points. Ce refus vaut pour
      tous les producteurs d'avoir, qui passent tous par cette fonction ;
    - une quantité nulle, négative, ou plus grande que celle de la ligne ;
    - une quantité partielle d'une ligne EN PARTIE offerte, ou EN PARTIE payée en
      jetons : le projet ne fait aucun prorata, il faut rembourser l'article entier.
      Une ligne entièrement offerte, ou entièrement en jetons, accepte une quantité
      partielle (aucun prorata à faire).
    / Refuses a non-AVOIR sale, a line paid in points or time, a wrong quantity, and a
    partial return of a partly offered or partly token-paid item (no prorata: refund
    the whole item). A fully offered or fully token-paid line accepts it.

    :param vente_avoir: la `Vente` AVOIR EN_ATTENTE qui reçoit l'article
    :param ligne_d_origine: la `LigneArticle` vendue que l'avoir annule
    :param quantite: la quantité rendue (Decimal), positive, au plus celle de la ligne
    :return: la `LigneArticle` d'avoir créée
    """
    if vente_avoir.nature != Vente.Nature.AVOIR:
        raise ValueError(
            f"La vente {vente_avoir.uuid} est de nature {vente_avoir.nature} : un "
            f"article d'avoir va dans une vente AVOIR."
        )

    if ligne_payee_en_points(ligne_d_origine):
        raise ValueError(
            f"La ligne {ligne_d_origine.uuid} a été payée en points ou en temps : un "
            f"avoir est impossible (il rendrait de l'argent pour des points)."
        )

    quantite_vendue = ligne_d_origine.qty
    quantite_hors_bornes = quantite <= 0 or quantite > quantite_vendue
    if quantite_hors_bornes:
        raise ValueError(
            f"La quantité rendue ({quantite}) doit être positive et au plus égale à "
            f"la quantité vendue ({quantite_vendue})."
        )

    montants_imposes = _montants_imposes_d_un_avoir(ligne_d_origine, quantite)
    total_catalogue_de_l_avoir = montants_imposes["total_catalogue_impose"]
    part_offerte_de_l_avoir = montants_imposes["part_offerte"]
    part_en_jetons_de_l_avoir = montants_imposes["part_en_jetons"]

    if part_offerte_de_l_avoir != 0:
        source_de_l_offert = ligne_d_origine.source_offert
    else:
        source_de_l_offert = ""

    # Le coût d'achat : le coût figé de la ligne d'origine, en négatif, au prorata de la
    # quantité rendue. On multiplie avant de diviser (plus exact), puis on arrondit une
    # seule fois. Ligne sans coût : l'avoir n'a pas de coût (inconnu, jamais 0).
    # / The purchase cost: the original line's frozen cost, negative, prorated; no cost
    # gives no cost (unknown, never 0).
    cout_achat_d_origine = ligne_d_origine.cout_achat
    if cout_achat_d_origine is None:
        cout_achat_de_l_avoir = None
    else:
        cout_exact_de_la_partie_rendue = (
            Decimal(cout_achat_d_origine) * -quantite / quantite_vendue
        )
        cout_achat_de_l_avoir = arrondir_au_centime_demi_haut(
            cout_exact_de_la_partie_rendue
        )

    # La trace de la ligne d'origine dans les métadonnées de l'avoir. Une copie : le
    # dictionnaire de la ligne d'origine n'est jamais modifié. Une ligne QR historique
    # (déjà en base, reprise des anciennes ventes) peut porter ses métadonnées en TEXTE
    # JSON : le texte est relu en dictionnaire. Un texte vide ou blanc vaut « aucune
    # métadonnée » (`json.loads` le refuserait).
    # / The original line's trace in the credit note metadata, on a copy. Older QR
    # lines keep their metadata as JSON TEXT: the text is read back as a dict. An empty
    # or blank text means "no metadata".
    metadonnees_de_l_avoir = {}
    metadonnees_de_la_ligne_d_origine = ligne_d_origine.metadata
    if isinstance(metadonnees_de_la_ligne_d_origine, str):
        texte_des_metadonnees = metadonnees_de_la_ligne_d_origine.strip()
        if texte_des_metadonnees == "":
            metadonnees_de_la_ligne_d_origine = {}
        else:
            metadonnees_de_la_ligne_d_origine = json.loads(texte_des_metadonnees)
    if metadonnees_de_la_ligne_d_origine:
        metadonnees_de_l_avoir.update(metadonnees_de_la_ligne_d_origine)
    metadonnees_de_l_avoir["original_lignearticle_uuid"] = str(ligne_d_origine.uuid)

    article_d_avoir = ajouter_article(
        vente_avoir,
        pricesold=ligne_d_origine.pricesold,
        quantite=-quantite,
        prix_unitaire=ligne_d_origine.amount,
        taux_tva=ligne_d_origine.vat,
        part_offerte=part_offerte_de_l_avoir,
        source_offert=source_de_l_offert,
        part_en_jetons=part_en_jetons_de_l_avoir,
        total_catalogue_impose=total_catalogue_de_l_avoir,
        cout_achat_impose=cout_achat_de_l_avoir,
        hors_chiffre_affaires=ligne_d_origine.hors_chiffre_affaires,
        credit_note_for=ligne_d_origine,
        payment_method=ligne_d_origine.payment_method,
        asset=ligne_d_origine.asset,
        wallet=ligne_d_origine.wallet,
        carte=ligne_d_origine.carte,
        paiement_stripe=ligne_d_origine.paiement_stripe,
        membership=ligne_d_origine.membership,
        reservation=ligne_d_origine.reservation,
        booking=ligne_d_origine.booking,
        metadata=metadonnees_de_l_avoir,
        status=LigneArticle.CREATED,
    )
    return article_d_avoir


def ligne_entierement_offerte(ligne):
    """
    Dit si une ligne vendue a été entièrement offerte : aucun argent n'est à rendre.
    / Tells whether a sold line was fully offered: no money to give back.

    LOCALISATION : BaseBillet/services_vente.py

    Deux façons de le savoir :
    - ses montants : part offerte = total catalogue, non nul (ligne écrite par le
      service) ;
    - son moyen historique « offert » (FREE) : ligne écrite avant le chantier, montants
      à 0. Même règle que celle d'`ajouter_article` (retirée en fiche H).
    / By its amounts (offered = catalogue, non-zero) or by its historical FREE method.

    Lue par `ligne_sans_argent_a_rendre` (ce module).
    / Read by `ligne_sans_argent_a_rendre`.
    """
    ligne_offerte_par_ses_montants = (
        ligne.total_catalogue != 0 and ligne.part_offerte == ligne.total_catalogue
    )
    ligne_offerte_par_son_moyen = ligne.payment_method == PaymentMethod.FREE
    return ligne_offerte_par_ses_montants or ligne_offerte_par_son_moyen


def ligne_entierement_payee_en_jetons(ligne):
    """
    Dit si une ligne vendue a été ENTIÈREMENT payée en jetons cadeau : son avoir ne
    rend aucun argent.
    / Tells whether a sold line was FULLY paid in gift tokens.

    LOCALISATION : BaseBillet/services_vente.py

    Deux façons de le savoir :
    - ligne d'une vente : sa part en jetons vaut son net vendu, non nul. Une ligne
      mixte (une part en jetons, le reste en argent) n'est PAS entièrement en jetons :
      elle a net − part en jetons d'argent à rendre ;
    - ligne écrite sans vente (avant le chantier) : son moyen historique « jetons »
      (LG), seul indice qu'elle porte.
    / A sale's line: token part = net, non-zero. A line without sale: its historical
    LG method.

    Lue par `ligne_sans_argent_a_rendre` et `ajouter_les_reglements_d_un_avoir` (ce
    module).
    / Read by `ligne_sans_argent_a_rendre` and the credit note payments.
    """
    if ligne.vente_id is None:
        return ligne.payment_method == PaymentMethod.LOCAL_GIFT
    return ligne.part_en_jetons != 0 and ligne.part_en_jetons == ligne.total_ttc


def ligne_payee_en_points(ligne):
    """
    Dit si une ligne vendue a été payée en points ou en temps : une telle ligne ne
    reçoit jamais d'avoir.
    / Tells whether a sold line was paid in points or time: it never gets a credit note.

    LOCALISATION : BaseBillet/services_vente.py

    Deux façons de le savoir :
    - sa vente n'est pas en euros (`unite` ≠ "EUR") : vente en points de la caisse,
      recharge offerte en points ou en temps de l'API v2 (moyen FREE, pas NM) ;
    - son moyen historique est « points ou temps » (NM), avec ou sans vente : c'est le
      seul indice d'une ligne écrite sans vente.
    / Its sale is not in euros, or its historical method is NM (with or without sale).

    Lue par `ajouter_l_article_d_avoir` (ce module, le refus commun à tous les avoirs)
    et le formulaire d'annulation d'adhésion (BaseBillet/views.py, MembershipMVT).
    / Read by the shared credit note function and the membership cancellation form.
    """
    vente_de_la_ligne_en_points = (
        ligne.vente_id is not None and ligne.vente.unite != "EUR"
    )
    ligne_au_moyen_points_ou_temps = (
        ligne.payment_method == PaymentMethod.NON_MONETAIRE
    )
    return vente_de_la_ligne_en_points or ligne_au_moyen_points_ou_temps


def ligne_sans_argent_a_rendre(ligne):
    """
    Dit si l'avoir d'une ligne vendue ne rend aucun argent : la ligne a été entièrement
    offerte, ou entièrement payée en jetons cadeau.
    / Tells whether a sold line's credit note gives no money back: fully offered, or
    fully paid in gift tokens.

    LOCALISATION : BaseBillet/services_vente.py

    Une part payée en jetons est une vente ordinaire (D8 bis), mais l'avoir rend la
    dette au lieu, pas de l'argent ni les jetons (règlement « jetons » négatif, aucun
    recrédit de la carte). Une ligne mixte a de l'argent à rendre : net − part en
    jetons.
    / A token part is an ordinary sale, but its credit note gives back the debt, not
    money nor tokens. A mixed line has money to give back.

    Lue par les écrans qui décident d'afficher le champ « Remboursé par » : l'écran
    « Avoir sur un article » de la fiche « Vente », l'écran d'annulation des actions
    admin
    (Administration/admin_tenant.py), le formulaire d'annulation d'adhésion
    (BaseBillet/views.py), et les messages d'annulation de l'utilisateur
    (BaseBillet/models.py, booking/models.py).
    / Read by the screens that decide whether to show the "Refunded by" field.
    """
    return ligne_entierement_offerte(ligne) or ligne_entierement_payee_en_jetons(ligne)


# Les moyens proposés par le champ « Remboursé par » : de l'argent rendu à la main. Le
# recrédit d'une carte cashless n'en fait pas partie.
# Lus par les écrans de l'admin (Administration/admin_tenant.py : avoir, annulations) et
# par le formulaire d'annulation d'adhésion (BaseBillet/views.py, MembershipMVT).
# / The methods offered by the "Refunded by" field: money given back by hand. Read by
# the admin screens and the membership cancellation form.
MOYENS_DU_CHAMP_REMBOURSE_PAR = [
    PaymentMethod.CASH,
    PaymentMethod.CC,
    PaymentMethod.CHEQUE,
    PaymentMethod.TRANSFER,
]


def choix_du_champ_rembourse_par():
    """
    Les choix du champ « Remboursé par » : une ligne vide, puis les quatre moyens.
    / The "Refunded by" choices: an empty line, then the four methods.
    """
    choix = [("", "---------")]
    for moyen in MOYENS_DU_CHAMP_REMBOURSE_PAR:
        choix.append((moyen.value, moyen.label))
    return choix


# Les règlements qui ne sont pas de l'argent rendu à la main : l'offert (la trace
# d'un cadeau) et les jetons cadeau (l'avoir rend la dette, pas de l'argent). Ils ne
# comptent pas pour choisir le moyen « Remboursé par » proposé d'avance.
# / Payments that are not money given back by hand: offered and gift tokens.
MOYENS_IGNORES_POUR_LE_REMBOURSE_PAR = [PaymentMethod.FREE, PaymentMethod.LOCAL_GIFT]


def moyen_d_argent_unique_de_la_vente(vente):
    """
    Le seul moyen d'argent de la vente, lu dans ses règlements NETS (la vente et ses
    ventes CORRECTION, `reglements_nets_de_la_vente`), ou None.
    / The sale's single money method, read from its NET payments, or None.

    LOCALISATION : BaseBillet/services_vente.py

    On garde les moyens dont le net n'est pas nul, sans l'offert ni les jetons cadeau
    (`MOYENS_IGNORES_POUR_LE_REMBOURSE_PAR`). Le cashless compte comme un moyen : une
    vente payée 5 € en monnaie locale + 5,50 € en espèces a DEUX moyens, et rend None.
    Une vente payée en espèces puis corrigée en CB a un seul moyen : la CB.
    Le moyen rendu peut être hors de la liste du champ « Remboursé par » (ex. la
    monnaie locale) : c'est à l'appelant de vérifier qu'il y est
    (`MOYENS_DU_CHAMP_REMBOURSE_PAR`).
    / Non-zero nets, offered and gift tokens left out; cashless counts. The caller
    checks the method is in the field's list.

    LU PAR : `moyen_d_origine_de_la_ligne` (ce module) et l'« Avoir total »
    (Administration/admin_tenant.py, `_moyen_pre_rempli_de_l_avoir_total`).
    / Read by the line's original method and the full credit note pre-fill.

    :param vente: la `Vente`
    :return: le code du moyen (texte), ou None (aucun moyen, ou plusieurs)
    """
    # Import local, obligatoire : un import en tête de module ferait un cycle.
    # services_vente → laboutik.affichage_des_ventes → comptabilite.rapport et
    # laboutik.plan_comptable → services_vente (ces deux modules importent
    # services_vente en tête).
    # / Local import, required: a top-level import would make an import cycle
    # (services_vente → affichage_des_ventes → rapport / plan_comptable → services_vente).
    from laboutik.affichage_des_ventes import reglements_nets_de_la_vente

    moyens_d_argent_nets = []
    for reglement_net in reglements_nets_de_la_vente(vente, {}):
        moyen_du_reglement = reglement_net["moyen"]
        if moyen_du_reglement in MOYENS_IGNORES_POUR_LE_REMBOURSE_PAR:
            continue
        if reglement_net["montant"] == 0:
            continue
        if moyen_du_reglement not in moyens_d_argent_nets:
            moyens_d_argent_nets.append(moyen_du_reglement)
    if len(moyens_d_argent_nets) != 1:
        return None
    return moyens_d_argent_nets[0]


def moyen_d_origine_de_la_ligne(ligne):
    """
    Le moyen d'origine d'une ligne vendue, pour pré-remplir « Remboursé par » : le
    seul moyen d'argent de sa vente (`moyen_d_argent_unique_de_la_vente`), ou None.
    Une ligne écrite sans vente (avant le chantier) n'a pas de règlements : on lit
    alors son moyen historique (`payment_method`).
    / A sold line's original method: its sale's single money method, or the line's
    historical method when it has no sale.

    LOCALISATION : BaseBillet/services_vente.py

    LU PAR : Administration/admin_tenant.py (`VenteAdmin.avoir_sur_un_article`,
    `preparer_le_champ_rembourse_par`) et le formulaire d'annulation d'adhésion
    (BaseBillet/views.py, `MembershipMVT._contexte_du_formulaire_d_annulation`).
    / Read by the line credit note, the admin cancel screen and the membership form.

    :param ligne: la `LigneArticle` vendue
    :return: le code du moyen (texte), ou None
    """
    if ligne.vente_id is None:
        return ligne.payment_method
    return moyen_d_argent_unique_de_la_vente(ligne.vente)


def article_vendu_au_poids_ou_a_la_tireuse(ligne):
    """
    Dit si une ligne vendue est une pesée de la caisse ou un tirage de la tireuse (D15) :
    sa quantité est un poids ou un volume, pas un nombre d'articles. Son avoir porte
    toujours sur tout ce qui reste (Q-H5) : une partie d'une pesée n'existe pas.
    / Tells whether a sold line is a register weighing or a tap pour: its credit note
    always covers everything left (Q-H5).

    LOCALISATION : BaseBillet/services_vente.py

    Deux indices : le poids ou le volume saisi (`weight_quantity`, posé par la caisse
    et par la tireuse), ou l'origine « tireuse » de la ligne.
    / Two clues: the entered weight / volume, or the "tap" origin of the line.

    LU PAR : `ecrire_la_vente_d_avoir_d_une_ligne` (ce module, le refus) et l'écran
    « Avoir sur un article » (Administration/admin_tenant.py, quantité figée).
    """
    ligne_avec_un_poids_ou_un_volume = bool(ligne.weight_quantity)
    ligne_de_la_tireuse = ligne.sale_origin == SaleOrigin.TIREUSE
    return ligne_avec_un_poids_ou_un_volume or ligne_de_la_tireuse


# Les refus de l'avoir d'une ligne qui viennent de l'article ou de sa vente. Textes du
# service (français), affichés tels quels par l'écran de l'admin.
# / Line credit note refusals coming from the item or its sale.
MESSAGE_AVOIR_LIGNE_VENTE_AVEC_UN_ECART = (
    "Cette vente a un écart d'encaissement : aucun avoir n'est possible sur ses "
    "articles."
)
MESSAGE_AVOIR_LIGNE_RECHARGE = (
    "Cet article est une recharge de carte (hors chiffre d'affaires) : un avoir ne "
    "retire pas l'argent de la carte, il est impossible."
)
MESSAGE_AVOIR_LIGNE_PARTIE_D_UNE_PESEE = (
    "Cet article est vendu au poids ou à la tireuse : il faut rembourser l'article "
    "entier (pas de remboursement d'une partie de la quantité)."
)


def quantite_restante_de_la_ligne_sous_verrou(ligne):
    """
    Verrouille une ligne vendue et rend la quantité qui reste à rendre : la quantité
    vendue, moins celle de ses avoirs et de ses remboursements Stripe (les lignes qui la
    citent dans `credit_note_for`, de quantité négative).
    / Locks a sold line and returns the quantity left to give back: the sold quantity
    minus its credit notes and Stripe refunds.

    LOCALISATION : BaseBillet/services_vente.py

    À appeler DANS une transaction, AVANT toute écriture et tout appel à Stripe. Le
    verrou (`select_for_update`) tient jusqu'à la fin de la transaction : une seconde
    demande pour la même ligne (double clic, nouvel essai) attend que la première
    finisse, puis relit la quantité déjà rendue. Sans lui, deux demandes simultanées
    lisent la même quantité restante et rendent deux fois.
    / Call INSIDE a transaction, BEFORE any write or Stripe call. The lock holds until the
    transaction ends: a second request for the same line waits, then reads again.

    APPELÉE PAR : `ecrire_la_vente_d_avoir_d_une_ligne` (ce module) et
    PaiementStripe/utils.py `partial_refund_payment`.

    :param ligne: la `LigneArticle` vendue (l'objet peut être périmé : on relit en base)
    :return: la quantité restante (Decimal), 0 si tout est déjà rendu
    """
    ligne_verrouillee = LigneArticle.objects.select_for_update().get(pk=ligne.pk)
    quantite_restante = ligne_verrouillee.qty
    for ligne_qui_rend_une_partie in ligne_verrouillee.credit_notes.all():
        # Un avoir ou un remboursement a une quantité négative : on l'ajoute.
        # / A credit note or a refund has a negative quantity: it is added.
        quantite_restante += ligne_qui_rend_une_partie.qty
    return quantite_restante


def ecrire_la_vente_d_avoir_d_une_ligne(ligne, quantite, moyen_rembourse, origine):
    """
    Écrit l'avoir de `quantite` unités d'une ligne vendue : une vente AVOIR complète,
    encaissée, puis la ligne d'avoir passe CREDIT_NOTE. Tout ou rien.
    / Writes the credit note of `quantite` units of a sold line: a full, settled AVOIR
    sale, then the credit note line turns CREDIT_NOTE. All or nothing.

    LOCALISATION : BaseBillet/services_vente.py

    APPELÉE PAR :
    - Administration/admin_tenant.py `VenteAdmin.avoir_sur_un_article` (action de la
      fiche « Vente ») ;
    - BaseBillet/models.py `Reservation.cancel_and_refund_resa` et
      `cancel_and_refund_ticket`, quand l'ADMIN annule des lignes hors Stripe ;
    - BaseBillet/views.py, l'annulation d'une adhésion par l'admin.
    / Called by the "Credit note" buttons and by the admin cancellations.

    FLUX (dans UNE transaction ; un point de sauvegarde si l'appelant en a une) :
    1. refus si la vente d'origine existe et n'est pas réglée, si elle porte un écart
       d'encaissement, ou si la ligne est une recharge (hors chiffre d'affaires) ;
    1b. la ligne est verrouillée et la quantité déjà rendue relue
       (`quantite_restante_de_la_ligne_sous_verrou`) : refus si `quantite` dépasse ce
       qui reste. Deux demandes pour la même ligne (double clic) n'écrivent jamais deux
       avoirs. Une PARTIE de ce qui reste doit être un nombre entier d'articles, et
       jamais une partie d'une pesée ou d'un tirage (Q-H5). Tout ce qui reste est
       toujours accepté, même une quantité non entière (pesée, « part » d'historique) ;
    2. vente AVOIR, origine `origine`, liée à la vente de la ligne (vide pour une ligne
       d'avant le chantier), client = celui de la vente liée ;
    3. l'article d'avoir : `ajouter_l_article_d_avoir` ;
    4. les règlements du net rendu, s'il n'est pas nul :
       - la part en jetons : un règlement « jetons » négatif, avec la monnaie et la
         carte des règlements LG de la vente d'origine (sans carte s'il y en a eu
         plusieurs) ; aucun recrédit de la carte (la dette revient, les jetons ne
         reviennent pas) ;
       - le reste, payé par Stripe : au moyen Stripe d'origine, relié au paiement, sans
         référence externe (aucun appel à Stripe : l'admin rembourse depuis Stripe) ;
       - le reste, sinon : au moyen `moyen_rembourse` (« Remboursé par »), obligatoire
         s'il y a de l'argent à rendre ;
    5. un règlement FREE négatif pour la part offerte, sauf la partie déjà tracée par la
       règle « offert » d'`ajouter_article` (jamais deux fois) ;
    6. `encaisser_vente` ;
    7. PUIS la transition CREDIT_NOTE par `save()` : elle déclenche l'envoi à l'ancien
       LaBoutik (BaseBillet/signals.py).
    / Refuse an unsettled original sale; AVOIR sale; mirrored item; one payment (LG for a
    token line, the original Stripe method, or the chosen one); one FREE payment for the
    offered part; settle; THEN CREDIT_NOTE.

    Refuse (ValueError, rien n'est écrit) : vente d'origine pas réglée ; vente qui porte
    un écart d'encaissement (Q-H13) ;
    ligne de recharge ; quantité plus grande que ce qui reste à rendre ; partie de ce
    qui reste non entière, ou partie d'une pesée ou d'un tirage ; argent hors Stripe à
    rendre sans moyen ; toute règle du service (quantité, avoir partiel d'un article en
    partie offert ou en partie payé en jetons, ligne payée en points…).
    / Refuses (ValueError, nothing written): unsettled original sale, sale with a
    collection gap, top-up line, more than what is left, a non-whole part or a part of
    a weighing / pour, money to give back without a method, any service rule.

    :param ligne: la `LigneArticle` vendue (VALID ou PAID)
    :param quantite: la quantité rendue (Decimal), positive, au plus celle de la ligne
    :param moyen_rembourse: `PaymentMethod` de l'argent rendu (espèces, CB, chèque,
        virement), ou None quand il n'y a pas d'argent hors Stripe à rendre (ligne
        offerte, payée en jetons)
    :param origine: `SaleOrigin` de la vente AVOIR (ADMIN pour l'admin)
    :return: la `LigneArticle` d'avoir, au statut CREDIT_NOTE
    """
    vente_d_origine = ligne.vente
    vente_d_origine_pas_reglee = (
        vente_d_origine is not None and vente_d_origine.statut != Vente.Statut.REGLEE
    )
    if vente_d_origine_pas_reglee:
        raise ValueError(
            "La vente d'origine n'est pas réglée : l'avoir est impossible."
        )

    # Une vente qui porte un écart d'encaissement ne reçoit aucun avoir sur ses
    # articles (Q-H13) : l'avoir ne saurait pas quoi faire de l'écart.
    # / A sale with a collection gap gets no credit note on its items (Q-H13).
    if vente_d_origine is not None and vente_porte_un_ecart_d_encaissement(vente_d_origine):
        raise ValueError(MESSAGE_AVOIR_LIGNE_VENTE_AVEC_UN_ECART)

    # Une recharge (hors chiffre d'affaires) : l'avoir ne reprendrait pas l'argent mis
    # sur la carte. Même refus que l'« Avoir total » (`vente_contient_une_recharge`).
    # Une recharge payée en points ou en temps garde le refus commun « points »
    # (`ajouter_l_article_d_avoir`), plus précis : il est levé plus loin.
    # / A top-up (off revenue): the credit note would not take the money back. A
    # points top-up keeps the shared, more precise "points" refusal raised later.
    if ligne.hors_chiffre_affaires and not ligne_payee_en_points(ligne):
        raise ValueError(MESSAGE_AVOIR_LIGNE_RECHARGE)

    with transaction.atomic():
        # 1b. Sous verrou, la quantité qui reste à rendre. / 1b. Under lock, what is left.
        quantite_restante = quantite_restante_de_la_ligne_sous_verrou(ligne)
        if quantite > quantite_restante:
            raise ValueError(
                f"La quantité rendue ({quantite}) dépasse ce qui reste à rendre sur la "
                f"ligne {ligne.uuid} ({quantite_restante}) : un avoir ou un "
                f"remboursement a déjà été fait."
            )

        # Une PARTIE de ce qui reste : un nombre entier d'articles à la pièce, jamais
        # une partie d'une pesée ou d'un tirage (Q-H5). Tout ce qui reste passe
        # toujours, même non entier (une pesée, une « part » d'historique).
        # / A PART of what is left: a whole number of pieces, never a part of a
        # weighing or a pour. Everything left always passes, even non-whole.
        avoir_d_une_partie_du_reste = quantite != quantite_restante
        if avoir_d_une_partie_du_reste:
            if article_vendu_au_poids_ou_a_la_tireuse(ligne):
                raise ValueError(MESSAGE_AVOIR_LIGNE_PARTIE_D_UNE_PESEE)
            quantite_en_decimal = Decimal(quantite)
            quantite_entiere = quantite_en_decimal == quantite_en_decimal.to_integral_value()
            if not quantite_entiere:
                raise ValueError(
                    f"La quantité rendue ({quantite}) doit être un nombre entier "
                    f"d'articles."
                )

        # 2. La vente AVOIR. / 2. The AVOIR sale.
        if vente_d_origine is not None:
            client_de_la_vente_liee = vente_d_origine.client
        else:
            client_de_la_vente_liee = None
        vente_d_avoir = ouvrir_vente(
            origine=origine,
            nature=Vente.Nature.AVOIR,
            client=client_de_la_vente_liee,
            vente_liee=vente_d_origine,
        )

        # 3. L'article d'avoir. / 3. The credit note item.
        article_d_avoir = ajouter_l_article_d_avoir(vente_d_avoir, ligne, quantite)

        # 4 et 5. Les règlements de l'avoir : la règle commune aux avoirs d'une ligne et
        # d'une vente entière.
        # / 4 and 5. The credit note payments: the rule shared with whole-sale ones.
        ajouter_les_reglements_d_un_avoir(
            vente_d_avoir, [(ligne, article_d_avoir)], moyen_rembourse
        )

        # 6. L'encaissement. / 6. Settlement.
        encaisser_vente(vente_d_avoir)

        # 7. PUIS la transition : elle déclenche la machine à états.
        # / 7. THEN the transition: it triggers the state machine.
        article_d_avoir.status = LigneArticle.CREDIT_NOTE
        article_d_avoir.save()

    return article_d_avoir


def monnaie_et_carte_des_jetons_de_la_vente(vente_d_origine):
    """
    La monnaie et la carte des jetons cadeau d'une vente, lues dans ses règlements
    « jetons » (LG). L'avoir d'une part en jetons les recopie sur son règlement LG.
    / The currency and card of a sale's gift tokens, read from its LG payments.

    LOCALISATION : BaseBillet/services_vente.py
    LUE PAR : `ajouter_les_reglements_d_un_avoir` (ce module, l'écriture) et
    Administration/admin_tenant.py `_sommes_rendues_par_l_avoir_total` (l'écran
    « Avoir total », qui annonce donc le même refus que l'écriture).
    / Read by the credit note payments and by the "Full credit note" screen.

    - une seule monnaie et une seule carte : cette monnaie et cette carte ;
    - une seule monnaie, plusieurs cartes (le client a payé avec deux cartes) : cette
      monnaie, et AUCUNE carte. Le compte comptable (419100) ne dépend que de la
      monnaie ;
    - plusieurs monnaies : refus (ValueError). On ne choisit pas à la place du lieu à
      quelle monnaie la dette revient ;
    - aucun règlement LG : refus (ValueError).
    / One currency and one card: both. One currency, several cards: the currency, no
    card. Several currencies or none: refused.

    :param vente_d_origine: la `Vente` vendue
    :return: (uuid de la monnaie ou None, `CarteCashless` ou None)
    """
    monnaies_des_jetons = []
    cartes_des_jetons = []
    reglements_en_jetons = Reglement.objects.filter(
        vente=vente_d_origine, moyen=PaymentMethod.LOCAL_GIFT
    ).select_related("carte")
    for reglement_en_jetons in reglements_en_jetons:
        if reglement_en_jetons.asset not in monnaies_des_jetons:
            monnaies_des_jetons.append(reglement_en_jetons.asset)
        if reglement_en_jetons.carte not in cartes_des_jetons:
            cartes_des_jetons.append(reglement_en_jetons.carte)

    if len(monnaies_des_jetons) == 0:
        raise ValueError(
            "La vente d'origine a une part payée en jetons, mais aucun règlement en "
            "jetons : l'avoir est impossible."
        )
    if len(monnaies_des_jetons) > 1:
        raise ValueError(
            "La vente d'origine a été payée avec plusieurs monnaies de jetons : "
            "l'avoir automatique est impossible."
        )

    monnaie_des_jetons = monnaies_des_jetons[0]
    if len(cartes_des_jetons) == 1:
        carte_des_jetons = cartes_des_jetons[0]
    else:
        carte_des_jetons = None
    return monnaie_des_jetons, carte_des_jetons


def ajouter_les_reglements_d_un_avoir(
    vente_d_avoir, lignes_et_articles_d_avoir, moyen_rembourse
):
    """
    Écrit les règlements d'une vente AVOIR, d'après ses articles d'avoir : la règle
    commune à l'avoir d'une ligne et à l'avoir d'une vente entière.
    / Writes the payments of an AVOIR sale from its items: the rule shared by the
    credit note of a line and of a whole sale.

    LOCALISATION : BaseBillet/services_vente.py

    APPELÉE PAR : `ecrire_la_vente_d_avoir_d_une_ligne` et
    `ecrire_la_vente_d_avoir_d_une_vente` (ce module), dans leur transaction.

    LA RÈGLE (le net rendu de chaque article, quand il n'est pas nul) :
    - la part en jetons rendue (`part_en_jetons` des articles d'avoir) : UN règlement
      « jetons » (LG) négatif par vente d'origine, avec la monnaie et la carte de ses
      règlements LG (`monnaie_et_carte_des_jetons_de_la_vente` : sans carte si le
      client a payé avec plusieurs cartes). Aucun argent n'est rendu pour elle et la
      carte n'est pas recréditée : la dette du lieu revient, les jetons ne reviennent
      pas ;
    - une ligne d'avant le chantier (sans vente) au moyen LG : tout son net en
      « jetons », avec la monnaie et la carte de la ligne ;
    - le reste (net − part en jetons) est de l'argent :
      - ligne payée par Stripe : UN règlement par paiement Stripe, au moyen Stripe
        d'origine, relié au paiement, sans référence externe (aucun appel à Stripe :
        l'admin rembourse depuis le tableau de bord Stripe) ;
      - tout autre argent : UN SEUL règlement pour tout, au moyen « Remboursé par »
        (`moyen_rembourse`), obligatoire s'il y a de l'argent à rendre ;
    - puis la part offerte annulée : UN règlement FREE négatif, sauf la partie déjà
      tracée par la règle « offert » d'`ajouter_article` (jamais deux fois).
    / Token part: one LG payment per original sale (currency and card of its LG
    payments); the rest is money: one payment per Stripe payment (no Stripe call), ONE
    payment with the "Refunded by" method for any other money; then the offered part
    as one FREE payment, never twice.

    :param vente_d_avoir: la `Vente` AVOIR EN_ATTENTE
    :param lignes_et_articles_d_avoir: liste de (ligne d'origine, article d'avoir)
    :param moyen_rembourse: `PaymentMethod` de l'argent rendu, ou None
    :raises ValueError: de l'argent hors Stripe est à rendre sans moyen ; les jetons
        de la vente d'origine n'ont pas UNE monnaie (voir
        `monnaie_et_carte_des_jetons_de_la_vente`)
    """
    # Les nets à rendre, par paiement Stripe (dans l'ordre des articles), et ce qui se
    # rend par le moyen choisi.
    # / Nets to give back per Stripe payment, and what the chosen method gives back.
    nets_par_paiement_stripe = {}
    net_rendu_par_le_moyen_choisi = 0
    jetons_par_vente_d_origine = {}
    for ligne_d_origine, article_d_avoir in lignes_et_articles_d_avoir:
        net_rendu = article_d_avoir.total_ttc
        if net_rendu == 0:
            continue

        # Une ligne d'avant le chantier (sans vente) payée en jetons : elle n'a ni part
        # en jetons ni règlements ; sa monnaie et sa carte sont sur la ligne.
        # / A historical line (no sale) paid in tokens: currency and card on the line.
        ligne_historique_payee_en_jetons = (
            ligne_d_origine.vente_id is None
            and ligne_entierement_payee_en_jetons(ligne_d_origine)
        )
        if ligne_historique_payee_en_jetons:
            ajouter_reglement(
                vente_d_avoir,
                moyen=PaymentMethod.LOCAL_GIFT,
                montant=net_rendu,
                asset=ligne_d_origine.asset,
                carte=ligne_d_origine.carte,
            )
            continue

        # La part en jetons rendue, additionnée par vente d'origine : elle devient un
        # règlement « jetons » après la boucle.
        # / The token part given back, summed per original sale (one LG payment later).
        jetons_rendus = article_d_avoir.part_en_jetons
        if jetons_rendus != 0:
            cle_de_la_vente_d_origine = ligne_d_origine.vente_id
            if cle_de_la_vente_d_origine not in jetons_par_vente_d_origine:
                jetons_par_vente_d_origine[cle_de_la_vente_d_origine] = {
                    "vente": ligne_d_origine.vente,
                    "jetons": 0,
                }
            jetons_par_vente_d_origine[cle_de_la_vente_d_origine]["jetons"] += (
                jetons_rendus
            )

        # Le reste est de l'argent : Stripe, ou le moyen choisi.
        # / The rest is money: Stripe, or the chosen method.
        argent_rendu = net_rendu - jetons_rendus
        if argent_rendu == 0:
            continue
        ligne_payee_par_stripe = ligne_d_origine.paiement_stripe_id is not None
        if ligne_payee_par_stripe:
            cle_du_paiement = ligne_d_origine.paiement_stripe_id
            if cle_du_paiement not in nets_par_paiement_stripe:
                # Le moyen Stripe d'origine ; repli sur le moyen historique de la
                # ligne pour un paiement sans moyen (antérieur au chantier, fiche H).
                # / The original Stripe method; falls back on the line's method.
                paiement_d_origine = ligne_d_origine.paiement_stripe
                moyen_stripe = paiement_d_origine.moyen or ligne_d_origine.payment_method
                nets_par_paiement_stripe[cle_du_paiement] = {
                    "paiement": paiement_d_origine,
                    "moyen": moyen_stripe,
                    "net": 0,
                }
            nets_par_paiement_stripe[cle_du_paiement]["net"] += argent_rendu
            continue
        net_rendu_par_le_moyen_choisi += argent_rendu

    # Les jetons rendus : UN règlement « jetons » négatif par vente d'origine, avec la
    # monnaie et la carte de ses règlements LG, lues une seule fois par vente.
    # / Tokens given back: ONE negative LG payment per original sale, its currency and
    # card read once per sale.
    for jetons_d_une_vente in jetons_par_vente_d_origine.values():
        monnaie_des_jetons, carte_des_jetons = monnaie_et_carte_des_jetons_de_la_vente(
            jetons_d_une_vente["vente"]
        )
        ajouter_reglement(
            vente_d_avoir,
            moyen=PaymentMethod.LOCAL_GIFT,
            montant=jetons_d_une_vente["jetons"],
            asset=monnaie_des_jetons,
            carte=carte_des_jetons,
        )

    for net_d_un_paiement_stripe in nets_par_paiement_stripe.values():
        if net_d_un_paiement_stripe["net"] == 0:
            continue
        ajouter_reglement(
            vente_d_avoir,
            moyen=net_d_un_paiement_stripe["moyen"],
            montant=net_d_un_paiement_stripe["net"],
            paiement_stripe=net_d_un_paiement_stripe["paiement"],
        )

    if net_rendu_par_le_moyen_choisi != 0:
        if not moyen_rembourse:
            raise ValueError(
                "De l'argent est à rendre : le moyen « Remboursé par » est "
                "obligatoire."
            )
        ajouter_reglement(
            vente_d_avoir,
            moyen=moyen_rembourse,
            montant=net_rendu_par_le_moyen_choisi,
        )

    # La part offerte annulée, tracée par un règlement FREE. La règle « offert » du
    # service a pu l'écrire déjà (moyen historique FREE) : on n'écrit que ce qui manque.
    # / The cancelled offered part, as a FREE payment, never twice.
    part_offerte_des_articles = 0
    for _ligne_d_origine, article_d_avoir in lignes_et_articles_d_avoir:
        part_offerte_des_articles += article_d_avoir.part_offerte
    part_offerte_deja_tracee = 0
    reglements_offerts_deja_ecrits = Reglement.objects.filter(
        vente=vente_d_avoir, moyen=PaymentMethod.FREE
    )
    for reglement_offert in reglements_offerts_deja_ecrits:
        part_offerte_deja_tracee += reglement_offert.montant
    part_offerte_a_tracer = part_offerte_des_articles - part_offerte_deja_tracee
    if part_offerte_a_tracer != 0:
        ajouter_reglement(
            vente_d_avoir,
            moyen=PaymentMethod.FREE,
            montant=part_offerte_a_tracer,
        )


# Les refus de l'avoir total qui ne viennent pas de l'état de la vente, mais de son
# contenu. Textes du service (français) ; l'écran de l'admin a les siens, traduits.
# / Full credit note refusals coming from the sale's content.
MESSAGE_AVOIR_TOTAL_VENTE_PAS_EN_EUROS = (
    "Cette vente n'est pas en euros (points ou temps) : l'avoir total n'est pas "
    "possible."
)
MESSAGE_AVOIR_TOTAL_VENTE_AVEC_UN_ECART = (
    "Cette vente a un écart d'encaissement : aucun avoir n'est possible."
)
MESSAGE_AVOIR_TOTAL_VENTE_AVEC_UNE_RECHARGE = (
    "Cette vente contient une recharge de carte : l'avoir total n'est pas possible."
)


def vente_porte_un_ecart_d_encaissement(vente):
    """
    Dit si la vente porte un article « Écart d'encaissement » (reçu en plus ou en
    moins) : Stripe, la tireuse ou le paiement QR / NFC a encaissé un autre montant que
    les articles. Même critère que le
    filtre « À vérifier » de l'admin (le nom du produit système).
    / Tells whether the sale carries a "collection gap" item (same criterion as the
    admin "To check" filter).

    LOCALISATION : BaseBillet/services_vente.py
    LU PAR : `ecrire_la_vente_d_avoir_d_une_vente`, `ecrire_la_vente_d_avoir_d_une_ligne`
    (ce module) et les écrans « Avoir total » et « Avoir sur un article »
    (Administration/admin_tenant.py).
    """
    return LigneArticle.objects.filter(
        vente=vente,
        pricesold__productsold__product__name__in=[
            NOM_ECART_RECU_EN_PLUS,
            NOM_ECART_RECU_EN_MOINS,
        ],
    ).exists()


def vente_contient_une_recharge(vente):
    """
    Dit si la vente contient un article hors chiffre d'affaires qui n'est pas un écart
    d'encaissement : une recharge de carte (euros, cadeau, temps), un virement du pot
    central, de la fidélité. Rendre une recharge par un avoir ne retire pas l'argent de
    la carte : l'avoir total la refuse.
    / Tells whether the sale contains an off-revenue item that is not a gap: a card
    top-up (the credit note would not take the money back from the card).

    LOCALISATION : BaseBillet/services_vente.py
    LU PAR : `ecrire_la_vente_d_avoir_d_une_vente` (ce module) et l'écran « Avoir
    total » (Administration/admin_tenant.py).
    """
    return (
        LigneArticle.objects.filter(vente=vente, hors_chiffre_affaires=True)
        .exclude(
            pricesold__productsold__product__name__in=[
                NOM_ECART_RECU_EN_PLUS,
                NOM_ECART_RECU_EN_MOINS,
            ]
        )
        .exists()
    )


def ecrire_la_vente_d_avoir_d_une_vente(vente, moyen_rembourse, origine):
    """
    Écrit l'avoir de TOUT ce qui reste à rendre d'une vente : UNE vente AVOIR, un
    article d'avoir par ligne qui a encore une quantité à rendre, ses règlements,
    encaissée, puis les articles passent CREDIT_NOTE. Tout ou rien.
    / Writes the credit note of EVERYTHING left to give back on a sale: ONE AVOIR sale,
    one item per line with a quantity left, its payments, settled, then CREDIT_NOTE.

    LOCALISATION : BaseBillet/services_vente.py

    APPELÉE PAR : Administration/admin_tenant.py `VenteAdmin.avoir_total` (action
    « Avoir total » de la fiche « Vente »).

    FLUX (dans UNE transaction ; un point de sauvegarde si l'appelant en a une) :
    1. refus si la vente n'est pas de nature VENTE, ou pas réglée, ou pas en euros
       (points ou temps), ou si elle porte un article d'écart d'encaissement
       (`vente_porte_un_ecart_d_encaissement` : aucun avoir n'est possible, Q-H13), ou
       une recharge de carte (`vente_contient_une_recharge` : ses autres articles se
       remboursent un par un) ;
    2. chaque ligne vendue de la vente (quantité positive) est verrouillée et sa
       quantité déjà rendue relue (`quantite_restante_de_la_ligne_sous_verrou`). Rien
       ne reste sur aucune ligne : refus (« déjà remboursée en totalité »). Deux
       demandes pour la même vente (double clic) n'écrivent jamais deux avoirs ;
    3. UNE vente AVOIR, origine `origine`, liée à la vente, client = celui de la vente ;
    4. un article d'avoir par ligne, pour toute sa quantité restante
       (`ajouter_l_article_d_avoir`) ;
    5. les règlements (`ajouter_les_reglements_d_un_avoir`) : jetons, Stripe (aucun
       appel à Stripe), UN seul règlement pour tout autre argent, puis la part offerte ;
    6. `encaisser_vente` (les deux égalités vérifiées) ;
    7. PUIS chaque article passe CREDIT_NOTE par `save()`.
    Une vente couverte par une clôture J n'est PAS refusée : l'avoir est une nouvelle
    opération, comptée dans le service en cours.
    / Refuses a non-VENTE or unsettled sale, and a sale with nothing left; one AVOIR
    sale, one item per line left, shared payment rule, settle, THEN CREDIT_NOTE. A
    sale covered by a J is not refused.

    :param vente: la `Vente` d'origine (nature VENTE, réglée)
    :param moyen_rembourse: `PaymentMethod` de l'argent rendu hors Stripe, ou None
    :param origine: `SaleOrigin` de la vente AVOIR (ADMIN pour l'admin)
    :return: la vente AVOIR réglée
    :raises ValueError: refus, rien n'est écrit
    """
    if vente.nature != Vente.Nature.VENTE:
        raise ValueError(
            "Seule une vente de nature « Vente » reçoit un avoir total."
        )
    if vente.statut != Vente.Statut.REGLEE:
        raise ValueError(
            "La vente n'est pas réglée : l'avoir est impossible."
        )
    # Une vente tenue en points ou en temps (`unite` = l'uuid de la monnaie) ne reçoit
    # jamais d'avoir total : ce n'est pas de l'argent.
    # / A sale held in points or time never gets a full credit note.
    if vente.unite != "EUR":
        raise ValueError(MESSAGE_AVOIR_TOTAL_VENTE_PAS_EN_EUROS)
    if vente_porte_un_ecart_d_encaissement(vente):
        raise ValueError(MESSAGE_AVOIR_TOTAL_VENTE_AVEC_UN_ECART)
    if vente_contient_une_recharge(vente):
        raise ValueError(MESSAGE_AVOIR_TOTAL_VENTE_AVEC_UNE_RECHARGE)

    with transaction.atomic():
        # 2. Sous verrou, ce qui reste à rendre sur chaque ligne vendue.
        # / 2. Under lock, what is left to give back on each sold line.
        lignes_vendues = LigneArticle.objects.filter(
            vente=vente, qty__gt=0
        ).order_by("datetime", "pk")
        lignes_et_quantites_restantes = []
        for ligne_vendue in lignes_vendues:
            quantite_restante = quantite_restante_de_la_ligne_sous_verrou(ligne_vendue)
            if quantite_restante > 0:
                lignes_et_quantites_restantes.append((ligne_vendue, quantite_restante))
        if not lignes_et_quantites_restantes:
            raise ValueError(
                "La vente est déjà remboursée en totalité : rien n'est à rendre."
            )

        # 3. UNE vente AVOIR. / 3. ONE AVOIR sale.
        vente_d_avoir = ouvrir_vente(
            origine=origine,
            nature=Vente.Nature.AVOIR,
            client=vente.client,
            vente_liee=vente,
        )

        # 4. Un article d'avoir par ligne. / 4. One credit note item per line.
        lignes_et_articles_d_avoir = []
        for ligne_vendue, quantite_restante in lignes_et_quantites_restantes:
            article_d_avoir = ajouter_l_article_d_avoir(
                vente_d_avoir, ligne_vendue, quantite_restante
            )
            lignes_et_articles_d_avoir.append((ligne_vendue, article_d_avoir))

        # 5. Les règlements. / 5. The payments.
        ajouter_les_reglements_d_un_avoir(
            vente_d_avoir, lignes_et_articles_d_avoir, moyen_rembourse
        )

        # 6. L'encaissement. / 6. Settlement.
        vente_d_avoir_reglee = encaisser_vente(vente_d_avoir)

        # 7. PUIS les transitions. / 7. THEN the transitions.
        for _ligne_vendue, article_d_avoir in lignes_et_articles_d_avoir:
            article_d_avoir.status = LigneArticle.CREDIT_NOTE
            article_d_avoir.save()

    return vente_d_avoir_reglee


def ajouter_reglement(
    vente,
    moyen,
    montant,
    asset=None,
    carte=None,
    wallet=None,
    fedow_transaction_uuid=None,
    paiement_stripe=None,
    reference_externe="",
    uuid=None,
):
    """
    Ajoute un règlement à la vente. Le montant est COPIÉ de sa source (transaction
    Fedow, paiement Stripe, somme encaissée) : jamais calculé.
    / Adds a payment to the sale. The amount is COPIED from its source, never computed.

    LOCALISATION : BaseBillet/services_vente.py

    Refuse (ValueError) :
    - une vente qui n'est plus EN_ATTENTE (réglée ou annulée, statut relu en base) ;
    - un montant qui n'est pas un entier (`Decimal`, `float`) ou qui vaut 0 : une
      vente gratuite n'a aucun règlement ;
    - un moyen hors de `PaymentMethod`.
    / Refuses a sale no longer pending, a non-int amount, 0, or an unknown method.

    :param vente: la `Vente` EN_ATTENTE (sinon ValueError)
    :param moyen: `PaymentMethod` (CA, CC, LE, LG, FREE, NM, SN…)
    :param montant: centimes entiers, signés, non nuls (int)
    :param asset: uuid de la monnaie (cashless), ou None
    :param carte: `CarteCashless` (cashless), ou None
    :param wallet: `Wallet` (cashless), ou None
    :param fedow_transaction_uuid: uuid de la transaction Fedow, ou None
    :param paiement_stripe: `Paiement_stripe`, ou None
    :param reference_externe: id de remboursement Stripe, numéro de chèque… ou ""
    :param uuid: identifiant imposé du règlement, ou None (un nouveau). Une part d'une
        addition partagée (laboutik/services_addition_partagee.py) y met sa clé
        d'idempotence : un double envoi retrouve le règlement au lieu d'en créer un 2e.
        / Imposed payment id, or None. A shared-bill part uses its idempotency key.
    :return: le `Reglement` créé
    """
    # Une vente encaissée ne se modifie plus (D14), une vente annulée non plus.
    # On lit le statut EN BASE : l'objet reçu peut être ancien.
    # / A settled or cancelled sale takes nothing more. Status read in the database.
    statut_de_la_vente_en_base = (
        Vente.objects.filter(pk=vente.pk).values_list("statut", flat=True).first()
    )
    if statut_de_la_vente_en_base != Vente.Statut.EN_ATTENTE:
        raise ValueError(
            f"La vente {vente.uuid} n'est plus en attente (statut "
            f"{statut_de_la_vente_en_base}) : on ne peut plus lui ajouter de règlement."
        )

    # `type(...) is int` et non `isinstance` : un booléen est aussi un `int` en Python.
    # / `type(...) is int`, not isinstance: a bool is also an int in Python.
    montant_est_un_entier = type(montant) is int
    if not montant_est_un_entier:
        raise ValueError(
            f"Le montant d'un règlement doit être un entier en centimes, "
            f"reçu : {montant!r}"
        )
    if montant == 0:
        raise ValueError(
            "Un règlement de 0 n'existe pas : une vente gratuite n'a aucun règlement."
        )

    # La base ne vérifie pas les choix d'un champ texte : sans ce refus, un moyen
    # inconnu serait écrit tel quel, puis scellé dans l'empreinte de la vente.
    # / The database does not check a text field's choices: refused here.
    if moyen not in PaymentMethod.values:
        raise ValueError(
            f"Moyen de règlement inconnu : {moyen!r}. Attendu : une valeur de "
            f"PaymentMethod ({', '.join(PaymentMethod.values)})."
        )

    champs_du_reglement = {
        "vente": vente,
        "moyen": moyen,
        "montant": montant,
        "asset": asset,
        "carte": carte,
        "wallet": wallet,
        "fedow_transaction_uuid": fedow_transaction_uuid,
        "paiement_stripe": paiement_stripe,
        "reference_externe": reference_externe,
    }
    if uuid is not None:
        champs_du_reglement["uuid"] = uuid
    reglement = Reglement.objects.create(**champs_du_reglement)
    return reglement


def encaisser_vente(vente, datetime_encaissement=None):
    """
    Encaisse la vente : vérifie les deux égalités, pose le numéro, l'heure et les
    totaux, et passe la vente à REGLEE. Tout ou rien.
    / Settles the sale: checks both equalities, sets number, time and totals. All or nothing.

    LOCALISATION : BaseBillet/services_vente.py

    FLUX (dans une transaction ; un point de sauvegarde si l'appelant en a déjà une) :
    1. Verrou du lieu : `pg_advisory_xact_lock`. Deux encaissements du même lieu
       passent l'un après l'autre : deux ventes n'ont jamais le même numéro.
    2. Relecture de la vente sous verrou (`select_for_update`) :
       - déjà REGLEE → rendue telle quelle (webhook Stripe + retour de l'acheteur) ;
       - ANNULEE → refus (ValueError) : pas de retour arrière.
    3. Une vente sans article est refusée (ValueError), sauf VIDAGE_CARTE et
       CORRECTION.
    4. Les deux égalités, relues en base (sinon `EgaliteDeVenteRompue`) :
          Σ règlements                    = Σ totaux catalogue des articles
          Σ règlements hors « offert »    = Σ nets vendus des articles
    5. Numéro = plus grand numéro du lieu + 1 ; heure d'encaissement ; totaux de la
       vente = sommes des articles ; statut REGLEE.
    6. Empreinte chaînée (`laboutik/integrity.py` `calculer_hmac_vente`) :
       `previous_hmac` = empreinte de la vente numéro − 1 ("" pour la première),
       clé du lieu dans `LaboutikConfiguration`. Puis l'enregistrement.

    Le verrou est tenu jusqu'à la fin de la transaction la plus extérieure. L'appelant
    encaisse donc EN DERNIER, après tout appel réseau : sinon toute la caisse du lieu
    attend.
    / The lock is held until the outermost commit: settle LAST, after any network call.

    L'heure d'encaissement est « maintenant », sauf pour la reprise des ventes
    existantes (`BaseBillet/reprise_des_ventes_ecriture.py`) : elle passe la date
    d'origine de la vente. Cette heure fait partie de l'empreinte : elle est posée
    AVANT le calcul de l'empreinte.
    / The settlement time is "now", except for the takeover of existing sales, which
    passes the sale's original date. It is part of the fingerprint: set BEFORE it.

    :param vente: la `Vente` à encaisser
    :param datetime_encaissement: datetime avec fuseau, ou None (défaut) pour
        « maintenant »
    :return: la vente relue en base, REGLEE
    """
    # Le `atomic()` est indispensable même si l'appelant n'a pas de transaction : le
    # verrou du lieu ne dure que jusqu'à la fin de la transaction. Sans lui, deux
    # encaissements simultanés liraient le même plus grand numéro.
    # / atomic() is required: the venue lock only lasts until the end of the transaction.
    with transaction.atomic():
        # 1. Verrou du lieu, relâché à la fin de la transaction.
        # / 1. Venue lock, released at the end of the transaction.
        nom_du_verrou_du_lieu = f"vente-{connection.schema_name}"
        with connection.cursor() as curseur:
            curseur.execute(
                "SELECT pg_advisory_xact_lock(hashtext(%s))",
                [nom_du_verrou_du_lieu],
            )

        # 2. Relecture sous verrou : l'état en base fait foi, pas l'objet reçu.
        # / 2. Read back under lock: the database state rules, not the given object.
        vente_verrouillee = Vente.objects.select_for_update().get(pk=vente.pk)

        vente_deja_reglee = vente_verrouillee.statut == Vente.Statut.REGLEE
        if vente_deja_reglee:
            return vente_verrouillee

        vente_annulee = vente_verrouillee.statut == Vente.Statut.ANNULEE
        if vente_annulee:
            raise ValueError(
                f"La vente {vente_verrouillee.uuid} est annulée : elle ne peut plus "
                f"être encaissée."
            )

        articles_de_la_vente = list(
            LigneArticle.objects.filter(vente=vente_verrouillee)
        )
        reglements_de_la_vente = list(Reglement.objects.filter(vente=vente_verrouillee))

        # 3. Sans article : seulement un vidage de carte ou une correction.
        # / 3. No item: only a card emptying or a correction.
        vente_sans_article = len(articles_de_la_vente) == 0
        nature_sans_article_acceptee = (
            vente_verrouillee.nature in NATURES_SANS_ARTICLE_ACCEPTEES
        )
        if vente_sans_article and not nature_sans_article_acceptee:
            raise ValueError(
                f"Une vente de nature {vente_verrouillee.nature} doit avoir au moins "
                f"un article."
            )

        # Sommes des articles.
        # / Sums of the items.
        somme_des_totaux_catalogue = 0
        somme_des_parts_offertes = 0
        somme_des_nets_vendus = 0
        somme_des_totaux_ht = 0
        somme_des_totaux_tva = 0
        for article in articles_de_la_vente:
            somme_des_totaux_catalogue += article.total_catalogue
            somme_des_parts_offertes += article.part_offerte
            somme_des_nets_vendus += article.total_ttc
            somme_des_totaux_ht += article.total_ht
            somme_des_totaux_tva += article.total_tva

        # Sommes des règlements : tous, puis hors « offert ».
        # / Sums of the payments: all, then without "offered" ones.
        somme_de_tous_les_reglements = 0
        somme_des_reglements_hors_offert = 0
        for reglement in reglements_de_la_vente:
            somme_de_tous_les_reglements += reglement.montant
            reglement_offert = reglement.moyen in MOYENS_OFFERTS
            if not reglement_offert:
                somme_des_reglements_hors_offert += reglement.montant

        # 4. Les deux égalités.
        # / 4. The two equalities.
        if somme_de_tous_les_reglements != somme_des_totaux_catalogue:
            raise EgaliteDeVenteRompue(
                f"Vente {vente_verrouillee.uuid} : la somme des règlements "
                f"({somme_de_tous_les_reglements} centimes) ne vaut pas la somme des "
                f"totaux catalogue des articles ({somme_des_totaux_catalogue} centimes)."
            )
        if somme_des_reglements_hors_offert != somme_des_nets_vendus:
            raise EgaliteDeVenteRompue(
                f"Vente {vente_verrouillee.uuid} : la somme des règlements hors "
                f"offert ({somme_des_reglements_hors_offert} centimes) ne vaut pas la "
                f"somme des nets vendus des articles ({somme_des_nets_vendus} centimes)."
            )

        # 5. Numéro sans trou : le plus grand numéro du lieu + 1. Le verrou garantit
        # qu'aucun autre encaissement ne lit le même plus grand numéro en même temps.
        # / 5. Gapless number: highest number of the venue + 1, safe under the lock.
        plus_grand_numero_du_lieu = Vente.objects.aggregate(
            plus_grand_numero=Max("numero")
        )["plus_grand_numero"]
        if plus_grand_numero_du_lieu is None:
            numero_de_la_vente = 1
        else:
            numero_de_la_vente = plus_grand_numero_du_lieu + 1

        vente_verrouillee.numero = numero_de_la_vente
        if datetime_encaissement is None:
            datetime_encaissement = timezone.now()
        vente_verrouillee.datetime_encaissement = datetime_encaissement
        vente_verrouillee.total_catalogue = somme_des_totaux_catalogue
        vente_verrouillee.total_offert = somme_des_parts_offertes
        vente_verrouillee.total_ttc = somme_des_nets_vendus
        vente_verrouillee.total_ht = somme_des_totaux_ht
        vente_verrouillee.total_tva = somme_des_totaux_tva

        vente_verrouillee.statut = Vente.Statut.REGLEE

        # 6. Empreinte chaînée, toujours sous le verrou : la vente numéro − 1 est la
        # dernière réglée du lieu. Le statut REGLEE est posé AVANT le calcul : il fait
        # partie du message, et `verifier_chaine_ventes` le relit REGLEE en base.
        # / 6. Chained fingerprint, under the lock. REGLEE is set BEFORE the computation:
        # the status is part of the message and is read back as REGLEE by the check.
        if numero_de_la_vente == 1:
            empreinte_de_la_vente_precedente = ""
        else:
            empreinte_de_la_vente_precedente = Vente.objects.get(
                numero=numero_de_la_vente - 1
            ).hmac_hash
        cle_de_l_empreinte = LaboutikConfiguration.get_solo().get_or_create_hmac_key()
        vente_verrouillee.previous_hmac = empreinte_de_la_vente_precedente
        vente_verrouillee.hmac_hash = calculer_hmac_vente(
            vente_verrouillee,
            cle_de_l_empreinte,
            empreinte_de_la_vente_precedente,
        )

        vente_verrouillee.save()

    return vente_verrouillee


def annuler_vente(vente):
    """
    Annule une vente EN_ATTENTE : elle passe à ANNULEE, sans numéro, sans retour
    arrière. L'appellent : un paiement Stripe annulé (CANCELED), un prélèvement SEPA
    refusé (fiche D), et la suppression d'une table de restaurant dont l'addition ne
    contient que des articles à 0 € (laboutik/services_table.py:supprimer_la_table).
    Une session expirée reste EN_ATTENTE.
    / Cancels a PENDING sale, for good. Called on Stripe CANCELED, a refused SEPA, and
    when a restaurant table with a zero bill is deleted.

    LOCALISATION : BaseBillet/services_vente.py

    - Vente déjà ANNULEE → rendue telle quelle (même message Stripe reçu deux fois).
    - Vente REGLEE → refus (ValueError) : une vente encaissée ne s'annule pas, on fait
      un avoir.
    - Vente qui a un règlement → refus (ValueError) : une part payée ne s'annule pas.
    / Already cancelled: returned as is. Settled: refused (make a credit note).

    :param vente: la `Vente` à annuler
    :return: la vente relue en base, ANNULEE
    """
    with transaction.atomic():
        vente_verrouillee = Vente.objects.select_for_update().get(pk=vente.pk)

        vente_deja_annulee = vente_verrouillee.statut == Vente.Statut.ANNULEE
        if vente_deja_annulee:
            return vente_verrouillee

        vente_reglee = vente_verrouillee.statut == Vente.Statut.REGLEE
        if vente_reglee:
            raise ValueError(
                f"La vente {vente_verrouillee.uuid} est réglée : elle ne s'annule "
                f"pas, il faut faire un avoir."
            )

        # Une vente qui a un règlement ne s'annule pas : sa part est comptée comme
        # argent reçu dans les rapports, elle n'en ressortirait jamais. Une part payée
        # sur une addition ouverte se solde, ou s'offre (« Offrir le reste »).
        # / A sale with a payment is not cancelled: its part is counted as money received.
        vente_a_un_reglement = vente_verrouillee.reglements.exists()
        if vente_a_un_reglement:
            raise ValueError(
                f"La vente {vente_verrouillee.uuid} a un règlement : elle ne "
                f"s'annule pas, il faut la solder ou offrir le reste."
            )

        vente_verrouillee.statut = Vente.Statut.ANNULEE
        vente_verrouillee.save()

    return vente_verrouillee


def obtenir_ou_creer_produit_vendu(produit, evenement):
    """
    Le produit vendu (`ProductSold`, la photo du produit au moment de la vente) d'un
    produit, pour un événement ou sans événement. Il est créé à la première vente.
    Il n'y en a qu'un par couple (produit, événement), même quand plusieurs caisses
    vendent ce produit pour la première fois au même instant.
    / The sold product (`ProductSold`) of a product, for an event or without event.
    Created on the first sale. One per (product, event), even under concurrent sales.

    LOCALISATION : BaseBillet/services_vente.py

    APPELÉE PAR : tous les endroits qui fabriquent un `ProductSold` (caisse LaBoutik,
    tireuse, billetterie, API v2, admin, remboursements, produits système). Aucun
    autre code de l'application ne doit écrire `ProductSold.objects.get_or_create`.
    Seules les commandes de banc et de démo, lancées par un seul processus, le font
    encore (`preparer_banc_de_charge`, `create_test_pos_data`).
    / Called by every place that builds a `ProductSold`. No other application code may
    call `ProductSold.objects.get_or_create` (bench and demo commands excepted).

    POURQUOI UN VERROU :
    La table n'a pas de contrainte d'unicité sur (produit, événement). Un simple
    `get_or_create` laisse deux transactions lire « rien », puis créer chacune leur
    ligne. Le verrou PostgreSQL `pg_advisory_xact_lock` fait passer les créations
    l'une après l'autre : la seconde attend la fin de la première, relit, et trouve
    la ligne.
    / No unique constraint in the table: a plain get_or_create lets two transactions
    both create a row. The advisory lock makes the creations wait for each other.

    FLUX :
    1. La photo existe déjà (cas de toutes les ventes sauf la première) : elle est
       rendue tout de suite, sans verrou et sans attente.
    2. Sinon, verrou sur la clé (lieu, produit, événement). Il est relâché à la fin
       de la transaction LA PLUS EXTÉRIEURE : appelée dans le `atomic()` d'une vente,
       elle garde le verrou jusqu'à la fin de la vente. Une autre caisse qui vend ce
       même produit neuf attend donc cette fin. C'est le même comportement qu'une
       contrainte d'unicité.
    3. Relecture sous verrou : si une autre transaction vient de créer la photo, elle
       est rendue. Sinon, la photo est créée.
    / 1. Exists: returned at once, no lock. 2. Otherwise lock on (venue, product,
    event), held until the OUTERMOST commit. 3. Read again under lock, create if absent.

    DOUBLONS DÉJÀ EN BASE (créés avant ce verrou) : la fonction rend celui qui a le
    plus petit uuid, toujours le même. Aucun rapport ne lit le `ProductSold` lui-même :
    ils regroupent tous par produit (`pricesold__productsold__product`). Un doublon
    ne change donc aucun chiffre.
    / Existing duplicates: the one with the smallest uuid is returned, always the same.
    Reports group by product, never by ProductSold: a duplicate changes no figure.

    :param produit: le `Product` vendu
    :param evenement: l'`Event` du billet, ou None pour une vente sans événement
    :return: le `ProductSold`
    """
    # 1. Cas courant : la photo existe déjà. Pas de verrou.
    # / 1. Common case: the snapshot already exists. No lock.
    produit_vendu_existant = (
        ProductSold.objects.filter(product=produit, event=evenement)
        .order_by("uuid")
        .first()
    )
    if produit_vendu_existant is not None:
        return produit_vendu_existant

    # 2. Première vente : verrou sur la clé naturelle (lieu, produit, événement).
    # Même façon de calculer la clé que le verrou des ventes (`encaisser_vente`).
    # / 2. First sale: lock on the natural key, computed like the sales lock.
    if evenement is None:
        identifiant_de_l_evenement = "sans-evenement"
    else:
        identifiant_de_l_evenement = str(evenement.pk)
    nom_du_verrou_du_produit_vendu = (
        f"produit-vendu-{connection.schema_name}-{produit.pk}-"
        f"{identifiant_de_l_evenement}"
    )

    # Le `atomic()` est indispensable même si l'appelant n'a pas de transaction : le
    # verrou ne dure que jusqu'à la fin de la transaction.
    # / atomic() is required: the lock only lasts until the end of the transaction.
    with transaction.atomic():
        with connection.cursor() as curseur:
            curseur.execute(
                "SELECT pg_advisory_xact_lock(hashtext(%s))",
                [nom_du_verrou_du_produit_vendu],
            )

        # 3. Relecture sous verrou : une autre transaction a pu créer la photo
        # pendant l'attente.
        # / 3. Read again under lock: another transaction may have created it.
        produit_vendu_cree_pendant_l_attente = (
            ProductSold.objects.filter(product=produit, event=evenement)
            .order_by("uuid")
            .first()
        )
        if produit_vendu_cree_pendant_l_attente is not None:
            return produit_vendu_cree_pendant_l_attente

        produit_vendu_cree = ProductSold.objects.create(
            product=produit,
            event=evenement,
            categorie_article=produit.categorie_article,
        )
    return produit_vendu_cree


def creer_la_ligne_de_paiement_qrcode(
    montant_en_centimes,
    metadonnees,
    uuid_de_la_ligne=None,
):
    """
    Crée une ligne de paiement QR : une `LigneArticle` en attente (CREATED), qu'un
    client paie avec son portefeuille en ouvrant le lien
    `/qrcodescanpay/<uuid hex>/process_qrcode/`.
    / Creates a QR payment line: a pending `LigneArticle` that a customer pays with
    their wallet through the `process_qrcode` link.

    LOCALISATION : BaseBillet/services_vente.py

    APPELÉE PAR :
    - `QrCodeScanPay.generate_qrcode` (BaseBillet/views.py) : un encaisseur génère
      un QR code ;
    - `PaymentRequestViewSet._traiter_la_demande` (api_v2/views_payment_requests.py) :
      une demande de paiement de l'API v2 crée sa ligne, avec SON uuid.

    La ligne n'est pas une vente : elle n'a ni vente, ni empreinte. Au paiement,
    `QrCodeScanPay._ecrire_la_vente_payee` la remplace par une vente encaissée qui
    garde le même uuid.
    / The line is not a sale. On payment it is replaced by a settled sale with the
    same uuid.

    CONTRAINTE : les métadonnées sont écrites en TEXTE JSON, jamais en dictionnaire.
    `process_qrcode` les relit avec `json.loads`.
    / The metadata is written as JSON TEXT: `process_qrcode` reads it with json.loads.

    :param montant_en_centimes: le montant à payer (int, centimes)
    :param metadonnees: dict recopié dans la ligne (ex. `{"admin": email}`)
    :param uuid_de_la_ligne: l'uuid à donner à la ligne, ou None pour un uuid neuf
    :return: la `LigneArticle` créée
    """
    # Le produit système des paiements QR. `get_or_create` convient : la contrainte
    # `unique_product_non_archive_par_categorie_et_nom` empêche un doublon, et
    # `get_or_create` rattrape l'`IntegrityError` d'une création concurrente.
    # / The QR payment system product. A unique constraint prevents duplicates.
    produit_du_paiement_qrcode = Product.objects.get_or_create(
        name=_("Sale via QR code link"),
        categorie_article=Product.QRCODE_MA,
    )[0]
    produit_vendu = obtenir_ou_creer_produit_vendu(
        produit=produit_du_paiement_qrcode,
        evenement=None,
    )

    # Le tarif et le tarif vendu sont lus avec `filter().order_by("uuid").first()`,
    # JAMAIS avec `get_or_create`. Ces deux tables n'ont pas de contrainte
    # d'unicité. Deux créations au même instant (double appui sur un téléphone lent)
    # créent chacune leur ligne. Avec `get_or_create`, le `get()` suivant trouverait
    # deux lignes et lèverait `MultipleObjectsReturned` : ce montant ne pourrait
    # plus jamais être encaissé dans ce lieu. Avec `.first()`, un doublon est sans
    # effet : on prend toujours celui qui a le plus petit uuid.
    # / Price and PriceSold: filter().order_by("uuid").first(), NEVER get_or_create.
    # No unique constraint: get_or_create would raise MultipleObjectsReturned.
    montant_en_euros = dround(montant_en_centimes)
    nom_du_tarif = f"{montant_en_euros}€"

    tarif = Price.objects.filter(
        name=nom_du_tarif,
        product=produit_du_paiement_qrcode,
        prix=montant_en_euros,
    ).order_by("uuid").first()
    if tarif is None:
        tarif = Price.objects.create(
            name=nom_du_tarif,
            product=produit_du_paiement_qrcode,
            prix=montant_en_euros,
        )

    tarif_vendu = PriceSold.objects.filter(
        productsold=produit_vendu,
        price=tarif,
        prix=montant_en_euros,
    ).order_by("uuid").first()
    if tarif_vendu is None:
        tarif_vendu = PriceSold.objects.create(
            productsold=produit_vendu,
            price=tarif,
            prix=montant_en_euros,
        )

    champs_de_la_ligne = {
        "pricesold": tarif_vendu,
        "qty": 1,
        "amount": montant_en_centimes,
        "payment_method": PaymentMethod.QRCODE_MA,
        "status": LigneArticle.CREATED,
        "metadata": json.dumps(metadonnees),
        "sale_origin": SaleOrigin.QRCODE_MA,
    }
    if uuid_de_la_ligne is not None:
        champs_de_la_ligne["uuid"] = uuid_de_la_ligne

    ligne_de_paiement_qrcode = LigneArticle.objects.create(**champs_de_la_ligne)
    return ligne_de_paiement_qrcode


def tarif_vendu_d_ecart_d_encaissement(nom_du_produit):
    """
    Le tarif vendu du produit système « Écart d'encaissement » demandé, créé à la
    première demande avec sa catégorie du même nom.
    / The sold price of the requested "collection gap" system product, created on
    first request with its category of the same name.

    LOCALISATION : BaseBillet/services_vente.py

    Seule `ajouter_l_article_d_ecart_d_encaissement` l'utilise. Le produit est fabriqué
    par `tarif_vendu_d_un_produit_systeme`.
    / Only used by ajouter_l_article_d_ecart_d_encaissement; built by
    tarif_vendu_d_un_produit_systeme.

    :param nom_du_produit: `NOM_ECART_RECU_EN_PLUS` ou `NOM_ECART_RECU_EN_MOINS`
    :return: le `PriceSold` à passer à `ajouter_article`
    """
    return tarif_vendu_d_un_produit_systeme(nom_du_produit)


def tarif_vendu_d_un_produit_systeme(nom_du_produit):
    """
    Le tarif vendu d'un produit système, créé à la première demande avec sa catégorie
    du même nom : les deux écarts d'encaissement et les jetons cadeau repris au vidage.
    / The sold price of a system product, created on first request with its category
    of the same name: the two collection gaps and the gift tokens taken back.

    LOCALISATION : BaseBillet/services_vente.py

    Le produit n'est jamais publié et n'est jamais saisi à la main. Son tarif vaut 0 :
    le montant est porté par la ligne (`amount`), pas par le tarif. La catégorie porte
    le même nom : le chargeur du plan comptable la relie à son compte.
    / Never published, never typed by hand. Its price is 0: the amount is on the line.
    The category has the same name: the plan loader links it to its account.

    APPELÉE PAR : `tarif_vendu_d_ecart_d_encaissement` (ce module) et
    laboutik/views.py `_ecrire_la_vente_du_vidage`.

    :param nom_du_produit: `NOM_ECART_RECU_EN_PLUS`, `NOM_ECART_RECU_EN_MOINS` ou
        `NOM_JETONS_CADEAU_REPRIS_AU_VIDAGE`
    :return: le `PriceSold` à passer à `ajouter_article`
    """
    # `_created` et non `_` : « _ » masquerait gettext si on l'importe un jour.
    # / `_created`, not `_`: "_" would shadow gettext.
    categorie_du_produit_systeme, _created = CategorieProduct.objects.get_or_create(
        name=nom_du_produit
    )
    produit_systeme, _created = Product.objects.get_or_create(
        name=nom_du_produit,
        defaults={
            "categorie_article": Product.NONE,
            "categorie_pos": categorie_du_produit_systeme,
            "publish": False,
        },
    )
    tarif_du_produit_systeme, _created = Price.objects.get_or_create(
        product=produit_systeme,
        defaults={"name": nom_du_produit, "prix": Decimal("0"), "publish": False},
    )
    produit_vendu_systeme = obtenir_ou_creer_produit_vendu(
        produit=produit_systeme,
        evenement=None,
    )
    tarif_vendu_systeme, _created = PriceSold.objects.get_or_create(
        productsold=produit_vendu_systeme,
        price=tarif_du_produit_systeme,
        defaults={"prix": tarif_du_produit_systeme.prix},
    )
    return tarif_vendu_systeme


def ajouter_l_article_d_ecart_d_encaissement(vente, ecart_en_centimes):
    """
    Ajoute à la vente l'article « Écart d'encaissement » : la différence entre
    l'argent réellement encaissé et ce que valent les articles. Rien si l'écart vaut 0.
    / Adds the "collection gap" item to the sale: the difference between the money
    really collected and the items' value. Nothing when the gap is 0.

    LOCALISATION : BaseBillet/services_vente.py

    APPELÉE PAR :
    - `encaisser_vente_stripe` (encaissement d'une vente en ligne) et
      `PaiementStripe/utils.py` `partial_refund_payment` (remboursement Stripe) ;
    - `controlvanne/billing.py` `facturer_tirage` : solde insuffisant, la bière est
      servie mais les monnaies n'ont pas tout couvert (reçu en moins) ;
    - `BaseBillet/views.py` `QrCodeScanPay._ecrire_la_vente_payee` : l'ancien Fedow a
      débité moins (ou plus) que le montant demandé par le QR code.
    Un débit réseau ne s'annule pas : l'article garde son prix, l'écart porte la
    différence, et les deux égalités de la vente tiennent.
    / Called by the Stripe settlement and refund, the tap (balance too low) and the
    QR / NFC payment (old Fedow debited another amount). The item keeps its price.

    L'ARTICLE : écart positif (plus d'argent reçu que les articles) → produit
    « reçu en plus », quantité +1 ; écart négatif → « reçu en moins », quantité −1.
    Prix unitaire = |écart|, TVA 0, hors chiffre d'affaires. La ligne naît VALID et
    sans paiement Stripe : elle ne bloque pas le passage du paiement à VALID
    (`set_paiement_stripe_valid`) et ne déclenche aucune transition (création, pas de
    changement de statut). L'alerte au journal reste à l'appelant.
    / Positive gap: "received more", qty +1; negative: "received less", qty −1. Unit
    price |gap|, VAT 0, off revenue, born VALID without Stripe payment. The caller logs.

    :param vente: la `Vente` EN_ATTENTE qui reçoit l'article
    :param ecart_en_centimes: argent réellement encaissé − valeur des articles (int)
    :return: la `LigneArticle` d'écart, ou None si l'écart vaut 0
    """
    if ecart_en_centimes == 0:
        return None

    if ecart_en_centimes > 0:
        nom_du_produit_d_ecart = NOM_ECART_RECU_EN_PLUS
        quantite_de_l_ecart = Decimal("1")
    else:
        nom_du_produit_d_ecart = NOM_ECART_RECU_EN_MOINS
        quantite_de_l_ecart = Decimal("-1")

    article_d_ecart = ajouter_article(
        vente,
        pricesold=tarif_vendu_d_ecart_d_encaissement(nom_du_produit_d_ecart),
        quantite=quantite_de_l_ecart,
        prix_unitaire=abs(ecart_en_centimes),
        taux_tva=Decimal("0"),
        hors_chiffre_affaires=True,
        status=LigneArticle.VALID,
    )
    return article_d_ecart


def encaisser_vente_stripe(paiement_stripe):
    """
    Encaisse la vente d'origine d'un paiement Stripe, au montant que Stripe a
    réellement encaissé. Le point d'encaissement unique de la vente en ligne.
    / Settles the original sale of a Stripe payment, at the amount Stripe really
    collected. The single settlement point of online sales.

    LOCALISATION : BaseBillet/services_vente.py

    APPELÉE PAR : `BaseBillet/signals.py` `set_ligne_article_paid`, à la fin de la
    transition vers PAID (pre_save de `Paiement_stripe`), dans un `try`. Aussi pour
    rejouer un encaissement qui a échoué : on rappelle cette fonction, car un `save()`
    du paiement, déjà VALID, ne rejoue rien.
    / Called at the end of the PAID transition (pre_save), inside a `try`. Also called
    directly to replay a failed settlement.

    Le montant est lu sur l'OBJET reçu : dans le `pre_save`, il n'est pas encore en base.
    / The amount is read on the RECEIVED object: in the pre_save it is not in the database yet.

    FLUX (tout dans une transaction, un point de sauvegarde si l'appelant en a une) :
    0. Paiement sans vente (antérieur au chantier) : rien, noté au journal (INFO).
    1. Verrou du lieu (le même que `encaisser_vente`), vente relue sous verrou.
    2. Déjà REGLEE → rendue telle quelle, RIEN n'est écrit (rejeu du webhook, retour
       du navigateur). ANNULEE → ValueError (Stripe a dit non, puis « payé » : à
       regarder à la main).
    3. Montant encaissé vide → ValueError. Moyen vide alors qu'il y a un règlement à
       écrire → ValueError.
    4. Écart = montant encaissé − Σ totaux catalogue. Écart non nul : un article
       « Écart d'encaissement » (reçu en plus : quantité +1 ; reçu en moins : −1),
       prix unitaire = |écart|, TVA 0, hors chiffre d'affaires, ligne VALID sans
       paiement Stripe.
    5. Montant non nul : UN règlement au moyen du paiement (`Paiement_stripe.moyen`),
       relié au paiement. Montant 0 (facture payée par le solde du client) : aucun.
    6. `encaisser_vente` en dernier. Puis l'alerte d'écart au journal (ERROR).
    / 0. no sale: nothing; 1. lock, read back; 2. settled: returned as is, cancelled:
    refused; 3. empty amount / method: refused; 4. gap item; 5. one payment unless 0;
    6. settle, then log the gap alert.

    :param paiement_stripe: le `Paiement_stripe` constaté payé
    :return: la vente REGLEE, ou None pour un paiement sans vente
    """
    # 0. Un paiement antérieur au chantier n'a pas de vente : rien à encaisser.
    # / 0. A payment older than the sale model has no sale: nothing to settle.
    paiement_sans_vente = paiement_stripe.vente_id is None
    if paiement_sans_vente:
        logger.info(
            f"Paiement Stripe {paiement_stripe.uuid} sans vente d'origine : "
            f"rien à encaisser."
        )
        return None

    with transaction.atomic():
        # 1. Verrou du lieu, puis la vente relue sous verrou : l'état en base fait foi.
        # / 1. Venue lock, then the sale read back under lock.
        nom_du_verrou_du_lieu = f"vente-{connection.schema_name}"
        with connection.cursor() as curseur:
            curseur.execute(
                "SELECT pg_advisory_xact_lock(hashtext(%s))",
                [nom_du_verrou_du_lieu],
            )
        vente = Vente.objects.select_for_update().get(pk=paiement_stripe.vente_id)

        # 2. Rejeu : la vente est déjà encaissée, on ne réécrit rien.
        # / 2. Replay: the sale is already settled, nothing is written again.
        vente_deja_reglee = vente.statut == Vente.Statut.REGLEE
        if vente_deja_reglee:
            return vente

        vente_annulee = vente.statut == Vente.Statut.ANNULEE
        if vente_annulee:
            raise ValueError(
                f"Paiement Stripe {paiement_stripe.uuid} constaté payé, mais sa vente "
                f"{vente.uuid} est annulée : à vérifier à la main."
            )

        # 3. Le montant et le moyen viennent du paiement. Aucun des deux n'est inventé.
        # / 3. Amount and method come from the payment. Neither is invented.
        montant_encaisse = paiement_stripe.montant_encaisse
        if montant_encaisse is None:
            raise ValueError(
                f"Paiement Stripe {paiement_stripe.uuid} : montant encaissé vide, le "
                f"chemin qui l'a constaté payé ne l'a pas posé."
            )
        moyen_du_paiement = paiement_stripe.moyen
        reglement_a_ecrire = montant_encaisse != 0
        if reglement_a_ecrire and not moyen_du_paiement:
            raise ValueError(
                f"Paiement Stripe {paiement_stripe.uuid} : moyen de paiement vide, le "
                f"règlement ne peut pas être écrit."
            )

        # 4. L'écart entre l'argent reçu et le catalogue devient un article.
        # / 4. The gap between money received and catalogue becomes an item.
        somme_des_totaux_catalogue = 0
        for article in LigneArticle.objects.filter(vente=vente):
            somme_des_totaux_catalogue += article.total_catalogue
        ecart_en_centimes = montant_encaisse - somme_des_totaux_catalogue
        ajouter_l_article_d_ecart_d_encaissement(vente, ecart_en_centimes)

        # 5. Un seul règlement, du montant encaissé. Jamais de règlement de 0.
        # / 5. One single payment, of the collected amount. Never a 0 payment.
        if reglement_a_ecrire:
            ajouter_reglement(
                vente,
                moyen=moyen_du_paiement,
                montant=montant_encaisse,
                paiement_stripe=paiement_stripe,
            )

        # 6. Encaisser en dernier.
        # / 6. Settle last.
        vente_encaissee = encaisser_vente(vente)

        if ecart_en_centimes != 0:
            logger.error(
                f"Écart d'encaissement sur la vente {vente_encaissee.uuid} "
                f"(paiement Stripe {paiement_stripe.uuid}) : Stripe a encaissé "
                f"{montant_encaisse} centimes pour {somme_des_totaux_catalogue} "
                f"centimes au catalogue (écart {ecart_en_centimes})."
            )

    return vente_encaissee


# --------------------------------------------------------------------------
# La vente « virement reçu » : un virement Stripe de monnaie FED reçu par le lieu
# / The "transfer received" sale: a Stripe FED transfer received by the venue
# --------------------------------------------------------------------------

# Le début de la clé d'idempotence de la vente d'un virement reçu, écrite par le
# webhook `transfer.created` ou par la commande `rattraper_les_virements_recus` :
# "virement-recu-<uuid du paiement>". La reprise utilise sa propre clé "reprise-<…>".
# / Idempotency key prefix of a transfer sale written by the webhook or the catch-up.
PREFIXE_DE_LA_CLE_D_UN_VIREMENT_RECU = "virement-recu-"


def montant_et_date_du_transfert(metadata_stripe):
    """
    Le montant (centimes) et la date d'un transfert Stripe, lus dans le message du
    webhook `transfer.created` (ApiBillet/views.py). Le champ contient un TEXTE JSON
    (`json.dumps(payload)`). La date est `data.object.created` (horodatage Unix) :
    `order_date` porte l'heure de réception du webhook, pas celle du transfert.
    / Amount and date of a Stripe transfer, read in the webhook message (JSON text).

    LOCALISATION : BaseBillet/services_vente.py

    Lue par la reprise (`BaseBillet/reprise_des_ventes.py`) et par la commande
    `rattraper_les_virements_recus`. / Read by the takeover and the catch-up command.

    :return: (montant en centimes, datetime UTC), ou (None, None) si illisible
    """
    message_de_stripe = metadata_stripe
    if isinstance(message_de_stripe, str):
        try:
            message_de_stripe = json.loads(message_de_stripe)
        except ValueError:
            return None, None
    try:
        objet_du_transfert = message_de_stripe["data"]["object"]
        montant_du_transfert = objet_du_transfert["amount"]
        horodatage_du_transfert = objet_du_transfert["created"]
    except (KeyError, TypeError):
        return None, None

    montant_lisible = type(montant_du_transfert) is int and montant_du_transfert > 0
    horodatage_lisible = type(horodatage_du_transfert) is int
    if not montant_lisible or not horodatage_lisible:
        return None, None
    date_du_transfert = datetime.fromtimestamp(
        horodatage_du_transfert, tz=fuseau_horaire.utc
    )
    return montant_du_transfert, date_du_transfert


def ecrire_la_vente_d_un_virement_recu(
    paiement_stripe,
    montant_en_centimes,
    cle_d_idempotence,
    datetime_encaissement=None,
):
    """
    Écrit la vente « virement reçu » d'un paiement Stripe `T` (un virement de monnaie
    FED reçu par le lieu), et la relie au paiement. La seule fabrique de cette vente.
    / Writes the "transfer received" sale of a T Stripe payment, linked to it. The
    single factory of this sale.

    LOCALISATION : BaseBillet/services_vente.py

    APPELÉE PAR / CALLED BY :
    - le webhook Stripe `transfer.created` (ApiBillet/views.py), sans date ;
    - la reprise des ventes (BaseBillet/reprise_des_ventes_ecriture.py), date du plan ;
    - la commande `rattraper_les_virements_recus` (comptabilite/management/commands/).

    FLUX (tout dans une transaction ; un point de sauvegarde si l'appelant en a une) :
    1. Une vente porte déjà la clé : elle est rendue, rien n'est écrit (rejeu).
    2. La monnaie FED est lue AVANT d'ouvrir la vente. Introuvable : ValueError,
       rien n'est écrit.
    3. `ouvrir_vente` : origine webhook Stripe, nature VENTE, unité EUR.
    4. L'article `VR` : quantité 1, prix = montant, TVA 0, hors chiffre d'affaires,
       monnaie FED, ligne validée, sans moyen (le règlement le porte).
    5. Un règlement Stripe en ligne (`SN`) du montant, relié au paiement.
    6. `encaisser_vente` EN DERNIER : l'empreinte relit article et règlement en base.
    7. Une date donnée : la date de création de la vente, la date de l'article et
       celle du règlement deviennent cette date, par `.update()` (champs hors de
       l'empreinte).
    8. Le paiement reçoit sa vente, le moyen `SN` et son montant encaissé, par
       `.update()` : un `save()` relancerait la machine à statuts (BaseBillet/signals.py).
    / 1. key known: returned; 2. FED read first; 3. open; 4. VR item; 5. SN payment;
    6. settle last; 7. dates by update; 8. payment linked by update.

    :param paiement_stripe: le `Paiement_stripe` de source `T`
    :param montant_en_centimes: le montant du virement (int, centimes)
    :param cle_d_idempotence: la clé de la vente (ex. "virement-recu-<uuid>")
    :param datetime_encaissement: la date d'encaissement, ou None pour « maintenant »
    :return: la `Vente` réglée (écrite, ou déjà écrite avec cette clé)
    :raises ValueError: monnaie FED introuvable (rien n'est écrit)
    """
    with transaction.atomic():
        # 1. Rejeu : la vente de cette clé existe déjà.
        # / 1. Replay: the sale of this key already exists.
        vente_deja_ecrite = Vente.objects.filter(
            idempotency_key=cle_d_idempotence
        ).first()
        if vente_deja_ecrite is not None:
            return vente_deja_ecrite

        # 2. La monnaie FED, avant toute écriture : une vente à moitié écrite resterait
        # en attente.
        # / 2. The FED currency, before any write.
        monnaie_fed = AssetFedowPublic.objects.filter(
            category=AssetFedowPublic.STRIPE_FED_FIAT
        ).first()
        if monnaie_fed is None:
            raise ValueError(
                f"Virement reçu du paiement Stripe {paiement_stripe.uuid} : monnaie FED "
                f"introuvable (AssetFedowPublic STRIPE_FED_FIAT). Aucune vente écrite."
            )

        # 3. La vente. / 3. The sale.
        vente = ouvrir_vente(
            origine=SaleOrigin.WEBHOOK,
            nature=Vente.Nature.VENTE,
            unite="EUR",
            idempotency_key=cle_d_idempotence,
        )

        # 4. L'article du produit système « virement reçu ».
        # / 4. The item of the "transfer received" system product.
        produit_du_virement = get_or_create_product_virement_recu()
        tarif_vendu_du_virement = get_or_create_pricesold_refund(produit_du_virement)
        ajouter_article(
            vente,
            pricesold=tarif_vendu_du_virement,
            quantite=Decimal("1"),
            prix_unitaire=montant_en_centimes,
            taux_tva=Decimal("0"),
            hors_chiffre_affaires=True,
            asset=monnaie_fed.uuid,
            status=LigneArticle.VALID,
        )

        # 5. Le règlement Stripe en ligne, relié au paiement.
        # / 5. The online Stripe payment, linked to the Stripe payment.
        ajouter_reglement(
            vente,
            moyen=PaymentMethod.STRIPE_NOFED,
            montant=montant_en_centimes,
            paiement_stripe=paiement_stripe,
        )

        # 6. Encaisser en dernier. / 6. Settle last.
        encaisser_vente(vente, datetime_encaissement=datetime_encaissement)

        # 7. Les dates hors empreinte : `datetime_creation`, `LigneArticle.datetime` et
        # `Reglement.datetime` sont en `auto_now_add`.
        # / 7. Dates outside the fingerprint (auto_now_add fields).
        if datetime_encaissement is not None:
            Vente.objects.filter(pk=vente.pk).update(
                datetime_creation=datetime_encaissement
            )
            LigneArticle.objects.filter(vente=vente).update(
                datetime=datetime_encaissement
            )
            Reglement.objects.filter(vente=vente).update(
                datetime=datetime_encaissement
            )

        # 8. Le paiement Stripe reçoit sa vente. / 8. The Stripe payment gets its sale.
        Paiement_stripe.objects.filter(pk=paiement_stripe.pk).update(
            vente=vente,
            moyen=PaymentMethod.STRIPE_NOFED,
            montant_encaisse=montant_en_centimes,
        )

    return Vente.objects.get(pk=vente.pk)
