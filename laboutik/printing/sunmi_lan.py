"""
Imprimante Sunmi du reseau local (type LN).
/ Sunmi printer on the local network (type LN).

LOCALISATION : laboutik/printing/sunmi_lan.py

Protocole Sunmi : une requete HTTP POST sur http://<ip>/cgi-bin/print.cgi, sans
authentification. Le corps est le ticket ESC/POS ecrit en hexadecimal.

Le serveur fabrique la requete HTTP complete, en octets. La tablette l'envoie telle
quelle (reseau_local.py) : elle n'a pas a connaitre le protocole de Sunmi.
/ Sunmi protocol: HTTP POST, hex ESC/POS body. The server builds the whole HTTP request;
the tablet sends it as is.

Double-clic sur le bouton de couplage de l'imprimante : elle imprime son adresse IP.
"""

from laboutik.printing.escpos_builder import build_escpos_from_ticket_data
from laboutik.printing.reseau_local import ReseauLocalBackend, envoyer_par_la_tablette

PORT_HTTP = 80


def requete_http_du_ticket(adresse_ip, octets_escpos):
    """
    La requete HTTP complete qui imprime ce ticket.
    / The full HTTP request that prints this ticket.

    :param adresse_ip: adresse de l'imprimante (str)
    :param octets_escpos: bytes du ticket
    :return: bytes
    """
    corps = octets_escpos.hex()
    lignes_de_l_entete = [
        "POST /cgi-bin/print.cgi HTTP/1.1",
        f"Host: {adresse_ip}",
        f"Content-Length: {len(corps)}",
        "Connection: close",
        "",
        "",
    ]
    return ("\r\n".join(lignes_de_l_entete) + corps).encode("ascii")


class SunmiLanBackend(ReseauLocalBackend):
    """Sunmi en reseau local, avec le protocole HTTP de Sunmi. / Sunmi HTTP protocol."""

    def print_ticket(self, printer, ticket_data):
        octets_escpos = build_escpos_from_ticket_data(
            printer.dots_per_line, ticket_data
        )
        return envoyer_par_la_tablette(
            printer,
            ticket_data,
            requete_http_du_ticket(printer.ip_address, octets_escpos),
            port=PORT_HTTP,
            attend_une_reponse_http=True,
        )
