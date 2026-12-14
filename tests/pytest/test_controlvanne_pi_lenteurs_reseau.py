"""
Lenteurs réseau du client Pi de la tireuse : la vanne ne doit jamais en dépendre.
/ Network slowness of the tap Pi client: the valve must never depend on it.

LOCALISATION : tests/pytest/test_controlvanne_pi_lenteurs_reseau.py
Spec : TECH_DOC/SESSIONS/CONTROLVANNE/CHANTIER-08-boucle-locale-et-fil-reseau.md

Complète tests/pytest/test_controlvanne_pi_controleur.py (dont il réutilise les faux
objets) avec les cas réseau : envoi qui pend, DNS qui pend (vrai client requests),
serveur muet, pages HTML, réseau coupé puis rétabli, arrêt par SIGTERM.

RÈGLE : aucun sleep arbitraire. Les fils se donnent rendez-vous par des
threading.Event, avec un délai de sécurité jamais atteint quand tout va bien. Les
seules attentes réelles sont les délais du code testé (arrêt, délais de requests),
mesurés et bornés. Le lecteur « à rendez-vous » lance une action avant la lecture n°N.
/ No arbitrary sleep: threads meet through threading.Event.

Écrits par une relecture (agent Opus, 2026-12-08), vérifiés stables : 0 échec sur
160 passages du fichier, y compris sur un seul cœur.
"""

import json
import logging
import os
import signal
import socket
import threading
import time as horloge_reelle
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

# Importer le fichier voisin pose sys.path et le faux dotenv du code du Pi
# / Importing the sibling file sets sys.path and the dotenv stub
import test_controlvanne_pi_controleur  # noqa: F401
from test_controlvanne_pi_controleur import (
    CARTE,
    RIEN,
    DELAI_DE_SECURITE_DES_TESTS_S,
    EnvoyeurImmediat,
    FauxClientBloquable,
    FauxClientDuServeur,
    FauxDebitmetre,
    FauxEnvoyeurQuiNote,
    FauxLecteurAScenario,
    FausseHorloge,
    FausseVanneQuiSeSouvient,
    module_du_controleur,
    reponse_autorisee,
)
from controllers.tibeer_controller import TibeerController
from network.envoyeur_d_evenements import EnvoyeurDEvenements
from utils.exceptions import BackendError
from utils.logger import logger as journal_du_pi


class LecteurAvecRendezVous(FauxLecteurAScenario):
    """
    Lecteur à scénario qui, AVANT la lecture numéro N (1 = première), appelle
    l'action prévue pour N. Sert à synchroniser la boucle et l'envoyeur sans sleep.
    / Scripted reader running an action before read number N.
    """

    def __init__(self, lectures, vanne, client, actions_avant_la_lecture):
        super().__init__(lectures, vanne, client)
        self.actions_avant_la_lecture = actions_avant_la_lecture
        self.numero_de_lecture = 0

    def read_uid(self):
        self.numero_de_lecture += 1
        action = self.actions_avant_la_lecture.get(self.numero_de_lecture)
        if action is not None:
            action()
        # Même rejeu que FauxLecteurAScenario, sans lire le client (le vrai n'a pas
        # de liste d'événements) / Same replay, without reading the client
        if not self.lectures_a_rejouer:
            self.controleur.running = False
            return RIEN
        lecture = self.lectures_a_rejouer.pop(0)
        if not self.lectures_a_rejouer:
            self.controleur.running = False
        return lecture


def construire(
    monkeypatch, lectures, client, actions, envoyeur=None, delai_d_arret_s=2.0
):
    monkeypatch.setattr(module_du_controleur, "time", FausseHorloge())
    monkeypatch.setattr(
        module_du_controleur, "DELAI_MAX_ATTENTE_A_L_ARRET_S", delai_d_arret_s
    )
    vanne = FausseVanneQuiSeSouvient()
    lecteur = LecteurAvecRendezVous(lectures, vanne, client, actions)
    controleur = TibeerController(lecteur, vanne, FauxDebitmetre(6.5), client, envoyeur)
    lecteur.controleur = controleur
    return controleur, lecteur, vanne


# ──────────────────────────────────────────────────────────────────────
# A. Le cas mesuré sur le Pi : un pour_update bloqué, carte retirée
# ──────────────────────────────────────────────────────────────────────


def test_A_retrait_pendant_un_pour_update_bloque(monkeypatch):
    """
    Le cas mesuré sur le Pi : un pour_update pend, la carte est retirée. La vanne se ferme
    pendant que l'envoi pend encore ; un seul pour_update part (les suivants sont sautés).
    / A pour_update hangs, the card is removed: the valve closes anyway.
    """
    client = FauxClientBloquable(reponse_autorisee(), types_bloques=("pour_update",))
    etat = {}
    controleur_ref = {}

    def attendre_que_pour_start_soit_parti():
        assert controleur_ref["c"].envoyeur.attendre_que_tout_soit_parti(
            DELAI_DE_SECURITE_DES_TESTS_S
        )

    def attendre_que_pour_update_soit_bloque():
        assert client.envoi_bloque_commence.wait(DELAI_DE_SECURITE_DES_TESTS_S)

    def noter_puis_liberer():
        etat["vanne_ouverte"] = controleur_ref["c"].valve.est_ouverte
        etat["envoi_encore_bloque"] = client.envoi_bloque_en_cours
        client.feu_vert.set()

    # 30 lectures carte posée (t de 1000,0 à ~1002,8 s), puis 4 sans carte.
    lectures = [CARTE] * 30 + [RIEN] * 4
    actions = {
        3: attendre_que_pour_start_soit_parti,
        16: attendre_que_pour_update_soit_bloque,
        34: noter_puis_liberer,
    }
    controleur, _lecteur, vanne = construire(monkeypatch, lectures, client, actions)
    controleur_ref["c"] = controleur
    try:
        controleur.run()
    finally:
        client.feu_vert.set()

    assert etat == {"vanne_ouverte": False, "envoi_encore_bloque": True}
    # Un seul pour_update : pendant qu'il pend, les suivants sont sautés (R3, vrai envoyeur)
    assert [e[0] for e in client.evenements_envoyes] == [
        "pour_start",
        "pour_update",
        "pour_end",
        "card_removed",
    ]


# ──────────────────────────────────────────────────────────────────────
# B. R2 réel : authorize attend la fin d'un pour_end lent, plusieurs alertes
# ──────────────────────────────────────────────────────────────────────


class CompteurDAlertes(logging.Handler):
    """Compte les alertes « authorize retarde » ; à la 2e, libère l'envoi bloqué."""

    def __init__(self, client):
        super().__init__()
        self.client = client
        self.nombre = 0

    def emit(self, record):
        if "authorize retarde" in record.getMessage():
            self.nombre += 1
            if self.nombre == 2:
                self.client.feu_vert.set()


def test_B_authorize_attend_la_fin_d_un_pour_end_lent(monkeypatch):
    """
    R2 pour de vrai : pour_end de la carte 1 pend. authorize de la carte 2 attend sa fin
    (au moins deux alertes dans le journal), et ne part qu'une fois pour_end envoyé.
    / authorize waits for a slow pour_end to finish.
    """
    client = FauxClientBloquable(reponse_autorisee(), types_bloques=("pour_end",))
    etat_a_chaque_authorize = []
    authorize_d_origine = client.authorize

    def authorize_qui_note(uid):
        etat_a_chaque_authorize.append(
            (
                uid,
                client.envoi_bloque_en_cours,
                [e[0] for e in client.evenements_envoyes],
            )
        )
        return authorize_d_origine(uid)

    client.authorize = authorize_qui_note
    compteur = CompteurDAlertes(client)
    journal_du_pi.addHandler(compteur)
    monkeypatch.setattr(
        module_du_controleur, "DELAI_ENTRE_DEUX_ALERTES_D_ATTENTE_S", 0.05
    )
    lectures = ["CARTE01"] * 3 + ["CARTE02"] * 3
    controleur, _l, _v = construire(monkeypatch, lectures, client, {})
    try:
        controleur.run()
    finally:
        journal_du_pi.removeHandler(compteur)
        client.feu_vert.set()

    assert compteur.nombre >= 2
    assert etat_a_chaque_authorize == [
        ("CARTE01", False, []),
        ("CARTE02", False, ["pour_start", "pour_end"]),
    ]


# ──────────────────────────────────────────────────────────────────────
# C. R6 : l'arrêt est borné même si un envoi pend, et la vanne est fermée AVANT
# ──────────────────────────────────────────────────────────────────────


def test_C_arret_borne_et_vanne_fermee_avant_d_attendre(monkeypatch):
    """
    R6 : un envoi pend à l'arrêt. La vanne est fermée AVANT l'attente, et l'arrêt dure
    le délai maximal (0,3 s ici), pas le temps de l'envoi.
    / Stop is bounded; valve closed before waiting.
    """
    client = FauxClientBloquable(reponse_autorisee(), types_bloques=("pour_start",))
    controleur, _l, vanne = construire(
        monkeypatch, [CARTE] * 6, client, {}, delai_d_arret_s=0.3
    )
    vanne_a_chaque_attente = []
    attente_d_origine = controleur.envoyeur.attendre_que_tout_soit_parti

    def attente_qui_note(delai_max_s=None):
        vanne_a_chaque_attente.append(vanne.est_ouverte)
        return attente_d_origine(delai_max_s)

    controleur.envoyeur.attendre_que_tout_soit_parti = attente_qui_note
    debut = horloge_reelle.monotonic()
    try:
        controleur.run()
        duree_s = horloge_reelle.monotonic() - debut
    finally:
        client.feu_vert.set()

    assert vanne_a_chaque_attente[-1] is False
    # 0,3 s d'attente, bien moins que les 5 s de l'envoi bloqué
    assert 0.25 <= duree_s < 2.0, duree_s


# ──────────────────────────────────────────────────────────────────────
# D. authorize en erreur réseau : nouvel essai, jamais plus de 24 par minute
# ──────────────────────────────────────────────────────────────────────


def test_D_authorize_en_erreur_reseau_reessaye_sous_la_limite(monkeypatch):
    """
    authorize en erreur réseau : nouvel essai toutes les 2,5 s au moins (sous la limite du
    serveur de 30 par minute). Carte retirée pendant les erreurs : jamais ouverte.
    / authorize retries spaced by 2.5 s; removed card never opens.
    """
    horloge = FausseHorloge()
    monkeypatch.setattr(module_du_controleur, "time", horloge)

    class ClientDontAuthorizeEchoue(FauxClientDuServeur):
        def __init__(self, nombre_d_echecs):
            super().__init__(reponse_autorisee())
            self.nombre_d_echecs = nombre_d_echecs
            self.heures_des_authorize = []

        def authorize(self, uid):
            self.heures_des_authorize.append(horloge.time())
            if len(self.heures_des_authorize) <= self.nombre_d_echecs:
                raise BackendError("ReadTimeout simulé")
            return super().authorize(uid)

    # 1) carte posée : 3 échecs puis succès → la vanne s'ouvre au 4e essai
    client = ClientDontAuthorizeEchoue(nombre_d_echecs=3)
    vanne = FausseVanneQuiSeSouvient()
    lecteur = FauxLecteurAScenario([CARTE] * 10, vanne, client)
    controleur = TibeerController(
        lecteur, vanne, FauxDebitmetre(6.5), client, EnvoyeurImmediat(client)
    )
    lecteur.controleur = controleur
    controleur.run()
    assert len(client.heures_des_authorize) == 4
    ecarts = [
        b - a
        for a, b in zip(client.heures_des_authorize, client.heures_des_authorize[1:])
    ]
    assert min(ecarts) >= module_du_controleur.AUTHORIZE_RETRY_DELAY_S
    assert vanne.a_ete_ouverte is True

    # 2) carte retirée pendant les échecs : jamais ouverte, card_removed part
    client = ClientDontAuthorizeEchoue(nombre_d_echecs=99)
    vanne = FausseVanneQuiSeSouvient()
    lecteur = FauxLecteurAScenario([CARTE] + [RIEN] * 5, vanne, client)
    controleur = TibeerController(
        lecteur, vanne, FauxDebitmetre(6.5), client, EnvoyeurImmediat(client)
    )
    lecteur.controleur = controleur
    controleur.run()
    assert vanne.a_ete_ouverte is False
    assert [e[0] for e in client.evenements_envoyes] == ["card_removed"]


# ──────────────────────────────────────────────────────────────────────
# E. Réseau coupé (rafale d'erreurs) puis rétabli : l'envoyeur reprend
# ──────────────────────────────────────────────────────────────────────


def test_E_reseau_coupe_puis_retabli(monkeypatch):
    """
    Réseau coupé : les événements de la carte 1 sont perdus (journalisés). Réseau rétabli :
    ceux de la carte 2 partent, l'envoyeur a survécu.
    / Network down then back: the sender keeps working.
    """

    class ClientAvecReseauCoupable(FauxClientDuServeur):
        def __init__(self):
            super().__init__(reponse_autorisee())
            self.reseau_coupe = True
            self.evenements_perdus = []

        def send_event(self, event_type, uid, volume_ml=0):
            if self.reseau_coupe:
                self.evenements_perdus.append((event_type, uid))
                raise BackendError("réseau coupé (simulé)")
            return super().send_event(event_type, uid, volume_ml)

    client = ClientAvecReseauCoupable()
    controleur_ref = {}

    def vider_la_file_puis_retablir_le_reseau():
        assert controleur_ref["c"].envoyeur.attendre_que_tout_soit_parti(
            DELAI_DE_SECURITE_DES_TESTS_S
        )
        client.reseau_coupe = False

    lectures = ["CARTE01"] * 3 + [RIEN] * 3 + ["CARTE02"] * 3
    controleur, _l, _v = construire(
        monkeypatch, lectures, client, {7: vider_la_file_puis_retablir_le_reseau}
    )
    controleur_ref["c"] = controleur
    controleur.run()

    assert client.evenements_perdus == [
        ("pour_start", "CARTE01"),
        ("pour_end", "CARTE01"),
        ("card_removed", "CARTE01"),
    ]
    assert [(e[0], e[1]) for e in client.evenements_envoyes] == [
        ("pour_start", "CARTE02"),
        ("pour_end", "CARTE02"),
        ("card_removed", "CARTE02"),
    ]


# ──────────────────────────────────────────────────────────────────────
# F. Réponse JSON valide mais qui n'est pas un objet (liste) sur pour_end
# ──────────────────────────────────────────────────────────────────────


def test_F_reponse_json_qui_n_est_pas_un_objet_ne_tue_pas_l_envoyeur():
    """
    Réponse JSON qui n'est pas un objet (une liste) sur pour_end : l'envoyeur ne meurt pas,
    l'événement suivant part.
    / A non-object JSON answer does not kill the sender.
    """

    class ClientQuiRepondUneListe(FauxClientDuServeur):
        def send_event(self, event_type, uid, volume_ml=0):
            super().send_event(event_type, uid, volume_ml)
            if event_type == "pour_end":
                return ["reponse", "inattendue"]
            return {"status": "ok"}

    client = ClientQuiRepondUneListe(reponse_autorisee())
    envoyeur = EnvoyeurDEvenements(client)
    envoyeur.demarrer()
    envoyeur.envoyer("pour_end", CARTE, 100)
    envoyeur.envoyer("card_removed", CARTE, 0)
    assert envoyeur.attendre_que_tout_soit_parti(2.0) is True
    assert [e[0] for e in client.evenements_envoyes] == ["pour_end", "card_removed"]


# ──────────────────────────────────────────────────────────────────────
# Petit serveur HTTP local (bibliothèque standard) pour le VRAI BackendClient
# ──────────────────────────────────────────────────────────────────────


class FauxServeurDeTireuse:
    """
    Serveur HTTP local, une connexion par requête (HTTP/1.0) : chaque appel du Pi
    refait donc une résolution DNS, comme après un décrochage.
    `reponses` : chemin ('authorize' ou type d'événement) → (code, corps, bloquer?).
    """

    def __init__(self):
        self.recus = []
        self.liberer = threading.Event()
        self.reponses = {}
        serveur_ref = self

        class Gestionnaire(BaseHTTPRequestHandler):
            def log_message(self, *arguments):
                pass

            def do_POST(self):
                longueur = int(self.headers.get("Content-Length", 0))
                corps = json.loads(self.rfile.read(longueur) or b"{}")
                cle = (
                    "authorize"
                    if self.path.endswith("/authorize/")
                    else corps.get("event_type")
                )
                serveur_ref.recus.append(cle)
                code, reponse, bloquer = serveur_ref.reponses.get(
                    cle, (200, {"status": "ok"}, False)
                )
                if bloquer:
                    serveur_ref.liberer.wait(DELAI_DE_SECURITE_DES_TESTS_S)
                donnees = (
                    reponse.encode()
                    if isinstance(reponse, str)
                    else json.dumps(reponse).encode()
                )
                try:
                    self.send_response(code)
                    self.send_header(
                        "Content-Type",
                        "text/html" if isinstance(reponse, str) else "application/json",
                    )
                    self.send_header("Content-Length", str(len(donnees)))
                    self.end_headers()
                    self.wfile.write(donnees)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        self.serveur = ThreadingHTTPServer(("127.0.0.1", 0), Gestionnaire)
        self.serveur.daemon_threads = True
        self.port = self.serveur.server_address[1]
        threading.Thread(target=self.serveur.serve_forever, daemon=True).start()

    def arreter(self):
        self.liberer.set()
        self.serveur.shutdown()
        self.serveur.server_close()


def vrai_client_vers(serveur):
    from network.backend_client import BackendClient

    client = BackendClient()
    client.server_url = f"http://localhost:{serveur.port}"
    return client


# ──────────────────────────────────────────────────────────────────────
# G. DNS qui pend (le vrai incident), avec le VRAI BackendClient et requests
# ──────────────────────────────────────────────────────────────────────


def test_G_dns_qui_pend_avec_le_vrai_client(monkeypatch):
    """
    L'incident réel, avec le VRAI client (requests) : la résolution DNS pend pendant un
    pour_update. La vanne se ferme quand même au retrait de la carte.
    / Real incident with the real client: hanging DNS, the valve closes anyway.
    """
    serveur = FauxServeurDeTireuse()
    serveur.reponses["authorize"] = (200, reponse_autorisee(), False)
    dns_en_panne = threading.Event()
    dns_bloque = threading.Event()
    fin_de_panne = threading.Event()
    getaddrinfo_d_origine = socket.getaddrinfo

    def getaddrinfo_qui_pend(hote, *arguments, **options):
        if hote == "localhost" and dns_en_panne.is_set():
            dns_bloque.set()
            fin_de_panne.wait(DELAI_DE_SECURITE_DES_TESTS_S)
        return getaddrinfo_d_origine(hote, *arguments, **options)

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo_qui_pend)
    client = vrai_client_vers(serveur)
    etat = {}
    controleur_ref = {}

    def pour_start_parti_puis_dns_en_panne():
        assert controleur_ref["c"].envoyeur.attendre_que_tout_soit_parti(
            DELAI_DE_SECURITE_DES_TESTS_S
        )
        dns_en_panne.set()

    def attendre_le_dns_bloque():
        assert dns_bloque.wait(DELAI_DE_SECURITE_DES_TESTS_S)

    def noter_puis_retablir_le_dns():
        etat["vanne_ouverte"] = controleur_ref["c"].valve.est_ouverte
        etat["dns_encore_bloque"] = not fin_de_panne.is_set()
        dns_en_panne.clear()
        fin_de_panne.set()

    lectures = [CARTE] * 30 + [RIEN] * 4
    actions = {
        3: pour_start_parti_puis_dns_en_panne,
        16: attendre_le_dns_bloque,
        34: noter_puis_retablir_le_dns,
    }
    controleur, _l, _v = construire(
        monkeypatch, lectures, client, actions, delai_d_arret_s=5.0
    )
    controleur_ref["c"] = controleur
    try:
        controleur.run()
    finally:
        fin_de_panne.set()
        serveur.arreter()

    assert etat == {"vanne_ouverte": False, "dns_encore_bloque": True}
    assert serveur.recus == [
        "authorize",
        "pour_start",
        "pour_update",
        "pour_end",
        "card_removed",
    ]


# ──────────────────────────────────────────────────────────────────────
# H. Réponses illisibles (pages HTML) avec le vrai client
# ──────────────────────────────────────────────────────────────────────


def test_H1_authorize_en_html_500_est_un_refus(monkeypatch):
    """
    authorize répond une page HTML 500 : c'est un refus, la vanne ne s'ouvre pas.
    / An HTML 500 on authorize is a refusal.
    """
    serveur = FauxServeurDeTireuse()
    serveur.reponses["authorize"] = (500, "<html>Server Error</html>", False)
    client = vrai_client_vers(serveur)
    controleur, lecteur, vanne = construire(
        monkeypatch, [CARTE] * 3 + [RIEN] * 4, client, {}
    )
    try:
        controleur.run()
    finally:
        serveur.arreter()
    assert vanne.a_ete_ouverte is False
    assert serveur.recus == ["authorize", "card_removed"]


def test_H2_pour_update_en_html_200_n_arrete_pas_l_envoyeur():
    """
    pour_update répond une page HTML 200 (portail captif) : l'envoyeur continue.
    / An HTML 200 on pour_update does not stop the sender.
    """
    serveur = FauxServeurDeTireuse()
    serveur.reponses["pour_update"] = (200, "<html>portail captif</html>", False)
    envoyeur = EnvoyeurDEvenements(vrai_client_vers(serveur))
    envoyeur.demarrer()
    try:
        envoyeur.envoyer("pour_update", CARTE, 50)
        envoyeur.envoyer("pour_end", CARTE, 100)
        assert (
            envoyeur.attendre_que_tout_soit_parti(DELAI_DE_SECURITE_DES_TESTS_S) is True
        )
    finally:
        serveur.arreter()
    assert serveur.recus == ["pour_update", "pour_end"]


# ──────────────────────────────────────────────────────────────────────
# I. Serveur qui ne répond pas : le délai de 1 s de pour_update borne l'envoi
# ──────────────────────────────────────────────────────────────────────


def test_I_serveur_muet_sur_pour_update_borne_par_son_delai():
    """
    Serveur muet sur pour_update : l'envoi est borné par son délai d'1 s, puis pour_end part.
    / A silent server is bounded by the 1 s timeout.
    """
    serveur = FauxServeurDeTireuse()
    serveur.reponses["pour_update"] = (200, {"status": "ok"}, True)  # ne répond pas
    envoyeur = EnvoyeurDEvenements(vrai_client_vers(serveur))
    envoyeur.demarrer()
    debut = horloge_reelle.monotonic()
    try:
        envoyeur.envoyer("pour_update", CARTE, 50)
        envoyeur.envoyer("pour_end", CARTE, 100)
        assert (
            envoyeur.attendre_que_tout_soit_parti(DELAI_DE_SECURITE_DES_TESTS_S) is True
        )
        duree_s = horloge_reelle.monotonic() - debut
    finally:
        serveur.arreter()
    assert serveur.recus == ["pour_update", "pour_end"]
    assert 0.9 <= duree_s < 3.0, duree_s


# ──────────────────────────────────────────────────────────────────────
# J. SIGTERM (systemctl stop) pendant un envoi bloqué
# ──────────────────────────────────────────────────────────────────────


def test_J_sigterm_pendant_un_envoi_bloque(monkeypatch):
    """
    systemctl stop (SIGTERM) pendant un envoi bloqué : vanne fermée, arrêt en moins de 2 s,
    pour_end et card_removed déposés.
    / SIGTERM during a blocked send: valve closed, stop under 2 s.
    """

    def comme_main_py(numero, pile):
        raise KeyboardInterrupt

    ancien = signal.signal(signal.SIGTERM, comme_main_py)
    client = FauxClientBloquable(reponse_autorisee(), types_bloques=("pour_start",))

    def envoyer_sigterm_quand_l_envoi_pend():
        assert client.envoi_bloque_commence.wait(DELAI_DE_SECURITE_DES_TESTS_S)
        os.kill(os.getpid(), signal.SIGTERM)

    controleur, _l, vanne = construire(
        monkeypatch,
        [CARTE] * 20,
        client,
        {5: envoyer_sigterm_quand_l_envoi_pend},
        delai_d_arret_s=0.3,
    )
    debut = horloge_reelle.monotonic()
    try:
        controleur.run()
        duree_s = horloge_reelle.monotonic() - debut
    finally:
        signal.signal(signal.SIGTERM, ancien)
        client.feu_vert.set()
    assert vanne.est_ouverte is False
    assert duree_s < 2.0
    assert controleur.envoyeur.attendre_que_tout_soit_parti(
        DELAI_DE_SECURITE_DES_TESTS_S
    )
    assert [e[0] for e in client.evenements_envoyes] == [
        "pour_start",
        "pour_end",
        "card_removed",
    ]


# ──────────────────────────────────────────────────────────────────────
# K. R1 sans hasard : le premier envoi pend, les autres sont déposés pendant ce temps
# ──────────────────────────────────────────────────────────────────────


def test_K_ordre_garde_quand_le_premier_envoi_pend():
    """
    R1 sans hasard : le premier envoi pend pendant que les autres sont déposés ; ils partent
    ensuite dans l'ordre.
    / Order kept while the first send hangs.
    """
    client = FauxClientBloquable(reponse_autorisee(), types_bloques=("pour_start",))
    envoyeur = EnvoyeurDEvenements(client)
    envoyeur.demarrer()
    envoyeur.envoyer("pour_start", CARTE, 0)
    assert client.envoi_bloque_commence.wait(DELAI_DE_SECURITE_DES_TESTS_S)
    for event_type in ("pour_update", "pour_end", "card_removed"):
        envoyeur.envoyer(event_type, CARTE, 0)
    client.feu_vert.set()
    assert envoyeur.attendre_que_tout_soit_parti(DELAI_DE_SECURITE_DES_TESTS_S)
    assert [e[0] for e in client.evenements_envoyes] == [
        "pour_start",
        "pour_update",
        "pour_end",
        "card_removed",
    ]


# ──────────────────────────────────────────────────────────────────────
# L. I3 : un pour_update sauté part au premier tour où l'envoyeur est libre
# ──────────────────────────────────────────────────────────────────────


def test_L_pour_update_saute_part_des_que_l_envoyeur_est_libre(monkeypatch):
    """
    Un pour_update sauté (envoyeur occupé) part au premier tour où l'envoyeur se libère,
    pas une seconde plus tard.
    / A skipped pour_update leaves as soon as the sender is free.
    """
    journal = []
    client = FauxClientDuServeur(reponse_autorisee())
    envoyeur = FauxEnvoyeurQuiNote(client, journal, libre=False)

    def liberer():
        envoyeur.libre = True
        journal.append("envoyeur libre")

    # pour_update dû vers la lecture 12 (t ≈ 1001,0) ; envoyeur occupé jusqu'à la lecture 16.
    # Chaque lecture est notée dans le journal : on sait à quel tour part le dépôt.
    actions = {
        numero: (lambda numero=numero: journal.append(f"lecture {numero}"))
        for numero in range(1, 26)
    }
    actions[16] = lambda: (journal.append("lecture 16"), liberer())
    controleur, _l, _v = construire(
        monkeypatch, [CARTE] * 25, client, actions, envoyeur=envoyeur
    )
    controleur.run()
    position_libre = journal.index("envoyeur libre")
    # Le dépôt part au tour même où l'envoyeur se libère, pas une seconde plus tard
    assert journal[position_libre + 1] == f"depot pour_update {CARTE}"
