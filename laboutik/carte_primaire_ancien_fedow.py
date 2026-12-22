"""
Déclarer une carte primaire à l'ancien Fedow, ou l'en retirer.
/ Declare a primary card to the old Fedow, or withdraw it.

LOCALISATION : laboutik/carte_primaire_ancien_fedow.py

Le système est hybride : la MÊME carte primaire sert au Fedow local et à l'ancien Fedow.
L'ancien Fedow refuse un vidage signé par une carte qu'il ne connaît pas comme carte
primaire du lieu (« Primary card must be in place primary cards »). Une carte primaire
est donc déclarée là-bas à sa création, et retirée à sa suppression, comme dans
LaBoutik V1. Seulement si le lieu est relié à l'ancien Fedow.
/ The same primary card serves both Fedow servers: it is declared to the old Fedow when
created, and withdrawn when deleted, only when the venue is linked.

Une carte primaire est la carte du compte d'un responsable de caisse
(laboutik.ResponsableCaisse).

APPELS EXPLICITES, JAMAIS PAR UN SIGNAL. Qui appelle :
- l'admin des responsables de caisse (Administration/admin/laboutik.py) : chaque
  enregistrement déclare la carte du compte, la suppression (unitaire ou groupée) la
  retire ;
- l'ouverture de la caisse par la liste (laboutik/views.py) : une carte liée au compte
  après la création du responsable doit pouvoir signer ;
- la liaison d'une carte à une personne responsable de caisse, depuis l'admin ou par QR
  code (QrcodeCashless/services.py, `terminer_la_liaison_de_la_carte`) ;
- la commande `create_test_pos_data`, quand elle crée le responsable du simulateur ;
- la commande de rattrapage `declarer_cartes_primaires_ancien_fedow`.
« Vider et délier » à la caisse n'appelle rien : le VOID de l'ancien Fedow retire déjà
lui-même le lien primaire, et la carte détachée du compte n'est plus primaire en local.
/ Explicit calls only, never a signal.

Toutes les fonctions sont synchrones : l'appelant voit l'échec tout de suite.
/ All functions are synchronous: the caller sees the failure right away.
"""

import logging

from fedow_connect.fedow_api import FedowAPI
from fedow_connect.models import FedowConfig

from TiBillet.identifiants_pour_les_logs import carte_courte, uuid_court

logger = logging.getLogger(__name__)


def declarer_la_carte_primaire_a_l_ancien_fedow(carte):
    """
    Déclare la carte comme carte primaire du lieu sur l'ancien Fedow.
    / Declares the card as a primary card of the venue on the old Fedow.

    FLUX :
    1. Lieu non relié à l'ancien Fedow : rien à faire (le client n'est pas créé).
    2. On lit d'abord la carte sur l'ancien Fedow. Une carte qu'il ne connaît pas lève
       `CarteInconnueDeFedow` (réponse 404). Sans cette lecture, `card/set_primary`
       répondrait une erreur 500 impossible à distinguer d'une panne.
    3. On la déclare (`card/set_primary`, `delete=False`) : 200 déclarée, 208 déjà
       déclarée.

    :param carte: CarteCashless de la carte primaire
    :return: True si la carte a été déclarée, False si le lieu n'est pas relié
    :raises CarteInconnueDeFedow: l'ancien Fedow ne connaît pas la carte
    :raises Exception: l'ancien Fedow refuse ou ne répond pas (le code est dans le message)
    """
    lieu_relie_a_l_ancien_fedow = FedowConfig.get_solo().can_fedow()
    if not lieu_relie_a_l_ancien_fedow:
        return False

    client_de_l_ancien_fedow = FedowAPI()
    client_de_l_ancien_fedow.NFCcard.retrieve(carte.tag_id)
    client_de_l_ancien_fedow.NFCcard.set_primary(carte.tag_id, delete=False)
    logger.info(f"Carte primaire {carte_courte(carte.tag_id)} déclarée à l'ancien Fedow.")
    return True


def declarer_la_carte_du_responsable_sans_bloquer(responsable):
    """
    Déclare la carte du responsable à l'ancien Fedow. Ne lève jamais d'exception.
    / Declares the manager's card to the old Fedow. Never raises.

    LOCALISATION : laboutik/carte_primaire_ancien_fedow.py

    APPELÉE PAR :
    - l'ouverture de la caisse PAR LA LISTE (laboutik/views.py) ;
    - la liaison d'une carte (QrcodeCashless/services.py,
      `terminer_la_liaison_de_la_carte`).

    La carte d'un responsable peut être liée APRÈS la création du responsable (ou
    remplacée après une perte). Sans cette déclaration, l'ancien Fedow refuse les
    débits FED et les vidages qu'elle signe. La déclaration est idempotente
    (réponse 208 si déjà faite).
    Une erreur part dans le journal, elle ne bloque pas l'appelant.
    Le badge, lui, ne déclare rien : une carte posée que Fedow ne confirme pas
    (carte perdue, VOID) doit être refusée.
    / Idempotent, never blocks. The badge path never declares: an unconfirmed tapped
      card must be refused.

    :param responsable: ResponsableCaisse
    :return: False si le responsable n'a pas de carte ici, ou si l'ancien Fedow a refusé
        ou ne répond pas. True sinon (lieu non relié compris : rien à déclarer).
    """
    carte_du_responsable = responsable.carte_primaire()
    if carte_du_responsable is None:
        return False
    try:
        declarer_la_carte_primaire_a_l_ancien_fedow(carte_du_responsable)
    except Exception as erreur_de_l_ancien_fedow:
        logger.error(
            f"Carte {carte_courte(carte_du_responsable.number)} "
            f"du responsable {uuid_court(responsable.uuid)} non déclarée à l'ancien Fedow : "
            f"{type(erreur_de_l_ancien_fedow).__name__} {erreur_de_l_ancien_fedow}"
        )
        return False
    return True


def retirer_la_carte_primaire_de_l_ancien_fedow(carte):
    """
    Retire la carte des cartes primaires du lieu sur l'ancien Fedow.
    / Withdraws the card from the venue's primary cards on the old Fedow.

    Lieu non relié : rien à faire (le client n'est pas créé).
    Réponse attendue : 205. Une carte inconnue de l'ancien Fedow donne une erreur 500.
    / Unlinked venue: nothing to do. Expected answer: 205.

    :param carte: CarteCashless de la carte primaire
    :return: True si la carte a été retirée, False si le lieu n'est pas relié
    :raises Exception: l'ancien Fedow refuse ou ne répond pas (le code est dans le message)
    """
    lieu_relie_a_l_ancien_fedow = FedowConfig.get_solo().can_fedow()
    if not lieu_relie_a_l_ancien_fedow:
        return False

    client_de_l_ancien_fedow = FedowAPI()
    client_de_l_ancien_fedow.NFCcard.set_primary(carte.tag_id, delete=True)
    logger.info(f"Carte primaire {carte_courte(carte.tag_id)} retirée de l'ancien Fedow.")
    return True
