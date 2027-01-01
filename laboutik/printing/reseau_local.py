"""
Envoi d'un ticket a une imprimante du reseau local, par la tablette.
/ Sends a ticket to a local network printer, through the tablet.

LOCALISATION : laboutik/printing/reseau_local.py

LE SERVEUR NE VOIT PAS LE RESEAU DU LIEU. Il est sur internet, l'imprimante est derriere
la box. C'est donc la tablette qui a fait la vente qui se connecte a l'imprimante.

FLUX :
1. Un backend (sunmi_lan.py, escpos_reseau.py) prepare les octets exacts a envoyer.
2. envoyer_par_la_tablette() les pousse au terminal qui a demande le ticket
   (`ticket_data["terminal_uuid"]`).
3. ImpressionReseauConsumer (wsocket/consumers.py) les transmet a la tablette.
4. laboutik/static/js/impressionReseauLocal.js les donne au plugin Android
   ImprimanteReseauPlugin, qui ouvre la connexion TCP.
   Un appareil sans ce plugin (un Raspberry Pi) ne peut pas imprimer : il passe a l'etape 5.
5. Si le ticket ne sort pas, la tablette le dit au consumer, qui affiche l'alerte
   (laboutik/printing/alertes.py).

« ok » veut donc dire ici : « confie a la tablette », pas « imprime ».
/ The server cannot see the venue's network: the tablet connects to the printer. "ok"
means "handed to the tablet", not "printed"; the tablet reports failures.
"""

import base64
import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import connection
from django.utils import timezone

from AuthBillet.models import TibilletUser
from laboutik.printing.base import (
    PrinterBackend,
    nom_du_groupe_d_impression_du_terminal,
)

logger = logging.getLogger(__name__)


def envoyer_par_la_tablette(
    printer, ticket_data, octets, port, attend_une_reponse_http
):
    """
    Pousse les octets d'un ticket au terminal qui l'a demande.
    / Pushes a ticket's bytes to the terminal that asked for it.

    :param printer: laboutik.Printer, avec son adresse IP
    :param ticket_data: dict du ticket ; `terminal_uuid` = le terminal qui l'a demande
    :param octets: bytes a envoyer tels quels a l'imprimante
    :param port: port TCP de l'imprimante
    :param attend_une_reponse_http: True si l'imprimante repond « HTTP 200 »
    :return: dict {"ok": bool, "error": str}
    """
    terminal_uuid = ticket_data.get("terminal_uuid")
    if not terminal_uuid:
        return {
            "ok": False,
            "error": "Une imprimante du reseau local s'utilise depuis l'application "
            "LaBoutik, pas depuis un navigateur.",
        }

    nom_du_groupe = nom_du_groupe_d_impression_du_terminal(
        connection.schema_name, terminal_uuid
    )
    try:
        async_to_sync(get_channel_layer().group_send)(
            nom_du_groupe,
            {
                "type": "impression.reseau",
                "travail": {
                    "action": "imprimer_sur_le_reseau",
                    "adresse_ip": printer.ip_address,
                    "port": port,
                    "octets_en_base64": base64.b64encode(octets).decode("ascii"),
                    "attend_une_reponse_http": attend_une_reponse_http,
                    "nom_de_l_imprimante": printer.name,
                    "nom_de_la_table": ticket_data.get("nom_de_la_table", ""),
                },
            },
        )
    except Exception as erreur:
        logger.error(f"[PRINT] Reseau local, tablette non jointe : {erreur}")
        return {"ok": False, "error": f"Tablette non jointe : {erreur}"}

    logger.info(
        f"[PRINT] Reseau local, confie a la tablette — printer={printer.name} "
        f"terminal={terminal_uuid}"
    )
    return {"ok": True}


class ReseauLocalBackend(PrinterBackend):
    """
    Ce que les deux imprimantes du reseau local ont en commun.
    / What both local network printers share.
    """

    def can_print(self, printer):
        """Il faut une adresse IP. / An IP address is required."""
        if not printer.ip_address:
            return (False, "Adresse IP manquante sur l'imprimante.")
        return (True, None)

    def print_test(self, printer):
        """
        Ticket de test, demande depuis l'admin. L'admin n'est pas une tablette : le test
        passe par une caisse appairee. De preference une caisse qui sort ses tickets sur
        cette imprimante ; sinon la premiere du lieu, car une imprimante de cuisine n'est
        souvent l'imprimante de tickets d'aucune caisse.
        / The admin is not a tablet: the test goes through a paired register, preferably
        one that uses this printer, else the venue's first one.

        :return: dict {"ok": bool, "error": str, "confie_a": nom de la caisse}
        """
        from laboutik.models import Terminal

        caisses_appairees = Terminal.objects.filter(
            term_user__isnull=False,
            archived=False,
            terminal_role=TibilletUser.ROLE_LABOUTIK,
        ).order_by("name")
        terminal = (
            caisses_appairees.filter(printer=printer).first()
            or caisses_appairees.first()
        )
        if terminal is None:
            return {
                "ok": False,
                "error": "Aucune caisse appairee : le ticket de test doit passer par une "
                "tablette du lieu.",
            }
        resultat = self.print_ticket(
            printer,
            {
                "header": {
                    "title": "TEST IMPRESSION",
                    "subtitle": printer.name,
                    "date": timezone.localtime().strftime("%d/%m/%Y %H:%M"),
                },
                "articles": [],
                "total": {},
                "qrcode": None,
                "footer": [f"IP: {printer.ip_address}", "Impression de test OK"],
                "terminal_uuid": str(terminal.pk),
            },
        )
        resultat["confie_a"] = terminal.name
        return resultat
