#!/usr/bin/env python3
"""
SERVEUR DU BANC DE TEST NAVIGATEUR DE L'APPLICATION SCAN
/ Browser test bench server for the Scan app

LOCALISATION : scan-app/banc/serveur_banc.py

Ce serveur permet d'ouvrir l'app Scan dans Chromium, sans téléphone.
Il n'utilise que la bibliothèque standard de Python : pas de dépendance à installer.
Il n'est jamais dans l'APK.
/ Lets you open the Scan app in Chromium without a phone. Standard library only.

CE QU'IL FAIT :
1. Il sert les pages de l'app (scan-app/scan-app/www/).
2. Il sert /cordova.js : c'est la simulation de Cordova (simulation_cordova.js).
   Sur le téléphone, Cordova fournit ce fichier. Ici, c'est la simulation.
3. Il relaie les requêtes de l'app vers le vrai serveur Lespass :
       /__relais__/<adresse cible encodée>
   La page et le relais ont la même origine : il n'y a pas de CORS. C'est comme sur le
   téléphone, où le plugin natif cordova-plugin-advanced-http ne connaît pas le CORS.
   Le relais accepte les certificats auto-signés du Lespass de dev.
4. Il simule les pannes et les réponses bizarres du serveur (voir REGLAGES plus bas).
5. Il note chaque requête relayée dans un journal (/__banc__/journal).

SÉCURITÉ : CE N'EST PAS UN PROXY OUVERT.
- Le relais ne joint que les hôtes en .tibillet.localhost, et ceux donnés par --cible.
  Toute autre adresse est refusée (403).
- Toute requête dont l'en-tête Host n'est pas localhost:<port> ou 127.0.0.1:<port> est
  refusée (403). Une page Internet ne peut donc pas se servir du banc, même en faisant
  pointer un nom de domaine vers 127.0.0.1 (attaque « DNS rebinding »).
- Une redirection n'est suivie que si elle garde le même schéma (https reste https).
- Le serveur écoute sur 127.0.0.1 par défaut : la machine seulement.
/ Not an open proxy: allowed target hosts only, Host header checked, same-scheme redirects.

REGLAGES (GET, réponse en JSON) :
    /__banc__/reseau?etat=coupe            le serveur ne répond plus (panne réseau)
    /__banc__/reseau?etat=coupe&code=-4    même chose, avec ce code du plugin (-1, -2, -3, -4)
    /__banc__/reseau?etat=ok               le serveur répond de nouveau
    /__banc__/reseau?delai_ms=10000        chaque requête attend 10 s avant de partir
    /__banc__/forcer?chemin=/scan/ticket/&statut=500&type=text/html&corps=...
                                           les requêtes dont le chemin commence par
                                           `chemin` reçoivent cette réponse, sans
                                           toucher au serveur
    /__banc__/forcer?effacer=1             plus de réponse forcée
    /__banc__/journal                      les requêtes relayées (méthode, url, statut, corps)
    /__banc__/journal?effacer=1            vide le journal
    /__banc__/reinitialiser                tout revient à l'état de départ
    /__banc__/reseau                       état actuel

LANCEMENT (sur la machine du mainteneur) :
    python3 scan-app/banc/serveur_banc.py --port 8765
    puis ouvrir http://localhost:8765/index.html dans Chrome.

DANS LE CONTENEUR lespass_django (tests E2E), le nom *.tibillet.localhost ne mène pas à
Traefik. L'option --passerelle donne l'adresse à joindre à la place (la passerelle
Docker). L'en-tête Host garde le vrai nom, pour que Traefik trouve le bon lieu.
/ Inside the container, --passerelle routes *.localhost names to the Docker gateway.

COMMUNICATION :
Reçoit : les requêtes de simulation_cordova.js (fetch vers /__relais__/...)
Lancé par : tests/e2e/outils_banc_scan_app.py (fixture serveur_du_banc), ou à la main
"""

import argparse
import http.client
import http.server
import json
import ssl
import sys
import threading
import time
import urllib.parse
from pathlib import Path


DOSSIER_DU_BANC = Path(__file__).resolve().parent
# Dossier des pages de l'app. L'option --www en donne un autre (par exemple une
# ancienne version extraite de git, pour comparer).
# / App pages folder; --www gives another one (e.g. an old version, to compare).
DOSSIER_WWW_DE_L_APP = DOSSIER_DU_BANC.parent / "scan-app" / "www"
FICHIER_DE_LA_SIMULATION = DOSSIER_DU_BANC / "simulation_cordova.js"

# Suffixe des hôtes que le relais accepte toujours : les lieux du Lespass de dev.
# / Host suffix always accepted by the relay: the dev Lespass venues.
SUFFIXE_DES_HOTES_AUTORISES = ".tibillet.localhost"

# Un GET redirigé est suivi, comme le fait le plugin Android. Au-delà de 5 redirections,
# on s'arrête : c'est une boucle.
# / A redirected GET is followed, like the Android plugin. Stop after 5 (loop).
NOMBRE_MAXIMUM_DE_REDIRECTIONS = 5

# Délai d'attente du vrai serveur. Le délai de l'app (8 s) est compté dans la page,
# par simulation_cordova.js : celui-ci n'est qu'un filet de sécurité.
# / Upstream timeout; the app's own timeout is counted in the page.
DELAI_D_ATTENTE_DU_SERVEUR_CIBLE_EN_SECONDES = 60

# Codes de panne du plugin Android que le banc sait simuler.
# -1 erreur générale, -2 TLS impossible, -3 hôte introuvable, -4 délai dépassé.
# / Android plugin outage codes the bench can simulate.
CODES_DE_PANNE_SIMULABLES = ("-1", "-2", "-3", "-4")

# Le journal des requêtes relayées garde au plus ce nombre de lignes.
# / The relayed requests log keeps at most this many lines.
TAILLE_MAXIMUM_DU_JOURNAL = 500

# En-têtes de la réponse cible qu'on ne recopie pas tels quels : le relais écrit
# lui-même la longueur et la connexion.
# / Target response headers not copied as is.
ENTETES_DE_REPONSE_NON_RECOPIES = {
    "content-length",
    "connection",
    "transfer-encoding",
    "content-encoding",
}


class EtatDuBanc:
    """
    Réglages du banc et journal, partagés par toutes les requêtes du serveur.
    / Bench settings and log, shared by every request.
    """

    def __init__(self):
        self.verrou = threading.Lock()
        self.remettre_a_zero()

    def remettre_a_zero(self):
        self.reseau_coupe = False
        self.code_de_panne = "-3"
        self.delai_avant_envoi_en_ms = 0
        # Liste de dict : chemin, statut, type, corps.
        # / List of dicts: path prefix, status, content type, body.
        self.reponses_forcees = []
        self.journal_des_requetes = []

    def lire_le_reseau(self):
        with self.verrou:
            return {
                "reseau_coupe": self.reseau_coupe,
                "code": self.code_de_panne,
                "delai_ms": self.delai_avant_envoi_en_ms,
                "reponses_forcees": list(self.reponses_forcees),
            }

    def trouver_une_reponse_forcee(self, chemin_cible):
        with self.verrou:
            for reponse_forcee in self.reponses_forcees:
                if chemin_cible.startswith(reponse_forcee["chemin"]):
                    return reponse_forcee
        return None

    def noter_dans_le_journal(self, methode, url_cible, statut, corps):
        texte_du_corps = ""
        if corps:
            texte_du_corps = corps.decode("utf-8", errors="replace")[:1000]
        with self.verrou:
            self.journal_des_requetes.append(
                {
                    "methode": methode,
                    "url": url_cible,
                    "statut": statut,
                    "corps": texte_du_corps,
                    "instant": time.time(),
                }
            )
            if len(self.journal_des_requetes) > TAILLE_MAXIMUM_DU_JOURNAL:
                self.journal_des_requetes.pop(0)


ETAT_DU_BANC = EtatDuBanc()

# Remplis au démarrage par les options de la ligne de commande.
# / Filled at startup by the command line options.
ADRESSE_DE_LA_PASSERELLE = None
HOTES_CIBLES_EN_PLUS = []
PORT_DU_BANC = 8765


def l_hote_cible_est_autorise(nom_d_hote):
    """
    True si le relais a le droit de joindre cet hôte.
    / True if the relay may reach this host.
    """
    if nom_d_hote.endswith(SUFFIXE_DES_HOTES_AUTORISES):
        return True
    return nom_d_hote in HOTES_CIBLES_EN_PLUS


def adresse_a_joindre_pour(nom_d_hote):
    """
    Rend l'adresse réseau à joindre pour ce nom d'hôte.
    Avec --passerelle, les noms en .localhost partent vers la passerelle Docker.
    / Returns the network address to connect to for this host name.
    """
    nom_en_localhost = nom_d_hote == "localhost" or nom_d_hote.endswith(".localhost")
    if ADRESSE_DE_LA_PASSERELLE and nom_en_localhost:
        return ADRESSE_DE_LA_PASSERELLE
    return nom_d_hote


class CibleRefusee(Exception):
    """Adresse que le relais refuse de joindre. / Address the relay refuses to reach."""


def envoyer_au_serveur_cible(methode, url_cible, entetes_a_envoyer, corps):
    """
    Envoie UNE requête au serveur cible et rend (statut, entêtes, corps, url_finale).
    Suit les redirections d'un GET ou d'un HEAD, si le schéma ne change pas.
    Lève OSError si le serveur est injoignable, CibleRefusee si l'hôte n'est pas permis.
    / Sends ONE request to the target and returns (status, headers, body, final url).

    :param methode: "GET", "POST"…
    :param url_cible: adresse complète, par exemple https://lespass.tibillet.localhost/scan/ticket/
    :param entetes_a_envoyer: dict des en-têtes voulus par l'app (Authorization, Content-Type…)
    :param corps: bytes ou None
    """
    # Le Lespass de dev a un certificat auto-signé : on ne le vérifie pas.
    # / The dev Lespass has a self-signed certificate: not verified.
    contexte_tls_sans_verification = ssl.create_default_context()
    contexte_tls_sans_verification.check_hostname = False
    contexte_tls_sans_verification.verify_mode = ssl.CERT_NONE

    schema_de_depart = urllib.parse.urlsplit(url_cible).scheme
    url_en_cours = url_cible
    for _numero_de_redirection in range(NOMBRE_MAXIMUM_DE_REDIRECTIONS + 1):
        morceaux = urllib.parse.urlsplit(url_en_cours)
        nom_d_hote = morceaux.hostname or ""

        # Vérifié à chaque tour : une redirection ne doit pas faire sortir du Lespass.
        # / Checked on every hop: a redirect must not leave the Lespass.
        if not l_hote_cible_est_autorise(nom_d_hote):
            raise CibleRefusee(f"Hôte non autorisé : {nom_d_hote}")
        if morceaux.scheme != schema_de_depart:
            raise CibleRefusee(f"Changement de schéma refusé : {url_en_cours}")

        adresse_a_joindre = adresse_a_joindre_pour(nom_d_hote)
        if morceaux.scheme == "https":
            connexion = http.client.HTTPSConnection(
                adresse_a_joindre,
                morceaux.port or 443,
                timeout=DELAI_D_ATTENTE_DU_SERVEUR_CIBLE_EN_SECONDES,
                context=contexte_tls_sans_verification,
            )
        else:
            connexion = http.client.HTTPConnection(
                adresse_a_joindre,
                morceaux.port or 80,
                timeout=DELAI_D_ATTENTE_DU_SERVEUR_CIBLE_EN_SECONDES,
            )

        chemin_avec_requete = morceaux.path or "/"
        if morceaux.query:
            chemin_avec_requete = chemin_avec_requete + "?" + morceaux.query

        # L'en-tête Host porte le VRAI nom : Traefik choisit le lieu avec lui.
        # / The Host header carries the REAL name: Traefik picks the venue with it.
        entetes_de_cette_requete = dict(entetes_a_envoyer)
        entetes_de_cette_requete["Host"] = morceaux.netloc

        try:
            connexion.request(
                methode,
                chemin_avec_requete,
                body=corps,
                headers=entetes_de_cette_requete,
            )
            reponse = connexion.getresponse()
            corps_de_la_reponse = reponse.read()
            entetes_de_la_reponse = reponse.getheaders()
            statut = reponse.status
        finally:
            connexion.close()

        est_une_redirection = statut in (301, 302, 303, 307, 308)
        methode_sans_corps = methode in ("GET", "HEAD")
        if est_une_redirection and methode_sans_corps:
            adresse_suivante = None
            for nom, valeur in entetes_de_la_reponse:
                if nom.lower() == "location":
                    adresse_suivante = valeur
            if adresse_suivante:
                url_en_cours = urllib.parse.urljoin(url_en_cours, adresse_suivante)
                continue

        return statut, entetes_de_la_reponse, corps_de_la_reponse, url_en_cours

    raise OSError(f"Trop de redirections depuis {url_cible}")


class GestionnaireDuBanc(http.server.SimpleHTTPRequestHandler):
    """
    Répond aux requêtes du navigateur : fichiers de l'app, simulation, relais, réglages.
    / Answers browser requests: app files, simulation, relay, settings.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(DOSSIER_WWW_DE_L_APP), **kwargs)

    # Les fichiers de l'app changent pendant qu'on travaille : jamais de cache.
    # / App files change while we work: never cache.
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, format, *args):
        code = args[1] if len(args) > 1 else ""
        sys.stderr.write(f"[banc] {self.command} {self.path[:160]} {code}\n")

    # --- Garde : en-tête Host / Guard: Host header ---

    def l_entete_host_est_le_banc(self):
        """
        True si l'en-tête Host vaut localhost:<port> ou 127.0.0.1:<port>.
        Protège contre le « DNS rebinding » : une page Internet dont le nom pointe vers
        127.0.0.1 enverrait un autre Host.
        / True if the Host header is the bench itself (DNS rebinding protection).
        """
        hote_recu = self.headers.get("Host", "")
        hotes_du_banc = (f"localhost:{PORT_DU_BANC}", f"127.0.0.1:{PORT_DU_BANC}")
        return hote_recu in hotes_du_banc

    def refuser_si_host_inconnu(self):
        if self.l_entete_host_est_le_banc():
            return False
        message = "En-tete Host refuse : le banc ne repond qu'a localhost.".encode(
            "utf-8"
        )
        self.envoyer_les_octets(403, "text/plain; charset=utf-8", message)
        return True

    # --- Aiguillage / Routing ---

    def do_GET(self):
        if self.refuser_si_host_inconnu():
            return
        chemin_sans_requete = self.path.split("?")[0]
        if chemin_sans_requete in ("/cordova.js", "/__banc__/simulation_cordova.js"):
            self.envoyer_la_simulation_cordova()
            return
        if chemin_sans_requete == "/__banc__/reseau":
            self.regler_le_reseau_simule()
            return
        if chemin_sans_requete == "/__banc__/forcer":
            self.regler_les_reponses_forcees()
            return
        if chemin_sans_requete == "/__banc__/journal":
            self.rendre_le_journal()
            return
        if chemin_sans_requete == "/__banc__/reinitialiser":
            with ETAT_DU_BANC.verrou:
                ETAT_DU_BANC.remettre_a_zero()
            self.envoyer_le_json(ETAT_DU_BANC.lire_le_reseau())
            return
        if self.path.startswith("/__relais__/"):
            self.relayer_vers_le_serveur_cible()
            return
        super().do_GET()

    def do_HEAD(self):
        if self.refuser_si_host_inconnu():
            return
        if self.path.startswith("/__relais__/"):
            self.relayer_vers_le_serveur_cible()
            return
        super().do_HEAD()

    def do_POST(self):
        self.relayer_ou_refuser()

    def do_PUT(self):
        self.relayer_ou_refuser()

    def do_PATCH(self):
        self.relayer_ou_refuser()

    def do_DELETE(self):
        self.relayer_ou_refuser()

    def relayer_ou_refuser(self):
        if self.refuser_si_host_inconnu():
            return
        if self.path.startswith("/__relais__/"):
            self.relayer_vers_le_serveur_cible()
            return
        self.send_error(405, "Seul le relais accepte cette methode")

    # --- Réponses / Responses ---

    def envoyer_les_octets(self, statut, type_de_contenu, octets, entetes_en_plus=None):
        self.send_response(statut)
        self.send_header("Content-Type", type_de_contenu)
        self.send_header("Content-Length", str(len(octets)))
        for nom, valeur in (entetes_en_plus or {}).items():
            self.send_header(nom, valeur)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(octets)

    def envoyer_le_json(self, donnees, statut=200):
        octets = json.dumps(donnees).encode("utf-8")
        self.envoyer_les_octets(statut, "application/json", octets)

    def envoyer_la_simulation_cordova(self):
        octets = FICHIER_DE_LA_SIMULATION.read_bytes()
        self.envoyer_les_octets(200, "application/javascript; charset=utf-8", octets)

    def parametres_de_la_requete(self):
        return urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)

    def regler_le_reseau_simule(self):
        """
        /__banc__/reseau?etat=coupe|ok&code=-1..-4&delai_ms=N : règle la panne et le délai.
        Sans paramètre : rend l'état.
        / Sets the simulated outage, its plugin code and the delay; returns the state.
        """
        parametres = self.parametres_de_la_requete()
        etat_demande = parametres.get("etat", [None])[0]
        code_demande = parametres.get("code", [None])[0]
        delai_demande = parametres.get("delai_ms", [None])[0]

        if etat_demande not in (None, "coupe", "ok"):
            self.envoyer_le_json({"erreur": "etat vaut coupe ou ok"}, statut=400)
            return
        if code_demande is not None and code_demande not in CODES_DE_PANNE_SIMULABLES:
            self.envoyer_le_json({"erreur": "code vaut -1, -2, -3 ou -4"}, statut=400)
            return

        with ETAT_DU_BANC.verrou:
            if etat_demande == "coupe":
                ETAT_DU_BANC.reseau_coupe = True
            if etat_demande == "ok":
                ETAT_DU_BANC.reseau_coupe = False
            if code_demande is not None:
                ETAT_DU_BANC.code_de_panne = code_demande
            if delai_demande is not None:
                ETAT_DU_BANC.delai_avant_envoi_en_ms = max(0, int(delai_demande))

        etat_actuel = ETAT_DU_BANC.lire_le_reseau()
        sys.stderr.write(f"[banc] reseau simule : {etat_actuel}\n")
        self.envoyer_le_json(etat_actuel)

    def regler_les_reponses_forcees(self):
        """
        /__banc__/forcer?chemin=/scan/events/&statut=404&type=...&corps=... : ajoute une
        réponse forcée. /__banc__/forcer?effacer=1 : les retire toutes.
        / Adds a forced response for a path prefix, or clears them all.
        """
        parametres = self.parametres_de_la_requete()
        if parametres.get("effacer", [None])[0]:
            with ETAT_DU_BANC.verrou:
                ETAT_DU_BANC.reponses_forcees = []
            self.envoyer_le_json(ETAT_DU_BANC.lire_le_reseau())
            return

        chemin = parametres.get("chemin", [""])[0]
        statut = parametres.get("statut", [""])[0]
        if not chemin.startswith("/") or not statut.isdigit():
            self.envoyer_le_json(
                {"erreur": "chemin (/...) et statut (nombre) attendus"}, statut=400
            )
            return

        reponse_forcee = {
            "chemin": chemin,
            "statut": int(statut),
            "type": parametres.get("type", ["application/json"])[0],
            "corps": parametres.get("corps", [""])[0],
        }
        with ETAT_DU_BANC.verrou:
            ETAT_DU_BANC.reponses_forcees.append(reponse_forcee)
        self.envoyer_le_json(ETAT_DU_BANC.lire_le_reseau())

    def rendre_le_journal(self):
        parametres = self.parametres_de_la_requete()
        with ETAT_DU_BANC.verrou:
            if parametres.get("effacer", [None])[0]:
                ETAT_DU_BANC.journal_des_requetes = []
            journal = list(ETAT_DU_BANC.journal_des_requetes)
        self.envoyer_le_json(journal)

    def envoyer_une_panne(self, raison):
        """
        Panne simulée : 502 avec X-Banc-Panne et le code du plugin à rendre à l'app.
        / Simulated outage: 502 with the plugin code to give back to the app.
        """
        code_de_panne = ETAT_DU_BANC.lire_le_reseau()["code"]
        self.envoyer_les_octets(
            502,
            "text/plain; charset=utf-8",
            raison.encode("utf-8"),
            {"X-Banc-Panne": "oui", "X-Banc-Panne-Code": code_de_panne},
        )

    def envoyer_un_refus_de_cible(self, raison):
        """
        Cible refusée : 403 avec X-Banc-Refus. La simulation le rend à l'app comme une
        erreur du plugin (statut -1), pour ne pas le confondre avec un 403 du serveur.
        / Refused target: the simulation turns it into a plugin error (-1).
        """
        sys.stderr.write(f"[banc] {raison}\n")
        self.envoyer_les_octets(
            403,
            "text/plain; charset=utf-8",
            raison.encode("utf-8"),
            {"X-Banc-Refus": "oui"},
        )

    def relayer_vers_le_serveur_cible(self):
        """
        Relaie une requête de l'app vers le vrai serveur.
        / Relays an app request to the real server.

        FLUX :
        1. L'adresse cible est dans le chemin : /__relais__/<adresse encodée>.
           Hôte non autorisé → 403.
        2. Les en-têtes voulus par l'app sont dans X-Banc-Entetes (JSON). On envoie
           ceux-là seulement, pas ceux que Chromium ajoute (Origin, Cookie, Referer…),
           car le plugin natif ne les envoie pas.
        3. Délai simulé, puis panne simulée (502 avec X-Banc-Panne), puis réponse forcée.
        4. Sinon, envoi au serveur cible. Sa réponse revient telle quelle (statut et
           corps), avec ses en-têtes dans X-Banc-Entetes-Reponse (JSON).
        5. Serveur cible injoignable : 502 avec X-Banc-Panne.
        Chaque requête est notée dans le journal du banc.
        """
        adresse_encodee = self.path[len("/__relais__/") :]
        url_cible = urllib.parse.unquote(adresse_encodee)
        morceaux_de_la_cible = urllib.parse.urlsplit(url_cible)
        schema_connu = morceaux_de_la_cible.scheme in ("http", "https")
        if not schema_connu or not l_hote_cible_est_autorise(
            morceaux_de_la_cible.hostname or ""
        ):
            self.envoyer_un_refus_de_cible(
                f"Cible refusee par le banc : {url_cible[:200]}"
            )
            return

        entetes_voulus_par_l_app = json.loads(
            self.headers.get("X-Banc-Entetes") or "{}"
        )

        longueur_du_corps = int(self.headers.get("Content-Length") or 0)
        corps = None
        if longueur_du_corps > 0:
            corps = self.rfile.read(longueur_du_corps)

        delai_en_ms = ETAT_DU_BANC.lire_le_reseau()["delai_ms"]
        if delai_en_ms > 0:
            time.sleep(delai_en_ms / 1000)

        # On relit l'état APRÈS le délai : un test peut couper le réseau pendant l'attente.
        # / Re-read AFTER the delay: a test may cut the network meanwhile.
        if ETAT_DU_BANC.lire_le_reseau()["reseau_coupe"]:
            ETAT_DU_BANC.noter_dans_le_journal(self.command, url_cible, "panne", corps)
            self.envoyer_une_panne("panne simulee par le banc")
            return

        reponse_forcee = ETAT_DU_BANC.trouver_une_reponse_forcee(
            morceaux_de_la_cible.path
        )
        if reponse_forcee is not None:
            ETAT_DU_BANC.noter_dans_le_journal(
                self.command, url_cible, reponse_forcee["statut"], corps
            )
            self.envoyer_les_octets(
                reponse_forcee["statut"],
                reponse_forcee["type"],
                reponse_forcee["corps"].encode("utf-8"),
                {
                    "X-Banc-Entetes-Reponse": json.dumps(
                        {"content-type": reponse_forcee["type"]}
                    ),
                    "X-Banc-Url-Finale": urllib.parse.quote(url_cible, safe=":/?&=%#"),
                },
            )
            return

        try:
            statut, entetes_cible, corps_cible, url_finale = envoyer_au_serveur_cible(
                self.command, url_cible, entetes_voulus_par_l_app, corps
            )
        except CibleRefusee as refus:
            self.envoyer_un_refus_de_cible(f"Cible refusee par le banc : {refus}")
            return
        except OSError as erreur_reseau:
            sys.stderr.write(f"[banc] serveur cible injoignable : {erreur_reseau!r}\n")
            ETAT_DU_BANC.noter_dans_le_journal(
                self.command, url_cible, "injoignable", corps
            )
            self.envoyer_une_panne(f"serveur cible injoignable : {erreur_reseau}")
            return

        ETAT_DU_BANC.noter_dans_le_journal(self.command, url_cible, statut, corps)

        type_de_contenu = "application/octet-stream"
        entetes_pour_la_page = {}
        for nom, valeur in entetes_cible:
            nom_en_minuscules = nom.lower()
            if nom_en_minuscules == "content-type":
                type_de_contenu = valeur
            if nom_en_minuscules not in ENTETES_DE_REPONSE_NON_RECOPIES:
                entetes_pour_la_page[nom_en_minuscules] = valeur

        self.envoyer_les_octets(
            statut,
            type_de_contenu,
            corps_cible,
            {
                # json.dumps échappe tout en ASCII : l'en-tête reste valide.
                # / json.dumps escapes to ASCII: the header stays valid.
                "X-Banc-Entetes-Reponse": json.dumps(entetes_pour_la_page),
                "X-Banc-Url-Finale": urllib.parse.quote(url_finale, safe=":/?&=%#"),
            },
        )


def demarrer():
    global ADRESSE_DE_LA_PASSERELLE
    global DOSSIER_WWW_DE_L_APP
    global HOTES_CIBLES_EN_PLUS
    global PORT_DU_BANC

    lecteur_d_arguments = argparse.ArgumentParser(
        description="Banc de test navigateur de l'application Scan (sans telephone)."
    )
    lecteur_d_arguments.add_argument("--port", type=int, default=8765)
    lecteur_d_arguments.add_argument(
        "--hote",
        default="127.0.0.1",
        help="Adresse d'ecoute (127.0.0.1 par defaut : la machine seulement).",
    )
    lecteur_d_arguments.add_argument(
        "--passerelle",
        default=None,
        help="Adresse a joindre pour les noms en .localhost (dans le conteneur : 172.17.0.1).",
    )
    lecteur_d_arguments.add_argument(
        "--cible",
        action="append",
        default=[],
        help="Hote cible autorise en plus des *.tibillet.localhost (option repetable).",
    )
    lecteur_d_arguments.add_argument(
        "--www",
        default=None,
        help="Autre dossier de pages a servir (par defaut : scan-app/scan-app/www).",
    )
    arguments = lecteur_d_arguments.parse_args()
    ADRESSE_DE_LA_PASSERELLE = arguments.passerelle
    HOTES_CIBLES_EN_PLUS = list(arguments.cible)
    PORT_DU_BANC = arguments.port
    if arguments.www:
        DOSSIER_WWW_DE_L_APP = Path(arguments.www).resolve()

    if not DOSSIER_WWW_DE_L_APP.is_dir():
        sys.exit(f"Dossier de l'app introuvable : {DOSSIER_WWW_DE_L_APP}")

    serveur = http.server.ThreadingHTTPServer(
        (arguments.hote, arguments.port), GestionnaireDuBanc
    )
    serveur.daemon_threads = True
    print(
        f"Banc de l'app Scan : http://localhost:{arguments.port}/index.html", flush=True
    )
    print(f"Pages servies depuis : {DOSSIER_WWW_DE_L_APP}", flush=True)
    print(
        f"Hotes cibles : *{SUFFIXE_DES_HOTES_AUTORISES} {' '.join(HOTES_CIBLES_EN_PLUS)}",
        flush=True,
    )
    if ADRESSE_DE_LA_PASSERELLE:
        print(f"Noms en .localhost envoyes a : {ADRESSE_DE_LA_PASSERELLE}", flush=True)
    try:
        serveur.serve_forever()
    except KeyboardInterrupt:
        print("Arret du banc.", flush=True)
    finally:
        serveur.server_close()


if __name__ == "__main__":
    demarrer()
