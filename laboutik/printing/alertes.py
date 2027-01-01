"""
Alerte « ticket non imprime » sur l'ecran des caisses.
/ "Ticket not printed" alert on the POS screens.

LOCALISATION : laboutik/printing/alertes.py

FLUX :
Ce module -> group Redis -> LaboutikConsumer.notification -> swap hors bande dans
#alerte-impression (laboutik/templates/laboutik/views/common_user_interface.html).

Seul l'ecran qui a demande le ticket est prevenu, tablette ou navigateur, pour un ticket
client comme pour une commande. Un ecran hors ligne ne recoit pas l'alerte.
/ Only the screen that asked for the ticket is alerted. An offline one gets nothing.
"""

import logging

from laboutik.printing.base import nom_du_groupe_d_alerte_de_l_ecran
from wsocket.broadcast import broadcast_html

logger = logging.getLogger(__name__)


def alerter_l_ecran(schema_name, ecran, noms_des_imprimantes, nom_de_la_table=""):
    """
    Affiche l'alerte sur l'ecran de caisse qui a demande le ticket.
    / Shows the alert on the POS screen that asked for the ticket.

    :param schema_name: nom du schema du lieu
    :param ecran: identifiant_de_l_ecran() de la demande. None si elle ne vient pas d'un
        ecran (appel par cle d'API) : l'echec est alors seulement journalise.
    :param noms_des_imprimantes: liste des noms des imprimantes en echec
    :param nom_de_la_table: la table de la commande, vide pour un ticket client
    """
    if not ecran:
        logger.warning(
            f"[PRINT] Ticket non imprime sur {', '.join(noms_des_imprimantes)}, "
            f"demande sans ecran : aucune caisse a prevenir"
        )
        return
    # Une alerte qui echoue ne masque pas l'erreur d'impression : elle est journalisee.
    # / A failing alert must not hide the printing error: it is logged.
    try:
        broadcast_html(
            group_name=nom_du_groupe_d_alerte_de_l_ecran(schema_name, ecran),
            template_name="laboutik/partial/hx_alerte_impression.html",
            context={
                "nom_de_la_table": nom_de_la_table,
                "noms_des_imprimantes": ", ".join(noms_des_imprimantes),
            },
            message_type="notification",
        )
    except Exception as erreur_de_l_alerte:
        logger.error(f"[PRINT] Alerte non envoyee : {erreur_de_l_alerte}")
