#!/usr/bin/env python3
"""
Sonde de latence de l'écran de la tireuse.
/ Tap screen latency probe.

LOCALISATION : controlvanne/Pi/tests/sonde_latence_ecran.py

À QUOI ÇA SERT
Mesurer le temps entre l'envoi d'un événement par le Pi et l'arrivée du
message correspondant sur le WebSocket de l'écran. C'est le chemin complet :
Pi → Traefik → gunicorn → Redis → daphne → WebSocket. Seuls Chromium et le
lecteur de carte sont hors de la mesure.
/ Measures the time between a Pi event and the matching WebSocket message.

SANS EFFET EN BASE
La sonde envoie « card_removed » avec un UID inventé (SONDE-xxxx). Aucune
session n'existe pour cette carte : le serveur ne facture rien, n'appelle pas
l'ancien Fedow, et pousse seulement « écran en attente » au kiosk
(viewsets.py, event, cas « card_removed sans session »).
/ No DB effect: card_removed with a fake UID only pushes "idle" to the kiosk.

ATTENTION : LANCER QUAND LA TIREUSE EST AU REPOS.
Chaque essai remet l'écran en attente. Pendant un service, l'écran du client
reviendrait à l'accueil.
/ Run while the tap is idle: each try resets the screen to idle.

LANCER (sur le Pi, en SSH) :
    cd ~/tibeer/controlvanne/Pi
    .venv/bin/python tests/sonde_latence_ecran.py          # 30 essais
    .venv/bin/python tests/sonde_latence_ecran.py 100      # 100 essais

La configuration vient du .env du Pi : SERVER_URL, API_KEY, TIREUSE_UUID,
SSL_VERIFY. Les mêmes variables d'environnement passent devant le .env.

FLUX :
1. POST /controlvanne/auth-kiosk/ avec la clé de la tireuse → cookie de session
   « kiosk » (le même droit que l'écran du Pi).
2. Ouverture du WebSocket /ws/rfid/<uuid>/ avec ce cookie. Le client WebSocket
   est écrit avec la bibliothèque standard : le Pi n'a pas de paquet pour ça.
3. Pour chaque essai : POST event card_removed, puis attente du message.
4. Résumé : médiane, 95e centile, maximum, messages perdus.

Chaque essai est aussi visible côté serveur :
- journal gunicorn : « Event card_removed tireuse=… traite en N ms » ;
- journal d'accès de Traefik : POST /controlvanne/api/tireuse/event/.
"""

import base64
import json
import os
import socket
import ssl
import struct
import sys
import time
import uuid
from urllib.parse import urlparse

import requests

# Le .env est à côté de main.py, un dossier au-dessus de tests/. python-dotenv est
# dans le venv du Pi ; ailleurs, les variables d'environnement suffisent.
# / The .env sits next to main.py. python-dotenv is in the Pi venv; elsewhere,
# environment variables are enough.
try:
    from dotenv import load_dotenv

    load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".env"))
except ImportError:
    pass

SERVER_URL = os.getenv("SERVER_URL", "").rstrip("/")
API_KEY = os.getenv("API_KEY", "")
TIREUSE_UUID = os.getenv("TIREUSE_UUID", "")
SSL_VERIFY = os.getenv("SSL_VERIFY", "True").lower() != "false"

# Attente maximale d'un message avant de le compter comme perdu (secondes)
# / Max wait for a message before counting it as lost (seconds)
ATTENTE_MAX_DU_MESSAGE_S = 10.0

# Pause entre deux essais : le rythme des pour_update du Pi (1 par seconde)
# / Pause between tries: the Pi's pour_update pace (1 per second)
PAUSE_ENTRE_DEUX_ESSAIS_S = 1.0


# ──────────────────────────────────────────────────────────────────────
# Client WebSocket minimal (lecture seule, bibliothèque standard)
# / Minimal WebSocket client (read only, standard library)
# ──────────────────────────────────────────────────────────────────────


class WebSocketMinimal:
    """
    Ouvre un WebSocket et lit les messages texte. Répond aux « ping » du serveur
    (daphne coupe un client qui ne répond pas). N'envoie rien d'autre.
    / Opens a WebSocket and reads text messages. Answers server pings.
    """

    def __init__(self, url_https, chemin, cookie_de_session):
        adresse = urlparse(url_https)
        self.hote = adresse.hostname
        port = adresse.port or 443
        connexion = socket.create_connection((self.hote, port), timeout=10)
        contexte_tls = ssl.create_default_context()
        if not SSL_VERIFY:
            contexte_tls.check_hostname = False
            contexte_tls.verify_mode = ssl.CERT_NONE
        self.sock = contexte_tls.wrap_socket(connexion, server_hostname=self.hote)
        self.tampon = b""

        # Poignée de main HTTP « Upgrade ». L'en-tête Origin est obligatoire :
        # le serveur refuse un WebSocket dont l'origine n'est pas son domaine
        # (AllowedHostsOriginValidator, TiBillet/asgi.py).
        # / HTTP upgrade handshake. Origin is mandatory (AllowedHostsOriginValidator).
        cle = base64.b64encode(os.urandom(16)).decode()
        requete = (
            f"GET {chemin} HTTP/1.1\r\n"
            f"Host: {self.hote}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {cle}\r\n"
            "Sec-WebSocket-Version: 13\r\n"
            f"Origin: https://{self.hote}\r\n"
            f"Cookie: sessionid={cookie_de_session}\r\n"
            "\r\n"
        )
        self.sock.sendall(requete.encode())
        reponse = self._lire_jusqu_a(b"\r\n\r\n")
        premiere_ligne = reponse.split(b"\r\n", 1)[0].decode(errors="replace")
        if " 101 " not in premiere_ligne:
            raise RuntimeError(f"WebSocket refusé : {premiere_ligne}")

    def _lire_jusqu_a(self, separateur):
        while separateur not in self.tampon:
            morceau = self.sock.recv(4096)
            if not morceau:
                raise ConnectionError("Connexion fermée par le serveur")
            self.tampon += morceau
        avant, _, apres = self.tampon.partition(separateur)
        self.tampon = apres
        return avant

    def _lire_octets(self, nombre):
        while len(self.tampon) < nombre:
            morceau = self.sock.recv(4096)
            if not morceau:
                raise ConnectionError("Connexion fermée par le serveur")
            self.tampon += morceau
        donnees, self.tampon = self.tampon[:nombre], self.tampon[nombre:]
        return donnees

    def _envoyer_trame(self, code, donnees):
        # Un client doit masquer ses trames (RFC 6455) / Clients must mask frames
        masque = os.urandom(4)
        donnees_masquees = bytes(octet ^ masque[i % 4] for i, octet in enumerate(donnees))
        entete = bytes([0x80 | code, 0x80 | len(donnees)])
        self.sock.sendall(entete + masque + donnees_masquees)

    def lire_un_message(self, attente_max_s):
        """
        Renvoie le texte du prochain message, ou None si rien n'arrive à temps.
        / Returns the next text message, or None on timeout.
        """
        self.sock.settimeout(attente_max_s)
        try:
            while True:
                octet_1, octet_2 = self._lire_octets(2)
                code = octet_1 & 0x0F
                longueur = octet_2 & 0x7F
                if longueur == 126:
                    longueur = struct.unpack(">H", self._lire_octets(2))[0]
                elif longueur == 127:
                    longueur = struct.unpack(">Q", self._lire_octets(8))[0]
                donnees = self._lire_octets(longueur)
                if code == 0x1:  # texte / text
                    return donnees.decode()
                if code == 0x9:  # ping → pong
                    self._envoyer_trame(0xA, donnees)
                if code == 0x8:  # fermeture / close
                    raise ConnectionError("WebSocket fermé par le serveur")
        except socket.timeout:
            return None


# ──────────────────────────────────────────────────────────────────────
# Mesure / Measure
# ──────────────────────────────────────────────────────────────────────


def centile(valeurs_triees, pourcentage):
    """Valeur au centile demandé (liste déjà triée) / Value at the given percentile."""
    if not valeurs_triees:
        return 0.0
    rang = min(len(valeurs_triees) - 1, int(round(pourcentage / 100 * (len(valeurs_triees) - 1))))
    return valeurs_triees[rang]


def main():
    nombre_d_essais = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    if not (SERVER_URL and API_KEY and TIREUSE_UUID):
        print("SERVER_URL, API_KEY ou TIREUSE_UUID manquant (.env du Pi).")
        sys.exit(1)

    print(f"Serveur : {SERVER_URL} — tireuse {TIREUSE_UUID}")
    print("ATTENTION : la tireuse doit être au repos (chaque essai remet l'écran en attente).")

    http = requests.Session()
    entetes = {"Authorization": f"Api-Key {API_KEY}", "Content-Type": "application/json"}

    # 1. Cookie de session kiosk / Kiosk session cookie
    reponse = http.post(f"{SERVER_URL}/controlvanne/auth-kiosk/", headers=entetes, json={}, verify=SSL_VERIFY, timeout=10)
    reponse.raise_for_status()
    cookie_de_session = http.cookies.get("sessionid") or reponse.json().get("session_key")
    if not cookie_de_session:
        print("auth-kiosk n'a pas renvoyé de cookie de session.")
        sys.exit(1)

    # 2. WebSocket de la tireuse. Le premier message est l'état initial : on le lit.
    # / The tap's WebSocket. The first message is the initial state: read it.
    ecran = WebSocketMinimal(SERVER_URL, f"/ws/rfid/{TIREUSE_UUID}/", cookie_de_session)
    ecran.lire_un_message(3.0)

    uid_de_la_sonde = f"SONDE-{uuid.uuid4().hex[:6].upper()}"
    delais_ecran_ms = []
    durees_http_ms = []
    messages_perdus = 0

    for numero in range(1, nombre_d_essais + 1):
        debut = time.monotonic()
        heure_d_envoi = time.strftime("%H:%M:%S")
        reponse = http.post(
            f"{SERVER_URL}/controlvanne/api/tireuse/event/",
            headers=entetes,
            json={"tireuse_uuid": TIREUSE_UUID, "uid": uid_de_la_sonde, "event_type": "card_removed", "volume_ml": "0"},
            verify=SSL_VERIFY,
            timeout=ATTENTE_MAX_DU_MESSAGE_S,
        )
        duree_http_ms = (time.monotonic() - debut) * 1000
        durees_http_ms.append(duree_http_ms)

        # Le serveur pousse le message AVANT de répondre : il est peut-être déjà là.
        # / The server pushes BEFORE answering: the message may already be there.
        message = ecran.lire_un_message(ATTENTE_MAX_DU_MESSAGE_S)
        if message is None:
            messages_perdus += 1
            print(f"{numero:3d} {heure_d_envoi}  HTTP {reponse.status_code} {duree_http_ms:6.0f} ms   écran : PERDU")
        else:
            delai_ecran_ms = (time.monotonic() - debut) * 1000
            delais_ecran_ms.append(delai_ecran_ms)
            print(f"{numero:3d} {heure_d_envoi}  HTTP {reponse.status_code} {duree_http_ms:6.0f} ms   écran {delai_ecran_ms:6.0f} ms")
        time.sleep(PAUSE_ENTRE_DEUX_ESSAIS_S)

    delais_tries = sorted(delais_ecran_ms)
    http_tries = sorted(durees_http_ms)
    print()
    print(f"Essais : {nombre_d_essais}, messages perdus : {messages_perdus}")
    print(f"HTTP  : médiane {centile(http_tries, 50):.0f} ms, 95 % {centile(http_tries, 95):.0f} ms, max {max(http_tries):.0f} ms")
    if delais_tries:
        print(f"Écran : médiane {centile(delais_tries, 50):.0f} ms, 95 % {centile(delais_tries, 95):.0f} ms, max {max(delais_tries):.0f} ms")


if __name__ == "__main__":
    main()
