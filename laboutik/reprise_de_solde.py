"""
Reprise du solde des anciennes cartes d'un autre système cashless.
/ Takeover of old cards' balances from another cashless system.

LOCALISATION : laboutik/reprise_de_solde.py

Un lieu remplace son ancien système cashless par TiBillet. Ses clients ont encore de
l'argent sur leurs anciennes cartes (puces 125 kHz). Le lieu a déjà encaissé cet argent.
Une borne (Raspberry Pi, controlvanne/Pi/reprise_solde/) lit l'ancienne carte, puis une
carte TiBillet, et appelle l'API (laboutik/views_reprise_de_solde.py).

Ce module fait deux choses :
1. lire le solde d'une ancienne carte dans un CSV posé à la main sur le serveur ;
2. (plus bas) créditer ce solde en monnaie locale (TLF) sur la carte TiBillet, avec
   une vente réglée en « Reprise de solde » (PaymentMethod.REPRISE_SOLDE).

Le montant vient TOUJOURS du CSV du serveur, jamais de la borne : une clé volée ne
peut pas inventer de l'argent.
/ The amount always comes from the server's CSV, never from the kiosk.

Spec : TECH_DOC/SESSIONS/REPRISE_SOLDE/SPEC.md
"""

import csv
import logging
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.conf import settings
from django.db import connection, transaction

from BaseBillet.models import (
    LigneArticle,
    PaymentMethod,
    Price,
    PriceSold,
    Product,
    SaleOrigin,
)
from BaseBillet.models_vente import Reglement, Vente
from BaseBillet.services_vente import (
    ajouter_article,
    ajouter_reglement,
    encaisser_vente,
    obtenir_ou_creer_produit_vendu,
    ouvrir_vente,
)
from fedow_core.models import Asset
from fedow_core.services import CarteService, TransactionService, WalletService
from laboutik.plan_comptable import CompteComptableManquant, compte_pour_reglement
from QrcodeCashless.models import CarteCashless

logger = logging.getLogger(__name__)


# Le dossier des CSV, hors git (voir .gitignore). Un fichier par lieu, nommé
# d'après le schéma du lieu : reprise_solde/<schema>.csv.
# / The CSV folder, outside git. One file per venue: reprise_solde/<schema>.csv.
DOSSIER_DES_CSV_DE_REPRISE = Path(settings.BASE_DIR) / "reprise_solde"

# Les noms des colonnes de l'export « Solde des comptes » de l'ancien système. Les
# autres colonnes (Nom Client, Dernier passage, Encours autorisé) ne sont pas lues.
# Exemple de ligne : 011910CEF6,Nom,"3,74 €",11/12/2026 19:05:34,"0,00 €"
# / Column names of the old system's "Solde des comptes" export.
COLONNE_DE_L_ANCIEN_UID = "N° Carte"
COLONNE_DU_SOLDE = "Solde actuel"


class FichierDeRepriseAbsent(Exception):
    """
    Le lieu n'a pas de CSV de reprise : la reprise n'existe pas pour lui.
    / The venue has no takeover CSV: the feature does not exist for it.
    """


def chemin_du_csv_du_lieu():
    """
    Le chemin du CSV du lieu courant : reprise_solde/<schema>.csv.
    / The current venue's CSV path.

    :return: Path
    """
    return DOSSIER_DES_CSV_DE_REPRISE / f"{connection.schema_name}.csv"


def normaliser_l_ancien_uid(texte):
    """
    Met un identifiant d'ancienne carte sous une seule forme : majuscules, sans
    aucun espace. Le lecteur envoie « 0119107C37 » ; le CSV peut l'écrire autrement.
    / Normalizes an old card id: uppercase, no spaces.

    :param texte: str
    :return: str
    """
    texte_sans_espaces = "".join(texte.split())
    return texte_sans_espaces.upper()


def _solde_en_centimes(texte_du_solde):
    """
    Convertit un solde écrit en euros (« 3,74 € », « 23,50 » ou « 23.50 ») en
    centimes entiers. Le symbole € et les espaces (y compris insécables) sont retirés.
    Rend None si le texte n'est pas un montant, ou s'il a plus de deux décimales.
    / Converts a euro amount to integer cents; None if unreadable.

    :param texte_du_solde: str
    :return: int ou None
    """
    texte_sans_euro = texte_du_solde.replace("€", "")
    texte_sans_espaces = "".join(texte_sans_euro.split())
    texte_nettoye = texte_sans_espaces.replace(",", ".")
    if texte_nettoye == "":
        return None
    try:
        montant_en_euros = Decimal(texte_nettoye)
    except InvalidOperation:
        return None

    montant_en_centimes = montant_en_euros * 100
    # Plus de deux décimales : ce n'est pas un montant en euros, on refuse.
    # / More than two decimals: not a euro amount.
    if montant_en_centimes != montant_en_centimes.to_integral_value():
        return None
    return int(montant_en_centimes)


def lire_le_solde_d_une_ancienne_carte(ancien_uid):
    """
    Cherche le solde d'une ancienne carte dans le CSV du lieu.
    / Looks up an old card's balance in the venue's CSV.

    Le fichier est relu à chaque appel : on peut le corriger sans redémarrer.
    Il est lu en `utf-8-sig` (un export Excel commence par un BOM), et son
    séparateur est détecté entre « ; » et « , ».

    Une carte présente sur plusieurs lignes, ou dont le solde est illisible, est
    traitée comme absente : on ne choisit jamais un montant au hasard. L'erreur est
    journalisée pour que le lieu corrige son fichier.
    / A duplicated card, or an unreadable balance, is treated as absent and logged.

    :param ancien_uid: str, l'identifiant lu par le lecteur 125 kHz
    :return: int (centimes) ou None si la carte n'est pas utilisable
    :raises FichierDeRepriseAbsent: si le lieu n'a pas de CSV
    """
    chemin_du_csv = chemin_du_csv_du_lieu()
    if not chemin_du_csv.exists():
        raise FichierDeRepriseAbsent(str(chemin_du_csv))

    ancien_uid_cherche = normaliser_l_ancien_uid(ancien_uid)

    with open(chemin_du_csv, encoding="utf-8-sig", newline="") as fichier:
        contenu = fichier.read()

    dialecte = csv.Sniffer().sniff(contenu.splitlines()[0], delimiters=";,")
    lecteur = csv.DictReader(contenu.splitlines(), dialect=dialecte)

    soldes_trouves = []
    for ligne in lecteur:
        ancien_uid_de_la_ligne = normaliser_l_ancien_uid(
            ligne.get(COLONNE_DE_L_ANCIEN_UID) or ""
        )
        if ancien_uid_de_la_ligne == ancien_uid_cherche:
            soldes_trouves.append(ligne.get(COLONNE_DU_SOLDE) or "")

    if len(soldes_trouves) == 0:
        return None

    if len(soldes_trouves) > 1:
        logger.error(
            f"Reprise de solde : l'ancienne carte {ancien_uid_cherche} est "
            f"{len(soldes_trouves)} fois dans {chemin_du_csv}. Carte refusée."
        )
        return None

    solde_en_centimes = _solde_en_centimes(soldes_trouves[0])
    if solde_en_centimes is None:
        logger.error(
            f"Reprise de solde : solde illisible pour l'ancienne carte "
            f"{ancien_uid_cherche} dans {chemin_du_csv} : {soldes_trouves[0]!r}."
        )
        return None

    return solde_en_centimes


# --------------------------------------------------------------------------- #
#  L'écriture d'une reprise                                                    #
#  Writing a takeover                                                          #
# --------------------------------------------------------------------------- #

# Le préfixe de la clé d'idempotence de la vente de reprise. La contrainte
# d'unicité de Vente.idempotency_key fait de la vente le registre des reprises :
# une ancienne carte a été reprise si et seulement si une vente porte sa clé.
# / Prefix of the takeover sale's idempotency key: the sale is the takeover registry.
PREFIXE_DE_LA_CLE_DE_REPRISE = "reprise-solde-"


class RepriseRefusee(Exception):
    """
    La reprise ne peut pas se faire. `code` dit pourquoi, la borne l'affiche :
    - "ancienne_carte_inconnue" : absente du CSV (ou ligne illisible) ;
    - "deja_reprise" : une vente de reprise existe déjà pour cette ancienne carte ;
    - "solde_nul" : rien à reprendre ;
    - "carte_tibillet_inconnue" : la carte posée n'existe pas dans TiBillet ;
    - "configuration_incomplete" : monnaie locale, produit de recharge ou compte de
      contrepartie manquant (à régler dans l'admin).
    / The takeover cannot happen; `code` says why.
    """

    def __init__(self, code):
        super().__init__(code)
        self.code = code


@dataclass
class EtatDeLAncienneCarte:
    """
    Ce qu'on sait d'une ancienne carte, sans rien écrire.
    / What is known about an old card, without writing anything.

    statut : "inconnue" | "deja_reprise" | "a_reprendre" | "solde_nul"
    """

    statut: str
    montant_en_centimes: int | None = None
    date_de_reprise: datetime | None = None
    numero_de_la_carte_creditee: str | None = None


@dataclass
class ResultatDeReprise:
    """Le résultat d'une reprise faite. / The result of a done takeover."""

    montant_en_centimes: int
    numero_de_la_carte: str
    nouveau_solde_tlf_en_centimes: int
    uuid_de_la_vente: str


def cle_de_la_vente_de_reprise(ancien_uid):
    """
    La clé d'idempotence de la vente de reprise d'une ancienne carte.
    / The idempotency key of an old card's takeover sale.

    :param ancien_uid: str
    :return: str, ex. "reprise-solde-0119107C37"
    """
    return f"{PREFIXE_DE_LA_CLE_DE_REPRISE}{normaliser_l_ancien_uid(ancien_uid)}"


def _numero_de_la_carte_creditee(vente_de_reprise):
    """
    Le numéro de la carte TiBillet créditée par une vente de reprise, lu sur son
    règlement « Reprise de solde ». None si ce règlement n'existe pas (vente pas
    encore écrite en entier).
    / The credited TiBillet card number, read on the RS payment; None if absent.
    """
    reglement_de_la_reprise = (
        Reglement.objects.filter(
            vente=vente_de_reprise,
            moyen=PaymentMethod.REPRISE_SOLDE,
        )
        .select_related("carte")
        .first()
    )
    if reglement_de_la_reprise is None or reglement_de_la_reprise.carte is None:
        return None
    return reglement_de_la_reprise.carte.number


def etat_de_l_ancienne_carte(ancien_uid):
    """
    Dit si une ancienne carte est à reprendre, déjà reprise, inconnue ou à zéro.
    N'écrit rien. Appelée par la borne dès que l'ancienne carte est lue.
    / Tells whether an old card is to take over, done, unknown or empty. Read-only.

    LOCALISATION : laboutik/reprise_de_solde.py

    La vente de reprise est cherchée AVANT le CSV : une carte reprise reste
    « déjà reprise » même si le CSV change ensuite.
    / The takeover sale is looked up before the CSV.

    :param ancien_uid: str
    :return: EtatDeLAncienneCarte
    :raises FichierDeRepriseAbsent: si le lieu n'a pas de CSV
    """
    vente_de_reprise = Vente.objects.filter(
        idempotency_key=cle_de_la_vente_de_reprise(ancien_uid)
    ).first()
    if vente_de_reprise is not None:
        return EtatDeLAncienneCarte(
            statut="deja_reprise",
            date_de_reprise=vente_de_reprise.datetime_creation,
            numero_de_la_carte_creditee=_numero_de_la_carte_creditee(vente_de_reprise),
        )

    solde_en_centimes = lire_le_solde_d_une_ancienne_carte(ancien_uid)
    if solde_en_centimes is None:
        return EtatDeLAncienneCarte(statut="inconnue")
    if solde_en_centimes <= 0:
        return EtatDeLAncienneCarte(statut="solde_nul", montant_en_centimes=0)
    return EtatDeLAncienneCarte(
        statut="a_reprendre",
        montant_en_centimes=solde_en_centimes,
    )


def _la_monnaie_locale_du_lieu():
    """
    La monnaie locale (TLF) DU LIEU : active, non archivée, créée par ce lieu.
    Il en faut exactement une. On ne passe pas par `obtenir_assets_accessibles` :
    il rend aussi les monnaies fédérées des autres lieux.
    / The venue's own TLF; exactly one, never another venue's federated one.

    :return: Asset
    :raises RepriseRefusee: "configuration_incomplete"
    """
    monnaies_locales_du_lieu = list(
        Asset.objects.filter(
            tenant_origin=connection.tenant,
            category=Asset.TLF,
            active=True,
            archive=False,
        )
    )
    if len(monnaies_locales_du_lieu) != 1:
        logger.error(
            f"Reprise de solde : le lieu {connection.schema_name} a "
            f"{len(monnaies_locales_du_lieu)} monnaie(s) locale(s) TLF active(s), "
            f"il en faut exactement une."
        )
        raise RepriseRefusee("configuration_incomplete")
    return monnaies_locales_du_lieu[0]


def _le_tarif_libre_de_la_recharge(monnaie_locale):
    """
    Le tarif « Libre » du produit de recharge de la monnaie locale. Ce produit et
    ses 4 tarifs (1, 5, 10, Libre) sont créés par le signal de l'Asset
    (fedow_core/signals.py). Le tarif libre accepte n'importe quel montant.
    / The free-amount price of the local currency's top-up product.

    :param monnaie_locale: Asset TLF
    :return: Price
    :raises RepriseRefusee: "configuration_incomplete"
    """
    produit_de_recharge = Product.objects.filter(
        methode_caisse=Product.RECHARGE_EUROS,
        asset=monnaie_locale,
        archive=False,
    ).first()
    if produit_de_recharge is None:
        logger.error(
            f"Reprise de solde : pas de produit de recharge pour la monnaie "
            f"{monnaie_locale.name}."
        )
        raise RepriseRefusee("configuration_incomplete")

    tarif_libre = Price.objects.filter(
        product=produit_de_recharge,
        free_price=True,
    ).first()
    if tarif_libre is None:
        logger.error(
            f"Reprise de solde : pas de tarif libre sur « {produit_de_recharge.name} »."
        )
        raise RepriseRefusee("configuration_incomplete")
    return tarif_libre


def _le_compte_de_contrepartie_existe():
    """
    Vérifie que le moyen « Reprise de solde » a un compte de contrepartie (471000 par
    défaut, créé à la main dans l'admin du plan comptable). Sans lui, la ventilation
    de la clôture refuserait l'écriture.
    / Checks the RS method has a counter-account; otherwise closing would fail.

    :raises RepriseRefusee: "configuration_incomplete"
    """
    try:
        compte_pour_reglement(PaymentMethod.REPRISE_SOLDE, None)
    except CompteComptableManquant as erreur:
        logger.error(f"Reprise de solde : {erreur}")
        raise RepriseRefusee("configuration_incomplete")


def _la_photo_du_tarif_libre(tarif_libre):
    """
    La photo du tarif (`PriceSold`) à poser sur l'article de la vente : même règle
    que la caisse (laboutik/views.py, `_creer_lignes_articles`), cherchée par
    (produit vendu, tarif, prix) car les doublons sont permis.
    / The PriceSold snapshot of the free price, same rule as the register.

    :param tarif_libre: Price
    :return: PriceSold
    """
    produit_vendu = obtenir_ou_creer_produit_vendu(
        produit=tarif_libre.product, evenement=None
    )
    photo_du_tarif = PriceSold.objects.filter(
        productsold=produit_vendu,
        price=tarif_libre,
        prix=tarif_libre.prix,
    ).first()
    if photo_du_tarif is None:
        photo_du_tarif = PriceSold.objects.create(
            productsold=produit_vendu,
            price=tarif_libre,
            prix=tarif_libre.prix,
        )
    return photo_du_tarif


def _la_vente_est_neuve(vente):
    """
    Vrai si la vente vient d'être ouverte par CET appel : en attente, sans article ni
    règlement.
    / True if the sale was just opened by THIS call.

    INDISPENSABLE : `ouvrir_vente` fait un `get_or_create` sur la clé
    (BaseBillet/services_vente.py). Si un autre appel a repris la même ancienne carte
    en même temps, il ne lève PAS d'erreur : il rend la vente de l'autre appel. Sans
    cette vérification, la carte serait créditée deux fois.
    / ESSENTIAL: ouvrir_vente returns the other call's sale without error.
    """
    if vente.statut != Vente.Statut.EN_ATTENTE:
        return False
    if LigneArticle.objects.filter(vente=vente).exists():
        return False
    if Reglement.objects.filter(vente=vente).exists():
        return False
    return True


def reprendre_le_solde(ancien_uid, tag_id, ip="0.0.0.0"):
    """
    Reprend le solde d'une ancienne carte sur une carte TiBillet : crédit en monnaie
    locale (TLF) et vente réglée en « Reprise de solde ». Une seule fois par
    ancienne carte. On n'annule jamais une reprise.
    / Takes over an old card's balance onto a TiBillet card, once. Never undone.

    LOCALISATION : laboutik/reprise_de_solde.py
    APPELÉE PAR : laboutik/views_reprise_de_solde.py (action `reprendre`)

    FLUX (tout dans une transaction : un refus ou une erreur n'écrit rien) :
    1. État de l'ancienne carte : déjà reprise, inconnue ou à zéro → refus.
    2. Lecture AVANT toute écriture : monnaie locale du lieu, tarif libre de son
       produit de recharge, compte de contrepartie → sinon refus.
    3. La carte TiBillet (avec son `detail`) et son portefeuille (moteur V2).
    4. Ouverture de la vente, puis vérification qu'elle est neuve (course perdue
       contre un autre appel → refus « déjà reprise »).
    5. Crédit TLF : du portefeuille du lieu vers celui de la carte.
    6. L'article : recharge hors chiffre d'affaires, TVA 0.
    7. Le règlement « Reprise de solde », SANS monnaie : le compte vient du moyen
       (471000), jamais de la monnaie (un TLF mappé sur 419100 annulerait l'écriture).
    8. Encaissement EN DERNIER (empreinte chaînée).

    :param ancien_uid: str, identifiant lu par le lecteur 125 kHz
    :param tag_id: str, UID de la carte TiBillet lue par le RC522
    :param ip: str, adresse de la borne (traçabilité)
    :return: ResultatDeReprise
    :raises RepriseRefusee: voir ses codes
    :raises FichierDeRepriseAbsent: si le lieu n'a pas de CSV
    """
    ancien_uid_normalise = normaliser_l_ancien_uid(ancien_uid)
    tag_id_normalise = tag_id.strip().upper()

    with transaction.atomic():
        # 1. L'ancienne carte. / 1. The old card.
        etat = etat_de_l_ancienne_carte(ancien_uid_normalise)
        if etat.statut == "deja_reprise":
            raise RepriseRefusee("deja_reprise")
        if etat.statut == "inconnue":
            raise RepriseRefusee("ancienne_carte_inconnue")
        if etat.statut == "solde_nul":
            raise RepriseRefusee("solde_nul")
        montant_en_centimes = etat.montant_en_centimes

        # 2. La configuration du lieu, lue avant toute écriture.
        # / 2. The venue's setup, read before any write.
        monnaie_locale = _la_monnaie_locale_du_lieu()
        tarif_libre = _le_tarif_libre_de_la_recharge(monnaie_locale)
        _le_compte_de_contrepartie_existe()

        # 3. La carte TiBillet et son portefeuille. / 3. The TiBillet card and wallet.
        carte_tibillet = (
            CarteCashless.objects.filter(tag_id=tag_id_normalise)
            .select_related("detail__origine")
            .first()
        )
        carte_est_utilisable = (
            carte_tibillet is not None
            and carte_tibillet.detail is not None
            and carte_tibillet.detail.origine is not None
        )
        if not carte_est_utilisable:
            raise RepriseRefusee("carte_tibillet_inconnue")
        portefeuille_de_la_carte = CarteService.scanner_carte(
            carte_tibillet, carte_tibillet.detail.origine, ip
        ).wallet

        # 4. La vente, neuve obligatoirement. / 4. The sale, necessarily fresh.
        vente = ouvrir_vente(
            origine=SaleOrigin.LABOUTIK,
            nature=Vente.Nature.VENTE,
            unite="EUR",
            carte=carte_tibillet,
            idempotency_key=cle_de_la_vente_de_reprise(ancien_uid_normalise),
        )
        if not _la_vente_est_neuve(vente):
            raise RepriseRefusee("deja_reprise")

        # 5. Le crédit en monnaie locale. / 5. The local currency credit.
        transaction_de_recharge = TransactionService.creer_recharge(
            sender_wallet=monnaie_locale.wallet_origin,
            receiver_wallet=portefeuille_de_la_carte,
            asset=monnaie_locale,
            montant_en_centimes=montant_en_centimes,
            tenant=connection.tenant,
            comment=f"Reprise de solde {ancien_uid_normalise}",
            ip=ip,
        )

        # 6. L'article de recharge, hors chiffre d'affaires. / 6. The top-up item.
        ajouter_article(
            vente,
            pricesold=_la_photo_du_tarif_libre(tarif_libre),
            quantite=Decimal("1"),
            prix_unitaire=montant_en_centimes,
            taux_tva=Decimal("0"),
            hors_chiffre_affaires=True,
            asset=monnaie_locale.uuid,
            status=LigneArticle.VALID,
        )

        # 7. Le règlement « Reprise de solde », sans monnaie (voir FLUX).
        # / 7. The RS payment, without asset.
        ajouter_reglement(
            vente,
            moyen=PaymentMethod.REPRISE_SOLDE,
            montant=montant_en_centimes,
            carte=carte_tibillet,
            wallet=portefeuille_de_la_carte,
            fedow_transaction_uuid=transaction_de_recharge.uuid,
        )

        # 8. Encaisser en dernier. / 8. Settle last.
        encaisser_vente(vente)

    logger.info(
        f"Reprise de solde : ancienne carte {ancien_uid_normalise} → carte "
        f"{carte_tibillet.number} ({tag_id_normalise}), {montant_en_centimes} centimes, "
        f"vente {vente.uuid}."
    )

    nouveau_solde_en_centimes = WalletService.obtenir_solde(
        portefeuille_de_la_carte, monnaie_locale
    )
    return ResultatDeReprise(
        montant_en_centimes=montant_en_centimes,
        numero_de_la_carte=carte_tibillet.number,
        nouveau_solde_tlf_en_centimes=nouveau_solde_en_centimes,
        uuid_de_la_vente=str(vente.uuid),
    )
