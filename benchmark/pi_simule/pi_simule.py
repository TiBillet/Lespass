#!/usr/bin/env python3
"""
Pi simulés : le VRAI code du Pi de la tireuse, avec du faux matériel, sur un réseau
dégradé exprès.
/ Simulated Pis: the REAL tap Pi code, fake hardware, deliberately degraded network.

LOCALISATION : benchmark/pi_simule/pi_simule.py (lancé sur l'hôte, pas dans Docker)

À QUOI ÇA SERT
Les tests pytest font tourner le contrôleur avec un faux client réseau. Ici, chaque
Pi simulé utilise le vrai contrôleur (controllers/tibeer_controller.py), le vrai
envoyeur (network/envoyeur_d_evenements.py) ET le vrai client HTTP
(network/backend_client.py : requests, délais, reconnexion). Seuls le lecteur NFC, la
vanne et le débitmètre sont faux. Entre les Pi et le serveur, un relais TCP ajoute de
la latence et des décrochages réguliers, comme le Wi-Fi mesuré le 2026-12-08
(TECH_DOC/SESSIONS/CONTROLVANNE/CHANTIER-07, section 11).
/ Real controller, sender and HTTP client; fake reader, valve and flow meter; a TCP
relay adds latency and periodic stalls.

CE QU'ON MESURE (par Pi, puis pour tous)
- retrait → fermeture : temps entre le retrait de la carte (scénario) et la
  fermeture de la vanne. C'est LA propriété de CHANTIER-08 : il ne doit pas dépendre
  du réseau (~0,6 s attendu) ;
- plus long trou de lecture VANNE OUVERTE : le plus long temps entre deux lectures du
  lecteur pendant que la bière peut couler. Une boucle bloquée par le réseau le ferait
  exploser. (Vanne fermée, la boucle attend authorize : ce trou-là est sans danger, il est
  affiché à part) ;
- tirages : vanne ouverte ou non après la pose de la carte.

PRÉPARER (base de dev seulement), puis LANCER (depuis la racine du dépôt) :
    docker exec -i -e NOMBRE_DE_PIS=10 lespass_django poetry run python manage.py shell \\
        < benchmark/pi_simule/preparer.py | tail -1 > /tmp/pis_simules.json
    python3 benchmark/pi_simule/pi_simule.py /tmp/pis_simules.json --duree 120 \\
        --latence-ms 50 --decrochage-toutes-les 30 --duree-decrochage 3

Comparer avec une autre version du code du Pi (par ex. un worktree du dernier commit) :
    python3 benchmark/pi_simule/pi_simule.py /tmp/pis_simules.json --code-du-pi /tmp/ancien/controlvanne/Pi

Effets en base de dev : de vraies sessions et de vraies factures (cartes du
préparateur, solde de 1 000 €).
"""

import argparse
import json
import os
import random
import socket
import statistics
import sys
import tempfile
import threading
import time
import types

# ── Le code du Pi, importé tel quel ─────────────────────────────────────────
# / The Pi code, imported as is
# --code-du-pi est lu AVANT les imports : il choisit le code importé.
# / --code-du-pi is read BEFORE the imports: it picks the imported code.
DOSSIER_DU_DEPOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DOSSIER_DU_CODE_DU_PI = os.path.join(DOSSIER_DU_DEPOT, "controlvanne", "Pi")
if "--code-du-pi" in sys.argv:
    DOSSIER_DU_CODE_DU_PI = os.path.abspath(sys.argv[sys.argv.index("--code-du-pi") + 1])
sys.path.insert(0, DOSSIER_DU_CODE_DU_PI)
os.environ.setdefault("LOG_DIR", tempfile.mkdtemp(prefix="pi_simule_logs_"))
try:
    import dotenv  # noqa: F401
except ModuleNotFoundError:
    # python-dotenv n'existe que sur le Pi / python-dotenv only exists on the Pi
    module_vide = types.ModuleType("dotenv")
    module_vide.load_dotenv = lambda *arguments, **options: None
    sys.modules["dotenv"] = module_vide

from controllers.tibeer_controller import TibeerController  # noqa: E402
from network.backend_client import BackendClient  # noqa: E402
from utils.logger import logger  # noqa: E402

DEBIT_DE_LA_TIREUSE_ML_PAR_S = 50.0
DUREE_D_UNE_LECTURE_NFC_S = 0.06  # mesuré sur le vrai RC522 (double lecture)


# ─────────────────────────────────────────────────────────────────────────────
# Relais réseau dégradé (TCP, ne déchiffre rien)
# / Degraded network relay (TCP, decrypts nothing)
# ─────────────────────────────────────────────────────────────────────────────


class RelaisReseauDegrade:
    """
    Écoute sur 127.0.0.1:<port_local> et transmet à <hote_cible>:<port_cible>.
    Chaque morceau de données attend `latence_s`. Toutes les `periode_s`, pendant
    `duree_decrochage_s`, plus rien ne passe (dans les deux sens) : un Wi-Fi qui décroche.
    Le TLS passe de bout en bout : le relais ne voit que des octets chiffrés.
    / Adds latency to every chunk and holds all traffic during periodic stalls.
    """

    def __init__(self, port_local, hote_cible, port_cible, latence_s, periode_s, duree_decrochage_s):
        self.port_local = port_local
        self.cible = (hote_cible, port_cible)
        self.latence_s = latence_s
        self.periode_s = periode_s
        self.duree_decrochage_s = duree_decrochage_s
        self.debut = time.monotonic()

    def demarrer(self):
        ecoute = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        ecoute.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        ecoute.bind(("127.0.0.1", self.port_local))
        ecoute.listen(64)
        threading.Thread(target=self._accepter, args=(ecoute,), daemon=True).start()

    def _accepter(self, ecoute):
        while True:
            client, _adresse = ecoute.accept()
            try:
                serveur = socket.create_connection(self.cible, timeout=10)
            except OSError:
                client.close()
                continue
            serveur.settimeout(None)
            for source, destination in ((client, serveur), (serveur, client)):
                threading.Thread(
                    target=self._pomper, args=(source, destination), daemon=True
                ).start()

    def _attendre_la_fin_d_un_decrochage(self):
        if not self.periode_s or not self.duree_decrochage_s:
            return
        position = (time.monotonic() - self.debut) % self.periode_s
        debut_du_decrochage = self.periode_s - self.duree_decrochage_s
        if position >= debut_du_decrochage:
            time.sleep(self.periode_s - position)

    def _pomper(self, source, destination):
        try:
            while True:
                donnees = source.recv(65536)
                if not donnees:
                    break
                self._attendre_la_fin_d_un_decrochage()
                if self.latence_s:
                    time.sleep(self.latence_s)
                destination.sendall(donnees)
        except OSError:
            pass
        finally:
            for connexion in (source, destination):
                try:
                    connexion.close()
                except OSError:
                    pass


# ─────────────────────────────────────────────────────────────────────────────
# Faux matériel / Fake hardware
# ─────────────────────────────────────────────────────────────────────────────


class FauxDebitmetre:
    """Compte DEBIT_DE_LA_TIREUSE_ML_PAR_S tant que la vanne est ouverte.
    / Counts while the valve is open."""

    def __init__(self):
        self.volume_cumule_ml = 0.0
        self.ouverte_depuis = None
        self.verrou = threading.Lock()

    def vanne_ouverte(self):
        with self.verrou:
            self.ouverte_depuis = time.monotonic()

    def vanne_fermee(self):
        with self.verrou:
            if self.ouverte_depuis is not None:
                duree = time.monotonic() - self.ouverte_depuis
                self.volume_cumule_ml += duree * DEBIT_DE_LA_TIREUSE_ML_PAR_S
                self.ouverte_depuis = None

    def volume_l(self):
        with self.verrou:
            volume_ml = self.volume_cumule_ml
            if self.ouverte_depuis is not None:
                volume_ml += (time.monotonic() - self.ouverte_depuis) * DEBIT_DE_LA_TIREUSE_ML_PAR_S
        return volume_ml / 1000.0

    def set_calibration_factor(self, facteur):
        pass

    def update(self):
        pass

    def cleanup(self):
        pass


class FausseVanne:
    """Retient son état et l'heure de sa dernière fermeture. / Remembers its state."""

    def __init__(self, debitmetre):
        self.debitmetre = debitmetre
        self.est_ouverte = False
        self.heure_de_la_derniere_fermeture = None

    def open(self):
        if not self.est_ouverte:
            self.est_ouverte = True
            self.debitmetre.vanne_ouverte()

    def close(self):
        if self.est_ouverte:
            self.est_ouverte = False
            self.heure_de_la_derniere_fermeture = time.monotonic()
            self.debitmetre.vanne_fermee()

    def cleanup(self):
        self.close()


class FauxLecteurNFC:
    """
    Rend la carte posée par le scénario (ou rien). Chaque lecture dure comme sur le
    vrai RC522. Retient le plus long temps entre deux lectures.
    / Returns the card placed by the scenario. Records the longest gap between reads.
    """

    def __init__(self, vanne):
        self.vanne = vanne
        self.carte_posee = None
        self.heure_de_la_lecture_precedente = None
        self.vanne_ouverte_a_la_lecture_precedente = False
        self.plus_long_trou_vanne_ouverte_s = 0.0
        self.plus_long_trou_vanne_fermee_s = 0.0

    def read_uid(self):
        maintenant = time.monotonic()
        if self.heure_de_la_lecture_precedente is not None:
            trou = maintenant - self.heure_de_la_lecture_precedente
            if self.vanne_ouverte_a_la_lecture_precedente or self.vanne.est_ouverte:
                self.plus_long_trou_vanne_ouverte_s = max(self.plus_long_trou_vanne_ouverte_s, trou)
            else:
                self.plus_long_trou_vanne_fermee_s = max(self.plus_long_trou_vanne_fermee_s, trou)
        self.heure_de_la_lecture_precedente = maintenant
        self.vanne_ouverte_a_la_lecture_precedente = self.vanne.est_ouverte
        time.sleep(DUREE_D_UNE_LECTURE_NFC_S)
        return self.carte_posee


# ─────────────────────────────────────────────────────────────────────────────
# Un Pi simulé / One simulated Pi
# ─────────────────────────────────────────────────────────────────────────────


class PiSimule:
    def __init__(self, description, adresse_du_serveur):
        self.nom = description["nom"]
        self.cartes = description["cartes"]
        self.debitmetre = FauxDebitmetre()
        self.vanne = FausseVanne(self.debitmetre)
        self.lecteur = FauxLecteurNFC(self.vanne)

        client = BackendClient()
        client.server_url = adresse_du_serveur
        client.tireuse_uuid = description["uuid"]
        client.headers["Authorization"] = f"Api-Key {description['cle_api']}"
        self.controleur = TibeerController(self.lecteur, self.vanne, self.debitmetre, client)

        self.retrait_vers_fermeture_s = []
        self.tirages = 0
        self.tirages_sans_ouverture = 0
        self.fermetures_trop_lentes = 0

    def demarrer(self):
        threading.Thread(target=self.controleur.run, name=self.nom, daemon=True).start()

    def jouer_le_scenario(self, fin):
        """
        En boucle jusqu'à `fin` : poser une carte, la laisser 5 à 9 s (la bière coule
        tant que la vanne est ouverte), la retirer, mesurer le temps jusqu'à la
        fermeture de la vanne, puis laisser 2 à 4 s au client suivant.
        / Loop: place a card, keep it 5-9 s, remove it, time the valve closing.
        """
        while time.monotonic() < fin:
            self.lecteur.carte_posee = random.choice(self.cartes)
            time.sleep(random.uniform(5, 9))
            vanne_ouverte_au_retrait = self.vanne.est_ouverte
            self.tirages += 1
            heure_du_retrait = time.monotonic()
            self.lecteur.carte_posee = None
            if not vanne_ouverte_au_retrait:
                self.tirages_sans_ouverture += 1
            else:
                limite = heure_du_retrait + 15
                while self.vanne.est_ouverte and time.monotonic() < limite:
                    time.sleep(0.01)
                if self.vanne.est_ouverte:
                    self.fermetures_trop_lentes += 1
                else:
                    self.retrait_vers_fermeture_s.append(
                        self.vanne.heure_de_la_derniere_fermeture - heure_du_retrait
                    )
            time.sleep(random.uniform(2, 4))

    def arreter(self):
        self.controleur.running = False


def resumer(valeurs):
    if not valeurs:
        return "aucune mesure"
    triees = sorted(valeurs)
    p95 = triees[min(len(triees) - 1, int(round(0.95 * (len(triees) - 1))))]
    return (
        f"médiane {statistics.median(triees):.2f} s, 95 % {p95:.2f} s, max {triees[-1]:.2f} s"
        f" ({len(triees)} mesures)"
    )


def main():
    parametres = argparse.ArgumentParser(description="Pi simulés sur réseau dégradé")
    parametres.add_argument("fichier_des_pis", help="JSON écrit par preparer.py")
    parametres.add_argument("--duree", type=float, default=120, help="durée de l'essai (s)")
    parametres.add_argument("--latence-ms", type=float, default=0, help="latence ajoutée à chaque envoi")
    parametres.add_argument("--decrochage-toutes-les", type=float, default=0, help="période des décrochages (s), 0 = aucun")
    parametres.add_argument("--duree-decrochage", type=float, default=0, help="durée d'un décrochage (s)")
    parametres.add_argument("--port-du-relais", type=int, default=18443)
    parametres.add_argument("--cible", default="127.0.0.1:443", help="Traefik de dev")
    parametres.add_argument("--autorite", default=os.path.expanduser("~/.local/share/mkcert/rootCA.pem"))
    parametres.add_argument("--bavard", action="store_true", help="journal complet des Pi")
    parametres.add_argument("--code-du-pi", help="dossier controlvanne/Pi d'une autre version (lu avant les imports)")
    options = parametres.parse_args()

    if options.autorite:
        os.environ["REQUESTS_CA_BUNDLE"] = options.autorite
    if not options.bavard:
        logger.setLevel("WARNING")

    with open(options.fichier_des_pis, encoding="utf-8") as fichier:
        description = json.load(fichier)

    hote_cible, port_cible = options.cible.split(":")
    relais = RelaisReseauDegrade(
        options.port_du_relais,
        hote_cible,
        int(port_cible),
        options.latence_ms / 1000.0,
        options.decrochage_toutes_les,
        options.duree_decrochage,
    )
    relais.demarrer()
    adresse = f"https://{description['domaine']}:{options.port_du_relais}"
    print(f"Code du Pi : {DOSSIER_DU_CODE_DU_PI}")
    print(
        f"{len(description['pis'])} Pi simulés → {adresse} (relais vers {options.cible}), "
        f"latence {options.latence_ms:.0f} ms, décrochage {options.duree_decrochage:.0f} s "
        f"toutes les {options.decrochage_toutes_les:.0f} s, durée {options.duree:.0f} s"
    )

    pis = [PiSimule(pi, adresse) for pi in description["pis"]]
    for pi in pis:
        pi.demarrer()
    fin = time.monotonic() + options.duree
    scenarios = [
        threading.Thread(target=pi.jouer_le_scenario, args=(fin,), daemon=True) for pi in pis
    ]
    for scenario in scenarios:
        scenario.start()
    for scenario in scenarios:
        scenario.join()
    for pi in pis:
        pi.arreter()
    time.sleep(1)

    print()
    tous_les_delais = []
    for pi in pis:
        tous_les_delais += pi.retrait_vers_fermeture_s
        print(
            f"{pi.nom} : {pi.tirages} tirages, {pi.tirages_sans_ouverture} sans ouverture, "
            f"{pi.fermetures_trop_lentes} fermetures > 15 s ; retrait → fermeture : "
            f"{resumer(pi.retrait_vers_fermeture_s)} ; plus long trou de lecture vanne "
            f"ouverte {pi.lecteur.plus_long_trou_vanne_ouverte_s:.2f} s, vanne fermée "
            f"{pi.lecteur.plus_long_trou_vanne_fermee_s:.2f} s"
        )
    print()
    print(f"TOUS — retrait → fermeture : {resumer(tous_les_delais)}")
    print(
        "TOUS — plus long trou de lecture VANNE OUVERTE : "
        f"{max(pi.lecteur.plus_long_trou_vanne_ouverte_s for pi in pis):.2f} s "
        f"(vanne fermée : {max(pi.lecteur.plus_long_trou_vanne_fermee_s for pi in pis):.2f} s)"
    )
    print(f"TOUS — tirages sans ouverture : {sum(pi.tirages_sans_ouverture for pi in pis)} / {sum(pi.tirages for pi in pis)}")


if __name__ == "__main__":
    main()
