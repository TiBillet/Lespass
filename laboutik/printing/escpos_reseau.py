"""
Imprimante ESC/POS du reseau local : Epson et compatibles (type EP).
/ ESC/POS printer on the local network: Epson and compatible (type EP).

LOCALISATION : laboutik/printing/escpos_reseau.py

Les octets sont fabriques par la librairie python-escpos. Le builder du projet
(escpos_builder.py) ne convient pas ici : il ecrit en UTF-8 avec une commande propre a
Sunmi, qu'une Epson ne connait pas, et les accents sortiraient faux. python-escpos choisit
la table de caracteres que l'imprimante connait.

Le contenu du ticket vient de ticket_data_to_json_commands (sunmi_inner.py) : il n'y a
pas de troisieme traduction du ticket a tenir a jour.
/ Bytes are built by python-escpos (proper code pages; our own builder uses a Sunmi-only
UTF-8 mode). Content comes from ticket_data_to_json_commands: no third translation.
"""

from escpos.printer import Dummy

from laboutik.printing.reseau_local import ReseauLocalBackend, envoyer_par_la_tablette
from laboutik.printing.sunmi_inner import ticket_data_to_json_commands

# Le port des imprimantes ESC/POS du reseau (« RAW » ou « JetDirect »).
# / The standard raw printing port.
PORT_ESCPOS = 9100


def octets_escpos_du_ticket(ticket_data):
    """
    Traduit un ticket en octets ESC/POS standard.
    / Translates a ticket to standard ESC/POS bytes.

    :param ticket_data: dict du ticket
    :return: bytes
    """
    imprimante_en_memoire = Dummy()
    imprimante_en_memoire.hw("INIT")

    for commande in ticket_data_to_json_commands(ticket_data):
        alignement = commande.get("align", "left")

        if commande["type"] == "text":
            texte_en_grand = commande.get("size", 1) > 1
            imprimante_en_memoire.set(
                align=alignement,
                bold=commande.get("bold", False),
                double_height=texte_en_grand,
                double_width=False,
                normal_textsize=not texte_en_grand,
            )
            imprimante_en_memoire.textln(commande.get("value", ""))

        elif commande["type"] == "qrCode":
            imprimante_en_memoire.set(align=alignement)
            imprimante_en_memoire.qr(commande["value"], size=6, native=True)

        elif commande["type"] == "barCode":
            imprimante_en_memoire.set(align=alignement)
            imprimante_en_memoire.barcode(
                commande["value"], "CODE128", function_type="B"
            )

        elif commande["type"] == "cut":
            imprimante_en_memoire.cut()

    return imprimante_en_memoire.output


class EscposReseauBackend(ReseauLocalBackend):
    """Epson et compatibles : octets bruts sur le port 9100. / Raw bytes on port 9100."""

    def print_ticket(self, printer, ticket_data):
        return envoyer_par_la_tablette(
            printer,
            ticket_data,
            octets_escpos_du_ticket(ticket_data),
            port=PORT_ESCPOS,
            attend_une_reponse_http=False,
        )
