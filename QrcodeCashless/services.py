"""
Services des cartes NFC : rapatriement depuis l'ancien Fedow, liaison à une personne.
/ NFC card services: fetching cards from the old Fedow, linking them to a person.

LOCALISATION : QrcodeCashless/services.py

L'ancien Fedow (`../Fedow`) est la source de vérité des cartes. `CarteCashless` est
un miroir local. Une carte chargée chez Fedow (`import_cards`) n'existe pas encore
ici : elle est rapatriée au premier scan, carte par carte, comme dans LaBoutik V1.
Fedow n'a aucune route qui liste les cartes d'un lieu.

Specs : TECH_DOC/SESSIONS/QRCODECASHLESS/CHANTIER-02-rapatriement-cartes-fedow.md
et CHANTIER-05-lier-une-carte-depuis-l-admin.md
"""

import logging
import re

from django.core.cache import cache
from django.db import IntegrityError, connection, transaction
from django.utils import translation
from django.utils.translation import gettext_lazy as _

from AuthBillet.models import Wallet
from Customers.models import Client, Domain, lieu_en_moteur_legacy
from QrcodeCashless.models import CarteCashless, Detail
from fedow_connect.fedow_api import CarteInconnueDeFedow, NFCcardFedow
from fedow_connect.models import FedowConfig

from TiBillet.identifiants_pour_les_logs import carte_courte, uuid_court

logger = logging.getLogger(__name__)

# Un tag NFC : exactement 8 caractères hexadécimaux, en majuscules. Le numéro imprimé
# sur la carte a le même format.
# / An NFC tag: exactly 8 uppercase hexadecimal characters. Same for the printed number.
MOTIF_TAG_NFC = re.compile(r"^[0-9A-F]{8}$")


class FedowInjoignable(Exception):
    """
    L'ancien Fedow ne répond pas, ou répond une fiche de carte illisible.
    / The old Fedow does not answer, or answers an unreadable card record.

    LOCALISATION : QrcodeCashless/services.py

    À distinguer d'une carte inconnue : l'écran dit « Fedow injoignable », pas
    « Carte inconnue ». Les points de scan affichent `message_pour_l_ecran`.
    """

    message_pour_l_ecran = _(
        "Fedow injoignable : la carte n'a pas pu être vérifiée. Réessayez."
    )


class CarteDUnLieuNonMigre(Exception):
    """
    La carte vient d'un lieu encore sur l'ancien moteur (legacy), ou d'un lieu
    introuvable. Elle est refusée : aucune CarteCashless ni aucun Detail n'est créé.
    / The card comes from a venue still on the old engine, or an unknown venue.

    LOCALISATION : QrcodeCashless/services.py

    POURQUOI : créer le Detail d'un lieu legacy le retiendrait en legacy (raison 6
    de Customers/bascule_vers_v2.py, « Des cartes NFC sont rattachées à votre
    lieu »). Un scan fait ailleurs l'empêcherait de passer en V2.
    Les points de scan affichent `message_pour_l_ecran`.
    """

    message_pour_l_ecran = _(
        "Cette carte vient d'un lieu qui n'utilise pas encore le nouveau moteur TiBillet."
    )


class CarteNonLiable(Exception):
    """
    La carte ne peut pas être liée à cette personne. L'écran dit pourquoi.
    / The card cannot be linked to this person. The screen says why.

    LOCALISATION : QrcodeCashless/services.py

    Levée par `verifier_la_carte_a_lier` et `lier_la_carte_par_numero`. Les écrans de
    l'admin affichent `message_pour_l_ecran`.
    """

    def __init__(self, message_pour_l_ecran):
        super().__init__(str(message_pour_l_ecran))
        self.message_pour_l_ecran = message_pour_l_ecran


def trouver_ou_rapatrier_la_carte(tag_id):
    """
    Renvoie la CarteCashless locale du tag. Si elle manque et que le lieu est relié
    à l'ancien Fedow, la lit chez Fedow et fabrique le miroir local.
    / Returns the local CarteCashless of the tag. If missing and the venue is linked
    to the old Fedow, reads it there and builds the local mirror.

    LOCALISATION : QrcodeCashless/services.py

    À appeler dans un schéma tenant : lit FedowConfig (TENANT_APPS) et
    connection.tenant. JAMAIS dans un bloc transaction.atomic() : l'appel réseau
    tiendrait un verrou de base, jusqu'à 30 s si Fedow est en panne.

    FLUX :
    1. Tag nettoyé et mis en majuscules.
    2. Carte locale trouvée -> renvoyée, sans appel réseau. Sinon, tag contrôlé
       (8 hexadécimaux) avant tout appel réseau.
    3. Lieu non relié à l'ancien Fedow -> DoesNotExist, sans appel réseau.
    4. Lecture de la carte chez Fedow.
    5. à 7. Fabrication du miroir local (`fabriquer_le_miroir_de_la_carte`) : lieu
       d'origine, Detail, carte avec sa propriétaire si l'ancien Fedow la dit liée,
       origine du Wallet miroir.

    :param tag_id: tag NFC lu (str)
    :return: CarteCashless
    :raises CarteCashless.DoesNotExist: tag invalide, carte inconnue en local ET chez
        Fedow, lieu non relié à l'ancien Fedow, ou collision d'identifiant.
    :raises FedowInjoignable: Fedow ne répond pas, ou répond une fiche illisible.
    :raises CarteDUnLieuNonMigre: carte d'un lieu legacy ou introuvable. Les miroirs
        Wallet/Asset écrits par le CardValidator pendant la lecture restent : c'est
        l'effet de bord accepté de fedow_connect.
    """
    # 1. Tag nettoyé et mis en majuscules.
    # / Tag cleaned and uppercased.
    tag_id_propre = str(tag_id or "").strip().upper()

    # 2. Carte déjà connue ici : aucun appel réseau. La recherche locale passe AVANT
    #    le contrôle du format : une carte locale au tag non hexadécimal (données de
    #    test ou de démo) doit rester trouvée, comme avant ce service.
    # / Card already known here: no network call. Local lookup comes BEFORE the
    #   format check, so a local card with a non-hex tag is still found.
    carte_locale = CarteCashless.objects.filter(tag_id=tag_id_propre).first()
    if carte_locale is not None:
        return carte_locale

    # Contrôle du format AVANT tout appel réseau : sans lui, un tag vide partirait
    # en « GET card// ».
    # / Format check BEFORE any network call.
    tag_id_valide = MOTIF_TAG_NFC.match(tag_id_propre) is not None
    if not tag_id_valide:
        raise CarteCashless.DoesNotExist(f"Tag NFC invalide : {tag_id_propre!r}")

    # 3. Lieu non relié à l'ancien Fedow : rien à demander.
    # / Venue not linked to the old Fedow: nothing to ask.
    fedow_config = FedowConfig.get_solo()
    if not fedow_config.can_fedow():
        raise CarteCashless.DoesNotExist(
            f"Carte {carte_courte(tag_id_propre)} inconnue, lieu non relié à Fedow"
        )

    # 4. Lecture chez l'ancien Fedow.
    # / Read on the old Fedow.
    try:
        fiche_fedow = NFCcardFedow(fedow_config).retrieve(tag_id_propre)
    except CarteInconnueDeFedow:
        raise CarteCashless.DoesNotExist(
            f"Carte {carte_courte(tag_id_propre)} inconnue, ici et chez Fedow"
        )
    except Exception as erreur_de_fedow:
        logger.error(
            f"Rapatriement de la carte {carte_courte(tag_id_propre)} : Fedow injoignable : {erreur_de_fedow}"
        )
        raise FedowInjoignable(str(erreur_de_fedow))

    return fabriquer_le_miroir_de_la_carte(fiche_fedow, fedow_config)


def proprietaire_d_apres_la_fiche_fedow(fiche_fedow):
    """
    La personne à qui l'ancien Fedow dit que la carte appartient, si elle est connue
    ici. None pour une carte anonyme (portefeuille éphémère), ou si aucune personne de
    Lespass ne porte ce portefeuille.
    / The person the old Fedow says owns the card, if known here; None otherwise.

    LOCALISATION : QrcodeCashless/services.py

    Une carte liée chez l'ancien Fedow porte LE portefeuille de la personne
    (`is_wallet_ephemere: False`). Ici, ce portefeuille a le même uuid
    (`TibilletUser.wallet`, créé par `get_or_create_wallet`).
    / A linked card carries the person's own wallet, same uuid here.

    :param fiche_fedow: fiche de la carte (CardValidator)
    :return: TibilletUser ou None
    """
    from AuthBillet.models import TibilletUser

    carte_anonyme = fiche_fedow["is_wallet_ephemere"]
    if carte_anonyme:
        return None
    uuid_du_portefeuille = fiche_fedow["wallet"]["uuid"]
    return TibilletUser.objects.filter(wallet__uuid=uuid_du_portefeuille).first()


def fabriquer_le_miroir_de_la_carte(fiche_fedow, fedow_config):
    """
    Fabrique la carte locale (miroir) d'une carte de l'ancien Fedow, d'après sa fiche.
    / Builds the local (mirror) card of an old Fedow card, from its record.

    LOCALISATION : QrcodeCashless/services.py

    LA CARTE PORTE SA PROPRIÉTAIRE quand l'ancien Fedow la dit liée et que la personne
    est connue ici (`proprietaire_d_apres_la_fiche_fedow`). Sans elle, la page « mon
    compte », l'adhésion et le remboursement en caisse la prendraient pour une carte
    anonyme.
    / The card carries its owner when the old Fedow says it is linked.

    FLUX :
    1. Lieu d'origine de la carte. Peut refuser : aucune écriture avant ce point.
    2. Création du Detail (si besoin) et de la carte, dans un savepoint.
    3. Origine posée sur le Wallet miroir, s'il n'en a pas.

    APPELÉE PAR : `trouver_ou_rapatrier_la_carte` (premier scan) et
    `BaseBillet/views.py`, `ScanQrCode.link` (liaison par QR code d'une carte absente
    ici).

    :param fiche_fedow: fiche de la carte (CardValidator)
    :param fedow_config: FedowConfig du lieu courant
    :return: CarteCashless
    :raises CarteCashless.DoesNotExist: collision d'identifiant
    :raises CarteDUnLieuNonMigre: carte d'un lieu legacy ou introuvable
    """
    tag_id_propre = fiche_fedow["first_tag_id"].upper()

    # 1. Lieu d'origine de la carte. Peut refuser : aucune écriture avant ce point.
    # / Card's venue of origin. May refuse: no write before this point.
    lieu_d_origine = _trouver_le_lieu_d_origine(
        fiche_fedow, fedow_config, tag_id_propre
    )
    generation = fiche_fedow["origin"]["generation"]

    # 2. Création, dans un savepoint. Le except reste HORS du atomic : sinon la
    #    transaction englobante est cassée (« current transaction is aborted »).
    # / Creation inside a savepoint. The except stays OUTSIDE the atomic block.
    proprietaire = proprietaire_d_apres_la_fiche_fedow(fiche_fedow)
    try:
        with transaction.atomic():
            detail = _obtenir_ou_creer_le_detail(lieu_d_origine, generation)
            carte_rapatriee = CarteCashless.objects.create(
                tag_id=fiche_fedow["first_tag_id"].upper(),
                number=fiche_fedow["number_printed"].upper(),
                uuid=fiche_fedow["qrcode_uuid"],
                detail=detail,
                user=proprietaire,
            )
    except IntegrityError:
        # Deux scans simultanés : l'autre a créé la carte. On la renvoie.
        # / Two simultaneous scans: the other one created the card.
        carte_creee_entre_temps = CarteCashless.objects.filter(
            tag_id=tag_id_propre
        ).first()
        if carte_creee_entre_temps is not None:
            return carte_creee_entre_temps

        # Le numéro ou l'uuid est déjà porté par une AUTRE carte locale. Unicité
        # globale à toutes les instances (CarteCashless est en SHARED_APPS).
        # / The number or uuid already belongs to ANOTHER local card.
        logger.error(
            f"Rapatriement impossible : collision d'identifiant pour la carte "
            f"tag={carte_courte(tag_id_propre)} number={carte_courte(fiche_fedow['number_printed'])} "
            f"uuid={fiche_fedow['qrcode_uuid']}"
        )
        raise CarteCashless.DoesNotExist(
            f"Carte {carte_courte(tag_id_propre)} : collision d'identifiant en local"
        )

    # 3. Le Wallet miroir, créé sans origine par le CardValidator, reçoit celle du
    #    lieu. Une origine existante n'est jamais écrasée. Sinon,
    #    obtenir_wallet_carte_depuis_fedow (laboutik/views.py) trouverait ce Wallet
    #    et ne poserait jamais l'origine.
    # / The mirror Wallet gets the venue as origin, never overwriting one.
    uuid_du_portefeuille = fiche_fedow["wallet"]["uuid"]
    Wallet.objects.filter(uuid=uuid_du_portefeuille, origin__isnull=True).update(
        origin=connection.tenant,
    )

    # Fedow la dit primaire pour ce lieu : on ne crée pas de responsable de caisse
    # (il n'aurait aucun point de vente). Le gestionnaire le crée dans l'admin.
    # / Fedow says primary for this venue: no register manager is created.
    if fiche_fedow.get("is_primary"):
        logger.info(
            f"Carte {carte_courte(tag_id_propre)} rapatriée : carte primaire chez Fedow, "
            f"à déclarer dans l'admin des responsables de caisse."
        )

    logger.info(
        f"Carte {carte_courte(tag_id_propre)} rapatriée depuis Fedow (lieu d'origine : {lieu_d_origine})."
    )
    return carte_rapatriee


def relier_la_copie_locale_de_la_carte(fiche_fedow, utilisateur, ip="0.0.0.0"):
    """
    Met la copie locale de la carte d'accord avec l'ancien Fedow : elle porte la même
    personne. La fiche reçue vient de Fedow, qui fait foi : elle dit que la carte est à
    `utilisateur`.
    / Brings the local card copy in line with the old Fedow: same person. The record
    comes from Fedow, which is authoritative: the card belongs to `utilisateur`.

    LOCALISATION : QrcodeCashless/services.py

    FLUX :
    1. La carte existe ici : `CarteService.lier_a_user` pose la personne, fusionne le
       portefeuille éphémère local et rattrape les adhésions anonymes.
    2. La copie locale garde un ancien porteur : Fedow a détaché la carte sans prévenir
       Lespass (VOID de la caisse V1). On la détache de lui, puis on la lie. Son argent,
       ses jetons et ses adhésions ne bougent pas.
    3. Elle n'existe pas ici, dans un lieu V2 : on fabrique sa copie locale
       (`fabriquer_le_miroir_de_la_carte`), qui porte la personne d'après la fiche.
    4. Lieu legacy, ou carte d'un lieu legacy ou inconnu : pas de copie locale, ses
       cartes vivent dans LaBoutik V1.
    / 1. Local card: link it. 2. Former holder on the copy: detach, then link.
      3. Missing in a V2 venue: build its copy. 4. Legacy: none.

    APPELÉE PAR :
    `aligner_les_cartes_locales_sur_fedow` et `terminer_la_liaison_de_la_carte`.

    :param fiche_fedow: fiche de la carte rendue par Fedow (CardValidator)
    :param utilisateur: TibilletUser à qui Fedow attribue la carte
    :param ip: str, IP de la requête
    :return: CarteCashless, ou None (pas de copie locale)
    :raises UserADejaCarte: la personne a déjà une autre carte en local
    """
    from fedow_core.exceptions import CarteDejaLiee, CarteIntrouvable
    from fedow_core.services import CarteService

    try:
        return CarteService.lier_a_user(
            qrcode_uuid=fiche_fedow["qrcode_uuid"], user=utilisateur, ip=ip
        )
    except CarteIntrouvable:
        pass
    except CarteDejaLiee:
        carte_locale = CarteCashless.objects.select_related("user").get(
            uuid=fiche_fedow["qrcode_uuid"],
        )
        ancien_porteur = carte_locale.user
        logger.warning(
            f"Carte {carte_courte(carte_locale.number)} à {uuid_court(utilisateur.pk)} chez Fedow, encore à "
            f"{uuid_court(ancien_porteur.pk)} en local : détachée de cet ancien porteur."
        )
        # Détachée de l'ancien porteur, la carte n'est plus primaire nulle part :
        # une carte primaire est la carte du compte d'un responsable de caisse.
        # / Detached from the former holder, the card is no longer primary anywhere.
        CarteService.declarer_perdue(
            user=ancien_porteur, number_printed=carte_locale.number,
        )
        return CarteService.lier_a_user(
            qrcode_uuid=fiche_fedow["qrcode_uuid"], user=utilisateur, ip=ip
        )

    if lieu_en_moteur_legacy():
        logger.info(
            f"Carte {carte_courte(fiche_fedow['first_tag_id'])} liée chez Fedow, lieu legacy : "
            f"pas de copie locale."
        )
        return None

    try:
        return fabriquer_le_miroir_de_la_carte(fiche_fedow, FedowConfig.get_solo())
    except CarteDUnLieuNonMigre:
        logger.info(
            f"Carte {carte_courte(fiche_fedow['first_tag_id'])} liée chez Fedow, d'un lieu legacy ou "
            f"inconnu : pas de copie locale."
        )
        return None


def aligner_les_cartes_locales_sur_fedow(utilisateur, cartes_chez_fedow, ip="0.0.0.0"):
    """
    Met les cartes locales d'une personne d'accord avec ses cartes chez l'ancien Fedow.
    / Brings a person's local cards in line with their cards on the old Fedow.

    LOCALISATION : QrcodeCashless/services.py

    Fedow fait foi pour le lien carte <-> personne : toute liaison passe d'abord par lui
    (/qr/link, admin, caisse V2, commande `lier_carte`). Mais Fedow peut détacher une
    carte sans prévenir Lespass : la caisse V1 le fait quand elle vide une carte en mode
    VOID (carte perdue). La copie locale garde alors l'ancienne personne, et sa
    prochaine liaison est refusée en local (`UserADejaCarte`).

    FLUX :
    1. On note les cartes de la personne chez Fedow (leur `qrcode_uuid`). Ce relevé est
       fait EN PREMIER : une fiche illisible lève une erreur avant tout détachement.
    2. Une carte liée à la personne en local, absente chez Fedow : on la détache.
    3. Une carte de la personne chez Fedow, pas liée à elle en local : on la relie
       (`relier_la_copie_locale_de_la_carte`), même si la copie locale garde un ancien
       porteur.
    / 1. Read Fedow's card list first. 2. Detach local cards Fedow no longer has.
      3. Link Fedow cards missing locally, even from a former holder.

    APPELÉE PAR : `terminer_la_liaison_de_la_carte` et `BaseBillet/views.py`,
    `MyAccount.list`.
    L'appelant ne la lance qu'avec une réponse de Fedow réussie : une liste vide veut
    dire « aucune carte », et détache donc toutes les cartes locales de la personne.

    :param utilisateur: TibilletUser
    :param cartes_chez_fedow: liste des fiches rendues par `retrieve_card_by_signature`
    :param ip: str, IP de la requête
    :raises UserADejaCarte: la personne a déjà une autre carte en local
    """
    from fedow_core.services import CarteService

    qrcode_uuids_chez_fedow = set()
    for fiche_fedow in cartes_chez_fedow:
        qrcode_uuids_chez_fedow.add(str(fiche_fedow["qrcode_uuid"]))

    qrcode_uuids_lies_en_local = set()
    for carte_locale in utilisateur.cartecashless_set.all():
        carte_toujours_a_lui_chez_fedow = str(carte_locale.uuid) in qrcode_uuids_chez_fedow
        if carte_toujours_a_lui_chez_fedow:
            qrcode_uuids_lies_en_local.add(str(carte_locale.uuid))
            continue

        # Détachée, la carte n'est plus primaire nulle part (carte du compte d'un
        # responsable de caisse). / Detached: no longer primary anywhere.
        CarteService.declarer_perdue(
            user=utilisateur, number_printed=carte_locale.number,
        )
        logger.warning(
            f"Carte {carte_courte(carte_locale.number)} détachée chez Fedow mais encore liée en local à "
            f"{uuid_court(utilisateur.pk)} : détachée en local."
        )

    for fiche_fedow in cartes_chez_fedow:
        deja_liee_en_local = str(fiche_fedow["qrcode_uuid"]) in qrcode_uuids_lies_en_local
        if deja_liee_en_local:
            continue
        relier_la_copie_locale_de_la_carte(fiche_fedow, utilisateur, ip=ip)


def verifier_la_carte_a_lier(fedow_api, utilisateur, numero_de_carte):
    """
    Vérifie qu'une carte peut être liée à une personne, d'après son numéro imprimé.
    N'écrit rien et ne lie rien.
    / Checks that a card can be linked to a person, from its printed number. Read-only.

    LOCALISATION : QrcodeCashless/services.py

    Le portefeuille de la personne est déjà déclaré chez Fedow par l'appelant
    (`fedow_api.wallet.get_or_create_wallet`).
    / The caller has already declared the person's wallet on Fedow.

    FLUX :
    1. Le numéro a le bon format.
    2. La personne n'a pas déjà une carte. Lu chez Fedow, sans cache.
    3. Fedow connaît la carte, et elle est vierge (à personne).
    4. Dans un lieu V2, une carte absente d'ici doit venir d'un lieu V2 : sinon la
       caisse la refuserait, même liée.
    / 1. Format. 2. No card yet. 3. Known and blank on Fedow. 4. V2 venue: V2 card only.

    APPELÉE PAR : `BaseBillet/views.py` (`MyAccount.admin_verifier_une_carte` et
    `admin_lier_une_carte`) et `Administration/admin_tenant.py`
    (`MembershipAddForm.clean_card_number`).

    :param fedow_api: FedowAPI du lieu courant
    :param utilisateur: TibilletUser, avec son portefeuille
    :param numero_de_carte: str, numéro imprimé, casse libre
    :return: dict { "numero": numéro en majuscules, "lieu_d_origine": nom du lieu }
    :raises CarteNonLiable: la carte ne peut pas être liée à cette personne
    :raises FedowInjoignable: Fedow ne répond pas
    """
    # 1. Le format, avant tout appel réseau. / 1. Format, before any network call.
    numero_propre = str(numero_de_carte or "").strip().upper()
    if MOTIF_TAG_NFC.match(numero_propre) is None:
        raise CarteNonLiable(
            _("Le numéro de carte doit avoir 8 caractères : des chiffres et des lettres de A à F.")
        )

    try:
        portefeuille = fedow_api.wallet.retrieve_by_signature(utilisateur).validated_data
        carte_chez_fedow = fedow_api.NFCcard.card_number_retrieve(numero_propre)
    except Exception as erreur_de_fedow:
        logger.error(
            f"Vérification de la carte {carte_courte(numero_propre)} pour "
            f"{uuid_court(utilisateur.pk)} : Fedow injoignable : {erreur_de_fedow}"
        )
        raise FedowInjoignable(str(erreur_de_fedow))

    # 2. Une seule carte par personne. / 2. One card per person.
    if portefeuille.get("has_user_card"):
        raise CarteNonLiable(_("Cette personne a déjà une carte."))

    # 3. La carte existe et n'est à personne. / 3. The card exists and is blank.
    if carte_chez_fedow is None:
        raise CarteNonLiable(_("Numéro de carte inconnu."))
    if not carte_chez_fedow["is_wallet_ephemere"]:
        raise CarteNonLiable(_("Cette carte est déjà liée à une personne."))

    # 4. Le lieu d'origine, seulement si la copie locale est à fabriquer.
    # / 4. Venue of origin, only when the local copy has to be built.
    copie_locale_existe = CarteCashless.objects.filter(number=numero_propre).exists()
    if not copie_locale_existe and not lieu_en_moteur_legacy():
        try:
            _trouver_le_lieu_d_origine(
                carte_chez_fedow, FedowConfig.get_solo(), numero_propre
            )
        except CarteDUnLieuNonMigre as refus:
            raise CarteNonLiable(refus.message_pour_l_ecran)

    return {
        "numero": numero_propre,
        "lieu_d_origine": carte_chez_fedow["origin"]["place"]["name"],
    }


def lier_la_carte_par_numero(fedow_api, utilisateur, numero_de_carte, admin, ip="0.0.0.0"):
    """
    Un admin lie une carte à une personne, d'après son numéro imprimé.
    / An admin links a card to a person, from its printed number.

    LOCALISATION : QrcodeCashless/services.py

    JAMAIS dans un bloc transaction.atomic() : la liaison chez Fedow ne s'annule pas.
    L'appelant a déjà lancé `verifier_la_carte_a_lier`.
    / NEVER inside an atomic block. The caller has already checked the card.

    FLUX :
    1. Fedow lie la carte : l'argent présent dessus passe sur le compte.
    2. Le solde gardé 10 secondes en cache est effacé : il date d'avant la liaison.
    3. Fin de la liaison dans Lespass (`terminer_la_liaison_de_la_carte`).
    4. La personne reçoit un mail.
    Une fois la carte liée chez Fedow, plus rien ne lève d'exception : un problème
    devient un avertissement pour l'écran, et une erreur dans le journal.
    / 1. Fedow links. 2. Drop the cached balance. 3. Finish in Lespass. 4. Email.
      Once linked on Fedow, nothing raises: problems become warnings.

    APPELÉE PAR : `BaseBillet/views.py`, `MyAccount.admin_lier_une_carte`, et
    `Administration/admin_tenant.py`, `lier_la_carte_de_l_adhesion`.

    :param admin: TibilletUser qui lie la carte (pour le journal)
    :param ip: str, IP de la requête
    :return: liste des avertissements à afficher (vide si tout va bien)
    :raises CarteNonLiable: Fedow n'a pas lié la carte
    """
    numero_propre = str(numero_de_carte).strip().upper()

    # 1. La liaison chez Fedow. / 1. The link on Fedow.
    try:
        fiche_de_la_carte = fedow_api.NFCcard.linkwallet_card_number(
            user=utilisateur, card_number=numero_propre
        )
    except Exception as erreur_de_liaison:
        # La réponse a pu se perdre, ou le formulaire partir deux fois : la carte est
        # alors déjà à cette personne, et on continue.
        # / Lost answer or double submit: the card is already theirs, go on.
        fiche_de_la_carte = _fiche_de_la_carte_de_la_personne(
            fedow_api, utilisateur, numero_propre
        )
        if fiche_de_la_carte is None:
            logger.error(
                f"Carte {carte_courte(numero_propre)} NON liée chez Fedow à "
                f"{uuid_court(utilisateur.pk)} : {erreur_de_liaison}"
            )
            raise CarteNonLiable(
                _("La carte n'a pas pu être liée. Vérifiez les cartes de cette personne, puis réessayez.")
            )
        logger.warning(
            f"Carte {carte_courte(numero_propre)} déjà liée à {uuid_court(utilisateur.pk)} "
            f"chez Fedow : {erreur_de_liaison}"
        )

    # 2. Le solde en cache. / 2. The cached balance.
    cache.delete(f"wallet_user_{utilisateur.wallet.uuid}")

    # 3. La fin de la liaison. / 3. Finish the link.
    avertissements = terminer_la_liaison_de_la_carte(
        fedow_api, utilisateur, fiche_de_la_carte, ip=ip
    )
    logger.info(
        f"Carte {carte_courte(numero_propre)} liée à {uuid_court(utilisateur.pk)} "
        f"par l'admin {uuid_court(admin.pk)}"
    )

    # 4. Le mail. / 4. The email.
    try:
        _prevenir_la_personne_par_mail(utilisateur, numero_propre)
    except Exception as erreur_de_mail:
        logger.error(
            f"Carte {carte_courte(numero_propre)} liée à {uuid_court(utilisateur.pk)}, "
            f"mail non envoyé : {erreur_de_mail}"
        )
        avertissements.append(_("Le mail qui prévient la personne n'a pas pu partir."))

    return avertissements


def _fiche_de_la_carte_de_la_personne(fedow_api, utilisateur, numero_propre):
    """
    La fiche de la carte si elle est déjà à cette personne chez Fedow, sinon None.
    None aussi si Fedow ne répond pas : l'appelant garde son erreur d'origine.
    / The card record if it already belongs to this person on Fedow, else None.

    LOCALISATION : QrcodeCashless/services.py
    """
    try:
        cartes_de_la_personne = fedow_api.NFCcard.retrieve_card_by_signature(utilisateur)
    except Exception as erreur_de_lecture:
        logger.warning(
            f"Lecture des cartes de {uuid_court(utilisateur.pk)} impossible : {erreur_de_lecture}"
        )
        return None

    for fiche_fedow in cartes_de_la_personne:
        if fiche_fedow["number_printed"].upper() == numero_propre:
            return fiche_fedow
    return None


def _prevenir_la_personne_par_mail(utilisateur, numero_propre):
    """
    Demande l'envoi du mail « La carte ... a été liée à votre compte ».
    / Queues the "card linked to your account" email.

    LOCALISATION : QrcodeCashless/services.py

    La langue est celle du lieu, pas celle de l'admin qui clique.
    / Written in the venue's language, not the admin's.
    """
    from BaseBillet.models import Configuration
    from BaseBillet.tasks import send_email_generique

    configuration = Configuration.get_solo()
    with translation.override(configuration.language):
        texte_du_mail = translation.gettext(
            "La carte %(numero)s a été liée à votre compte %(email)s "
            "par un·e administrateur·ice du lieu %(lieu)s."
        ) % {
            "numero": numero_propre,
            "email": utilisateur.email,
            "lieu": configuration.organisation,
        }
        contexte_du_mail = {
            "title": translation.gettext("Une carte a été liée à votre compte"),
            "username": utilisateur.first_name,
            "main_text": texte_du_mail,
        }
    send_email_generique.delay(context=contexte_du_mail, email=utilisateur.email)


def terminer_la_liaison_de_la_carte(fedow_api, utilisateur, fiche_fedow, ip="0.0.0.0"):
    """
    Fin de liaison, une fois la carte liée chez Fedow. Ne lève jamais d'exception.
    / Finishes a link once Fedow has linked the card. Never raises.

    LOCALISATION : QrcodeCashless/services.py

    FLUX :
    1. Les cartes locales s'alignent sur Fedow : une ancienne carte détachée chez Fedow
       sans passer par Lespass (VOID de la caisse V1) bloquerait la liaison locale.
    2. La copie locale de la carte porte la personne. La caisse V2 lit cette copie.
    3. Les adhésions prises en caisse avec cette carte anonyme passent sur le compte.
    4. Si la personne est responsable de caisse ici, sa carte est déclarée carte
       primaire à l'ancien Fedow.
    / 1. Align local cards. 2. Link the local copy. 3. Anonymous memberships.
      4. Register manager: declare the primary card.

    ATTENTION : `fiche_fedow["is_primary"]` ne sert pas ici. Après une liaison, Fedow le
    calcule pour le lieu d'origine de la carte, pas pour le lieu courant.
    / WARNING: is_primary concerns the card's venue of origin, not the current venue.

    APPELÉE PAR : `lier_la_carte_par_numero` (admin) et `BaseBillet/views.py`,
    `ScanQrCode.lier` (QR code).

    :param fiche_fedow: fiche de la carte rendue par Fedow (CardValidator)
    :return: liste des avertissements (textes traduits), vide si tout va bien
    """
    from BaseBillet.models import Membership
    from laboutik.carte_primaire_ancien_fedow import (
        declarer_la_carte_du_responsable_sans_bloquer,
    )
    from laboutik.models import ResponsableCaisse

    avertissements = []
    numero_de_la_carte = fiche_fedow["number_printed"].upper()

    # 1. Aligner les cartes locales. / 1. Align the local cards.
    try:
        cartes_de_la_personne = fedow_api.NFCcard.retrieve_card_by_signature(utilisateur)
        aligner_les_cartes_locales_sur_fedow(utilisateur, cartes_de_la_personne, ip=ip)
    except Exception as erreur_alignement:
        logger.error(
            f"Divergence Fedow/Lespass sur les cartes de {uuid_court(utilisateur.pk)} : "
            f"alignement local impossible ({erreur_alignement})."
        )

    # 2. La copie locale. / 2. The local copy.
    try:
        relier_la_copie_locale_de_la_carte(fiche_fedow, utilisateur, ip=ip)
    except Exception as erreur_liaison_locale:
        # INCOHERENCE : Fedow a accepté la liaison, la base locale la refuse. Le point
        # de vente lit la version LOCALE : à remonter, pas seulement à journaliser.
        # / INCONSISTENCY: Fedow accepted, local refused. The POS reads the local one.
        logger.error(
            f"Divergence Fedow/Lespass sur la carte {carte_courte(numero_de_la_carte)} : liee cote "
            f"Fedow pour {uuid_court(utilisateur.pk)}, refusee cote Lespass ({erreur_liaison_locale}). "
            f"Le point de vente utilisera le proprietaire LOCAL."
        )
        avertissements.append(
            _("La carte est liée, mais la caisse ne la reconnaît pas encore. Contactez l'équipe TiBillet.")
        )

    # 3. Les adhésions prises en caisse avec cette carte, avant qu'elle ait un compte.
    # / 3. Memberships taken at the POS with this card, before it had an account.
    try:
        adhesions_anonymes = Membership.objects.filter(
            user__isnull=True, card_number=numero_de_la_carte
        )
        for adhesion in adhesions_anonymes:
            adhesion.user = utilisateur
            adhesion.first_name = utilisateur.first_name
            adhesion.last_name = utilisateur.last_name
            adhesion.save()
    except Exception as erreur_adhesions:
        logger.error(
            f"Carte {carte_courte(numero_de_la_carte)} liée à {uuid_court(utilisateur.pk)}, "
            f"adhésions anonymes non rattachées : {erreur_adhesions}"
        )
        avertissements.append(
            _("Les adhésions prises avec cette carte n'ont pas pu être rattachées au compte.")
        )

    # 4. La carte primaire, seulement pour un responsable de caisse de ce lieu.
    # / 4. The primary card, only for a register manager of this venue.
    responsable = ResponsableCaisse.objects.filter(user_id=utilisateur.pk).first()
    if responsable is not None:
        carte_primaire_declaree = declarer_la_carte_du_responsable_sans_bloquer(responsable)
        if not carte_primaire_declaree:
            avertissements.append(
                _("Cette personne est responsable de caisse, mais sa carte n'a pas pu être "
                  "déclarée comme carte primaire. Enregistrez de nouveau sa fiche de responsable de caisse.")
            )

    return avertissements


def _trouver_le_lieu_d_origine(fiche_fedow, fedow_config, tag_id):
    """
    Trouve le lieu (Client) qui a émis la carte, d'après la fiche Fedow.
    / Finds the venue (Client) that issued the card, from the Fedow record.

    LOCALISATION : QrcodeCashless/services.py

    - Le lieu courant : reconnu par l'uuid de sa place Fedow. Il est toujours v2 :
      caisse, borne et tireuse sont fermées aux lieux legacy.
    - Un autre lieu : retrouvé par `lespass_domain` -> Domain -> tenant. Accepté
      seulement s'il est v2.
    - Lieu legacy, ou introuvable : refus.

    LIMITE CONNUE : Fedow écrit `lespass_domain` une seule fois, à la création du
    lieu. Un lieu qui a changé de domaine sans garder l'ancien en Domain devient
    introuvable.

    :raises CarteDUnLieuNonMigre: lieu legacy ou introuvable
    """
    place_fedow = fiche_fedow["origin"]["place"]

    carte_du_lieu_courant = str(place_fedow["uuid"]) == str(
        fedow_config.fedow_place_uuid
    )
    if carte_du_lieu_courant:
        return connection.tenant

    lespass_domain = place_fedow.get("lespass_domain")
    domaine_du_lieu_d_origine = None
    if lespass_domain:
        domaine_du_lieu_d_origine = (
            Domain.objects.filter(domain=lespass_domain)
            .select_related("tenant")
            .first()
        )

    if domaine_du_lieu_d_origine is None:
        logger.info(
            f"Carte {carte_courte(tag_id)} refusée : lieu d'origine introuvable "
            f"(place {place_fedow.get('name')}, domaine {lespass_domain!r})."
        )
        raise CarteDUnLieuNonMigre(f"Carte {carte_courte(tag_id)} : lieu d'origine introuvable")

    lieu_d_origine = domaine_du_lieu_d_origine.tenant
    lieu_d_origine_en_v2 = lieu_d_origine.moteur_monnaie == Client.MOTEUR_V2
    if not lieu_d_origine_en_v2:
        logger.info(
            f"Carte {carte_courte(tag_id)} refusée : son lieu d'origine {lieu_d_origine} est legacy."
        )
        raise CarteDUnLieuNonMigre(f"Carte {carte_courte(tag_id)} : lieu d'origine legacy")

    return lieu_d_origine


def _obtenir_ou_creer_le_detail(lieu, generation):
    """
    Renvoie la génération de cartes (Detail) du lieu, créée si elle manque.
    / Returns the venue's card generation (Detail), created if missing.

    LOCALISATION : QrcodeCashless/services.py

    Pas de get_or_create : le couple (origine, generation) n'a aucune contrainte
    d'unicité, un lieu peut en porter plusieurs. On prend le premier par pk.
    Detail est en SHARED_APPS : écrire celui d'un autre lieu ne change pas de schéma.

    Le base_url reprend le calcul de _obtenir_la_generation_par_defaut_du_lieu
    (QrcodeCashless/admin.py). Ce module n'importe pas admin.py, qui tire
    Administration.
    """
    detail_existant = (
        Detail.objects.filter(origine=lieu, generation=generation)
        .order_by("pk")
        .first()
    )
    if detail_existant is not None:
        return detail_existant

    # base_url préfixe l'UUID dans le QR code imprimé. On ne le remplit que s'il
    # tient dans les 60 caractères du champ.
    # / base_url prefixes the printed QR code UUID; only set if it fits.
    base_url = None
    domaine_du_lieu = lieu.get_primary_domain()
    if domaine_du_lieu:
        adresse_des_qrcodes = f"https://{domaine_du_lieu.domain}/qr/"
        longueur_maximale = Detail._meta.get_field("base_url").max_length
        if len(adresse_des_qrcodes) <= longueur_maximale:
            base_url = adresse_des_qrcodes

    return Detail.objects.create(
        origine=lieu,
        generation=generation,
        base_url=base_url,
    )
