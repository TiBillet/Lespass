"""
Client HTTP vers le serveur Django Lespass.
/ HTTP client for the Django Lespass server.

LOCALISATION : controlvanne/Pi/network/backend_client.py

Endpoints appeles :
- POST /controlvanne/api/tireuse/ping/       → test connexion + config tireuse
- POST /controlvanne/api/tireuse/authorize/  → badge NFC → autorisation
- POST /controlvanne/api/tireuse/event/      → evenement temps reel
- POST /controlvanne/auth-kiosk/             → token API → cookie session
"""

import socket
import time
from http.cookiejar import DefaultCookiePolicy
from urllib.parse import urlparse

import requests
from config.settings import SERVER_URL, API_KEY, TIREUSE_UUID, SSL_VERIFY
from utils.logger import logger
from utils.exceptions import BackendError

# Délais de authorize, en secondes : (connexion, attente de la réponse).
# Sur un Pi en 4G, la réponse peut dépasser 1,5 s. Un délai trop court fait
# abandonner le Pi alors que le serveur a déjà autorisé la carte.
# / authorize timeouts in seconds: (connect, read). On 4G the answer can exceed 1.5 s.
AUTHORIZE_TIMEOUT_S = (3.0, 4.0)

# Au-delà de cette inactivité (en secondes), authorize repart d'une connexion neuve.
# Une connexion inactive peut être coupée en silence en chemin (box, réseau 4G).
# La réutiliser ferait attendre tout le délai de réponse avant de reconnecter.
# / Beyond this idle time (seconds), authorize opens a fresh connection.
# TODO : régler cette valeur d'après la durée de vie réelle d'une connexion
# inactive en 4G.
# / Tune this value from the real idle lifetime of a 4G connection.
IDLE_RECONNECT_S = 60.0


class BackendClient:
    """
    Client HTTP pour communiquer avec le ViewSet DRF de controlvanne.
    Auth : header Authorization: Api-Key <cle_unique> (TireuseAPIKey via discovery).
    / HTTP client for the controlvanne DRF ViewSet.
    Auth: Authorization: Api-Key <unique_key> (TireuseAPIKey via discovery).
    """

    def __init__(self):
        self.server_url = SERVER_URL.rstrip("/")
        self.tireuse_uuid = TIREUSE_UUID
        self.headers = {
            "Content-Type": "application/json",
            "Authorization": f"Api-Key {API_KEY}",
        }
        # Connexion HTTP réutilisée d'un appel à l'autre (keep-alive).
        # Ouvrir une connexion (TCP puis poignée de main TLS) coûte plus d'une
        # seconde sur un Pi en 4G. Elle n'est payée qu'une fois, pas à chaque badge.
        # / HTTP connection reused across calls (keep-alive): the TCP + TLS opening
        # cost is paid once, not on every badge.
        self.http = requests.Session()
        # Aucun cookie n'est gardé. L'API de la tireuse s'authentifie par la clé
        # seule, sans état. Sans ce blocage, le cookie de session posé par
        # auth-kiosk serait renvoyé à chaque appel.
        # / No cookie kept: the tap API authenticates by key only, statelessly.
        self.http.cookies.set_policy(DefaultCookiePolicy(allowed_domains=[]))
        self.last_request_ts = 0.0

    def _post(self, url, payload, timeout):
        """POST via la connexion reutilisee ; memorise l'heure du dernier appel abouti.
        / POST through the reused connection; records the last successful call time."""
        response = self.http.post(url, json=payload, headers=self.headers, timeout=timeout, verify=SSL_VERIFY)
        self.last_request_ts = time.monotonic()
        return response

    def ping(self):
        """
        POST /controlvanne/api/tireuse/ping/
        Test de connectivite + recuperation de la config tireuse.
        / Connectivity test + tap config retrieval.

        :return: dict avec status, tireuse (nom, prix, calibration, reservoir)
        :raises BackendError: si le serveur est injoignable
        """
        url = f"{self.server_url}/controlvanne/api/tireuse/ping/"
        payload = {"tireuse_uuid": self.tireuse_uuid}
        # Adresse du Pi sur le réseau du lieu, affichée dans l'admin de la tireuse
        # / Pi address on the venue network, shown in the tap admin
        ip_locale = self._adresse_ip_locale()
        if ip_locale:
            payload["ip_locale"] = ip_locale

        try:
            response = self._post(url, payload, 5.0)
            if response.status_code == 200:
                return response.json()
            else:
                logger.warning(f"Ping: HTTP {response.status_code} — {response.text[:200]}")
                return {"status": "error", "message": f"HTTP {response.status_code}"}
        except Exception as e:
            logger.error(f"Ping impossible: {e}")
            raise BackendError(f"Serveur injoignable: {e}") from e

    def _adresse_ip_locale(self):
        """
        Adresse IP locale du Pi : celle de l'interface qui mène au serveur.
        / The Pi's local IP: the one of the interface that reaches the server.

        Un socket UDP « connecté » n'envoie aucun paquet : le système choisit
        seulement l'interface de sortie, et getsockname() donne son adresse.
        Si le réseau ou le DNS ne répond pas, on renvoie None : le ping part
        quand même, sans l'adresse.
        / A "connected" UDP socket sends nothing: the OS only picks the outgoing
        interface. On failure, None: the ping is still sent, without the address.
        """
        hote_du_serveur = urlparse(self.server_url).hostname
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sonde:
                sonde.connect((hote_du_serveur, 443))
                return sonde.getsockname()[0]
        except OSError as e:
            logger.warning(f"Adresse IP locale introuvable : {e}")
            return None

    def authorize(self, uid):
        """
        POST /controlvanne/api/tireuse/authorize/
        Badge NFC pose → verification solde wallet → autorisation.
        / NFC badge placed → wallet balance check → authorization.

        :param uid: str — UID hex de la carte NFC (ex: "741ECC2A")
        :return: dict avec authorized, session_id, allowed_ml, solde_centimes, etc.
                 Une réponse illisible (page d'erreur HTML) devient un refus.
        :raises BackendError: seulement sur une erreur réseau (serveur injoignable,
                 délai dépassé)

        CONNEXION PARTAGÉE : self.http sert aussi au fil de l'envoyeur
        (network/envoyeur_d_evenements.py). C'est sûr parce que la boucle n'appelle
        authorize qu'une fois la file de l'envoyeur vide (tibeer_controller.py,
        _handle_new_session). Tout nouvel appel direct depuis la boucle (ping
        périodique...) devra attendre la file de la même façon, sinon les deux fils
        utiliseraient la connexion en même temps (et http.close() ci-dessous
        couperait un envoi en cours).
        / Shared Session: safe only because authorize runs with the sender queue empty.
        """
        url = f"{self.server_url}/controlvanne/api/tireuse/authorize/"
        payload = {
            "tireuse_uuid": self.tireuse_uuid,
            "uid": uid,
        }

        # Connexion inactive depuis trop longtemps : on la ferme pour en ouvrir une neuve
        # plutot que risquer une connexion morte (cf. IDLE_RECONNECT_S).
        # / Idle for too long: close it and open a fresh one (see IDLE_RECONNECT_S).
        if time.monotonic() - self.last_request_ts > IDLE_RECONNECT_S:
            self.http.close()

        # Seule une erreur RÉSEAU lève BackendError : le contrôleur réessaie alors.
        # Si le serveur a répondu, même en erreur, il n'y a pas de nouvel essai.
        # Un nouvel essai relancerait la clôture d'une session orpheline côté
        # serveur, donc sa facturation.
        # / Only a NETWORK error raises BackendError (the controller retries).
        # A server answer, even an error, is never retried.
        try:
            response = self._post(url, payload, AUTHORIZE_TIMEOUT_S)
        except requests.exceptions.RequestException as erreur_reseau:
            logger.error(f"Authorize impossible: {erreur_reseau}")
            raise BackendError(f"Erreur reseau authorize: {erreur_reseau}") from erreur_reseau

        # Le serveur a répondu. Une page d'erreur HTML (par exemple HTTP 500)
        # n'est pas du JSON : elle est traitée comme un refus.
        # / The server answered. A non-JSON error page (e.g. HTTP 500) is a refusal.
        try:
            reponse_du_serveur = response.json()
        except ValueError:
            logger.error(f"Authorize : reponse illisible du serveur (HTTP {response.status_code})")
            return {
                "authorized": False,
                "message": f"Reponse illisible du serveur (HTTP {response.status_code})",
            }

        # 200 (carte autorisée ou refusée), 403, 404... : on renvoie ce que dit le serveur.
        # / 200 (authorized or refused), 403, 404...: return the server's answer.
        return reponse_du_serveur

    def send_event(self, event_type, uid, volume_ml=0, carte_a_retirer=False):
        """
        POST /controlvanne/api/tireuse/event/
        Envoie un evenement temps reel (pour_start, pour_update, pour_end, card_removed).
        / Sends a real-time event.

        :param event_type: str — "pour_start", "pour_update", "pour_end", "card_removed"
        :param uid: str — UID hex de la carte NFC
        :param volume_ml: float — volume cumule depuis le debut de la session (ml)
        :param carte_a_retirer: bool — vanne fermee carte encore posee (minuteur
                                d'inactivite) : l'ecran demande de retirer la carte
        :return: dict avec status, event_type, session_id, volume_ml (+ montant_centimes pour pour_end)
        """
        url = f"{self.server_url}/controlvanne/api/tireuse/event/"
        payload = {
            "tireuse_uuid": self.tireuse_uuid,
            "uid": uid,
            "event_type": event_type,
            "volume_ml": str(round(volume_ml, 2)),
        }
        if carte_a_retirer:
            payload["carte_a_retirer"] = True

        # Délai court pour pour_update et pour_start : ils ne servent qu'à l'écran.
        # Délai plus long pour pour_end et card_removed, qui portent la facture.
        # Ces appels partent du fil de l'envoyeur (network/envoyeur_d_evenements.py) :
        # ils ne bloquent pas la boucle qui pilote la vanne, mais un délai court
        # libère plus vite l'envoyeur pour l'événement suivant.
        # / Short timeout for screen-only events, longer for billing ones. Sent from
        # the sender thread: they never block the valve loop.
        timeout = 1.0 if event_type in ("pour_update", "pour_start") else 3.0

        # Durée de chaque appel dans le journal (console, donc journald, donc la
        # supervision). L'heure de la ligne, le chemin /event/ et la durée se
        # comparent au journal d'accès de Traefik sur le serveur :
        # - Traefik voit la requête vite, mais le Pi attend → réseau ou réponse lente ;
        # - Traefik ne voit rien → la requête n'est jamais arrivée.
        # Le type d'erreur dit où ça a coincé : ConnectTimeout = connexion
        # impossible ; ReadTimeout = connecté, mais réponse trop lente.
        # / Each call's duration goes to the log (console → journald → supervision),
        # to be matched with Traefik's access log. The error type says where it got stuck.
        debut_de_l_appel = time.monotonic()
        try:
            response = self._post(url, payload, timeout)
        except Exception as e:
            duree_ms = (time.monotonic() - debut_de_l_appel) * 1000
            logger.error(
                f"Event {event_type} impossible apres {duree_ms:.0f} ms "
                f"({type(e).__name__}, delai {timeout} s) : {e}"
            )
            raise BackendError(f"Erreur reseau event: {e}") from e

        duree_ms = (time.monotonic() - debut_de_l_appel) * 1000
        if response.status_code == 200:
            logger.info(f"Event {event_type} : HTTP 200 en {duree_ms:.0f} ms (volume {payload['volume_ml']} ml)")
            return response.json()
        logger.error(f"Event {event_type} : HTTP {response.status_code} en {duree_ms:.0f} ms")
        return None

    def auth_kiosk(self):
        """
        POST /controlvanne/auth-kiosk/
        Obtient un jeton à usage unique (5 minutes) pour l'auth kiosk.
        main.py ouvre ensuite Chromium sur kiosk/<uuid>/?kiosk_token=<jeton> ;
        la page du kiosk consomme le jeton et pose le cookie de session.
        / Gets a one-time token (5 minutes) for kiosk auth.
        main.py then opens Chromium on kiosk/<uuid>/?kiosk_token=<token>;
        the kiosk page consumes it and sets the session cookie.

        :return: tuple (session_key, kiosk_token)
        :raises BackendError: si le serveur est injoignable
        """
        url = f"{self.server_url}/controlvanne/auth-kiosk/"

        try:
            response = self._post(url, {}, 5.0)
            if response.status_code == 200:
                data = response.json()
                session_key = data.get("session_key", "")
                kiosk_token = data.get("kiosk_token", "")
                logger.info(f"Auth kiosk OK — token obtenu")
                return session_key, kiosk_token
            else:
                logger.error(f"Auth kiosk: HTTP {response.status_code}")
                raise BackendError(f"Auth kiosk echoue: HTTP {response.status_code}")
        except requests.exceptions.RequestException as e:
            logger.error(f"Auth kiosk impossible: {e}")
            raise BackendError(f"Auth kiosk impossible: {e}") from e
