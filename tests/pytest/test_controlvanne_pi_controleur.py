"""
Tests du contrôleur du Pi de la tireuse, sans matériel.
/ Tests for the tap Pi controller, without hardware.

LOCALISATION : tests/pytest/test_controlvanne_pi_controleur.py

Le contrôleur (controlvanne/Pi/controllers/tibeer_controller.py) reçoit ses
quatre objets par son constructeur : lecteur NFC, vanne, débitmètre, client du
serveur. Ces tests lui donnent de faux objets écrits ici. Aucun Raspberry Pi,
aucune base de données, aucun réseau n'est nécessaire.
/ The controller gets its four objects through its constructor. These tests
pass fakes written here: no Pi, no database, no network.

Le code du Pi n'est pas un paquet de Lespass : on ajoute son dossier à
sys.path. Il lit sa configuration dans config/settings.py, qui :
- importe python-dotenv, absent du conteneur Django : on le remplace par un
  module vide s'il manque ;
- crée le dossier des journaux (LOG_DIR) : on le pointe vers un dossier
  temporaire, avant l'import.
/ The Pi code is not a Lespass package: its folder is added to sys.path.
python-dotenv is stubbed when missing, and LOG_DIR points to a temp folder.
"""

import os
import sys
import tempfile
import threading
import types
from pathlib import Path

# Dossier du code du Pi / Pi code folder
DOSSIER_DU_CODE_DU_PI = Path(__file__).resolve().parents[2] / "controlvanne" / "Pi"
if str(DOSSIER_DU_CODE_DU_PI) not in sys.path:
    sys.path.insert(0, str(DOSSIER_DU_CODE_DU_PI))

# Journaux du Pi dans un dossier temporaire / Pi logs in a temp folder
os.environ.setdefault("LOG_DIR", tempfile.mkdtemp(prefix="tibeer_logs_test_"))

# python-dotenv n'est installé que sur le Pi / python-dotenv only exists on the Pi
try:
    import dotenv  # noqa: F401
except ModuleNotFoundError:
    module_dotenv_vide = types.ModuleType("dotenv")
    module_dotenv_vide.load_dotenv = lambda *arguments, **options: None
    sys.modules["dotenv"] = module_dotenv_vide

import controllers.tibeer_controller as module_du_controleur  # noqa: E402
from controllers.tibeer_controller import TibeerController  # noqa: E402
from network.envoyeur_d_evenements import EnvoyeurDEvenements  # noqa: E402
from utils.exceptions import BackendError  # noqa: E402


# ──────────────────────────────────────────────────────────────────────
# Faux objets / Fakes
# ──────────────────────────────────────────────────────────────────────


class EnvoyeurImmediat(EnvoyeurDEvenements):
    """
    Envoyeur SYNCHRONE pour les tests du contrôleur : chaque événement part tout
    de suite, dans le fil du test, avec la même gestion d'erreur que le vrai
    (_envoyer_maintenant). Les scénarios restent ainsi déterministes.
    / SYNCHRONOUS sender for controller tests, same error handling as the real one.
    """

    def demarrer(self):
        pass

    def envoyer(self, event_type, uid, volume_ml, carte_a_retirer=False):
        self._envoyer_maintenant((event_type, uid, volume_ml, carte_a_retirer))


class FauxLecteurAvecCarte:
    """Lecteur NFC qui voit toujours la même carte (relecture avant ouverture).
    / NFC reader that always sees the same card (re-read before opening)."""

    def __init__(self, uid="CARTE01"):
        self.uid = uid

    def read_uid(self):
        return self.uid


class FausseVanne:
    """
    Retient si la vanne est ouverte, et le volume compté à sa fermeture.
    / Remembers whether the valve is open, and the volume counted when it closed.
    """

    def __init__(self, debitmetre=None):
        self.est_ouverte = False
        self.debitmetre = debitmetre
        self.volume_ml_a_la_premiere_fermeture = None

    def open(self):
        self.est_ouverte = True

    def close(self):
        premiere_fermeture_avec_debitmetre = (
            self.debitmetre is not None and self.volume_ml_a_la_premiere_fermeture is None
        )
        if self.est_ouverte and premiere_fermeture_avec_debitmetre:
            self.volume_ml_a_la_premiere_fermeture = self.debitmetre.volume_l() * 1000.0
        self.est_ouverte = False


class FauxDebitmetre:
    """
    Même calcul que controlvanne/Pi/hardware/flow_meter.py :
    1 litre = facteur × 60 impulsions, sur le compteur total.
    / Same math as the real flow meter: 1 L = factor × 60 pulses, on the total count.
    """

    def __init__(self, facteur_de_calibration, impulsions_deja_comptees=0):
        self.calibration_factor = float(facteur_de_calibration)
        self.total_pulses = impulsions_deja_comptees

    def volume_l(self):
        impulsions_par_litre = self.calibration_factor * 60
        return self.total_pulses / impulsions_par_litre

    def set_calibration_factor(self, factor):
        self.calibration_factor = float(factor)

    def update(self):
        pass


class FauxClientDuServeur:
    """
    Répond à authorize avec la réponse donnée au constructeur.
    Retient les événements envoyés. Les types listés dans
    `evenements_en_erreur_reseau` lèvent BackendError, comme une 4G coupée.
    / Answers authorize with the given response. Records sent events. Event
    types listed in `evenements_en_erreur_reseau` raise BackendError.
    """

    def __init__(self, reponse_a_authorize, evenements_en_erreur_reseau=()):
        self.reponse_a_authorize = reponse_a_authorize
        self.evenements_en_erreur_reseau = evenements_en_erreur_reseau
        self.evenements_envoyes = []
        # Types des événements envoyés avec carte_a_retirer=True (minuteur)
        # / Types of the events sent with carte_a_retirer=True (timer)
        self.evenements_avec_carte_a_retirer = []

    def authorize(self, uid):
        return self.reponse_a_authorize

    def send_event(self, event_type, uid, volume_ml=0, carte_a_retirer=False):
        if event_type in self.evenements_en_erreur_reseau:
            raise BackendError(f"Erreur reseau simulee sur {event_type}")
        self.evenements_envoyes.append((event_type, uid, volume_ml))
        if carte_a_retirer:
            self.evenements_avec_carte_a_retirer.append(event_type)
        return {"status": "ok"}


class FausseHorloge:
    """
    Remplace le module `time` du contrôleur. sleep() avance l'heure sans attendre.
    / Replaces the controller's `time` module. sleep() moves time forward instantly.
    """

    def __init__(self):
        self.heure_actuelle = 1000.0

    def time(self):
        return self.heure_actuelle

    def sleep(self, secondes):
        self.heure_actuelle += secondes


class FauxLecteurQuiVerse:
    """
    Carte toujours posée. À chaque lecture, tant que la vanne est ouverte, le
    débitmètre reçoit des impulsions (la bière coule). La boucle s'arrête après
    `nombre_de_lectures` lectures.
    / Card always present. On each read, while the valve is open, the flow meter
    gets pulses. The loop stops after `nombre_de_lectures` reads.
    """

    def __init__(self, uid, vanne, debitmetre, impulsions_par_lecture, nombre_de_lectures):
        self.uid = uid
        self.vanne = vanne
        self.debitmetre = debitmetre
        self.impulsions_par_lecture = impulsions_par_lecture
        self.lectures_restantes = nombre_de_lectures
        self.controleur = None

    def read_uid(self):
        if self.vanne.est_ouverte:
            self.debitmetre.total_pulses += self.impulsions_par_lecture
        self.lectures_restantes -= 1
        if self.lectures_restantes <= 0:
            self.controleur.running = False
        return self.uid


def reponse_autorisee(**champs_en_plus):
    """Réponse d'authorize pour une carte acceptée.
    / authorize response for an accepted card."""
    reponse = {
        "authorized": True,
        "session_id": 1,
        "allowed_ml": 1000.0,
        "solde_centimes": 500,
        "message": "OK",
    }
    reponse.update(champs_en_plus)
    return reponse


def volume_servi_ml(controleur):
    """Même calcul que le contrôleur pendant un service.
    / Same computation as the controller during a pour."""
    return controleur.flow_meter.volume_l() * 1000.0 - controleur.session_start_vol


# ──────────────────────────────────────────────────────────────────────
# Tests : facteur de calibration reçu à l'authorize
# ──────────────────────────────────────────────────────────────────────


class TestFacteurDeCalibrationRecuAuBadge:
    def test_le_facteur_recu_est_applique_avant_la_mesure(self):
        """
        Le facteur renvoyé par authorize sert à mesurer la session.
        / The factor returned by authorize is used to measure the session.

        Le compteur garde les impulsions des services précédents (390 ici).
        Si le facteur changeait APRÈS la photo du volume de départ, le volume
        servi serait faux : le départ serait calculé avec l'ancien facteur.
        / The counter keeps pulses from previous pours (390 here). Changing the
        factor AFTER the start snapshot would skew the served volume.
        """
        debimetre = FauxDebitmetre(facteur_de_calibration=6.5, impulsions_deja_comptees=390)
        client = FauxClientDuServeur(reponse_autorisee(calibration_factor=7.5))
        controleur = TibeerController(
            FauxLecteurAvecCarte(), FausseVanne(), debimetre, client, EnvoyeurImmediat(client)
        )

        controleur._handle_new_session("CARTE01")

        assert debimetre.calibration_factor == 7.5

        # 450 impulsions à 7,5 = exactement 1 litre / 450 pulses at 7.5 = 1 liter
        debimetre.total_pulses += 450
        assert round(volume_servi_ml(controleur), 1) == 1000.0

    def test_sans_facteur_dans_la_reponse_le_facteur_ne_change_pas(self):
        """
        Un serveur qui ne renvoie pas de facteur ne change rien au débitmètre.
        / A server that sends no factor leaves the flow meter unchanged.
        """
        debimetre = FauxDebitmetre(facteur_de_calibration=6.5)
        client = FauxClientDuServeur(reponse_autorisee())
        controleur = TibeerController(
            FauxLecteurAvecCarte(), FausseVanne(), debimetre, client, EnvoyeurImmediat(client)
        )

        controleur._handle_new_session("CARTE01")

        assert debimetre.calibration_factor == 6.5


# ──────────────────────────────────────────────────────────────────────
# Tests : erreurs réseau pendant le service
# ──────────────────────────────────────────────────────────────────────


class TestErreurReseauPendantLeService:
    def test_pour_start_en_erreur_ne_fait_pas_planter_le_pi(self):
        """
        Une erreur réseau sur pour_start ne lève rien : le service continue.
        / A network error on pour_start raises nothing: the pour goes on.

        pour_start ne sert qu'à l'écran. Sans protection, l'erreur remontait
        jusqu'à main.py, qui quittait : le Pi redémarrait, vanne ouverte.
        / pour_start only feeds the screen; unprotected, the error killed the Pi.
        """
        debimetre = FauxDebitmetre(facteur_de_calibration=6.5)
        vanne = FausseVanne()
        client = FauxClientDuServeur(
            reponse_autorisee(), evenements_en_erreur_reseau=("pour_start",)
        )
        controleur = TibeerController(
            FauxLecteurAvecCarte(), vanne, debimetre, client, EnvoyeurImmediat(client)
        )

        controleur._handle_new_session("CARTE01")

        assert vanne.est_ouverte is True
        assert controleur.is_serving is True


# ──────────────────────────────────────────────────────────────────────
# Tests : plafond de volume
# ──────────────────────────────────────────────────────────────────────


def lancer_un_service_jusqu_au_plafond(monkeypatch, client, debimetre):
    """
    Lance la vraie boucle run() avec une fausse horloge, carte posée, bière qui coule.
    10 impulsions par tour de 0,1 s, au facteur 6,5 : environ 25,6 ml par tour.
    / Runs the real run() loop with a fake clock, card present, beer flowing.
    """
    monkeypatch.setattr(module_du_controleur, "time", FausseHorloge())
    vanne = FausseVanne(debitmetre=debimetre)
    lecteur = FauxLecteurQuiVerse(
        "CARTE01", vanne, debimetre, impulsions_par_lecture=10, nombre_de_lectures=40
    )
    controleur = TibeerController(lecteur, vanne, debimetre, client, EnvoyeurImmediat(client))
    lecteur.controleur = controleur
    controleur.run()
    return vanne, controleur


class TestPlafondDeVolume:
    def test_la_vanne_se_ferme_des_que_le_plafond_est_atteint(self, monkeypatch):
        """
        Le plafond est contrôlé à chaque tour de boucle, pas une fois par seconde.
        / The cap is checked on every loop turn, not once per second.

        Plafond de 100 ml, environ 25,6 ml versés par tour de 0,1 s. La vanne doit
        se fermer au premier tour qui dépasse 100 ml, donc avant 130 ml.
        Contrôlé une fois par seconde, elle se fermait vers 256 ml : le surplus
        n'est pas facturé, c'est une perte pour le lieu.
        / 100 ml cap, ~25.6 ml per 0.1 s turn: the valve must close before 130 ml.
        """
        debimetre = FauxDebitmetre(facteur_de_calibration=6.5)
        client = FauxClientDuServeur(reponse_autorisee(allowed_ml=100.0))

        vanne, _controleur = lancer_un_service_jusqu_au_plafond(monkeypatch, client, debimetre)

        assert vanne.volume_ml_a_la_premiere_fermeture is not None
        assert 100.0 <= vanne.volume_ml_a_la_premiere_fermeture < 130.0
        evenements_de_fin = [e for e in client.evenements_envoyes if e[0] == "pour_end"]
        assert len(evenements_de_fin) == 1

    def test_pour_end_en_erreur_au_plafond_ne_fait_pas_planter_le_pi(self, monkeypatch):
        """
        Au plafond, une erreur réseau sur pour_end ne lève rien. La vanne reste fermée.
        Le serveur clôt la session au retrait de la carte, ou au badge suivant.
        / At the cap, a network error on pour_end raises nothing; the valve stays closed.
        """
        debimetre = FauxDebitmetre(facteur_de_calibration=6.5)
        client = FauxClientDuServeur(
            reponse_autorisee(allowed_ml=100.0), evenements_en_erreur_reseau=("pour_end",)
        )

        vanne, controleur = lancer_un_service_jusqu_au_plafond(monkeypatch, client, debimetre)

        assert vanne.volume_ml_a_la_premiere_fermeture is not None
        assert vanne.est_ouverte is False


# ──────────────────────────────────────────────────────────────────────
# Lecteur à scénario : retrait de carte, lectures ratées, appels lents
# / Scripted reader: card removal, missed reads, slow calls
# ──────────────────────────────────────────────────────────────────────

CARTE = "CARTE01"
RIEN = None  # lecture ratée ou carte absente / missed read or no card


class FausseVanneQuiSeSouvient(FausseVanne):
    """Retient si la vanne a été ouverte au moins une fois.
    / Remembers whether the valve was ever opened."""

    def __init__(self, debitmetre=None):
        super().__init__(debitmetre)
        self.a_ete_ouverte = False

    def open(self):
        super().open()
        self.a_ete_ouverte = True


class FauxLecteurAScenario:
    """
    Rejoue une liste de lectures : l'UID de la carte (carte lue) ou RIEN.
    La boucle run() s'arrête après la dernière lecture de la liste.

    À chaque lecture, le lecteur note l'état du contrôleur AVANT que la boucle
    ne traite cette lecture : vanne ouverte ou non, événements déjà envoyés.
    Les tests regardent cet historique, et pas l'état final : à l'arrêt,
    cleanup() clôt la session et enverrait ses propres événements.
    / Replays a list of reads. Records the controller state at each read, before
    the loop handles it: tests use this history, not the final state (cleanup()
    closes the session on stop).
    """

    def __init__(self, lectures, vanne, client):
        self.lectures_a_rejouer = list(lectures)
        self.vanne = vanne
        self.client = client
        self.controleur = None
        self.etat_a_chaque_lecture = []

    def read_uid(self):
        self.etat_a_chaque_lecture.append(
            {
                "vanne_ouverte": self.vanne.est_ouverte,
                "evenements": [e[0] for e in self.client.evenements_envoyes],
            }
        )
        if not self.lectures_a_rejouer:
            self.controleur.running = False
            return RIEN
        lecture = self.lectures_a_rejouer.pop(0)
        if not self.lectures_a_rejouer:
            self.controleur.running = False
        return lecture


class FauxClientQuiCompteLesAuthorize(FauxClientDuServeur):
    """
    Compte les authorize. Un pour_update peut avancer la fausse horloge, pour
    simuler un appel réseau lent qui bloque la boucle.
    / Counts authorize calls. A pour_update can move the fake clock forward,
    to simulate a slow network call blocking the loop.
    """

    def __init__(self, reponse_a_authorize, horloge=None, duree_d_un_pour_update_s=0.0):
        super().__init__(reponse_a_authorize)
        self.nombre_d_authorize = 0
        self.uid_des_authorize = []
        self.horloge = horloge
        self.duree_d_un_pour_update_s = duree_d_un_pour_update_s

    def authorize(self, uid):
        self.nombre_d_authorize += 1
        self.uid_des_authorize.append(uid)
        return super().authorize(uid)

    def send_event(self, event_type, uid, volume_ml=0, carte_a_retirer=False):
        if event_type == "pour_update" and self.horloge is not None:
            self.horloge.sleep(self.duree_d_un_pour_update_s)
        return super().send_event(
            event_type, uid, volume_ml, carte_a_retirer=carte_a_retirer
        )


def jouer_un_scenario(monkeypatch, lectures, client=None, envoyeur=None):
    """
    Lance la vraie boucle run() avec une fausse horloge et le scénario de lectures.
    / Runs the real run() loop with a fake clock and the read scenario.

    :return: (lecteur, vanne, client)
    """
    horloge = FausseHorloge()
    monkeypatch.setattr(module_du_controleur, "time", horloge)
    if client is None:
        client = FauxClientQuiCompteLesAuthorize(reponse_autorisee())
    if getattr(client, "horloge", "absente") is None:
        client.horloge = horloge
    vanne = FausseVanneQuiSeSouvient()
    lecteur = FauxLecteurAScenario(lectures, vanne, client)
    if envoyeur is None:
        envoyeur = EnvoyeurImmediat(client)
    controleur = TibeerController(lecteur, vanne, FauxDebitmetre(6.5), client, envoyeur)
    lecteur.controleur = controleur
    controleur.run()
    return lecteur, vanne, client


class TestRetraitDeLaCarte:
    def test_le_retrait_ferme_la_vanne_puis_envoie_pour_end_et_card_removed(self, monkeypatch):
        """
        Carte posée, puis absente longtemps : la vanne se ferme, et le serveur
        reçoit pour_end puis card_removed, dans cet ordre.
        / Card present, then absent for long: valve closes, pour_end then card_removed.
        """
        lectures = [CARTE] * 3 + [RIEN] * 40
        lecteur, _vanne, _client = jouer_un_scenario(monkeypatch, lectures)

        etat_final_avant_arret = lecteur.etat_a_chaque_lecture[-1]
        assert etat_final_avant_arret["vanne_ouverte"] is False
        evenements = etat_final_avant_arret["evenements"]
        assert evenements[-2:] == ["pour_end", "card_removed"]

    def test_une_lecture_ratee_sur_deux_ne_ferme_pas_la_vanne(self, monkeypatch):
        """
        Une lecture ratée sur deux pendant le service (le RC522 sans double
        lecture) ne ferme pas la vanne, et authorize n'est appelé qu'une fois.
        Les deux premières lectures sont le badge et la relecture avant ouverture.
        / One missed read out of two must not close the valve, nor re-authorize.
        """
        lectures = [CARTE, CARTE] + [CARTE, RIEN] * 20
        lecteur, _vanne, client = jouer_un_scenario(monkeypatch, lectures)

        assert client.nombre_d_authorize == 1
        assert all(etat["vanne_ouverte"] for etat in lecteur.etat_a_chaque_lecture[3:])
        assert "card_removed" not in lecteur.etat_a_chaque_lecture[-1]["evenements"]

    def test_le_retrait_est_vu_apres_trois_tours_sans_carte(self, monkeypatch):
        """
        Trois tours de suite sans lecture = carte retirée. Au quatrième tour, la
        vanne est déjà fermée et card_removed est parti. Le temps écoulé ne compte
        pas : c'est le nombre de lectures ratées qui décide.
        / Three reads in a row without the card = removed, whatever the elapsed time.
        """
        lectures = [CARTE] * 5 + [RIEN] * 4
        lecteur, _vanne, _client = jouer_un_scenario(monkeypatch, lectures)

        # Au 3e tour sans carte (avant traitement), la vanne est encore ouverte :
        # deux tours ratés ne suffisent pas / Two missed turns are not enough
        etat_au_troisieme_tour_sans_carte = lecteur.etat_a_chaque_lecture[-2]
        assert etat_au_troisieme_tour_sans_carte["vanne_ouverte"] is True

        etat_au_quatrieme_tour_sans_carte = lecteur.etat_a_chaque_lecture[-1]
        assert etat_au_quatrieme_tour_sans_carte["vanne_ouverte"] is False
        assert "card_removed" in etat_au_quatrieme_tour_sans_carte["evenements"]

    def test_un_pour_update_lent_ne_fait_pas_croire_au_retrait(self, monkeypatch):
        """
        Envoyeur synchrone ici : chaque pour_update bloque la boucle 3,5 s (pire
        cas, comme si l'envoi était dans la boucle). Suivi d'une lecture ratée, il
        ne doit pas fermer la vanne : le retrait se compte en tours, pas en secondes.
        / Even if a 3.5 s pour_update blocked the loop, one missed read must not close it.
        """
        client = FauxClientQuiCompteLesAuthorize(
            reponse_autorisee(), horloge=None, duree_d_un_pour_update_s=3.5
        )
        lectures = [CARTE, CARTE] + [CARTE, RIEN] * 30
        lecteur, _vanne, client = jouer_un_scenario(monkeypatch, lectures, client)

        evenements = lecteur.etat_a_chaque_lecture[-1]["evenements"]
        assert "pour_update" in evenements
        assert "card_removed" not in evenements
        assert client.nombre_d_authorize == 1

    def test_carte_retiree_pendant_authorize_la_vanne_ne_s_ouvre_pas(self, monkeypatch):
        """
        La carte part pendant l'appel authorize (réponse lente). Avant d'ouvrir,
        le contrôleur relit la carte : absente, il n'ouvre pas. card_removed part
        ensuite, et le serveur clôt la session à 0 ml, sans facture.
        / Card leaves during authorize: the controller re-reads before opening.
        """
        lectures = [CARTE] + [RIEN] * 10
        lecteur, vanne, _client = jouer_un_scenario(monkeypatch, lectures)

        assert vanne.a_ete_ouverte is False
        evenements = lecteur.etat_a_chaque_lecture[-1]["evenements"]
        assert "pour_start" not in evenements
        assert "card_removed" in evenements

    def test_relecture_ratee_puis_carte_relue_authorize_est_redemande(self, monkeypatch):
        """
        La relecture avant ouverture rate (lecture manquée), mais la carte est
        bien là au tour suivant : authorize est redemandé et la vanne s'ouvre.
        La tireuse ne reste pas bloquée jusqu'au retrait.
        / Re-read misses, card read again next turn: authorize again, valve opens.
        """
        lectures = [CARTE, RIEN, CARTE, CARTE, CARTE, CARTE]
        lecteur, vanne, client = jouer_un_scenario(monkeypatch, lectures)

        assert client.nombre_d_authorize == 2
        assert vanne.a_ete_ouverte is True
        assert lecteur.etat_a_chaque_lecture[-1]["vanne_ouverte"] is True

    def test_autre_carte_a_la_relecture_la_vanne_ne_s_ouvre_pas_pour_la_premiere(
        self, monkeypatch
    ):
        """
        Pendant l'authorize de CARTE01, la carte est remplacée par CARTE02. La vanne
        ne s'ouvre pas pour CARTE01 (CARTE01 paierait la bière de CARTE02). CARTE02
        obtient ensuite son propre authorize, et c'est pour elle que le service démarre.
        / Another card at the re-read: no opening for the first card; the second
        card gets its own authorize.
        """
        lectures = ["CARTE01"] + ["CARTE02"] * 6
        lecteur, _vanne, client = jouer_un_scenario(monkeypatch, lectures)

        assert client.uid_des_authorize == ["CARTE01", "CARTE02"]
        evenements_pour_start = [e for e in client.evenements_envoyes if e[0] == "pour_start"]
        assert [e[1] for e in evenements_pour_start] == ["CARTE02"]


# ──────────────────────────────────────────────────────────────────────
# Tests : délai court de pour_start (client réseau)
# / Short pour_start timeout (network client)
# ──────────────────────────────────────────────────────────────────────


class TestDelaiDePourStart:
    def test_pour_start_a_le_meme_delai_court_que_pour_update(self, monkeypatch):
        """
        pour_start ne sert qu'à l'écran : un délai court libère vite l'envoyeur
        pour l'événement suivant (pour_end, qui porte la facture).
        / pour_start only feeds the screen: a short timeout frees the sender sooner.
        """
        from network.backend_client import BackendClient

        delais_utilises = []

        class FausseReponse:
            status_code = 200

            def json(self):
                return {"status": "ok"}

        client = BackendClient()
        monkeypatch.setattr(
            client,
            "_post",
            lambda url, payload, timeout: delais_utilises.append(timeout) or FausseReponse(),
        )
        client.send_event("pour_start", CARTE, 0)
        client.send_event("pour_update", CARTE, 10)

        assert delais_utilises == [1.0, 1.0]


# ──────────────────────────────────────────────────────────────────────
# Tests : double lecture du RC522
# / RC522 double read
# ──────────────────────────────────────────────────────────────────────


def lecteur_rc522_sans_materiel(faux_mfrc522):
    """
    Construit un RFIDReader RC522 sans SPI : mfrc522 et pyserial n'existent que
    sur le Pi, on les remplace par des modules vides avant l'import.
    / Builds an RC522 RFIDReader without SPI: mfrc522 and pyserial are stubbed.
    """
    for nom_du_module in ("mfrc522", "serial"):
        if nom_du_module not in sys.modules:
            module_vide = types.ModuleType(nom_du_module)
            module_vide.MFRC522 = object
            sys.modules[nom_du_module] = module_vide
    from hardware.rfid_reader import RFIDReader

    lecteur = RFIDReader.__new__(RFIDReader)
    lecteur.reader_type = "RC522"
    lecteur.reader = faux_mfrc522
    lecteur.serial = None
    lecteur.acr_connection = None
    return lecteur


class FauxRC522QuiAlterne:
    """
    Comme le vrai RC522 avec une carte posée : après une lecture réussie, la
    carte reste « prête » et ne répond pas à la demande suivante ; cette demande
    ratée la remet « au repos », et la suivante réussit.
    / Like the real RC522: after a read, the next request fails, then the next succeeds.
    """

    MI_OK = 0
    MI_ERR = 2
    PICC_REQIDL = 0x26

    def __init__(self):
        self.carte_prete = False
        self.nombre_de_demandes = 0

    def MFRC522_Request(self, mode):
        self.nombre_de_demandes += 1
        if self.carte_prete:
            self.carte_prete = False
            return (self.MI_ERR, None)
        return (self.MI_OK, 0x10)

    def MFRC522_Anticoll(self):
        self.carte_prete = True
        return (self.MI_OK, [0x4C, 0xF8, 0xC6, 0x5D, 0x4C ^ 0xF8 ^ 0xC6 ^ 0x5D])


class TestDoubleLectureRC522:
    def test_la_carte_posee_est_lue_a_chaque_tour(self):
        """
        Avec la double lecture, chaque appel à read_uid trouve la carte, même si
        la première demande échoue une fois sur deux.
        / With the double read, every read_uid call finds the card.
        """
        faux_rc522 = FauxRC522QuiAlterne()
        lecteur = lecteur_rc522_sans_materiel(faux_rc522)

        lectures = [lecteur.read_uid() for _ in range(10)]

        assert lectures == ["4CF8C65D"] * 10

    def test_sans_carte_read_uid_renvoie_rien(self):
        """Aucune carte : les deux demandes échouent, read_uid renvoie None.
        / No card: both requests fail, read_uid returns None."""

        class FauxRC522SansCarte(FauxRC522QuiAlterne):
            def MFRC522_Request(self, mode):
                self.nombre_de_demandes += 1
                return (self.MI_ERR, None)

        faux_rc522 = FauxRC522SansCarte()
        lecteur = lecteur_rc522_sans_materiel(faux_rc522)

        assert lecteur.read_uid() is None
        assert faux_rc522.nombre_de_demandes == 2


# ──────────────────────────────────────────────────────────────────────
# Envoyeur d'événements dans son propre fil (CHANTIER-08)
# / Event sender in its own thread
# ──────────────────────────────────────────────────────────────────────

DELAI_DE_SECURITE_DES_TESTS_S = 5.0  # jamais atteint si tout va bien / never reached if fine


class FauxClientBloquable(FauxClientDuServeur):
    """
    send_event attend `feu_vert` avant de répondre pour les types listés dans
    `types_bloques`. Note l'ordre des envois. Peut lever une erreur imprévue.
    / send_event waits for `feu_vert` for the listed types. Records the order.
    """

    def __init__(self, reponse_a_authorize, types_bloques=(), types_en_erreur_imprevue=()):
        super().__init__(reponse_a_authorize)
        self.feu_vert = threading.Event()
        self.types_bloques = types_bloques
        self.types_en_erreur_imprevue = types_en_erreur_imprevue
        self.envoi_bloque_commence = threading.Event()
        # Vrai seulement PENDANT un envoi bloqué / True only DURING a blocked send
        self.envoi_bloque_en_cours = False

    def send_event(self, event_type, uid, volume_ml=0, carte_a_retirer=False):
        if event_type in self.types_bloques:
            self.envoi_bloque_en_cours = True
            self.envoi_bloque_commence.set()
            self.feu_vert.wait(DELAI_DE_SECURITE_DES_TESTS_S)
            self.envoi_bloque_en_cours = False
        if event_type in self.types_en_erreur_imprevue:
            raise ValueError("reponse 200 qui n'est pas du JSON (simulee)")
        return super().send_event(
            event_type, uid, volume_ml, carte_a_retirer=carte_a_retirer
        )


class TestEnvoyeurDEvenements:
    def test_les_evenements_partent_dans_l_ordre_de_depot(self):
        """/ Events leave in the order they were dropped."""
        client = FauxClientBloquable(reponse_autorisee())
        envoyeur = EnvoyeurDEvenements(client)
        envoyeur.demarrer()
        for event_type in ("pour_start", "pour_update", "pour_end", "card_removed"):
            envoyeur.envoyer(event_type, CARTE, 0)

        assert envoyeur.attendre_que_tout_soit_parti(DELAI_DE_SECURITE_DES_TESTS_S)
        assert [e[0] for e in client.evenements_envoyes] == [
            "pour_start", "pour_update", "pour_end", "card_removed",
        ]

    def test_attendre_respecte_son_delai_puis_rend_vrai_quand_tout_est_parti(self):
        """
        Envoi bloqué : est_libre() est faux et l'attente rend faux à son délai.
        Envoi débloqué : l'attente rend vrai.
        / Blocked send: not free, wait times out. Unblocked: wait returns True.
        """
        client = FauxClientBloquable(reponse_autorisee(), types_bloques=("pour_end",))
        envoyeur = EnvoyeurDEvenements(client)
        envoyeur.demarrer()
        envoyeur.envoyer("pour_end", CARTE, 100)
        assert client.envoi_bloque_commence.wait(DELAI_DE_SECURITE_DES_TESTS_S)

        assert envoyeur.est_libre() is False
        assert envoyeur.attendre_que_tout_soit_parti(delai_max_s=0.2) is False

        client.feu_vert.set()
        assert envoyeur.attendre_que_tout_soit_parti(DELAI_DE_SECURITE_DES_TESTS_S) is True
        assert envoyeur.est_libre() is True

    def test_une_erreur_imprevue_n_arrete_pas_l_envoyeur(self):
        """
        Une erreur qui n'est pas réseau (réponse illisible) est journalisée, et
        l'événement suivant part quand même. L'attente ne reste pas bloquée.
        / A non-network error is logged; the next event still leaves.
        """
        client = FauxClientBloquable(
            reponse_autorisee(), types_en_erreur_imprevue=("pour_update",)
        )
        envoyeur = EnvoyeurDEvenements(client)
        envoyeur.demarrer()
        envoyeur.envoyer("pour_update", CARTE, 50)
        envoyeur.envoyer("pour_end", CARTE, 100)

        assert envoyeur.attendre_que_tout_soit_parti(DELAI_DE_SECURITE_DES_TESTS_S) is True
        assert [e[0] for e in client.evenements_envoyes] == ["pour_end"]


class TestBouclePendantUnEnvoiBloque:
    def test_la_vanne_se_ferme_au_retrait_pendant_qu_un_envoi_est_bloque(self, monkeypatch):
        """
        LA propriété du chantier 08. pour_start reste bloqué (réseau coupé). La
        carte est retirée pendant ce temps : la boucle ferme quand même la vanne,
        sans attendre la fin de l'envoi. Le faux lecteur note l'état à sa dernière
        lecture, puis libère l'envoi.
        / The valve closes on removal while a network send is still blocked.
        """
        client = FauxClientBloquable(reponse_autorisee(), types_bloques=("pour_start",))
        etat_a_la_derniere_lecture = {}

        class LecteurQuiLibereLEnvoi(FauxLecteurAScenario):
            def read_uid(self):
                # Vanne ouverte = pour_start déposé : on attend que l'envoyeur soit
                # VRAIMENT entré dans l'envoi bloqué (sinon le test dépend de
                # l'ordonnancement des fils). / Wait until the send really blocks.
                if self.vanne.est_ouverte:
                    assert client.envoi_bloque_commence.wait(DELAI_DE_SECURITE_DES_TESTS_S)
                if len(self.lectures_a_rejouer) == 1:
                    etat_a_la_derniere_lecture["vanne_ouverte"] = self.vanne.est_ouverte
                    etat_a_la_derniere_lecture["envoi_encore_bloque"] = client.envoi_bloque_en_cours
                    client.feu_vert.set()
                return super().read_uid()

        monkeypatch.setattr(module_du_controleur, "time", FausseHorloge())
        monkeypatch.setattr(module_du_controleur, "DELAI_MAX_ATTENTE_A_L_ARRET_S", 2.0)
        vanne = FausseVanneQuiSeSouvient()
        lectures = [CARTE, CARTE, CARTE] + [RIEN] * 4
        lecteur = LecteurQuiLibereLEnvoi(lectures, vanne, client)
        controleur = TibeerController(lecteur, vanne, FauxDebitmetre(6.5), client)
        lecteur.controleur = controleur
        controleur.run()

        assert vanne.a_ete_ouverte is True
        assert etat_a_la_derniere_lecture == {"vanne_ouverte": False, "envoi_encore_bloque": True}
        assert [e[0] for e in client.evenements_envoyes] == ["pour_start", "pour_end", "card_removed"]

    def test_l_arret_ferme_la_vanne_et_ne_reste_pas_bloque(self, monkeypatch):
        """
        Arrêt pendant un service, réseau coupé (envoi bloqué) : la vanne est
        fermée, et l'arrêt rend la main après son délai maximal. Un second
        cleanup() ne refait rien.
        / Stop with a blocked send: valve closed, stop returns after its max delay.
        """
        client = FauxClientBloquable(reponse_autorisee(), types_bloques=("pour_start",))
        monkeypatch.setattr(module_du_controleur, "time", FausseHorloge())
        monkeypatch.setattr(module_du_controleur, "DELAI_MAX_ATTENTE_A_L_ARRET_S", 0.3)
        vanne = FausseVanneQuiSeSouvient()
        lecteur = FauxLecteurAScenario([CARTE] * 6, vanne, client)
        controleur = TibeerController(lecteur, vanne, FauxDebitmetre(6.5), client)
        lecteur.controleur = controleur
        try:
            controleur.run()
            assert vanne.a_ete_ouverte is True
            assert vanne.est_ouverte is False
            import time as horloge_reelle

            debut = horloge_reelle.monotonic()
            controleur.cleanup()  # second appel : ne refait rien / second call: no-op
            assert horloge_reelle.monotonic() - debut < 0.1
        finally:
            client.feu_vert.set()


class FauxEnvoyeurQuiNote(EnvoyeurImmediat):
    """
    Envoyeur synchrone qui note, dans un journal partagé avec le client, chaque
    attente et chaque dépôt. `libre` règle la réponse de est_libre().
    / Synchronous sender recording waits and drops in a shared journal.
    """

    def __init__(self, client, journal, libre=True):
        super().__init__(client)
        self.journal = journal
        self.libre = libre

    def envoyer(self, event_type, uid, volume_ml, carte_a_retirer=False):
        self.journal.append(f"depot {event_type} {uid}")
        super().envoyer(event_type, uid, volume_ml, carte_a_retirer=carte_a_retirer)

    def est_libre(self):
        return self.libre

    def attendre_que_tout_soit_parti(self, delai_max_s=None):
        self.journal.append("attente")
        return True


class FauxClientQuiNoteAuthorize(FauxClientDuServeur):
    """Note chaque authorize dans le journal partagé. / Records authorize calls."""

    def __init__(self, reponse_a_authorize, journal):
        super().__init__(reponse_a_authorize)
        self.journal = journal

    def authorize(self, uid):
        self.journal.append(f"authorize {uid}")
        return super().authorize(uid)


class TestOrdreEtFileAvecLaBoucle:
    def test_changement_de_carte_pour_end_puis_attente_puis_authorize(self, monkeypatch):
        """
        Carte A remplacée par B sans retrait : pour_end(A) est déposé, la boucle
        attend que la file soit vide, PUIS demande authorize(B).
        / A replaced by B: pour_end(A) dropped, then wait, then authorize(B).
        """
        journal = []
        client = FauxClientQuiNoteAuthorize(reponse_autorisee(), journal)
        envoyeur = FauxEnvoyeurQuiNote(client, journal)
        lectures = ["CARTE01", "CARTE01", "CARTE01", "CARTE02", "CARTE02", "CARTE02"]
        jouer_un_scenario(monkeypatch, lectures, client, envoyeur)

        position_pour_end_a = journal.index("depot pour_end CARTE01")
        position_authorize_b = journal.index("authorize CARTE02")
        assert "attente" in journal[position_pour_end_a:position_authorize_b]

    def test_aucun_pour_update_depose_quand_l_envoyeur_est_occupe(self, monkeypatch):
        """
        Envoyeur occupé (réseau lent) : aucun pour_update n'est déposé, ils ne
        s'empilent pas. Envoyeur libre : ils sont déposés.
        / Busy sender: no pour_update dropped. Free sender: they are.
        """
        lectures = [CARTE] * 40

        journal_occupe = []
        client = FauxClientQuiNoteAuthorize(reponse_autorisee(), journal_occupe)
        jouer_un_scenario(
            monkeypatch, lectures, client, FauxEnvoyeurQuiNote(client, journal_occupe, libre=False)
        )
        assert not any("pour_update" in ligne for ligne in journal_occupe)

        journal_libre = []
        client = FauxClientQuiNoteAuthorize(reponse_autorisee(), journal_libre)
        jouer_un_scenario(
            monkeypatch, lectures, client, FauxEnvoyeurQuiNote(client, journal_libre, libre=True)
        )
        assert any("pour_update" in ligne for ligne in journal_libre)


class TestPlafondPendantUnEnvoiBloque:
    def test_le_plafond_ferme_la_vanne_pendant_qu_un_envoi_est_bloque(self, monkeypatch):
        """
        pour_start pend (réseau coupé) pendant que la bière coule. Le plafond est
        atteint : la boucle ferme la vanne sans attendre la fin de l'envoi.
        / pour_start hangs while pouring; the cap closes the valve anyway.
        """
        client = FauxClientBloquable(
            reponse_autorisee(allowed_ml=100.0), types_bloques=("pour_start",)
        )
        debimetre = FauxDebitmetre(facteur_de_calibration=6.5)
        vanne = FausseVanne(debitmetre=debimetre)
        etat_a_la_derniere_lecture = {}

        class LecteurQuiVerseEtLibere(FauxLecteurQuiVerse):
            def read_uid(self):
                if self.vanne.est_ouverte:
                    assert client.envoi_bloque_commence.wait(DELAI_DE_SECURITE_DES_TESTS_S)
                if self.lectures_restantes == 1:
                    etat_a_la_derniere_lecture["envoi_encore_bloque"] = client.envoi_bloque_en_cours
                    client.feu_vert.set()
                return super().read_uid()

        monkeypatch.setattr(module_du_controleur, "time", FausseHorloge())
        monkeypatch.setattr(module_du_controleur, "DELAI_MAX_ATTENTE_A_L_ARRET_S", 2.0)
        lecteur = LecteurQuiVerseEtLibere(
            "CARTE01", vanne, debimetre, impulsions_par_lecture=10, nombre_de_lectures=40
        )
        controleur = TibeerController(lecteur, vanne, debimetre, client)
        lecteur.controleur = controleur
        try:
            controleur.run()
        finally:
            client.feu_vert.set()

        assert etat_a_la_derniere_lecture == {"envoi_encore_bloque": True}
        assert vanne.volume_ml_a_la_premiere_fermeture is not None
        assert 100.0 <= vanne.volume_ml_a_la_premiere_fermeture < 130.0



# ──────────────────────────────────────────────────────────────────────
# Minuteur d'inactivité : 5 minutes sans débit ferment la vanne
# / Inactivity timer: 5 minutes without flow close the valve
# ──────────────────────────────────────────────────────────────────────


class FauxLecteurQuiVerseUneFois(FauxLecteurAScenario):
    """
    Rejoue le scénario de lectures, et fait couler un peu de bière (10 impulsions)
    à une seule lecture, si la vanne est ouverte.
    / Replays the reads, and pours a little beer at one given read.
    """

    def __init__(self, lectures, vanne, client, numero_de_la_lecture_qui_verse):
        super().__init__(lectures, vanne, client)
        self.numero_de_la_lecture_qui_verse = numero_de_la_lecture_qui_verse

    def read_uid(self):
        numero_de_cette_lecture = len(self.etat_a_chaque_lecture)
        if (
            numero_de_cette_lecture == self.numero_de_la_lecture_qui_verse
            and self.vanne.est_ouverte
        ):
            self.controleur.flow_meter.total_pulses += 10
        return super().read_uid()


class TestMinuteurSansDebit:
    """
    La vanne ouverte chauffe : 5 minutes sans débit la ferment, et l'écran
    demande de retirer la carte. Un tour de boucle dure 0,1 s sur la fausse
    horloge : 3 000 lectures font 5 minutes.
    / An open valve heats up: 5 minutes without flow close it. One loop turn is
    0.1 s on the fake clock: 3,000 reads make 5 minutes.
    """

    def test_5_minutes_sans_debit_ferment_la_vanne_et_demandent_de_retirer_la_carte(
        self, monkeypatch
    ):
        """
        Carte gérant posée (pas de plafond), rien ne coule : la vanne se ferme
        vers 300 s, pour_end part avec carte_a_retirer, et la carte restée posée
        ne rouvre pas la vanne (un seul authorize).
        / Nothing flows: the valve closes around 300 s, pour_end carries
        carte_a_retirer, the card left on does not reopen the valve.
        """
        client = FauxClientQuiCompteLesAuthorize(reponse_autorisee(allowed_ml=0.0))
        lectures = [CARTE] * 3200
        lecteur, _vanne, client = jouer_un_scenario(monkeypatch, lectures, client=client)

        etats = lecteur.etat_a_chaque_lecture
        assert etats[2900]["vanne_ouverte"] is True
        assert etats[-1]["vanne_ouverte"] is False
        assert client.evenements_avec_carte_a_retirer == ["pour_end"]
        assert client.nombre_d_authorize == 1

    def test_un_debit_a_250_secondes_repousse_la_fermeture(self, monkeypatch):
        """
        Un peu de bière coule vers 250 s : le minuteur repart, la vanne est
        encore ouverte à 320 s, et rien n'est envoyé avec carte_a_retirer.
        / A little flow around 250 s restarts the timer: still open at 320 s.
        """
        horloge = FausseHorloge()
        monkeypatch.setattr(module_du_controleur, "time", horloge)
        client = FauxClientQuiCompteLesAuthorize(reponse_autorisee(allowed_ml=0.0))
        vanne = FausseVanneQuiSeSouvient()
        lecteur = FauxLecteurQuiVerseUneFois(
            [CARTE] * 3200, vanne, client, numero_de_la_lecture_qui_verse=2500
        )
        controleur = TibeerController(
            lecteur, vanne, FauxDebitmetre(6.5), client, EnvoyeurImmediat(client)
        )
        lecteur.controleur = controleur
        controleur.run()

        assert lecteur.etat_a_chaque_lecture[-1]["vanne_ouverte"] is True
        assert client.evenements_avec_carte_a_retirer == []
