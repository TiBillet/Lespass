"""
tests/pytest/test_fedow_connexion_gardee_ouverte.py

La connexion HTTP vers l'ancien Fedow reste ouverte d'un appel à l'autre, sans
jamais risquer un double débit.
/ The HTTP connection to the old Fedow stays open across calls, with no risk of a
double debit.

LOCALISATION : tests/pytest/test_fedow_connexion_gardee_ouverte.py

CE QUI EST TESTÉ / WHAT IS TESTED
---------------------------------
`fedow_connect/fedow_api.py` envoie tout par UNE session HTTP par processus,
`SESSION_HTTP_VERS_FEDOW` :
1. `_get` et `_post` passent par elle, et ne créent pas de session à chaque appel
   (sinon chaque appel refait la poignée de main TLS).
2. Deux appels à la suite réutilisent la MÊME connexion TCP (keep-alive).
3. Elle refuse les cookies : sinon le cookie reçu pendant l'appel d'un lieu
   repartirait avec l'appel d'un autre lieu.
4. Connexion coupée après l'envoi : un GET (lecture) est renvoyé une fois et
   réussit ; un POST (débit) n'est JAMAIS renvoyé. Fedow ne le reçoit qu'une fois,
   et l'erreur remonte.

COMMENT / HOW
-------------
Un petit serveur HTTP local (fil d'exécution, port libre) joue l'ancien Fedow. Il
note chaque requête reçue : méthode, port du client (même port = même connexion
TCP), cookie envoyé. Il sait couper la connexion sans répondre, une fois, pour
simuler une connexion gardée ouverte que le proxy ferme au même moment.
En HTTP simple, sans TLS : la session monte le même adaptateur (nouvel essai) sur
http:// et https://. Le TLS lui-même n'est pas testé ici ; le banc de charge le
mesure (TECH_DOC/SESSIONS/CHARGE/CONSTATS-2026-12-01.md §7).
/ A tiny local HTTP server plays the old Fedow and records every request.

Aucune base de données, aucun appel au vrai Fedow.

Lancement / Run:
    docker exec lespass_django poetry run pytest \
        tests/pytest/test_fedow_connexion_gardee_ouverte.py -v
"""

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

import pytest
import requests

from fedow_connect import fedow_api


class FauxFedowLocal(BaseHTTPRequestHandler):
    """
    Faux ancien Fedow : répond 200 avec un cookie, ou coupe la connexion sans répondre.
    / Fake old Fedow: answers 200 with a cookie, or drops the connection unanswered.

    L'état est rangé sur le serveur (self.server), pour que le test le lise.
    """

    # HTTP/1.1 : la connexion reste ouverte après la réponse (keep-alive).
    # / HTTP/1.1: the connection stays open after the answer.
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        self._noter_puis_repondre("GET")

    def do_POST(self):
        # Le corps doit être lu en entier, sinon la connexion ne peut pas resservir.
        # / The body must be fully read, or the connection cannot be reused.
        longueur_du_corps = int(self.headers.get("Content-Length", 0))
        self.rfile.read(longueur_du_corps)
        self._noter_puis_repondre("POST")

    def _noter_puis_repondre(self, methode):
        requete_recue = {
            "methode": methode,
            "port_du_client": self.client_address[1],
            "cookie_envoye": self.headers.get("Cookie"),
        }
        self.server.requetes_recues.append(requete_recue)

        # Coupure simulée : Fedow a reçu la demande, mais la connexion tombe avant
        # la réponse. Le client ne peut pas savoir si la demande a été traitée.
        # / Simulated cut: the request arrived, the connection drops before the answer.
        if self.server.couper_sans_repondre.get(methode):
            self.server.couper_sans_repondre[methode] = False
            self.close_connection = True
            return

        corps_de_la_reponse = b'{"ok": true}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(corps_de_la_reponse)))
        self.send_header("Set-Cookie", "sessionid=cookie-du-lieu-a; Path=/")
        self.end_headers()
        self.wfile.write(corps_de_la_reponse)

    def log_message(self, format, *args):
        # Silence dans la sortie de pytest. / Quiet in pytest output.
        pass


@pytest.fixture
def faux_fedow():
    """
    Démarre le faux ancien Fedow sur un port libre, puis l'arrête.
    / Starts the fake old Fedow on a free port, then stops it.

    Les connexions déjà ouvertes par la session partagée sont fermées avant et
    après : chaque test part d'un réservoir de connexions vide.
    / Pooled connections are closed before and after: each test starts empty.
    """
    serveur = ThreadingHTTPServer(("127.0.0.1", 0), FauxFedowLocal)
    serveur.daemon_threads = True
    serveur.requetes_recues = []
    serveur.couper_sans_repondre = {}
    fil_du_serveur = threading.Thread(target=serveur.serve_forever, daemon=True)
    fil_du_serveur.start()

    fedow_api.SESSION_HTTP_VERS_FEDOW.close()
    fedow_api.SESSION_HTTP_VERS_FEDOW.cookies.clear()

    adresse_du_faux_fedow = f"http://127.0.0.1:{serveur.server_address[1]}/"
    yield serveur, adresse_du_faux_fedow

    fedow_api.SESSION_HTTP_VERS_FEDOW.close()
    serveur.shutdown()
    serveur.server_close()


class ConfigurationFedowFactice:
    """
    Le minimum que `_get` et `_post` lisent dans FedowConfig.
    / The minimum `_get` and `_post` read from FedowConfig.
    """

    def fedow_domain(self):
        return "fedow.exemple.invalid"

    def get_fedow_place_admin_apikey(self):
        return "cle-api-factice"


def test_get_et_post_passent_par_la_session_partagee():
    """
    `_get` et `_post` envoient par SESSION_HTTP_VERS_FEDOW, sans créer de session.
    / `_get` and `_post` send through the shared session, without creating one.

    Créer une session par appel ferme la connexion à chaque fois : chaque appel
    referait la poignée de main TLS.
    """
    reponse_factice = mock.Mock(status_code=200)
    creation_de_session_interdite = mock.Mock(
        side_effect=AssertionError("requests.Session() appelé : connexion non réutilisée")
    )

    with mock.patch.object(fedow_api.requests, "Session", creation_de_session_interdite), \
            mock.patch.object(fedow_api.SESSION_HTTP_VERS_FEDOW, "get", return_value=reponse_factice) as envoi_get, \
            mock.patch.object(fedow_api.SESSION_HTTP_VERS_FEDOW, "post", return_value=reponse_factice) as envoi_post:
        fedow_api._get(ConfigurationFedowFactice(), path="card/AABBCCDD", timeout=7)
        fedow_api._post(ConfigurationFedowFactice(), path="transaction", data={"montant": 100})

    assert envoi_get.call_count == 1
    assert envoi_post.call_count == 1

    # Le délai reste obligatoire à chaque appel (incident du 2026-06-11).
    # / The timeout stays mandatory on every call.
    assert envoi_get.call_args.kwargs["timeout"] == 7
    assert envoi_post.call_args.kwargs["timeout"] == 30
    assert envoi_get.call_args.args[0] == "https://fedow.exemple.invalid/card/AABBCCDD/"


def test_deux_appels_reutilisent_la_meme_connexion(faux_fedow):
    """
    Deux appels à la suite passent par la même connexion TCP (même port client).
    / Two calls in a row go through the same TCP connection (same client port).
    """
    serveur, adresse_du_faux_fedow = faux_fedow

    fedow_api.SESSION_HTTP_VERS_FEDOW.get(adresse_du_faux_fedow, timeout=5)
    fedow_api.SESSION_HTTP_VERS_FEDOW.post(adresse_du_faux_fedow, data="{}", timeout=5)
    fedow_api.SESSION_HTTP_VERS_FEDOW.get(adresse_du_faux_fedow, timeout=5)

    ports_des_clients = {requete["port_du_client"] for requete in serveur.requetes_recues}
    assert len(serveur.requetes_recues) == 3
    assert len(ports_des_clients) == 1


def test_la_session_partagee_refuse_les_cookies(faux_fedow):
    """
    Le cookie posé par Fedow n'est ni gardé ni renvoyé à l'appel suivant.
    / The cookie set by Fedow is neither kept nor sent back on the next call.

    Sinon il repartirait avec l'appel d'un autre lieu, servi par le même processus.
    """
    serveur, adresse_du_faux_fedow = faux_fedow

    fedow_api.SESSION_HTTP_VERS_FEDOW.get(adresse_du_faux_fedow, timeout=5)
    fedow_api.SESSION_HTTP_VERS_FEDOW.get(adresse_du_faux_fedow, timeout=5)

    assert len(fedow_api.SESSION_HTTP_VERS_FEDOW.cookies) == 0
    assert serveur.requetes_recues[1]["cookie_envoye"] is None


def test_get_coupe_apres_envoi_est_renvoye_une_fois(faux_fedow):
    """
    Connexion coupée après l'envoi d'un GET : nouvel essai, qui réussit.
    / Connection dropped after a GET was sent: one retry, which succeeds.

    Une lecture ne change rien chez Fedow : la renvoyer est sans risque.
    """
    serveur, adresse_du_faux_fedow = faux_fedow
    serveur.couper_sans_repondre["GET"] = True

    reponse = fedow_api.SESSION_HTTP_VERS_FEDOW.get(adresse_du_faux_fedow, timeout=5)

    assert reponse.status_code == 200
    methodes_recues = [requete["methode"] for requete in serveur.requetes_recues]
    assert methodes_recues == ["GET", "GET"]


def test_post_coupe_apres_envoi_n_est_jamais_renvoye(faux_fedow):
    """
    Connexion coupée après l'envoi d'un POST : PAS de nouvel essai, l'erreur remonte.
    / Connection dropped after a POST was sent: NO retry, the error is raised.

    Fedow a peut-être déjà débité. Renvoyer la demande risquerait un double débit.
    Fedow ne doit la recevoir qu'une seule fois.
    """
    serveur, adresse_du_faux_fedow = faux_fedow
    serveur.couper_sans_repondre["POST"] = True

    with pytest.raises(requests.exceptions.ConnectionError):
        fedow_api.SESSION_HTTP_VERS_FEDOW.post(
            adresse_du_faux_fedow, data='{"montant": 100}', timeout=5
        )

    methodes_recues = [requete["methode"] for requete in serveur.requetes_recues]
    assert methodes_recues == ["POST"]
