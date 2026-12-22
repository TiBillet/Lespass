import json
import logging
import uuid
from datetime import datetime
from decimal import Decimal
from http.cookiejar import DefaultCookiePolicy
from uuid import UUID, uuid4

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.signing import TimestampSigner
from django.db import connection
from django.utils import timezone
from django_tenants.postgresql_backend.base import FakeTenant
from django_tenants.utils import schema_context

from AuthBillet.models import TibilletUser, Wallet, HumanUser
from BaseBillet.models import Configuration, Membership, Product
from Customers.models import Client
from fedow_connect.models import FedowConfig
from fedow_connect.utils import sign_message, data_to_b64, verify_signature, rsa_decrypt_string
from fedow_connect.validators import WalletValidator, AssetValidator, TransactionValidator, \
    PaginatedTransactionValidator, CardValidator, QrCardValidator, validate_hex8
from fedow_public.models import AssetFedowPublic

from TiBillet.identifiants_pour_les_logs import carte_courte, uuid_court

logger = logging.getLogger(__name__)


class CarteInconnueDeFedow(Exception):
    """
    Fedow ne connait pas cette carte NFC (reponse 404).
    / Fedow does not know this NFC card (404 response).

    LOCALISATION : fedow_connect/fedow_api.py

    Levee par NFCcardFedow.retrieve() quand le tag_id est absent de Fedow.
    Elle herite d'Exception : les appelants qui font `except Exception`
    (kiosk/validators.py, kiosk/views.py) se comportent comme avant.
    L'admin des cartes, lui, l'attrape specifiquement pour distinguer
    « carte inconnue, on la cree » de « Fedow injoignable, on abandonne ».
    / Inherits from Exception so existing `except Exception` callers are
    unaffected. The card admin catches it specifically to tell
    "unknown card, create it" from "Fedow unreachable, give up".
    """
    pass


class CarteNonLieeAuPorteurChezFedow(Exception):
    """
    Fedow ne trouve pas cette carte liee a ce porteur (reponse 404 de
    `card/lost_my_card_by_signature`).
    / Fedow does not find this card linked to this holder (404).

    LOCALISATION : fedow_connect/fedow_api.py

    Cote Fedow : `get_object_or_404(Card, user=wallet.user, number_printed=...)`.
    Un 404 veut dire « cette carte n'est pas, ou plus, a cette personne » : deja
    detachee (double clic, caisse V1, autre client Fedow) ou numero inconnu.
    Ce n'est PAS une panne. Levee par NFCcardFedow.lost_my_card_by_signature().
    / A 404 means "this card is not, or no longer, this person's". Not an outage.
    """
    pass


### CONNEXION HTTP VERS L'ANCIEN FEDOW / HTTP CONNECTION TO THE OLD FEDOW ###
# Une seule session HTTP par processus (worker Gunicorn, enfant Celery, Daphne), pour
# tous les appels de `_get` et `_post`. Elle garde ses connexions ouvertes (keep-alive)
# et les réutilise d'un appel à l'autre. Une session neuve par appel referait à chaque
# fois une connexion TCP et une poignée de main TLS complètes : 12 % du processeur des
# workers au banc de charge (TECH_DOC/SESSIONS/CHARGE/CONSTATS-2026-12-01.md §7), plus la
# latence réseau vers l'autre serveur en production.
# / One HTTP session per process, keep-alive connections reused across calls.
#
# PARTAGÉE PAR TOUS LES LIEUX du processus : rien d'un lieu n'y est rangé. L'Api-Key, le
# portefeuille et la signature passent dans les en-têtes de CHAQUE appel. Ne jamais
# modifier la session après sa création (en-têtes, authentification) : plusieurs fils
# (runserver, Daphne) peuvent l'utiliser en même temps.
# Aucune connexion ne s'ouvre à l'import : la première s'ouvre au premier appel, donc
# dans le processus enfant (Gunicorn tourne sans --preload).
# / Shared by every venue: nothing venue-specific is stored in it. No connection at import.
SESSION_HTTP_VERS_FEDOW = requests.Session()

# COOKIES REFUSÉS : une session garde les cookies reçus et les renvoie à l'appel suivant,
# donc à l'appel d'un AUTRE lieu. Fedow s'authentifie par les en-têtes : aucun cookie
# n'est accepté.
# / Cookies refused: they would leak from one venue's call to another's.
SESSION_HTTP_VERS_FEDOW.cookies.set_policy(DefaultCookiePolicy(allowed_domains=[]))

# NOUVEL ESSAI, une seule fois, SANS JAMAIS RISQUER UN DOUBLE DÉBIT :
# - connexion impossible à ouvrir (`connect`) : la demande n'est jamais partie. Nouvel
#   essai pour toutes les méthodes, POST compris : sans risque.
# - connexion coupée APRÈS l'envoi (`read`), par exemple une connexion gardée ouverte que
#   le proxy ferme au même moment : Fedow a PEUT-ÊTRE traité la demande. Nouvel essai pour
#   GET seulement (une lecture). Un POST (débit, recharge, création) n'est JAMAIS renvoyé :
#   l'erreur remonte, comme une coupure réseau.
# - toute autre erreur (`other`, par exemple TLS refusé) : pas de nouvel essai.
# Effet de bord accepté : un GET qui dépasse son délai est essayé une 2e fois, donc
# l'attente peut doubler quand Fedow est très lent.
# / One retry: connect errors for any method (never sent), errors after sending for GET
# only. A POST is never resent.
NOUVEL_ESSAI_SANS_DOUBLE_DEBIT = Retry(
    total=1,
    connect=1,
    read=1,
    other=0,
    allowed_methods=frozenset({"GET"}),
)
ADAPTATEUR_HTTP_VERS_FEDOW = HTTPAdapter(max_retries=NOUVEL_ESSAI_SANS_DOUBLE_DEBIT)
SESSION_HTTP_VERS_FEDOW.mount("https://", ADAPTATEUR_HTTP_VERS_FEDOW)
SESSION_HTTP_VERS_FEDOW.mount("http://", ADAPTATEUR_HTTP_VERS_FEDOW)


### GENERIC GET AND POST ###
def _post(fedow_config: FedowConfig = None,
          user: TibilletUser = None,
          data: dict = None,
          path: str = None,
          apikey: str = None):
    fedow_domain = fedow_config.fedow_domain()
    now = f"{datetime.now().isoformat()}"

    # Pour la création, on prend la clé api de Root. On rempli apikey
    # Si vide, on prend la clé du lieu du tenant
    if apikey is None:
        # Pour la création, on prend la clé api de Root. apikey est donné en arguement.
        # Si vide, on prend la clé du lieu du tenant
        apikey = fedow_config.get_fedow_place_admin_apikey()
    headers = {
        "Date": f"{now}",
        'Authorization': f'Api-Key {apikey}',
        "Content-type": "application/json",
    }

    # Si un user est donné, on indique son wallet dans le header et on le signe avec now
    if user:
        # Signature de la requete
        signature = sign_message(
            data_to_b64(data),
            user.get_private_key(),
        ).decode('utf-8')

        # Ici, on s'autovérifie :
        if not verify_signature(user.get_public_key(),
                                data_to_b64(data),
                                signature):
            raise Exception("Signature auto verification failed")

        headers.update({
            "Wallet": f"{user.wallet.uuid}" if user.wallet else "",
            "Signature": f"{signature}",
        })

    # Session partagée : la connexion reste ouverte pour l'appel suivant (voir plus haut).
    # timeout obligatoire : sans lui, si Fedow ne repond pas, le thread
    # du serveur reste bloque pour toujours (incident du 2026-06-11 :
    # runserver gele 1h, toutes les requetes en 504).
    # / Shared session: the connection stays open. Mandatory timeout: without it, if
    # Fedow does not answer, the server thread hangs forever (2026-06-11 incident).
    request_fedow = SESSION_HTTP_VERS_FEDOW.post(
        f"https://{fedow_domain}/{path}/",
        headers=headers,
        data=json.dumps(data),
        verify=bool(not settings.DEBUG),
        timeout=30,
    )

    # TODO: Vérifier la signature de FEDOW avec root_config.fedow_primary_pub_pem

    return request_fedow


def _get(fedow_config: FedowConfig = None,
         user: TibilletUser = None,
         path: str = None,
         apikey: str = None,
         timeout: int = 30,
         params: dict = None):
    # params : parametres de l'URL (?page=2&page_size=100), ajoutes par requests.
    # / params: URL query parameters, added by requests.
    fedow_domain = fedow_config.fedow_domain()
    now = f"{datetime.now().isoformat()}"

    if apikey is None:
        # Pour la création, on prend la clé api de Root. apikey est donné en arguement.
        # Si vide, on prend la clé du lieu du tenant
        apikey = fedow_config.get_fedow_place_admin_apikey()
    headers = {
        "Date": f"{now}",
        'Authorization': f'Api-Key {apikey}',
    }

    # Si un user est donné, on indique son wallet dans le header et on le signe avec now
    if user:
        # On signe le message
        message = f"{user.wallet.uuid}:{now}"
        signature = sign_message(
            message.encode('utf8'),
            user.get_private_key(),
        ).decode('utf-8')

        # Ici, on s'autovérifie :
        if not verify_signature(user.get_public_key(),
                                message.encode('utf8'),
                                signature):
            raise Exception("Signature auto verification failed")

        headers.update({
            "Wallet": f"{user.wallet.uuid}",
            "Signature": f"{signature}",
        })

    # Session partagée : la connexion reste ouverte pour l'appel suivant (voir plus haut).
    # timeout obligatoire : meme raison que _post (incident 2026-06-11).
    # / Shared session. Mandatory timeout: same reason as _post (2026-06-11 incident).
    request_fedow = SESSION_HTTP_VERS_FEDOW.get(
        f"https://{fedow_domain}/{path}/",
        headers=headers,
        params=params,
        verify=bool(not settings.DEBUG),
        timeout=timeout,
    )

    # TODO: Vérifier la signature de réponse FEDOW
    return request_fedow


class AssetFedow():
    def __init__(self, fedow_config: FedowConfig or None = None):
        self.fedow_config: FedowConfig = fedow_config
        if fedow_config is None:
            self.fedow_config = FedowConfig.get_solo()

    # def list(self):
    #     response_asset = _get(self.config, ['asset', ])
    #     if response_asset.status_code == 200:
    #         serialized_assets = AssetValidator(data=response_asset.json(), many=True)
    #         if serialized_assets.is_valid():
    #             return serialized_assets.validated_data
    #         logger.error(serialized_assets.errors)
    #         raise Exception(f"{serialized_assets.errors}")

    def retrieve_bank_deposits(self, asset: AssetFedowPublic):
        response = _get(self.fedow_config, path=f'asset/{asset.uuid}/retrieve_bank_deposits')
        if response.status_code == 200:
            serialized_transaction = TransactionValidator(data=response.json(), many=True)
            if serialized_transaction.is_valid():
                validated_data = serialized_transaction.validated_data
                return validated_data
            logger.error(serialized_transaction.errors)
            return serialized_transaction.errors
        else:
            logger.error(response.json())
            return response.status_code

    def total_by_place_with_uuid(self, uuid: uuid4 = None) -> dict:
        response_asset = _get(self.fedow_config, path=f'asset/{UUID(uuid)}/total_by_place_with_uuid')
        if not response_asset.status_code == 200:
            logger.warning(response_asset)
            raise Exception(f"{response_asset.status_code}")
        logger.info(response_asset.json())
        return response_asset.json()

    def retrieve(self, uuid: uuid4 = None):
        response_asset = _get(self.fedow_config, path=f'asset/{UUID(uuid)}/retrieve_membership_asset')

        if response_asset.status_code == 200:
            serialized_assets = AssetValidator(data=response_asset.json(), many=False)
            if serialized_assets.is_valid():
                return serialized_assets.validated_data
            logger.error(serialized_assets.errors)
            raise Exception(f"{serialized_assets.errors}")
        if response_asset.status_code == 404:
            # Pas forcément une anomalie : get_or_create_* s'en sert pour savoir s'il faut créer.
            # / Not necessarily an anomaly: get_or_create_* relies on it to know whether to create.
            logger.info(f"Asset {uuid} absent de Fedow (404)")
        else:
            logger.warning(f"Asset {uuid} : réponse Fedow inattendue {response_asset}")
        raise Exception(f"{response_asset.status_code}")

    def get_accepted_assets(self):
        response_asset = _get(self.fedow_config, path=f'asset/get_accepted_assets')
        if response_asset.status_code == 200:
            serialized_assets = AssetValidator(data=response_asset.json(), many=True)
            if serialized_assets.is_valid():
                return serialized_assets.validated_data
            logger.error(serialized_assets.errors)
            raise Exception(f"{serialized_assets.errors}")
        logger.warning(response_asset)
        raise Exception(f"{response_asset.status_code}")

    def cached_retrieve(self, uuid: uuid4 = None):
        try:
            return cache.get_or_set(f"asset_fedow_{uuid}", lambda: self.retrieve(uuid), 60 * 60 * 24)
        except Exception as e:
            logger.warning(f"cached_retrieve : {e} - fetch from fedow without cache.")
            return self.retrieve(uuid)

    def get_or_create_token_asset(self, asset: AssetFedowPublic):
        try:
            asset_serialized = self.retrieve(uuid=f"{asset.uuid}")
            return asset_serialized, False
        # Asset n'existe pas, on l'envoie
        except Exception as e:
            logger.info(f"Création de l'asset pour le produit {asset.name}")
            asset = {
                "uuid": f"{asset.uuid}",
                "name": f"{asset.name}",
                "currency_code": f"{asset.currency_code}".upper(),
                "category": f"{asset.category}",
                "created_at": timezone.now().isoformat()
            }
            response_asset = _post(self.fedow_config, path='asset/create_token_asset', data=asset)
            if response_asset.status_code == 201:
                serialized_assets = AssetValidator(data=response_asset.json(), many=False)
                if serialized_assets.is_valid():
                    return serialized_assets.validated_data, True
                logger.error(serialized_assets.errors)
                raise Exception(f"{serialized_assets.errors}")
            logger.error(response_asset)
            raise Exception(f"{response_asset.status_code} {response_asset.content}")

    def get_or_create_membership_asset(self, product: Product = None):
        try:
            asset_serialized = self.retrieve(uuid=f"{product.uuid}")
            return asset_serialized, False

        # Asset n'existe pas, on l'envoie
        except Exception as e:
            logger.info(f"Création de l'asset pour le produit {product.name}")
            asset = {
                "uuid": f"{product.pk}",
                "name": f"{product.name}",
                "currency_code": f"{product.name[:2]}{product.categorie_article[1:]}".upper(),
                "category": f"{product.fedow_category()}",
                "created_at": timezone.now().isoformat()
            }
            response_asset = _post(self.fedow_config, path='asset/create_membership_asset', data=asset)
            if response_asset.status_code == 201:
                serialized_assets = AssetValidator(data=response_asset.json(), many=False)
                if serialized_assets.is_valid():
                    return serialized_assets.validated_data, True
                logger.error(serialized_assets.errors)
                raise Exception(f"{serialized_assets.errors}")
            logger.error(response_asset)
            raise Exception(f"{response_asset.status_code} {response_asset.content}")

    def archive_asset(self, asset_uuid: UUID):
        response_archive_asset = _get(self.fedow_config, path=f'asset/{asset_uuid}/archive_asset')
        if response_archive_asset.status_code != 200:
            logger.error(f"archive_asset ERROR {response_archive_asset.status_code} {response_archive_asset.content}")
            raise Exception(
                f"archive_asset ERROR {response_archive_asset.status_code} {response_archive_asset.content}")
        logger.info("Asset archived")


class BadgeFedow():
    def __init__(self, fedow_config: FedowConfig or None = None):
        self.fedow_config: FedowConfig = fedow_config
        if not fedow_config:
            self.fedow_config = FedowConfig.get_solo()

    def badge_in(self, user, product):
        response_badge = _get(
            self.fedow_config,
            user=user,
            path=f'wallet/{product.uuid}/badge',
        )

        if not response_badge.status_code == 201:
            logger.error(f"badge_in ERRORS : {response_badge.status_code}")
            raise Exception(f"badge_in ERRORS : {response_badge.status_code}")

        transaction_serialized = TransactionValidator(data=response_badge.json())
        if transaction_serialized.is_valid():
            return transaction_serialized.validated_data
        else:
            logger.error(f"badge_in wallet_serialized transaction_serialized ERRORS : {transaction_serialized.errors}")
            raise Exception(f"badge_in transaction_serialized ERRORS : {transaction_serialized.errors}")


# La classe MembershipFedow a ete retiree : Lespass ne pousse plus les adhesions vers
# Fedow. Ce push existait pour que LaBoutik V1 lise l'adhesion sous forme de jeton SUB
# dans le wallet Fedow du porteur ; LaBoutik interroge desormais Lespass directement
# (`/api/v2/memberships/by-wallet/`), qui est la source de verite — c'est lui qui porte
# la deadline, donc la VALIDITE, que Fedow n'a jamais connue.
# L'asset d'adhesion, lui, reste declare a Fedow (AssetFedow.get_or_create_membership_asset,
# appele par BaseBillet.signals) : c'est par lui qu'un comptoir V1 peut encore VENDRE une
# adhesion, et que Fedow peut notifier Lespass d'une vente au comptoir (fedow_connect/views.py).
# / MembershipFedow was removed: Lespass no longer pushes memberships to Fedow. LaBoutik
#   now queries Lespass directly, which holds the deadline and therefore validity. The
#   membership ASSET is still declared to Fedow so a V1 counter can still SELL memberships.

class WalletFedow():
    def __init__(self, fedow_config):
        self.fedow_config: FedowConfig = fedow_config
        if not fedow_config:
            self.fedow_config = FedowConfig.get_solo()

    def local_asset_bank_deposit(self,
                                 user: TibilletUser = None,
                                 wallet_to_deposit: UUID = None,
                                 asset: AssetFedowPublic = None
                                 ):
        '''
        Remise en euro des tokens locaux en cas de remboursement par l'origin de l'asset ou par déclaration du wallet de destination.
        ex : une SSA qui fait des virements à tout ses producteurs
        ex : un festival qui déclare avoir bien reçu le virement de l'asset d'une association
        '''
        data = {
            "wallet_to_deposit": f"{UUID(wallet_to_deposit)}",
            "asset": f"{asset.uuid}",
        }

        # Prendre la clé du lieu permet de l'identifier sur fedow (request.place)
        fedow_config = FedowConfig.get_solo()
        apikey = fedow_config.get_fedow_place_admin_apikey()

        tr_reponse = _post(
            fedow_config=self.fedow_config,
            user=user,
            path='wallet/local_asset_bank_deposit',
            data=data,
            apikey=apikey,
        )
        if tr_reponse.status_code == 201:
            serialized_transaction = TransactionValidator(data=tr_reponse.json())
            if serialized_transaction.is_valid():
                validated_data = serialized_transaction.validated_data
                return validated_data
            logger.error(serialized_transaction.errors)
            raise Exception(f"{serialized_transaction.errors}")
        else:
            logger.error(tr_reponse.json())
            raise Exception(f"{tr_reponse.json()}")

    def global_asset_bank_stripe_deposit(self, payload: dict):
        '''
        Remise en euro des tokens.
        Arrive lorsque un virement stripe primaire vers le stripe connect du lieu
        pour un transfert des sommes correspondantes a articles vendu avec l'asset primaire.
        Check de la valeur des tokens primaire du wallet du lieu (place)
        On ajoute une transaction de type action "DEPOSIT" su montant du virement

        auth : même niveau de protection que create place. Seul le tenant ROOT peut demander cette action
        '''

        # Pour la création, on prend la clé "create_place_apikey" de Root
        fedow_config = FedowConfig.get_solo()
        # Prendre la clé du lieu permet de l'identifier sur fedow (request.place)
        apikey = fedow_config.get_fedow_place_admin_apikey()

        # On a besoin d'un user pour signer la requete. On prend le premier admin du lieu.
        admin = HumanUser.objects.filter(client_admin=connection.tenant).first()
        data = {
            "payload": payload,
        }
        request_bank_stripe_deposit = _post(fedow_config=self.fedow_config,
                                            user=admin,
                                            path='wallet/global_asset_bank_stripe_deposit',
                                            data=data, apikey=apikey)

        if request_bank_stripe_deposit.status_code == 208:
            logger.info(f"Fedow global_asset_bank_stripe_deposit HTTP_208_ALREADY_REPORTED")

        if not request_bank_stripe_deposit.ok:
            error_body = request_bank_stripe_deposit.text[:500]
            logger.error(
                f"Fedow global_asset_bank_stripe_deposit: "
                f"HTTP {request_bank_stripe_deposit.status_code} — {error_body}"
            )
            raise Exception(
                f"Fedow global_asset_bank_stripe_deposit: "
                f"HTTP {request_bank_stripe_deposit.status_code} — {error_body}"
            )

        try:
            response_data = request_bank_stripe_deposit.json()
        except ValueError:
            logger.error(
                f"Fedow global_asset_bank_stripe_deposit: reponse non-JSON — "
                f"status={request_bank_stripe_deposit.status_code} "
                f"body={request_bank_stripe_deposit.text[:500]}"
            )
            raise

        serialized_transaction = TransactionValidator(data=response_data)
        if serialized_transaction.is_valid():
            serialized_transaction = serialized_transaction  # tout le serialized_transaction plutôt que validated data pour récupérer l'objet FedowTransaction créé en DB
            return serialized_transaction
        raise Exception(f"{serialized_transaction.errors}")

    def get_total_fiducial_and_all_federated_token(self, user, use_cache=True) -> Decimal:
        # Lecture du wallet Fedow. Avec cache (10 s) pour les affichages courants ;
        # frais (sans cache) quand le solde va servir tout de suite a un paiement.
        # / Read the Fedow wallet. Cached (10s) for plain displays; fresh (no cache)
        # / when the balance is about to be used for a payment.
        if use_cache:
            serialized_wallet = self.cached_retrieve_by_signature(user).validated_data
        else:
            serialized_wallet = self.retrieve_by_signature(user).validated_data
        total_euro = 0

        # Prise en compte du tenant d'origine de la demande
        client: Client = connection.tenant
        fed_fid_assets = AssetFedowPublic.objects.filter(
            category=AssetFedowPublic.TOKEN_LOCAL_FIAT,
            federated_with=client,
        )
        uuid_fed_fid_assets = [asset.uuid for asset in fed_fid_assets]

        try:
            # Itération sur tous les tokens du wallet
            for token in serialized_wallet['tokens']:
                # fed : Stripe asset
                if token['asset_category'] == 'FED':
                    total_euro += token['value']
                elif token['asset_category'] == 'TLF':
                    # token local fidicaire avec pour origine le lieu
                    if token['asset']['place_origin']['uuid'] == self.fedow_config.fedow_place_uuid:
                        total_euro += token['value']
                    # token local fidicaire non origin mais fédéré
                    elif token['asset']['uuid'] in uuid_fed_fid_assets:
                        total_euro += token['value']

        except KeyError as e:
            logger.warning(f"get_total_fed_token : {e} - fetch from fedow without cache.")
        except Exception as e:
            logger.error(f"get_total_fed_token : {e}")
            raise e

        return total_euro

    def get_total_fed_token(self, user) -> Decimal:
        # Récupération du wallet mis en cache
        serialized_wallet = self.cached_retrieve_by_signature(user).validated_data
        total_fed = 0
        # Itération sur tout les tokens du wallet, on s'arrete lorsqu'on trouve le Token Fédéré
        try:
            for token in serialized_wallet['tokens']:
                if token['asset_category'] == 'FED':
                    total_fed = token['value']
                    break
        except KeyError as e:
            logger.warning(f"get_total_fed_token : {e} - fetch from fedow without cache.")
        except Exception as e:
            logger.error(f"get_total_fed_token : {e}")
            raise e

        return total_fed

    def get_total_fed_token_du_lieu(self, timeout: int = 5) -> int:
        """
        Le solde FED du portefeuille du lieu, en centimes, lu chez l'ancien Fedow.
        / The venue wallet's FED balance, in cents, read from the old Fedow.

        LOCALISATION : fedow_connect/fedow_api.py
        APPELÉE PAR : Administration/admin/tableau_de_bord.py (tableau de bord de l'admin)

        Fedow rend le portefeuille du lieu (`GET wallet/<uuid>/`, signé par la clé du
        lieu) avec tous ses tokens. On additionne ceux de la monnaie fédérée (FED).
        Rien n'est écrit en base : le JSON est lu tel quel, sans `WalletValidator`
        (qui crée le `Wallet` local s'il manque).
        / Fedow returns the venue wallet with all its tokens; FED ones are added up.
        Nothing is written: the JSON is read as is, without WalletValidator.

        `timeout` court : cet appel est fait à l'affichage d'une page. Fedow lent ou
        injoignable lève une exception, que l'appelant affiche.
        / Short timeout: called while rendering a page; errors are raised to the caller.

        :return: le solde FED du lieu en centimes (0 si le lieu n'a aucun token FED)
        """
        reponse_de_fedow = _get(
            self.fedow_config,
            path=f"wallet/{self.fedow_config.fedow_place_wallet_uuid}",
            timeout=timeout,
        )
        if reponse_de_fedow.status_code != 200:
            raise Exception(
                f"get_total_fed_token_du_lieu : Fedow répond {reponse_de_fedow.status_code}"
            )

        total_fed_en_centimes = 0
        for token in reponse_de_fedow.json()["tokens"]:
            if token["asset_category"] == AssetFedowPublic.STRIPE_FED_FIAT:
                total_fed_en_centimes += token["value"]
        return total_fed_en_centimes

    def cached_retrieve_by_signature(self, user):
        if not user.wallet:
            wallet = self.get_or_create_wallet(user)
        try:
            # get_or_set va toujours faire la fonction callable avant de vérifier le cache.
            # Solution : soit retirer les () dans le callable, soit utiliser cache.lambda
            serialized_wallet = cache.get_or_set(f"wallet_user_{user.wallet.uuid}",
                                                 lambda: self.retrieve_by_signature(user), 10)
        except KeyError as e:
            # Exception soulevé parfois : AttributeError: 'NoneType' object has no attribute 'recv'
            # A investiguer, peut être que l'écriture du cache est en concurence avec une autre écriture
            # réalisée en même temps, avec les requetes async
            logger.warning(f"cached_retrieve_by_signature : {e} - fetch from fedow without cache.")
            serialized_wallet = self.retrieve_by_signature(user)
        except Exception as e:
            logger.error(f"cached_retrieve_by_signature : {e}")
            raise e

        return serialized_wallet

    def retrieve_by_signature(self, user):
        response_link = _get(
            self.fedow_config,
            user=user,
            path=f'wallet/retrieve_by_signature',
        )

        if not response_link.status_code == 200:
            logger.error(f"retrieve_by_signature ERRORS : {response_link.status_code}")
            raise Exception(f"retrieve_by_signature ERRORS : {response_link.status_code}")

        wallet_serialized = WalletValidator(data=response_link.json())
        if wallet_serialized.is_valid():
            # On cache le resultat
            cache.set(f"wallet_user_{user.wallet.uuid}", wallet_serialized, 10)
            return wallet_serialized
        else:
            logger.error(f"retrieve_by_signature wallet_serialized ERRORS : {wallet_serialized.errors}")
            raise Exception(f"retrieve_by_signature wallet_serialized ERRORS : {wallet_serialized.errors}")

    def refund_fed_by_signature(self, user):
        response_refund_fed = _get(
            self.fedow_config,
            user=user,
            path=f'wallet/refund_fed_by_signature',
        )

        if not response_refund_fed.status_code == 202:
            logger.error(f"retrieve_by_signature ERRORS : {response_refund_fed.status_code}")
            return (response_refund_fed.status_code, response_refund_fed.json())

        wallet_serialized = WalletValidator(data=response_refund_fed.json())
        if wallet_serialized.is_valid():
            return response_refund_fed.status_code, wallet_serialized
        return (500, wallet_serialized.errors)

    def get_or_create_wallet(self, user: TibilletUser):
        email = user.email.lower()
        response_link = _post(self.fedow_config, user=user, path='wallet/get_or_create', data={
            "email": email,
            "public_pem": user.get_public_pem(),
        })

        if response_link.status_code in [200, 201]:
            # Création du wallet dans la base de donnée s'il n'existe pas
            if not user.wallet:
                user.wallet = Wallet.objects.get_or_create(
                    uuid=UUID(response_link.json()),
                    origin=connection.tenant,
                )[0]
                user.save()
                logger.info(f"user {uuid_court(user.pk)} tout neuf, on ajoute le wallet : {uuid_court(user.wallet.uuid)}")

            # Wallet existe déja et est lié à l'user, on compare avec celui envoyé par Fedow
            elif user.wallet.uuid != UUID(response_link.json()):
                raise Exception("Wallet and member mismatch")

            # Si c'est 201, c'est created :
            created = False if response_link.status_code == 200 else True
            return user.wallet, created

        raise Exception(f"Wallet FedowAPI create_from_email response : {response_link.status_code}")

    def get_federated_token_refill_checkout(self, user: TibilletUser):
        # Pour que le retour Fedow soit vérifié par un élément de signature créé lors de la demande
        wallet = user.wallet
        if not wallet:
            wallet, created = self.get_or_create_wallet(user)

        signer = TimestampSigner()
        signed_data = signer.sign({
            "origin_request_wallet": f"{wallet.uuid}"
        })
        response_checkout = _post(
            self.fedow_config,
            user=user,
            path=f'wallet/get_federated_token_refill_checkout',
            data={"lespass_signed_data": signed_data},
        )

        if response_checkout.status_code == 417:
            logger.warning("get_federated_token_refill_checkout. RETURN FEDOW : No stripe key provided on .env -> 417")
            return None

        if response_checkout.status_code != 202:
            logger.error(response_checkout.json())
            raise Exception(response_checkout.json())

        stripe_checkout_url = response_checkout.json()
        return stripe_checkout_url

    def retrieve_from_refill_checkout(self, user: TibilletUser, pk: uuid4):
        # Vérifie que le paiement stripe a bien été validé coté Fedow.
        response_checkout = _get(
            self.fedow_config,
            user=user,
            path=f'wallet/{pk}/retrieve_from_refill_checkout'
        )

        if response_checkout.status_code == 402:
            logger.warning(
                f"retrieve_from_refill_checkout - Checkout Stripe non paid : 402 - {response_checkout.json()}")
            return None

        if not response_checkout.status_code == 200:
            logger.error(
                f"retrieve_from_refill_checkout ERRORS : {response_checkout.status_code} - {response_checkout.json()}")
            raise Exception(
                f"retrieve_from_refill_checkout ERRORS : {response_checkout.status_code} - {response_checkout.json()}")

        wallet_serialized = WalletValidator(data=response_checkout.json())
        if not wallet_serialized.is_valid():
            logger.error(f"retrieve_by_signature wallet_serialized ERRORS : {wallet_serialized.errors}")
            raise Exception(f"retrieve_by_signature wallet_serialized ERRORS : {wallet_serialized.errors}")

        return wallet_serialized


class PlaceFedow():
    def __init__(self, fedow_config, admin=None):
        self.fedow_config: FedowConfig = fedow_config
        if not fedow_config:
            self.fedow_config = FedowConfig.get_solo()

        if not fedow_config.can_fedow():
            # Premier contact entre une nouvelle place (nouveau tenant) et Fedow
            self.create_place(admin=admin)

    def link_cashless_to_place(self, admin):
        link_response = _get(fedow_config=self.fedow_config,
                             user=admin,
                             path='place/link_cashless_to_place')

        if not link_response.status_code == 201:
            logger.error(f"link_cashless_to_place ERRORS : {link_response.status_code}")
            raise Exception(f"link_cashless_to_place ERRORS : {link_response.status_code}")

        rsa_cypher_message = link_response.json()['rsa_cypher_message']
        temp_key = rsa_decrypt_string(utf8_enc_string=rsa_cypher_message, private_key=admin.get_private_key())
        return temp_key

    def create_place(self, admin: TibilletUser = None, place_name=None):
        # Premier contact entre une nouvelle place (nouveau tenant) et Fedow
        # Se lance automatiquement si can_fedow() is false

        if any([
            self.fedow_config.fedow_place_uuid,
            self.fedow_config.fedow_place_wallet_uuid,
            self.fedow_config.fedow_place_admin_apikey,
        ]):
            raise Exception("Place already created")

        tenant = connection.tenant
        tenant_config = Configuration.get_solo()

        # Si on est en mode test/debug :
        if type(tenant) == FakeTenant and settings.DEBUG:
            logger.warning("FakeTenant in DEBUG mode")
            from Customers.models import Client
            tenant = Client.objects.get(schema_name='meta')
            tenant_domain = "test.tibillet.localhost"
        else:
            tenant_domain = tenant_config.domain()

        if place_name is None:
            place_name = tenant_config.organisation

        if admin is None:
            # Un seul admin lors de la création du lieu est présent.
            User: TibilletUser = get_user_model()
            admin = User.objects.filter(client_admin=tenant).first()

        # Pour la création, on prend la clé "create_place_apikey" de Root
        apikey = self.fedow_config.get_fedow_create_place_apikey()
        data = {
            'place_name': place_name,
            'place_domain': tenant_domain,
            'admin_email': admin.email,
            'admin_pub_pem': admin.get_public_pem(),
        }

        request_for_new_place = _post(fedow_config=self.fedow_config,
                                      user=admin,
                                      path='place',
                                      data=data, apikey=apikey)

        if request_for_new_place.status_code != 201:
            raise Exception(
                f"PlaceFedow Create : {request_for_new_place.status_code} : {request_for_new_place.content}")

        new_place_data = request_for_new_place.json()

        # Le wallet est créé par fedow, on récupère son uuid et on le créé ici.
        wallet = Wallet.objects.create(
            uuid=new_place_data['wallet'],
            origin=tenant,
        )

        self.fedow_config.wallet = wallet
        self.fedow_config.fedow_place_uuid = new_place_data['uuid']
        self.fedow_config.fedow_place_wallet_uuid = new_place_data['wallet']
        self.fedow_config.set_fedow_place_admin_apikey(new_place_data['key'])
        self.fedow_config.save()

        logger.info(f"Place and Fedow linked : wallet {new_place_data['wallet']}")


class NFCcardFedow():
    def __init__(self, fedow_config: FedowConfig or None = None):
        self.fedow_config: FedowConfig = fedow_config
        if fedow_config is None:
            # Bugfix : c'etait `self.config`, jamais lu -> NFCcardFedow() direct
            # crashait dans _get(self.fedow_config=None). / Bugfix: was `self.config`,
            # never read -> direct NFCcardFedow() crashed in _get(self.fedow_config=None).
            self.fedow_config = FedowConfig.get_solo()

    def retrieve_card_by_signature(self, user: TibilletUser):
        if not user.wallet:
            wallet_fedow = WalletFedow(self.fedow_config)
            wallet, created = wallet_fedow.get_or_create_wallet(user)

        response_get_card = _get(
            self.fedow_config,
            user=user,
            path=f'card/retrieve_card_by_signature',
        )

        if not response_get_card.status_code == 200:
            logger.error(f"retrieve_card_by_signature ERRORS : {response_get_card.status_code}")
            raise Exception(f"retrieve_card_by_signature ERRORS : {response_get_card.status_code}")

        card_serialized = CardValidator(data=response_get_card.json(), many=True)
        if card_serialized.is_valid():
            return card_serialized.validated_data
        else:
            logger.error(f"retrieve_card_by_signature card_serialized ERRORS : {card_serialized.errors}")
            raise Exception(f"retrieve_card_by_signature card_serialized ERRORS : {card_serialized.errors}")

    def lost_my_card_by_signature(self, user, number_printed):
        response_lost_my_card = _post(
            self.fedow_config,
            user=user,
            path=f'card/lost_my_card_by_signature',
            data={'number_printed': number_printed}
        )

        # warning et pas error : c'est l'appelant qui decide de la gravite
        # (voir BaseBillet.views.declarer_la_carte_perdue).
        # / warning, not error: the caller decides how serious it is.
        if response_lost_my_card.status_code == 404:
            logger.warning(f"lost_my_card_by_signature : carte {carte_courte(number_printed)} non liee a ce porteur (404)")
            raise CarteNonLieeAuPorteurChezFedow(
                f"lost_my_card_by_signature : carte {number_printed} non liee a ce porteur (404)"
            )
        if not response_lost_my_card.status_code == 200:
            logger.warning(f"lost_my_card_by_signature ERRORS : {response_lost_my_card.status_code}")
            raise Exception(f"lost_my_card_by_signature ERRORS : {response_lost_my_card.status_code}")
        return True

    def retrieve(self, tag_id: str, timeout: int = 30):
        """
        Recupere une carte NFC cote Fedow par son tag_id. Appelle la route
        standard CardAPI.retrieve (vue DRF non decoree -> GET card/{tag_id}/,
        cf. Fedow fedow_core/views.py:377, Card.objects.get(first_tag_id=pk)).
        Utilise par le kiosque (RefillWisePoseValidator.validate_tag_id) pour
        verifier qu'une carte existe avant de lancer une recharge TPE Stripe.
        Pas de header user : la place Lespass est de confiance (sans cashless
        RSA), l'Api-Key seule suffit cote Fedow (HasKeyAndPlaceSignature).
        / Retrieves an NFC card from Fedow by tag_id. Calls the plain (non
        @action-decorated) DRF retrieve route -> GET card/{tag_id}/. Used by
        the kiosk (RefillWisePoseValidator.validate_tag_id) to check a card
        exists before starting a Stripe terminal refill. No user header: the
        Lespass place is trusted (no cashless RSA), the Api-Key alone is
        enough on Fedow's side (HasKeyAndPlaceSignature).

        :param tag_id: identifiant hexadecimal 8 caracteres de la carte NFC.
        :param timeout: delai de connexion, puis de reponse, en secondes.
        :return: donnees validees de la carte (dict), dont qrcode_uuid et number_printed.
        :raises CarteInconnueDeFedow: carte absente de Fedow (404).
        :raises Exception: erreur HTTP ou de validation.
        """
        response_card = _get(
            self.fedow_config, path=f'card/{tag_id.upper()}', timeout=timeout
        )
        if response_card.status_code == 404:
            # Seul le 404 de Fedow veut dire « carte inconnue ». Fedow le renvoie en
            # JSON. Un 404 en texte ou en HTML vient du reverse-proxy, quand Fedow est
            # arrêté : c'est une panne, pas une carte inconnue.
            # / Only Fedow's own 404 (JSON) means "unknown card". A text/HTML 404
            # comes from the reverse proxy while Fedow is down: an outage.
            type_de_la_reponse = response_card.headers.get("Content-Type", "")
            reponse_json_de_fedow = type_de_la_reponse.startswith("application/json")
            if reponse_json_de_fedow:
                raise CarteInconnueDeFedow(f"Carte inconnue de Fedow : {carte_courte(tag_id)}")
            logger.error(
                f"NFCcardFedow.retrieve : 404 sans JSON ({type_de_la_reponse}), "
                f"Fedow injoignable derrière le proxy ?"
            )
            raise Exception(f"NFCcardFedow.retrieve ERRORS : 404 hors Fedow ({type_de_la_reponse})")
        if not response_card.status_code == 200:
            logger.error(f"NFCcardFedow.retrieve ERRORS : {response_card.status_code}")
            raise Exception(f"NFCcardFedow.retrieve ERRORS : {response_card.status_code}")

        serialized_card = CardValidator(data=response_card.json())
        if not serialized_card.is_valid():
            logger.error(serialized_card.errors)
            raise Exception(serialized_card.errors)

        return serialized_card.validated_data

    def refund(self,
               user_card_firstTagId: str = None,
               primary_card_fisrtTagId: str = None,
               void: bool = False):
        """
        Vide une carte sur l'ancien Fedow (route `card/refund`).
        / Empties a card on the old Fedow (`card/refund` route).

        LOCALISATION : fedow_connect/fedow_api.py

        L'ancien Fedow reprend les jetons de la carte qui viennent du lieu (monnaie
        locale TLF, jetons cadeau TNF) et la monnaie fédérée (FED). Il écrit une
        transaction REFUND par jeton repris, vers le portefeuille du lieu.
        Avec `void=True` (action VOID), il délie aussi la carte de son utilisateur.
        La carte primaire doit être une carte primaire du lieu connue de l'ancien Fedow.
        / The old Fedow takes back the venue's tokens (TLF, TNF) and the FED, one REFUND
        transaction per token. VOID also unlinks the card from its user.

        Repris du client de LaBoutik V1 (`NFCcard.refund` / `void`), SANS ses écritures
        en base : la caisse Lespass met elle-même la carte à jour (fedow_core/services.py,
        `rembourser_en_especes`).
        / Taken from the LaBoutik V1 client, WITHOUT its database writes.

        Toute réponse autre que 205 lève une exception : un résultat vide rendu en
        silence ferait croire la carte vidée sur l'ancien Fedow.
        / Any answer other than 205 raises: a silent empty result would look like success.

        APPELÉ PAR : laboutik/views.py, `_vider_la_carte_sur_l_ancien_fedow`.

        :param user_card_firstTagId: tag NFC de la carte à vider
        :param primary_card_fisrtTagId: tag NFC de la carte primaire du caissier
        :param void: True pour « vider et délier » (VOID), False pour vider (REFUND)
        :return: dict {
            "serialized_card": la carte après le vidage (données brutes),
            "before_refund_serialized_wallet": le portefeuille avant le vidage (brut),
            "serialized_transactions": les transactions REFUND, validées
                (`TransactionValidator`),
        }
        :raises Exception: réponse autre que 205, ou transactions invalides
        """
        # VID = vider et délier, RFD = vider (codes de `TransactionValidator`).
        # / VID = empty and unlink, RFD = empty.
        if void:
            action_demandee = TransactionValidator.VOID
        else:
            action_demandee = TransactionValidator.REFUND

        donnees_du_vidage = {
            "user_card_firstTagId": user_card_firstTagId.upper(),
            "primary_card_fisrtTagId": primary_card_fisrtTagId.upper(),
            "action": action_demandee,
        }
        reponse_du_vidage = _post(
            fedow_config=self.fedow_config,
            data=donnees_du_vidage,
            path='card/refund',
        )

        if reponse_du_vidage.status_code != 205:
            logger.error(
                f"NFCcardFedow.refund ERRORS : {reponse_du_vidage.status_code} "
                f"{reponse_du_vidage.content}"
            )
            raise Exception(
                f"card/refund refusé par l'ancien Fedow : {reponse_du_vidage.status_code}"
            )

        corps_de_la_reponse = reponse_du_vidage.json()
        transactions_validees = TransactionValidator(
            data=corps_de_la_reponse.get('serialized_transactions'),
            many=True,
        )
        if not transactions_validees.is_valid():
            logger.error(f"NFCcardFedow.refund transactions : {transactions_validees.errors}")
            raise Exception(
                f"card/refund : transactions invalides {transactions_validees.errors}"
            )

        return {
            "serialized_card": corps_de_la_reponse.get('serialized_card'),
            "before_refund_serialized_wallet": corps_de_la_reponse.get(
                'before_refund_serialized_wallet'
            ),
            "serialized_transactions": transactions_validees.validated_data,
        }

    def set_primary(self, tag_id: str, delete: bool = False):
        """
        Déclare une carte comme carte primaire du lieu sur l'ancien Fedow, ou la retire.
        / Declares a card as a primary card of the venue on the old Fedow, or withdraws it.

        LOCALISATION : fedow_connect/fedow_api.py

        L'ancien Fedow refuse un vidage signé par une carte qu'il ne connaît pas comme
        carte primaire du lieu. La même carte primaire sert aux deux Fedow : elle est donc
        déclarée là-bas à sa création, et retirée à sa suppression.
        / The old Fedow refuses an emptying signed by a card it does not know as a primary
        card of the venue: the same primary card is declared there, and withdrawn.

        Repris du client de LaBoutik V1 (`NFCcard.set_primary`). Réponses de l'ancien
        Fedow : 200 déclarée, 208 déjà déclarée, 205 retirée. Une carte inconnue de
        l'ancien Fedow donne une erreur 500 (le serveur ne gère pas son absence).
        / Taken from the LaBoutik V1 client. 200 declared, 208 already, 205 withdrawn.

        `delete` part en vrai booléen (corps JSON) : l'ancien Fedow le lit tel quel, et
        une chaîne « False » serait vraie pour lui.
        / `delete` is sent as a real boolean: the old Fedow reads it as is.

        APPELÉ PAR : laboutik/carte_primaire_ancien_fedow.py.

        :param tag_id: tag NFC de la carte (8 caractères hexadécimaux)
        :param delete: True pour retirer la carte, False pour la déclarer
        :raises Exception: réponse autre que 200, 205 ou 208, avec le code dans le message
        """
        donnees_de_la_declaration = {
            "first_tag_id": tag_id,
            "delete": delete,
        }
        reponse_de_la_declaration = _post(
            fedow_config=self.fedow_config,
            data=donnees_de_la_declaration,
            path='card/set_primary',
        )

        codes_acceptes = [200, 205, 208]
        if reponse_de_la_declaration.status_code not in codes_acceptes:
            logger.error(
                f"NFCcardFedow.set_primary ERRORS : {reponse_de_la_declaration.status_code} "
                f"{reponse_de_la_declaration.content}"
            )
            raise Exception(
                f"card/set_primary refusé par l'ancien Fedow : "
                f"{reponse_de_la_declaration.status_code}"
            )

        logger.info(
            f"NFCcardFedow.set_primary {carte_courte(tag_id)} (retrait : {delete}) : "
            f"{reponse_de_la_declaration.status_code}"
        )

    def card_tag_id_retrieve(self, card_number: str):
        response_qr = _get(self.fedow_config, path=f'card/{card_number}/card_tag_id_retrieve')
        if not response_qr.status_code == 200:
            return None

        serialized_card = QrCardValidator(data=response_qr.json())
        if not serialized_card.is_valid():
            logger.error(serialized_card.errors)
            raise Exception(serialized_card.errors)

        return serialized_card.validated_data

    def create(self, cartes: list, generation: int = 1):
        """
        Facade sur create_cards() : complete les cartes avec generation et is_primary.
        / Facade over create_cards(): fills in generation and is_primary.

        LOCALISATION : fedow_connect/fedow_api.py

        Sert aux fixtures de dev (cartes du simulateur NFC), qui ne connaissent
        que les trois identifiants d'une carte. Appelants :
        Administration/management/commands/demo_data_v2.py et
        tests/pytest/test_wallet_carte_fedow_integration.py.
        / Used by dev fixtures which only know a card's three identifiers.

        La generation vaut 1 par defaut. L'admin des cartes, lui, appelle
        directement create_cards() avec la generation du Detail choisi : Fedow
        cree un Origin par (place, generation), et se tromper de generation ferait
        diverger les deux bases en silence.
        / Generation defaults to 1. The card admin calls create_cards() directly
        with the chosen Detail's generation: Fedow creates one Origin per
        (place, generation), and a wrong generation would silently diverge the
        two databases.

        :param cartes: liste de dicts {first_tag_id, qrcode_uuid, number_printed}
        :param generation: numero de generation cote Fedow (defaut 1)
        :return: True si les cartes sont creees.
        """
        cartes_completes = [
            {
                "first_tag_id": carte["first_tag_id"],
                "qrcode_uuid": carte["qrcode_uuid"],
                "number_printed": carte["number_printed"],
                "generation": generation,
                "is_primary": False,
            }
            for carte in cartes
        ]
        return self.create_cards(cartes_completes)

    def card_number_retrieve(self, card_number: str):
        """
        Lit une carte chez Fedow par son numéro imprimé.
        / Reads a card on Fedow by its printed number.

        LOCALISATION : fedow_connect/fedow_api.py

        Seul le 404 en JSON veut dire « carte inconnue ». Un 404 en texte ou en HTML
        vient du reverse-proxy, quand Fedow est arrêté : c'est une panne.
        / Only a JSON 404 means "unknown card"; an HTML 404 comes from the proxy.

        :param card_number: numéro imprimé (8 caractères hexadécimaux)
        :return: dict (wallet_uuid, is_wallet_ephemere, origin), ou None si inconnue
        :raises Exception: Fedow en panne, ou réponse illisible
        """
        response_qr = _get(self.fedow_config, path=f'card/{card_number}/card_number_retrieve')
        type_de_la_reponse = response_qr.headers.get("Content-Type", "")
        carte_inconnue_de_fedow = (
            response_qr.status_code == 404
            and type_de_la_reponse.startswith("application/json")
        )
        if carte_inconnue_de_fedow:
            return None
        if response_qr.status_code != 200:
            raise Exception(
                f"card_number_retrieve : {response_qr.status_code} ({type_de_la_reponse})"
            )

        serialized_card = QrCardValidator(data=response_qr.json())
        if not serialized_card.is_valid():
            logger.error(serialized_card.errors)
            raise Exception(serialized_card.errors)

        return serialized_card.validated_data

    def create_cards(self, cards_data: list):
        """
        Cree des cartes NFC chez Fedow (endpoint signe par la place).
        / Creates NFC cards on Fedow (place-signed endpoint).

        LOCALISATION : fedow_connect/fedow_api.py

        Appelle l'endpoint Fedow CardAPI.create (POST 'card'). La requete est
        authentifiee par la cle API de la place du tenant (HasKeyAndPlaceSignature),
        comme get_or_create_token_asset : pas besoin de header user.
        Fedow attend une LISTE de cartes et cree l'Origin automatiquement depuis
        la place signataire (une seule generation par requete).
        Sert a fabriquer des cartes ephemeres (sans utilisateur) pour les tests
        et le seed de demo.
        / Calls Fedow's CardAPI.create (POST 'card'), authenticated by the
        tenant place API key (no user header). Fedow expects a LIST of cards and
        auto-creates the Origin from the signing place (one generation per request).

        ATTENTION — le 409 de Fedow ne se declenche jamais. Fedow ne renvoie 409
        que si l'erreur porte sur la cle 'uuid' (cf. Fedow fedow_core/views.py).
        Or Card.uuid est la cle primaire : DRF la met en read_only, donc aucun
        validateur d'unicite ne s'y applique. Un doublon reel porte sur
        first_tag_id, qrcode_uuid ou number_printed, et produit un 400.
        / WARNING — Fedow's 409 is dead code. It only fires when the error is on
        the 'uuid' key, but Card.uuid is the primary key (read_only in DRF), so
        it never carries a unique error. A real duplicate yields a 400.

        :param cards_data: liste de dict avec les cles first_tag_id,
            complete_tag_id_uuid, qrcode_uuid, number_printed, generation, is_primary.
        :return: True si les cartes sont creees (201).
        :raises Exception: message d'erreur de Fedow (400 = doublon ou donnee invalide).
        """
        # _post signe avec la cle de la place (apikey du lieu du tenant).
        # / _post signs with the place key (tenant place api key).
        response_creation = _post(self.fedow_config, path='card', data=cards_data)

        # 201 = creees. On garde 409 par prudence si Fedow corrige un jour sa vue.
        # / 201 = created. 409 kept in case Fedow ever fixes its view.
        if response_creation.status_code in (201, 409):
            return True

        # Le corps du 400 porte le detail utile. Fedow renvoie une liste (une
        # entree par carte envoyee) de dicts {nom_du_champ: [messages]}. On en
        # extrait les phrases pour que l'admin affiche un texte lisible plutot
        # qu'un objet bytes.
        # / The 400 body carries the useful detail: a list (one entry per card
        # sent) of {field_name: [messages]} dicts. Extract the sentences so the
        # admin shows readable text instead of a raw bytes object.
        logger.error(
            f"create_cards : {response_creation.status_code} {response_creation.content}"
        )

        messages_d_erreur = []
        try:
            erreurs_par_carte = response_creation.json()
            for erreurs_d_une_carte in erreurs_par_carte:
                for messages_du_champ in erreurs_d_une_carte.values():
                    messages_d_erreur.extend(messages_du_champ)
        except Exception:
            # Reponse non-JSON (500, page d'erreur nginx...) : on garde le texte.
            # / Non-JSON response: keep the raw text.
            messages_d_erreur = [response_creation.text[:200]]

        raise Exception(" ".join(messages_d_erreur))

    def qr_retrieve(self, qrcode_uuid: uuid4):
        # On vérifie que l'uuid soit bien un uuid :
        checked_uuid = uuid.UUID(str(qrcode_uuid))
        response_qr = _get(self.fedow_config, path=f'card/{checked_uuid}/qr_retrieve')
        if not response_qr.status_code == 200:
            return None

        serialized_card = QrCardValidator(data=response_qr.json())
        if not serialized_card.is_valid():
            logger.error(serialized_card.errors)
            raise Exception(serialized_card.errors)

        return serialized_card.validated_data

    def linkwallet_card_number(self, user: TibilletUser = None, card_number: str = None):
        response_link = _post(
            fedow_config=self.fedow_config,
            user=user,
            data={
                "wallet": f"{user.wallet.uuid}",
                "card_number": f"{card_number}",
            },
            path='wallet/linkwallet_card_number',
        )

        if response_link.status_code != 200:
            # warning et pas error : un refus peut etre benin (carte deja liee a ce membre,
            # double envoi). C'est l'appelant qui decide de la gravite : voir
            # lier_la_carte_par_numero (QrcodeCashless/services.py) et laboutik/views.py (caisse).
            # / warning, not error: the caller decides how serious a refusal is.
            logger.warning(f"linkwallet_card_number : {response_link.status_code} {response_link.json()}")
            raise Exception(f"linkwallet_card_number : {response_link.status_code} {response_link.json()}")

        validated_card = CardValidator(data=response_link.json())
        if not validated_card.is_valid():
            logger.error(validated_card.errors)
            raise Exception(validated_card.errors)

        return validated_card.validated_data

    def linkwallet_cardqrcode(self, user: TibilletUser = None, qrcode_uuid: uuid4 = None):
        checked_uuid = uuid.UUID(str(qrcode_uuid))

        response_link = _post(
            fedow_config=self.fedow_config,
            user=user,
            data={
                "wallet": f"{user.wallet.uuid}",
                "card_qrcode_uuid": f"{checked_uuid}",
            },
            path='wallet/linkwallet_cardqrcode',
        )

        if response_link.status_code != 200:
            # Cas géré par l'appelant (BaseBillet.views.ScanQrCode.link affiche un message
            # utilisateur) : QR inconnu de Fedow, carte non activée, etc. → warning plutôt
            # qu'error, pour ne pas remonter dans Sentry une situation utilisateur normale.
            # / Handled by the caller (a user message is shown): unknown QR, card not
            # activated… → warning, not error, to avoid Sentry noise on a normal user case.
            logger.warning(f"linkwallet_cardqrcode : {response_link.status_code} {response_link.json()}")
            return False

        validated_card = CardValidator(data=response_link.json())
        if not validated_card.is_valid():
            logger.error(validated_card.errors)
            return False

        return validated_card.validated_data


class FederationFedow():
    def __init__(self, fedow_config: FedowConfig or None = None):
        self.fedow_config: FedowConfig = fedow_config
        if fedow_config is None:
            self.config = FedowConfig.get_solo()

    def create_fed(self, user=None, asset=None, place_added_uuid=None, place_origin_uuid=None):
        response_fed = _post(
            fedow_config=self.fedow_config,
            user=user,
            data={
                "place_origin": f"{place_origin_uuid}",
                "place_added": f"{place_added_uuid}",
                "asset": f"{asset.uuid}",
                "name": f"{asset.name}",
            },
            path='federation',
        )
        if response_fed.status_code == 200:
            return response_fed.json()

        logger.error(response_fed.json())
        raise Exception(response_fed.json())


class TransactionFedow():
    def __init__(self, fedow_config: FedowConfig or None = None):
        self.fedow_config: FedowConfig = fedow_config
        if fedow_config is None:
            self.config = FedowConfig.get_solo()

    def retrieve(self, uuid):
        response = _get(self.fedow_config, path=f'transaction/{uuid}')
        if response.status_code == 200:
            serialized_transaction = TransactionValidator(data=response.json())
            if serialized_transaction.is_valid():
                validated_data = serialized_transaction.validated_data
                return validated_data
            logger.error(serialized_transaction.errors)
            return serialized_transaction.errors
        else:
            logger.error(response.json())
            return response.status_code

    def get_from_hash(self, hash_fedow: str = None):
        response_hash = _get(self.fedow_config, path=f'transaction/{hash_fedow}/get_from_hash')
        if response_hash.status_code == 200:
            serialized_transaction = TransactionValidator(data=response_hash.json())
            if serialized_transaction.is_valid():
                validated_data = serialized_transaction.validated_data
                return validated_data
            logger.error(serialized_transaction.errors)
            return serialized_transaction.errors

        else:
            logger.error(response_hash.json())
            return response_hash.status_code

    def paginated_list_by_wallet_signature(self, user, page: int = None, page_size: int = None):
        # Sans page ni page_size : la premiere page de Fedow (10 transactions, les plus recentes).
        # page_size : 100 au maximum cote Fedow.
        # / Without page/page_size: Fedow's first page (10 most recent). page_size max is 100.
        parametres_de_l_url = {}
        if page:
            parametres_de_l_url['page'] = page
        if page_size:
            parametres_de_l_url['page_size'] = page_size

        response_link = _get(
            self.fedow_config,
            user=user,
            path=f'transaction/paginated_list_by_wallet_signature',
            params=parametres_de_l_url,
        )

        if not response_link.status_code == 200:
            logger.error(f"paginated_list_by_wallet_signature ERRORS : {response_link.status_code}")
            raise Exception(f"paginated_list_by_wallet_signature ERRORS : {response_link.status_code}")

        paginated_transactions_serialized = PaginatedTransactionValidator(data=response_link.json())

        if paginated_transactions_serialized.is_valid():
            return paginated_transactions_serialized
        else:
            logger.error(f"retrieve_by_signature wallet_serialized ERRORS : {paginated_transactions_serialized.errors}")
            raise Exception(
                f"retrieve_by_signature wallet_serialized ERRORS : {paginated_transactions_serialized.errors}")

    def to_place_from_qrcode(self,
                             user: TibilletUser = None,
                             amount: int = None,
                             asset_type: uuid4 = None,  # peut être EURO, CADEAU, etc ....
                             comment: str = None,
                             metadata: json = None,
                             ):

        if not user.wallet:
            wallet_fedow = WalletFedow(self.fedow_config)
            user.wallet, created = wallet_fedow.get_or_create_wallet(user)
        # Transaction depuis une carte cashless vers un lieu

        transaction_w2w = {
            "amount": amount,
            "sender": f"{user.wallet.uuid}",
            "receiver": f"{self.fedow_config.wallet.uuid}",
            "asset_type": f"{asset_type}",
            "comment": comment,
            "metadata": metadata,
        }
        response_w2w = _post(
            fedow_config=self.fedow_config,
            user=user,
            data=transaction_w2w,
            path='transaction/qrcodescanpay')

        if response_w2w.status_code == 201:
            serialized_transaction = TransactionValidator(data=response_w2w.json(), many=True)

            if serialized_transaction.is_valid():
                logger.info(f"retrieve_by_signature : {response_w2w.status_code} : {response_w2w.content}")
                # On mets à jour le wallet du user:
                wallet_fedow = WalletFedow(self.fedow_config)
                wallet_fedow.retrieve_by_signature(user)
                return serialized_transaction.validated_data

            logger.error(serialized_transaction.errors)
            raise Exception(response_w2w.json())

        else:
            logger.error(response_w2w.json())
            raise Exception(response_w2w.json())

    def to_place(self,
                 amount: int = None,
                 asset: uuid4 = None,
                 wallet: uuid4 = None,
                 user_card_firstTagId: str = None,
                 primary_card_fisrtTagId: str = None,
                 comment: str = None,
                 metadata: dict = None,
                 ):
        """
        Débite une carte au profit du lieu, par la carte du client et une carte primaire
        du lieu (route `POST transaction/`, action SALE de l'ancien Fedow).
        / Debits a card in favour of the venue, through the customer card and a venue
        primary card (`POST transaction/`, SALE action).

        LOCALISATION : fedow_connect/fedow_api.py

        Aucune signature de personne : la clé API du lieu suffit (place Lespass de
        confiance). La carte peut donc être liée à une personne ou anonyme (portefeuille
        éphémère). L'ancien Fedow contrôle lui-même :
        - que la carte primaire est une carte primaire de ce lieu ;
        - que la monnaie est acceptée par le lieu ;
        - que le portefeuille débité est celui de la carte, et qu'il a assez de jetons.
        Une transaction pour UNE monnaie : pas de cascade côté serveur.
        / No person signature: the venue API key is enough. One transaction for ONE
        currency, no server-side cascade. The old Fedow checks the primary card, the
        accepted currency, the card's wallet and its balance.

        Repris du client de LaBoutik V1 (`TransactionFedow.to_place`).
        / Taken from the LaBoutik V1 client.

        APPELÉ PAR : laboutik/views.py, `_debiter_legacy`.

        :param amount: montant en centimes (int)
        :param asset: uuid de la monnaie débitée (le FED)
        :param wallet: uuid du portefeuille de la carte, lu dans sa fiche
        :param user_card_firstTagId: tag NFC de la carte du client
        :param primary_card_fisrtTagId: tag NFC de la carte primaire du lieu
        :param comment: texte libre
        :param metadata: dict (traçabilité, ex. uuid de la vente)
        :return: la transaction, validée par `TransactionValidator`
        :raises Exception: réponse autre que 201, ou transaction invalide
        """
        transaction_w2w = {
            "amount": amount,
            "sender": f"{wallet}",
            "receiver": f"{self.fedow_config.fedow_place_wallet_uuid}",
            "asset": f"{asset}",
            "comment": comment,
            "metadata": metadata,
            "user_card_firstTagId": f"{user_card_firstTagId}".upper(),
            "primary_card_fisrtTagId": f"{primary_card_fisrtTagId}".upper(),
        }
        reponse_du_debit = _post(
            fedow_config=self.fedow_config,
            data=transaction_w2w,
            path='transaction',
        )

        if reponse_du_debit.status_code != 201:
            logger.error(
                f"TransactionFedow.to_place ERRORS : {reponse_du_debit.status_code} "
                f"{reponse_du_debit.content}"
            )
            raise Exception(
                f"transaction refusée par l'ancien Fedow : {reponse_du_debit.status_code} "
                f"{reponse_du_debit.content}"
            )

        transaction_validee = TransactionValidator(data=reponse_du_debit.json())
        if not transaction_validee.is_valid():
            logger.error(f"TransactionFedow.to_place : {transaction_validee.errors}")
            raise Exception(f"transaction invalide : {transaction_validee.errors}")
        return transaction_validee.validated_data

    def list_by_asset(self,
                            asset: AssetFedowPublic = None,
                            start_date: datetime = None,
                            end_date: datetime = None,
                            user: TibilletUser = None
                            ):

        response = _post(
            fedow_config=self.fedow_config,
            user=user,
            data={
                "asset_uuid": f"{asset.uuid}",
                "start_date": f"{start_date}",
                "end_date": f"{end_date}",
            },
            path='transaction/list_by_asset')

        if response.status_code == 200:
            serialized_transaction = TransactionValidator(data=response.json(), many=True)
            if serialized_transaction.is_valid():
                return serialized_transaction.validated_data
            logger.error(serialized_transaction.errors)
            raise Exception(response.json())
        else:
            logger.error(response.json())
            raise Exception(response.json())



    def refill_from_lespass_to_user_wallet(self,
                                           user: TibilletUser = None,
                                           amount: int = None,
                                           asset: AssetFedowPublic = None,
                                           metadata: json = None,
                                           ):
        """
        Send tokens from current place wallet to the given user wallet for specified asset.
        Amount is expected in raw integer units as Fedow expects (like cents or token base unit).
        """
        if not user.wallet:
            wallet_fedow = WalletFedow(self.fedow_config)
            user.wallet, created = wallet_fedow.get_or_create_wallet(user)

        if not isinstance(amount, int) or amount < 0:
            raise Exception("Amount must be an positive integer")
        if not isinstance(asset, AssetFedowPublic):
            raise Exception("asset must be an Asset object")

        transaction = {
            "amount": amount,
            "sender": f"{self.fedow_config.fedow_place_wallet_uuid}",
            "receiver": f"{user.wallet.uuid}",
            "asset": f"{asset.uuid}",
            "metadata": metadata,
        }
        response = _post(
            fedow_config=self.fedow_config,
            user=user,
            data=transaction,
            path='transaction/refill_from_lespass_to_user_wallet')

        if response.status_code == 201:
            serialized_transaction = TransactionValidator(data=response.json())
            if serialized_transaction.is_valid():
                # Update wallet cache
                wallet_fedow = WalletFedow(self.fedow_config)
                wallet_fedow.retrieve_by_signature(user)
                return serialized_transaction.validated_data
            logger.error(serialized_transaction.errors)
            raise Exception(response.json())
        else:
            logger.error(response.json())
            raise Exception(response.json())


# from fedow_connect.fedow_api import FedowAPI
class FedowAPI():
    def __init__(self, fedow_config: FedowConfig = None, admin=None):
        self.fedow_config = fedow_config
        if fedow_config is None:
            self.fedow_config = FedowConfig.get_solo()

        self.wallet = WalletFedow(fedow_config=self.fedow_config)
        self.place = PlaceFedow(fedow_config=self.fedow_config, admin=admin)
        self.asset = AssetFedow(fedow_config=self.fedow_config)
        self.transaction = TransactionFedow(fedow_config=self.fedow_config)
        self.NFCcard = NFCcardFedow(fedow_config=self.fedow_config)
        self.badge = BadgeFedow(fedow_config=self.fedow_config)
        self.federation = FederationFedow(fedow_config=self.fedow_config)

    def handshake(self):
        pass
