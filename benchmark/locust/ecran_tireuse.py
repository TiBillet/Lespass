"""
Écran d'une tireuse vu par le banc : WebSocket du kiosk, et latence des pour_update.
/ A tap screen as seen by the bench: kiosk WebSocket, and pour_update latency.

LOCALISATION : benchmark/locust/ecran_tireuse.py (utilisé par locustfile.py, scénario S5)

CE QU'ON MESURE
Sur un vrai Pi, chaque pour_update fait monter les chiffres de l'écran : le serveur
reçoit l'événement, puis pousse un message au WebSocket de l'écran
(controlvanne/consumers.py). Ici, chaque tireuse du banc ouvre ce WebSocket comme le
ferait Chromium, et note, pour chaque pour_update, le temps entre l'ENVOI de
l'événement et l'ARRIVÉE du message à l'écran. Un message qui n'arrive pas compte
comme perdu.
/ Each bench tap opens the screen WebSocket like Chromium would, and measures the time
between sending a pour_update and receiving the screen message. Missing = lost.

LIEN ENVOI ↔ MESSAGE
Le message de l'écran porte `volume_ml`, le volume reçu par le serveur. Le banc envoie
des volumes tous différents pendant un tirage : le volume sert d'étiquette.
/ The screen message carries volume_ml; volumes differ within a pour: the volume is the key.

CLIENT WEBSOCKET MINIMAL
L'image Locust n'a pas de client WebSocket. Celui-ci utilise la bibliothèque standard
(socket, ssl) : Locust remplace ces modules par leurs versions gevent, donc la lecture
attend sans bloquer les autres utilisateurs. Même principe que
controlvanne/Pi/tests/sonde_latence_ecran.py (le conteneur Locust ne voit que
benchmark/locust/ : le code n'est pas partagé).
/ Minimal stdlib WebSocket client (gevent-patched by Locust).
"""

import base64
import json
import os
import socket
import ssl
import struct
import time

import gevent
import requests

# Temps laissé à un message pour arriver, à la fin d'un tirage, avant de le compter perdu
# / Time left for a message to arrive, at the end of a pour, before counting it lost
DELAI_AVANT_DE_COMPTER_UN_MESSAGE_PERDU_S = 3.0


class EcranDeTireuse:
    """
    Le WebSocket de l'écran d'une tireuse, et la mesure de ses messages.
    / A tap screen WebSocket, and the measurement of its messages.

    :param signaler: fonction (type, nom, duree_ms, erreur) qui ajoute une ligne aux
                     statistiques Locust (locustfile.signaler_une_issue, environnement lié)
    """

    def __init__(self, domaine, uuid_de_la_tireuse, cle_api, ip_vue_par_lespass, autorite, signaler):
        self.domaine = domaine
        self.uuid_de_la_tireuse = uuid_de_la_tireuse
        self.cle_api = cle_api
        self.ip_vue_par_lespass = ip_vue_par_lespass
        self.autorite = autorite
        self.signaler = signaler
        self.sock = None
        self.tampon = b""
        self.est_ouvert = False
        # volume (arrondi au centième) → heure d'envoi du pour_update
        # / volume (rounded) → pour_update send time
        self.envois_en_attente = {}

    # ── Ouverture ────────────────────────────────────────────────────────

    def ouvrir(self):
        """
        Session kiosk (auth-kiosk avec la clé de la tireuse, comme le Pi), puis WebSocket
        /ws/rfid/<uuid>/ et lecture des messages dans un greenlet.
        / Kiosk session, then the WebSocket, read in a greenlet.
        """
        http = requests.Session()
        http.verify = self.autorite
        http.headers["X-Forwarded-For"] = self.ip_vue_par_lespass
        reponse = http.post(
            f"https://{self.domaine}/controlvanne/auth-kiosk/",
            headers={"Authorization": f"Api-Key {self.cle_api}"},
            json={},
            timeout=10,
        )
        reponse.raise_for_status()
        cookie_de_session = http.cookies.get("sessionid") or reponse.json().get("session_key")

        connexion = socket.create_connection((self.domaine, 443), timeout=10)
        if isinstance(self.autorite, str):
            contexte_tls = ssl.create_default_context(cafile=self.autorite)
        else:
            contexte_tls = ssl.create_default_context()
        self.sock = contexte_tls.wrap_socket(connexion, server_hostname=self.domaine)
        self.tampon = b""

        # Poignée de main. Origin obligatoire (AllowedHostsOriginValidator, TiBillet/asgi.py).
        # / Handshake. Origin is mandatory.
        cle = base64.b64encode(os.urandom(16)).decode()
        requete = (
            f"GET /ws/rfid/{self.uuid_de_la_tireuse}/ HTTP/1.1\r\n"
            f"Host: {self.domaine}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {cle}\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            f"Origin: https://{self.domaine}\r\n"
            f"Cookie: sessionid={cookie_de_session}\r\n"
            f"X-Forwarded-For: {self.ip_vue_par_lespass}\r\n"
            "\r\n"
        )
        self.sock.sendall(requete.encode())
        entete = self._lire_jusqu_a(b"\r\n\r\n")
        premiere_ligne = entete.split(b"\r\n", 1)[0].decode(errors="replace")
        if " 101 " not in premiere_ligne:
            raise RuntimeError(f"WebSocket refusé : {premiere_ligne}")

        # Plus de délai sur la lecture : le greenlet attend les messages sans fin
        # / No read timeout: the greenlet waits for messages forever
        self.sock.settimeout(None)
        self.est_ouvert = True
        gevent.spawn(self._lire_les_messages)

    # ── Mesure ───────────────────────────────────────────────────────────

    def noter_un_envoi(self, volume_ml, heure_d_envoi):
        """À appeler juste AVANT d'envoyer un pour_update. / Call right BEFORE sending."""
        self.envois_en_attente[round(float(volume_ml), 2)] = heure_d_envoi

    def compter_les_messages_perdus(self):
        """
        Fin d'un tirage : laisse aux messages en retard le temps d'arriver, puis compte
        les autres comme perdus.
        / End of a pour: wait for late messages, then count the rest as lost.
        """
        fin_de_l_attente = time.time() + DELAI_AVANT_DE_COMPTER_UN_MESSAGE_PERDU_S
        while self.envois_en_attente and time.time() < fin_de_l_attente:
            gevent.sleep(0.05)
        for _volume in list(self.envois_en_attente):
            self.signaler(
                "ECRAN",
                "tireuse ecran (pour_update)",
                DELAI_AVANT_DE_COMPTER_UN_MESSAGE_PERDU_S * 1000,
                RuntimeError("message de l'ecran perdu"),
            )
        self.envois_en_attente.clear()

    # ── Lecture du WebSocket (greenlet) ──────────────────────────────────

    def _lire_les_messages(self):
        """
        Lit les messages tant que la connexion vit. Un message dont le volume attend
        son arrivée donne une ligne « tireuse ecran (pour_update) » avec sa latence.
        / Reads messages; a message matching a pending volume gives a latency line.
        """
        try:
            while True:
                texte = self._lire_un_message_texte()
                heure_d_arrivee = time.time()
                try:
                    message = json.loads(texte)
                except ValueError:
                    continue
                volume = message.get("volume_ml")
                if volume is None:
                    continue
                cle = round(float(volume), 2)
                heure_d_envoi = self.envois_en_attente.pop(cle, None)
                if heure_d_envoi is not None:
                    self.signaler(
                        "ECRAN",
                        "tireuse ecran (pour_update)",
                        (heure_d_arrivee - heure_d_envoi) * 1000,
                        None,
                    )
        except Exception as erreur:
            self.est_ouvert = False
            self.signaler("ISSUE", f"ecran : connexion perdue ({type(erreur).__name__})", 0, None)

    def _lire_un_message_texte(self):
        """Renvoie le prochain message texte ; répond aux ping ; lève sur fermeture.
        / Returns the next text message; answers pings; raises on close."""
        while True:
            octet_1, octet_2 = self._lire_des_octets(2)
            code = octet_1 & 0x0F
            longueur = octet_2 & 0x7F
            if longueur == 126:
                longueur = struct.unpack(">H", self._lire_des_octets(2))[0]
            elif longueur == 127:
                longueur = struct.unpack(">Q", self._lire_des_octets(8))[0]
            donnees = self._lire_des_octets(longueur)
            if code == 0x1:
                return donnees.decode()
            if code == 0x9:
                self._envoyer_une_trame(0xA, donnees)
            if code == 0x8:
                raise ConnectionError("WebSocket fermé par le serveur")

    def _lire_jusqu_a(self, separateur):
        while separateur not in self.tampon:
            morceau = self.sock.recv(4096)
            if not morceau:
                raise ConnectionError("connexion fermée")
            self.tampon += morceau
        avant, _, apres = self.tampon.partition(separateur)
        self.tampon = apres
        return avant

    def _lire_des_octets(self, nombre):
        while len(self.tampon) < nombre:
            morceau = self.sock.recv(4096)
            if not morceau:
                raise ConnectionError("connexion fermée")
            self.tampon += morceau
        donnees, self.tampon = self.tampon[:nombre], self.tampon[nombre:]
        return donnees

    def _envoyer_une_trame(self, code, donnees):
        # Un client doit masquer ses trames (RFC 6455) / Clients must mask their frames
        masque = os.urandom(4)
        donnees_masquees = bytes(octet ^ masque[i % 4] for i, octet in enumerate(donnees))
        self.sock.sendall(bytes([0x80 | code, 0x80 | len(donnees)]) + masque + donnees_masquees)
