"""
Interface de base pour les backends d'impression (pattern Strategy).
Chaque backend concret herite de PrinterBackend et implemente les 3 methodes.
/ Base interface for printing backends (Strategy pattern).
Each concrete backend inherits from PrinterBackend and implements the 3 methods.

LOCALISATION : laboutik/printing/base.py

Pas de ABC/metaclass — simple classe avec NotImplementedError.
C'est plus lisible et plus FALC.
/ No ABC/metaclass — simple class with NotImplementedError.
More readable and more FALC.
"""

from django.utils.crypto import salted_hmac


def nom_du_groupe_websocket(schema_name, printer_uuid):
    """
    Le nom du canal Redis d'une imprimante Sunmi Inner.
    / The Redis channel name of a Sunmi Inner printer.

    LOCALISATION : laboutik/printing/base.py

    LE NOM DU LIEU EST DANS LE CANAL, ET C'EST INDISPENSABLE.
    Redis est partage par TOUS les lieux. Un canal qui ne porterait que l'identifiant de
    l'imprimante mettrait dans le meme canal une imprimante du lieu A et une imprimante du
    lieu B — il suffirait de connaitre un identifiant pour ecouter les tickets d'un autre
    lieu. Le nom du schema cloisonne les canaux.
    / The venue name belongs IN the channel: Redis is shared by ALL venues.

    Les deux bouts de la chaine appellent cette fonction — celui qui ECOUTE
    (wsocket/consumers.py : PrinterConsumer) et celui qui ENVOIE
    (laboutik/printing/sunmi_inner.py). S'ils calculaient le nom chacun de leur cote, une
    divergence rendrait l'impression muette, sans erreur.
    / BOTH ends call this function. Computing the name separately would silently break
    printing.

    :param schema_name: le nom du schema du tenant (ex: "lespass")
    :param printer_uuid: l'identifiant de l'imprimante (str ou UUID)
    :return: le nom du canal Redis (str)
    """
    return f"printer-{schema_name}-{printer_uuid}"


def nom_du_groupe_d_impression_du_terminal(schema_name, terminal_pk):
    """
    Le canal Redis des tickets qu'UN terminal doit envoyer sur son reseau local.
    / The Redis channel of the tickets ONE terminal must send on its local network.

    Ecoute / Listener : wsocket/consumers.py:ImpressionReseauConsumer
    Envoi / Sender : laboutik/printing/reseau_local.py
    """
    return f"impression-reseau-{schema_name}-{terminal_pk}"


def identifiant_de_l_ecran(session):
    """
    L'identifiant de l'ecran de caisse qui fait une demande, ou None.
    / The identifier of the POS screen making a request, or None.

    LOCALISATION : laboutik/printing/base.py

    Un ecran = une session : une tablette ou un navigateur. Deux appareils ouverts avec le
    meme compte sont donc deux ecrans differents. Deux onglets du meme navigateur sont le
    meme ecran.

    La cle de session ne sort JAMAIS d'ici : elle suffit pour se connecter a la place de la
    personne. On en tire une empreinte, qui peut aller dans Redis et dans Celery.
    / The session key never leaves: it grants access. Only its digest goes to Redis/Celery.

    :param session: request.session, ou scope["session"] d'un WebSocket
    """
    if session is None or not session.session_key:
        return None
    return salted_hmac("laboutik.printing.ecran", session.session_key).hexdigest()


def nom_du_groupe_d_alerte_de_l_ecran(schema_name, ecran):
    """
    Le canal Redis des messages affiches sur UN ecran de caisse.
    / The Redis channel of messages shown on ONE POS screen.

    Ecoute / Listener : wsocket/consumers.py:LaboutikConsumer
    Envoi / Sender : laboutik/printing/alertes.py
    """
    return f"laboutik-ecran-{schema_name}-{ecran}"


class PrinterBackend:
    """
    Interface pour les backends d'impression.
    Chaque type d'imprimante (Sunmi Cloud, Sunmi Inner) implemente cette interface.
    / Interface for printing backends.
    Each printer type (Sunmi Cloud, Sunmi Inner) implements this interface.

    LOCALISATION : laboutik/printing/base.py
    """

    def can_print(self, printer):
        """
        Verifie que l'imprimante est joignable et prete a imprimer.
        Retourne (True, None) si OK, ou (False, "message d'erreur") sinon.
        / Checks that the printer is reachable and ready to print.
        Returns (True, None) if OK, or (False, "error message") otherwise.

        :param printer: Instance de laboutik.models.Printer
        :return: tuple (bool, str ou None)
        """
        raise NotImplementedError(
            "Les sous-classes doivent implementer can_print(). "
            "/ Subclasses must implement can_print()."
        )

    def print_ticket(self, printer, ticket_data):
        """
        Envoie les donnees du ticket a l'imprimante.
        Retourne {"ok": True} en cas de succes, {"ok": False, "error": "..."} sinon.
        / Sends ticket data to the printer.
        Returns {"ok": True} on success, {"ok": False, "error": "..."} otherwise.

        :param printer: Instance de laboutik.models.Printer
        :param ticket_data: bytes — donnees ESC/POS a envoyer
        :return: dict avec "ok" (bool) et optionnellement "error" (str)
        """
        raise NotImplementedError(
            "Les sous-classes doivent implementer print_ticket(). "
            "/ Subclasses must implement print_ticket()."
        )

    def print_test(self, printer):
        """
        Imprime une page de test sur l'imprimante.
        Retourne {"ok": True} en cas de succes, {"ok": False, "error": "..."} sinon.
        / Prints a test page on the printer.
        Returns {"ok": True} on success, {"ok": False, "error": "..."} otherwise.

        :param printer: Instance de laboutik.models.Printer
        :return: dict avec "ok" (bool) et optionnellement "error" (str)
        """
        raise NotImplementedError(
            "Les sous-classes doivent implementer print_test(). "
            "/ Subclasses must implement print_test()."
        )
