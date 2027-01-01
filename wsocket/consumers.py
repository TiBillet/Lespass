"""
Consumer WebSocket pour la caisse LaBoutik
/ WebSocket consumer for the LaBoutik POS

LOCALISATION : wsocket/consumers.py

Ce consumer gere la connexion WebSocket entre le serveur Django
et l'interface caisse (navigateur). Il est utilise pour :
- Repondre aux pings du navigateur (mesure de latence)
- Pousser des mises a jour de jauge billetterie (jauge_update)
- Pousser des mises a jour de badges stock (stock_update)
- Prevenir que les articles ont change (articles_modifies) : la caisse se
  recharge des qu'elle est libre (laboutik/static/js/articles.js)
- Envoyer des notifications aux caisses connectees (notification)

FLUX :
1. Le navigateur ouvre une connexion WebSocket via HTMX ws extension
2. WebSocketTenantMiddleware resout le tenant depuis le hostname
3. Le consumer rejoint le group Redis `laboutik-pv-{pv_uuid}`
4. Les vues Django envoient des messages au group via broadcast.py
5. Le consumer transmet le HTML au navigateur
6. Le navigateur peut envoyer un ping, le consumer repond avec un pong

DEPENDENCIES :
- Django Channels (channels_redis pour le channel layer)
- HTMX ws extension (cote navigateur)
- WebSocketTenantMiddleware (wsocket/middlewares.py) pour le contexte tenant
"""

import json
import logging
import time
from uuid import UUID

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from django.conf import settings
from django.template.loader import get_template
from django_tenants.utils import tenant_context

from AuthBillet.models import TibilletUser
from TiBillet.identifiants_pour_les_logs import uuid_court
from laboutik.models import Printer
from laboutik.printing.alertes import alerter_l_ecran
from laboutik.printing.base import (
    identifiant_de_l_ecran,
    nom_du_groupe_d_alerte_de_l_ecran,
    nom_du_groupe_d_impression_du_terminal,
    nom_du_groupe_websocket,
)

logger = logging.getLogger(__name__)


def uuid_du_terminal_connecte(tenant, user):
    """
    L'identifiant (str) du terminal qui ouvre la connexion, ou None.
    / The connecting terminal's identifier (str), or None.

    LOCALISATION : wsocket/consumers.py

    LE getattr DOIT RESTER DANS LE tenant_context : c'est lui qui lance la requete. Le
    terminal d'un AUTRE lieu reste ainsi introuvable
    (voir imprimante_appartient_au_terminal).
    / The getattr MUST stay inside the tenant_context: it triggers the query.

    :param tenant: le lieu, resolu depuis le nom de domaine, ou None
    :param user: l'utilisateur de la connexion WebSocket, ou None
    """
    if not tenant or not user or not user.is_authenticated:
        return None
    with tenant_context(tenant):
        terminal = getattr(user, "terminal", None)
    if terminal is None:
        return None
    return str(terminal.pk)


class LaboutikConsumer(AsyncWebsocketConsumer):
    """
    Consumer WebSocket pour un point de vente LaBoutik.
    / WebSocket consumer for a LaBoutik point of sale.

    Chaque PV a son propre group Redis (`laboutik-pv-{pv_uuid}`).
    Le tenant est disponible dans self.scope["tenant"] grace au middleware.
    """

    async def connect(self):
        """
        Connexion WebSocket : rejoint le group du PV et le group jauges du tenant.
        / WebSocket connection: joins the PV group and the tenant gauges group.
        """
        self.pv_uuid = self.scope["url_route"]["kwargs"]["pv_uuid"]
        self.pv_group_name = f"laboutik-pv-{self.pv_uuid}"

        # Rejoindre le group Redis du point de vente
        # / Join the Redis group for this point of sale
        await self.channel_layer.group_add(self.pv_group_name, self.channel_name)

        # Rejoindre le group global jauges du tenant
        # Toutes les caisses du tenant recoivent les mises a jour de jauge
        # (OOB swap ignore silencieusement les events non affiches par ce PV)
        # / Join the tenant-wide gauges group
        # All POS terminals in the tenant receive gauge updates
        # (OOB swap silently ignores events not displayed by this PV)
        tenant = self.scope.get("tenant")
        tenant_schema = tenant.schema_name if tenant else "public"
        self.jauges_group_name = f"laboutik-jauges-{tenant_schema}"
        await self.channel_layer.group_add(self.jauges_group_name, self.channel_name)

        # Le group de CET ecran, tablette ou navigateur : les alertes d'impression qui ne
        # concernent que lui.
        # / THIS screen's group, tablet or browser: printing alerts meant for it only.
        ecran = identifiant_de_l_ecran(self.scope.get("session"))
        if ecran:
            self.ecran_group_name = nom_du_groupe_d_alerte_de_l_ecran(
                tenant_schema, ecran
            )
            await self.channel_layer.group_add(
                self.ecran_group_name, self.channel_name
            )

        await self.accept()
        logger.info(
            f"[WS] Caisse connectee au PV {self.pv_uuid} (tenant: {tenant_schema})"
        )

    async def disconnect(self, close_code):
        """
        Deconnexion : quitte le group du PV et le group jauges.
        / Disconnection: leaves the PV group and the gauges group.
        """
        await self.channel_layer.group_discard(self.pv_group_name, self.channel_name)
        # Quitter le group jauges si il a ete rejoint
        # / Leave the gauges group if it was joined
        if hasattr(self, "jauges_group_name"):
            await self.channel_layer.group_discard(
                self.jauges_group_name, self.channel_name
            )
        if hasattr(self, "ecran_group_name"):
            await self.channel_layer.group_discard(
                self.ecran_group_name, self.channel_name
            )
        logger.info(f"[WS] Caisse deconnectee du PV {self.pv_uuid}")

    async def receive(self, text_data):
        """
        Reception de messages du navigateur.
        / Receives messages from browser.

        Seul message accepte : ping.
        Le consumer repond avec un pong contenant le timestamp serveur
        pour que le navigateur calcule la latence aller-retour.
        / Only accepted message: ping.
        The consumer responds with a pong containing the server timestamp
        so the browser can calculate round-trip latency.
        """
        try:
            message = json.loads(text_data)
        except (json.JSONDecodeError, TypeError):
            return

        type_message = message.get("type")
        if type_message == "ping":
            # Renvoyer le timestamp client + le timestamp serveur
            # / Send back the client timestamp + the server timestamp
            reponse_pong = json.dumps(
                {
                    "type": "pong",
                    "client_ts": message.get("client_ts", 0),
                    "server_ts": time.time() * 1000,
                }
            )
            await self.send(text_data=reponse_pong)

    async def jauge_update(self, event):
        """
        Recoit une mise a jour de jauge depuis le group Redis
        et la pousse au navigateur.
        / Receives a gauge update from the Redis group and pushes it to the browser.

        Le HTML est pre-rendu par broadcast.py (render_to_string cote serveur).
        """
        await self.send(text_data=event["html"])

    async def notification(self, event):
        """
        Recoit une notification depuis le group Redis
        et la pousse au navigateur.
        / Receives a notification from the Redis group and pushes it to the browser.
        """
        await self.send(text_data=event["html"])

    async def stock_update(self, event):
        """
        Reçoit une mise à jour de stock depuis le group Redis
        et la pousse au navigateur (OOB swap des badges stock).
        / Receives a stock update from the Redis group and pushes it to the browser.
        """
        await self.send(text_data=event["html"])

    async def articles_modifies(self, event):
        """
        Reçoit « les articles ont changé » depuis le group du lieu et pousse au
        navigateur le marqueur hors bande (hx_articles_modifies.html). La caisse
        se recharge quand elle est libre (articles.js).
        / Receives "articles changed" and pushes the OOB marker to the browser.

        Envoyé par wsocket/broadcast.py:prevenir_les_caisses_que_les_articles_ont_change().
        """
        await self.send(text_data=event["html"])


def imprimante_appartient_au_terminal(tenant, user, printer_uuid):
    """
    Vrai si l'imprimante demandee est integree a la tablette qui se connecte.
    / True if the requested printer is built into the connecting tablet.

    LOCALISATION : wsocket/consumers.py

    C'est LA regle qui garde le canal d'impression. Elle est ecrite ici, en clair et de
    facon synchrone, pour rester lisible et testable directement — PrinterConsumer.connect()
    ne fait que l'appeler.

    ELLE LIT Printer.host, JAMAIS Terminal.printer. `Terminal.printer` dit ou sortent les
    tickets d'une caisse : plusieurs caisses peuvent designer la meme imprimante. Si elles
    ecoutaient toutes, le ticket sortirait aussi sur leurs propres imprimantes integrees.
    / It reads Printer.host, NEVER Terminal.printer, which several terminals may share.

    On se place dans le schema du lieu pour lire le Terminal. C'est ce qui rend une
    imprimante d'un AUTRE lieu introuvable, et donc la connexion impossible : la table des
    terminaux n'existe que dans le schema de son lieu.

    Renvoie Faux quand :
    - l'utilisateur n'est pas un terminal (un humain en session admin, par exemple) ;
    - l'imprimante demandee n'est pas integree a ce terminal ;
    - l'identifiant demande n'est pas un UUID valide.

    :param tenant: le lieu (Customers.Client), resolu depuis le nom de domaine
    :param user: l'utilisateur de la connexion WebSocket
    :param printer_uuid: l'identifiant d'imprimante demande dans l'URL
    :return: bool
    """
    if not user or not user.is_authenticated:
        return False

    with tenant_context(tenant):
        # LE getattr DOIT RESTER A L'INTERIEUR DU tenant_context.
        # `user` a ete charge depuis le schema public, mais sa relation `terminal` n'est
        # PAS encore chargee : c'est ce getattr qui declenche la requete, et elle part donc
        # dans le schema du lieu courant. C'est ce qui rend le terminal d'un AUTRE lieu
        # introuvable — la table des terminaux n'existe que dans le schema de son lieu.
        # Sortir cette ligne du bloc ouvrirait une fuite entre lieux.
        # / The getattr MUST stay INSIDE the tenant_context: it is what triggers the query,
        # which then runs in the current venue's schema. Moving it out would leak across venues.
        #
        # getattr avec une valeur par defaut renvoie None quand la relation inverse OneToOne
        # est absente : Django leve RelatedObjectDoesNotExist, qui herite d'AttributeError.
        # / getattr with a default returns None when the reverse OneToOne is missing.
        terminal = getattr(user, "terminal", None)
        if terminal is None:
            return False

        try:
            identifiant_demande = UUID(str(printer_uuid))
        except (ValueError, AttributeError, TypeError):
            # L'identifiant dans l'URL n'est pas un UUID : requete malformee.
            # / The URL identifier is not a UUID: malformed request.
            return False

        return Printer.objects.filter(
            pk=identifiant_demande, host=terminal
        ).exists()


class PrinterConsumer(AsyncWebsocketConsumer):
    """
    Consumer WebSocket dedie aux imprimantes Sunmi Inner.
    L'app Android de la tablette Sunmi se connecte a ce consumer
    et recoit des commandes JSON pour imprimer.
    / Dedicated WebSocket consumer for Sunmi Inner printers.
    The Sunmi tablet's Android app connects to this consumer
    and receives JSON commands to print.

    LOCALISATION : wsocket/consumers.py

    FLUX :
    1. L'app Android ouvre ws/printer/{printer_uuid}/
    2. Le consumer rejoint le group Redis `printer-{printer_uuid}`
    3. Le SunmiInnerBackend envoie des commandes via channel_layer.group_send
    4. Le consumer transmet les commandes JSON a l'app Android
    5. L'app Android interprete les commandes et imprime

    FORMAT DES COMMANDES :
    {"action": "print", "commands": [
        {"type": "text", "value": "...", "bold": true, "size": 2, "align": "center"},
        {"type": "qrcode", "value": "https://...", "size": 5},
        {"type": "cut"}
    ]}
    """

    async def connect(self):
        """
        Connexion : n'accepte QUE le terminal proprietaire de l'imprimante demandee.
        / Connection: accepts ONLY the terminal that owns the requested printer.

        Ce canal transporte le CONTENU des tickets clients : noms, montants, articles.
        Un abonne indesirable les lit en clair. Le controle d'acces est donc strict, et
        il tient en une question : « est-ce que cette imprimante est la tienne ? »

        Trois barrieres, dans cet ordre :
        1. le lieu doit etre resolu ;
        2. l'utilisateur doit etre authentifie ;
        3. l'utilisateur doit etre le TERMINAL dont c'est l'imprimante.

        La barriere 3 ferme aussi le passage entre lieux : l'imprimante est cherchee dans
        le schema du lieu courant. Une imprimante du lieu B est introuvable depuis le lieu
        A, donc la connexion est refusee — meme si l'identifiant est correct.
        """
        # 1. Le lieu (resolu par WebSocketTenantMiddleware depuis le nom de domaine)
        # / 1. The venue, resolved from the hostname
        tenant = self.scope.get("tenant")
        if not tenant:
            logger.warning("[WS] Printer connexion refusee : pas de tenant")
            await self.close()
            return

        # 2. L'utilisateur doit etre authentifie
        # / 2. The user must be authenticated
        user = self.scope.get("user")
        if not user or not user.is_authenticated:
            logger.warning(
                f"[WS] Printer connexion refusee : utilisateur non authentifie "
                f"(tenant={tenant.schema_name})"
            )
            await self.close()
            return

        self.printer_uuid = self.scope["url_route"]["kwargs"]["printer_uuid"]

        # 3. L'imprimante demandee doit etre CELLE DE CE TERMINAL.
        # / 3. The requested printer must be THIS TERMINAL'S OWN.
        c_est_bien_son_imprimante = await self._est_l_imprimante_de_ce_terminal(
            tenant, user, self.printer_uuid,
        )
        if not c_est_bien_son_imprimante:
            logger.warning(
                f"[WS] Printer connexion refusee : l'imprimante {self.printer_uuid} "
                f"n'est pas celle de cet utilisateur "
                f"(user={user.email}, tenant={tenant.schema_name})"
            )
            await self.close()
            return

        # Le canal porte le nom du lieu : Redis est partage par tous les lieux.
        # Les deux bouts (ici et laboutik/printing/sunmi_inner.py) appellent la MEME
        # fonction pour le calculer — sinon l'impression deviendrait muette sans erreur.
        # / The channel carries the venue name: Redis is shared across venues.
        self.group_name = nom_du_groupe_websocket(tenant.schema_name, self.printer_uuid)

        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()
        logger.info(
            f"[WS] Imprimante connectee : {self.printer_uuid} "
            f"(user={user.email}, tenant={tenant.schema_name})"
        )

    @database_sync_to_async
    def _est_l_imprimante_de_ce_terminal(self, tenant, user, printer_uuid):
        """
        Enveloppe asynchrone : la regle elle-meme est dans imprimante_appartient_au_terminal().
        / Async wrapper: the rule itself lives in imprimante_appartient_au_terminal().
        """
        return imprimante_appartient_au_terminal(tenant, user, printer_uuid)

    async def disconnect(self, close_code):
        """
        Deconnexion : quitte le group Redis si la connexion avait ete acceptee.
        / Disconnection: leaves the Redis group if connection was accepted.
        """
        # Si la connexion a ete refusee dans connect(), group_name n'existe pas
        # / If connection was rejected in connect(), group_name doesn't exist
        if hasattr(self, "group_name"):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)
            logger.info(f"[WS] Imprimante deconnectee : {self.printer_uuid}")

    async def receive(self, text_data):
        """
        Reception de messages de l'app Android (pas utilise pour l'instant).
        / Receives messages from the Android app (not used for now).
        """
        pass

    async def print_ticket(self, event):
        """
        Recoit une commande d'impression depuis le channel layer Redis
        et la transmet a l'app Android.
        Le type "print.ticket" dans group_send devient la methode "print_ticket"
        (Channels convertit les points en underscores).
        / Receives a print command from the Redis channel layer
        and forwards it to the Android app.
        """
        await self.send(
            text_data=json.dumps(
                {
                    "action": "print",
                    "commands": event["commands"],
                }
            )
        )


class ImpressionReseauConsumer(AsyncWebsocketConsumer):
    """
    Porte les tickets des imprimantes du reseau local jusqu'a la tablette.
    / Carries local network printers' tickets to the tablet.

    LOCALISATION : wsocket/consumers.py

    FLUX :
    1. La tablette ouvre ws/impression-reseau/
       (laboutik/static/js/impressionReseauLocal.js).
    2. Le consumer rejoint le group de CE terminal.
    3. laboutik/printing/reseau_local.py y envoie les octets d'un ticket.
    4. La tablette les envoie a l'imprimante. En cas d'echec, elle repond
       {"type": "echec_d_impression", ...}, et cette caisse est alertee.

    L'adresse ne contient aucun identifiant : le terminal est lu sur la session. Une
    tablette ne peut donc pas demander les tickets d'une autre.
    / The URL holds no identifier: the terminal comes from the session.
    """

    async def connect(self):
        tenant = self.scope.get("tenant")
        self.terminal_uuid = await database_sync_to_async(uuid_du_terminal_connecte)(
            tenant, self.scope.get("user")
        )
        if not self.terminal_uuid:
            logger.warning("[WS] Impression reseau refusee : pas un terminal du lieu")
            await self.close()
            return

        self.schema_name = tenant.schema_name
        self.group_name = nom_du_groupe_d_impression_du_terminal(
            self.schema_name, self.terminal_uuid
        )
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

    async def disconnect(self, close_code):
        # Une connexion refusee n'a pas de group. / A refused connection has no group.
        if hasattr(self, "group_name"):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def receive(self, text_data):
        """
        La tablette signale un ticket qui n'est pas sorti.
        / The tablet reports a ticket that did not print.
        """
        try:
            message = json.loads(text_data)
        except (json.JSONDecodeError, TypeError):
            return
        if not isinstance(message, dict):
            return
        if message.get("type") != "echec_d_impression":
            return

        nom_de_l_imprimante = str(message.get("nom_de_l_imprimante", ""))[:100]
        nom_de_la_table = str(message.get("nom_de_la_table", ""))[:100]
        logger.error(
            f"[PRINT] Reseau local, ticket non imprime — "
            f"printer={nom_de_l_imprimante} terminal={self.terminal_uuid} "
            f"erreur={str(message.get('erreur', ''))[:200]}"
        )

        await database_sync_to_async(alerter_l_ecran)(
            self.schema_name,
            identifiant_de_l_ecran(self.scope.get("session")),
            [nom_de_l_imprimante],
            nom_de_la_table=nom_de_la_table,
        )

    async def impression_reseau(self, event):
        """
        Le type "impression.reseau" du group devient cette methode.
        / The group's "impression.reseau" type maps to this method.
        """
        await self.send(text_data=json.dumps(event["travail"]))


# --- TerminalConsumer (kiosk, CHANTIER-02 Task 02B) ---
class TerminalConsumer(AsyncWebsocketConsumer):
    """
    Consumer WebSocket pour le suivi d'un paiement TPE Stripe depuis le kiosk.
    / WebSocket consumer tracking a Stripe terminal payment from the kiosk.

    Copie rebranchee de LaBoutik htmxview/consumers.py (TerminalConsumer).
    Le room_name est le `payment_intent_stripe_id` (voir kiosk/routing.py et
    kiosk/templates/kiosk/waiting_credit_card_terminal.html).
    / Rebranched copy of LaBoutik htmxview/consumers.py (TerminalConsumer).
    room_name is the `payment_intent_stripe_id` (see kiosk/routing.py and
    kiosk/templates/kiosk/waiting_credit_card_terminal.html).

    Garde d'acces : LaBoutik verifie `hasattr(self.user, 'appareil')`
    (modele Appareil, absent cote Lespass). Ici on verifie le role terminal
    du user (TibilletUser.ROLE_KIOSQUE), pose par l'auth de session du kiosk.
    / Access guard: LaBoutik checks `hasattr(self.user, 'appareil')`
    (Appareil model, absent on Lespass side). Here we check the user's
    terminal role (TibilletUser.ROLE_KIOSQUE), set by the kiosk's session auth.
    """

    async def connect(self):
        self.room_name = self.scope["url_route"]["kwargs"]["room_name"]
        self.user = self.scope["user"]

        # Garde d'acces. On ne court-circuite PLUS en DEBUG : un serveur prod lance
        # par erreur en DEBUG=True exposerait sinon ce websocket a n'importe qui
        # (le nom du group Redis est l'id Stripe, partage par tous les schemas).
        # La regle est calquee sur IsKioskTerminal (cote HTTP) : borne Kiosque
        # proprietaire du paiement, OU admin du tenant (supervision demo/debug).
        # L'admin passe en dev comme en prod, donc la garde reste active sans
        # bloquer les tests navigateur.
        # / Access guard. We no longer bypass in DEBUG: a prod server mistakenly in
        # DEBUG=True would expose this socket to anyone. Rule mirrors IsKioskTerminal:
        # Kiosk device owning the payment, OR tenant admin (demo/debug supervision).
        if not await self.connexion_autorisee():
            # L'UUID court et pas str(user) : c'est l'e-mail. / Short UUID, not str(user): it is the email.
            logger.error(f"{self.room_name} user {uuid_court(self.user.pk)} ERROR WEBSOCKET ACCESS REFUSED")
            await self.close()
            return

        logger.info(f"{self.room_name} user {uuid_court(self.user.pk)} connected")

        # Join room group
        await self.channel_layer.group_add(self.room_name, self.channel_name)

        await self.accept()

        # REJEU D'ETAT A LA (RE)CONNEXION
        # / State replay on (re)connect
        #
        # Le resultat final du paiement (succes/annule) est pousse une seule fois
        # par la tache Celery `poll_payment_intent_status`.
        # Si le reseau de la borne coupe juste a cet instant, ou si le paiement
        # reussit avant meme que ce websocket soit connecte, le message est perdu :
        # l'ecran reste bloque sur le spinner alors que Stripe a deja valide.
        #
        # Pour eviter ca : des qu'un client (re)connecte, on relit l'etat reel du
        # paiement en base. S'il est deja termine, on lui renvoie tout de suite le
        # bon ecran. La tache Celery met l'etat a jour en base meme quand la borne
        # est deconnectee, donc l'etat lu ici est fiable.
        #
        # / The final payment result is pushed only once by the Celery task and can
        # be lost on a flaky network. On reconnect we re-read the real status from
        # the database and replay the correct screen.
        await self.replay_payment_state_if_finished()

    @database_sync_to_async
    def connexion_autorisee(self):
        """
        La connexion au suivi du paiement est-elle autorisee ?
        / Is the connection to this payment's tracking allowed?

        - Borne Kiosque (role KI) : doit posseder le paiement suivi.
        - Admin du tenant : acces de supervision (demo/debug), comme IsKioskTerminal.
        - Tout le reste : refuse.
        / Kiosk device must own the payment; tenant admin allowed for supervision.

        Le tenant vient du scope (pose par WebSocketTenantMiddleware).
        """
        user = self.user
        if not user.is_authenticated:
            return False

        # Borne Kiosque : elle ne suit que SON paiement.
        # / Kiosk device: it only tracks ITS payment.
        est_borne_kiosk = getattr(user, "terminal_role", None) == TibilletUser.ROLE_KIOSQUE
        if est_borne_kiosk:
            return self._paiement_appartient_a(user)

        # Admin du tenant : supervision UNIQUEMENT en demo/debug (meme regle que
        # IsKioskTerminal cote HTTP). En production, seule la borne proprietaire
        # suit son paiement.
        # / Tenant admin: supervision ONLY in demo/debug (same rule as
        # IsKioskTerminal). In production only the owning device follows its payment.
        if not (settings.DEMO or settings.DEBUG):
            return False
        tenant = self.scope.get("tenant")
        if tenant is not None and user.is_tenant_admin(tenant):
            return True

        return False

    def _paiement_appartient_a(self, user):
        """
        Le paiement (room_name == payment_intent_stripe_id) appartient-il a la borne ?
        Chaine : PaymentsIntent -> Terminal (TPE) -> term_user (la borne).
        / Does the payment belong to the device? Chain: PaymentsIntent -> Terminal -> term_user.

        Methode SYNCHRONE : appelee depuis connexion_autorisee (deja en contexte
        sync via database_sync_to_async). Ne PAS decorer.
        / SYNC method: called from connexion_autorisee (already sync). Do NOT decorate.

        IMPORTANT — schema tenant : PaymentsIntent est une TENANT_APP. Le
        `database_sync_to_async` s'execute sur un thread du pool ou `connection`
        est sur le schema PUBLIC (la table kiosk_paymentsintent n'y existe pas).
        On force donc le schema du tenant via tenant_context(scope["tenant"]),
        sinon la requete leve « relation does not exist » et TOUTE borne KI est
        refusee. / PaymentsIntent is a TENANT_APP; the sync thread runs on the
        PUBLIC schema. We must wrap in tenant_context(scope["tenant"]), otherwise
        the query raises and EVERY KI device is rejected.

        Catch large : un paiement inconnu doit REFUSER proprement plutot que
        laisser remonter une exception qui planterait connect().
        / Broad catch: an unknown payment must REFUSE cleanly instead of raising.
        """
        from django_tenants.utils import tenant_context
        from kiosk.models import PaymentsIntent

        tenant = self.scope.get("tenant")
        if tenant is None:
            logger.error(f"_paiement_appartient_a : aucun tenant dans le scope pour {self.room_name}")
            return False

        try:
            with tenant_context(tenant):
                payment_intent = PaymentsIntent.objects.select_related("terminal").get(
                    payment_intent_stripe_id=self.room_name,
                )
                # Un TPE non appaire (term_user=None) n'appartient a aucune borne.
                # / An unpaired terminal (term_user=None) belongs to no device.
                return payment_intent.terminal.term_user_id == user.id
        except Exception as erreur:
            logger.error(f"_paiement_appartient_a : {self.room_name} introuvable : {erreur}")
            return False

    @database_sync_to_async
    def get_finished_template_name(self):
        """
        Lit le statut reel du paiement en base et renvoie le nom du template final
        si le paiement est termine, sinon None. Renvoie aussi le contexte de
        l'ecran final (PaymentsIntent.contexte_ecran_final).
        / Reads the real payment status from DB; returns (final template name or
        None, final screen context).

        room_name == payment_intent_stripe_id
        (voir kiosk/routing.py et kiosk/templates/kiosk/waiting_credit_card_terminal.html)
        """
        from django_tenants.utils import tenant_context
        from kiosk.models import PaymentsIntent

        # Meme contrainte que _paiement_appartient_a : PaymentsIntent est TENANT_APP,
        # le thread sync est sur le schema public -> tenant_context obligatoire.
        # / Same as _paiement_appartient_a: TENANT_APP on the public sync thread.
        tenant = self.scope.get("tenant")
        if tenant is None:
            return None, {}
        try:
            with tenant_context(tenant):
                payment_intent = PaymentsIntent.objects.get(payment_intent_stripe_id=self.room_name)
                statut = payment_intent.status
                contexte_ecran_final = payment_intent.contexte_ecran_final()
        except Exception:
            return None, {}

        if statut == PaymentsIntent.SUCCEEDED:
            return "success.html", contexte_ecran_final
        if statut == PaymentsIntent.CANCELED:
            return "cancel.html", contexte_ecran_final
        # Paiement encore en cours : le polling enverra la suite.
        # / Still in progress: polling will send the rest.
        return None, {}

    async def replay_payment_state_if_finished(self):
        """
        Renvoie immediatement l'ecran final (succes/annule) si le paiement est
        deja termine au moment ou ce client (re)connecte. Sinon ne fait rien.
        / Immediately replays the final screen if the payment is already finished.
        """
        template_name, contexte_ecran_final = await self.get_finished_template_name()
        if not template_name:
            return
        logger.info(f"Rejeu d'etat WS pour {self.room_name} -> kiosk/{template_name}")
        # Meme rendu que la methode `template()` : le HTML porte un hx-swap-oob
        # qui remplace #tb-kiosque cote borne. Le contexte a la meme forme que
        # l'evenement de kiosk/tasks.py (montant ajoute, nouveau solde).
        # / Same render as `template()`: the HTML carries an hx-swap-oob. Context
        # has the same shape as kiosk/tasks.py's event.
        html = get_template(f"kiosk/{template_name}").render(
            context={"event": contexte_ecran_final},
        )
        await self.send(text_data=html)

    async def disconnect(self, close_code):
        await self.channel_layer.group_discard(self.room_name, self.channel_name)

    async def receive(self, text_data):
        """Non utilise cote kiosk : le serveur pousse, la borne ne parle pas.
        / Not used on the kiosk side: server pushes, the kiosk does not talk back."""
        pass

    # Recoit un message du group Redis. Doit avoir le meme nom que le type du
    # message envoye par `group_send` (ex : depuis kiosk/tasks.py).
    # / Receives a message from the Redis group. Must have the same name as the
    # `type` sent by `group_send` (e.g. from kiosk/tasks.py).
    async def template(self, event):
        logger.info(f"template event: {event}")
        template_name = event["template"]

        # Le contexte de l'ecran final (montant, nouveau solde, statut certain)
        # est RELU en base ici, plutot que pris tel quel dans l'evenement : un
        # worker Celery pas encore redemarre enverrait un evenement incomplet,
        # et l'ecran de refus deviendrait « incertain » a tort.
        # / The final screen context is RE-READ from the DB here, so an outdated
        # Celery worker sending an incomplete event cannot degrade the screen.
        _nom_du_template_en_base, contexte_depuis_la_base = await self.get_finished_template_name()
        contexte_de_l_ecran = dict(event)
        contexte_de_l_ecran.update(contexte_depuis_la_base)

        html = get_template(f"kiosk/{template_name}").render(context={"event": contexte_de_l_ecran})
        await self.send(text_data=html)

    async def message(self, event):
        """
        Message de progression du polling (kiosk/tasks.py envoie type='message'
        a chaque tick, avant l'evenement final type='template'). Le front kiosk
        garde la zone #message masquee (voir waiting_credit_card_terminal.html) :
        on logge simplement l'evenement. Sans ce handler, group_send lève une
        exception (pas de handler pour ce type) qui ferme le websocket a chaque tick.
        / Polling progress message (kiosk/tasks.py sends type='message' on every
        tick, before the final type='template' event). The kiosk front keeps the
        #message zone hidden: we just log the event. Without this handler,
        group_send raises (no handler for this type), closing the websocket on
        every tick.
        """
        logger.info(f"message event: {event}")
