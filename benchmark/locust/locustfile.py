"""
Scenarios mesures du banc de charge (Locust).
/ Measured load bench scenarios (Locust).

LOCALISATION : benchmark/locust/locustfile.py (lance par benchmark/scripts/mesurer.sh)

Scenarios de cette version (TECH_DOC/SESSIONS/CHARGE/SPEC.md §7.3) :
- S1 caisse : un utilisateur Locust = un terminal LaBoutik. Bridge, carte primaire, puis
  une vente toutes les N secondes : 80 % NFC sur une carte FED, 20 % NFC sur une carte
  locale, 10 % des ventes en especes.
- S1 recharges en caisse (BANC_RECHARGES_PAR_MINUTE > 0) : un utilisateur = un terminal
  « Recharge ». Il recharge une carte locale au hasard, payee une fois sur deux en carte
  bancaire, une fois sur deux en especes. Ses requetes sont nommees « recharge ... ».
- S5 tireuses : un utilisateur = une tireuse, qui imite le Pi (controlvanne/Pi/) :
  authorize, pour_start, un pour_update par seconde, pour_end puis card_removed (le Pi
  voit le retrait de la carte en ~0,6 s : le client suivant ne peut pas arriver avant).
  Avec BANC_ECRANS_TIREUSES=1 (par defaut), chaque tireuse ouvre aussi le WebSocket de
  son ecran (ecran_tireuse.py) : ligne « tireuse ecran (pour_update) », le temps entre
  l'envoi d'un pour_update et l'arrivee du message a l'ecran (type ECRAN).
- S6 billetterie anonyme : un utilisateur = un visiteur qui lit des pages publiques.
- S9 admin (BANC_ADMINS > 0) : un utilisateur = un gestionnaire d'un festival, connecte
  par code comme une personne (admin-<schema>@<domaine du banc>). Il lit le tableau de
  bord, le rapport temps reel et la liste des ventes : des pages qui lisent beaucoup de
  lignes en base, sans passer par l'ancien Fedow.
Pas encore dans cette version : S2 (WebSockets des caisses ; ceux des ecrans de tireuse
sont mesures dans S5), S3 bornes, S4 scans, S7 achat de billet,
S8 recharge en ligne pendant la mesure (elle sert deja au temps 2, construire_argent.py).
/ S1 registers, S5 taps, S6 anonymous visitors. S2-S4, S7, S8 not yet measured.

RYTHMES (variables d'environnement, posees par mesurer.sh) :
- BANC_VENTES_PAR_MINUTE : ventes par minute et par terminal (palier C2 = 2) ;
- BANC_RECHARGES_PAR_MINUTE : recharges par minute et par terminal de recharge (0 = les
  terminaux de recharge ne font rien pendant la mesure) ;
- BANC_TIREUSES : 1 pour faire servir les tireuses, 0 sinon ;
- BANC_ECRANS_TIREUSES : 1 pour ouvrir l'ecran (WebSocket) de chaque tireuse, 0 sinon ;
- BANC_VISITEURS_WEB : nombre de visiteurs anonymes ; BANC_PAGES_PAR_MINUTE : pages par
  minute et par visiteur ;
- BANC_ADMINS : nombre de gestionnaires connectes a l'admin (0 par defaut : S9 coupe) ;
  BANC_PAGES_ADMIN_PAR_MINUTE : pages par minute et par gestionnaire.
Rythme FIXE par appareil (constant_pacing) : le debit atteint est compare au debit vise
dans le resultat (SPEC §7.2). Les terminaux de vente ont un alea de +/-20 % sur chaque
intervalle (rythme_fixe_avec_alea, depuis le 2026-12-01) : sans lui, ils se calent en
vagues.
/ Fixed pacing per device; achieved vs target throughput is compared in the result.

Chaque geste complet (vente, tirage) est aussi compte comme une « requete » Locust :
- type VENTE ou TIRAGE, nom « vente complete » / « tirage complet » : son temps total ;
- type ISSUE, nom « vente : <issue> » / « tirage : <issue> » : le nombre de chaque issue
  (succes, fonds insuffisants, complement, erreur...), avec un temps nul.
Le compte rendu lit ces lignes (benchmark/scripts/mesurer.py).
/ Each full gesture is reported twice: its total time, and its outcome (ISSUE, zero time).
"""

import itertools
import os
import random
import sys
import time

import gevent
from locust import HttpUser, constant, constant_pacing, events, task

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import commun  # noqa: E402
from ecran_tireuse import EcranDeTireuse  # noqa: E402

BANC = commun.lire_banc_json()
FESTIVALS = BANC["festivals"]

VENTES_PAR_MINUTE = float(os.environ.get("BANC_VENTES_PAR_MINUTE", "2"))
RECHARGES_PAR_MINUTE = float(os.environ.get("BANC_RECHARGES_PAR_MINUTE", "0"))
TIREUSES_ACTIVES = os.environ.get("BANC_TIREUSES", "1") == "1"
ECRANS_DES_TIREUSES = os.environ.get("BANC_ECRANS_TIREUSES", "1") == "1"
NOMBRE_DE_VISITEURS_WEB = int(os.environ.get("BANC_VISITEURS_WEB", "10"))
PAGES_PAR_MINUTE = float(os.environ.get("BANC_PAGES_PAR_MINUTE", "6"))
NOMBRE_D_ADMINS = int(os.environ.get("BANC_ADMINS", "0"))
PAGES_ADMIN_PAR_MINUTE = float(os.environ.get("BANC_PAGES_ADMIN_PAR_MINUTE", "2"))
PART_DES_VENTES_EN_ESPECES = 0.10
PART_DES_CARTES_FED = 0.80

# Les terminaux de vente (pas ceux de recharge) de tous les festivals, et les tireuses.
# Le generateur tourne en un seul processus : un compteur suffit pour donner a chaque
# utilisateur Locust son propre appareil.
# / Sale terminals and taps of all festivals; one process, so a counter is enough.
TERMINAUX_DE_VENTE = []
for festival in FESTIVALS:
    for terminal in festival["terminaux"]:
        if (
            terminal["role"] == "vente"
            and festival["points_de_vente"][terminal["point_de_vente"]]["articles"]
        ):
            TERMINAUX_DE_VENTE.append((festival, terminal))
# Les terminaux de recharge des festivals qui ont des cartes locales a recharger.
# / Refill terminals of festivals that have local cards to refill.
TERMINAUX_DE_RECHARGE = []
for festival in FESTIVALS:
    for terminal in festival["terminaux"]:
        if (
            terminal["role"] == "recharge"
            and festival["cartes_locales"]
            and festival["points_de_vente"][terminal["point_de_vente"]]["recharges"]
        ):
            TERMINAUX_DE_RECHARGE.append((festival, terminal))
TIREUSES = []
for festival in FESTIVALS:
    for tireuse in festival["tireuses"]:
        TIREUSES.append((festival, tireuse))

compteur_des_terminaux = itertools.count()
compteur_des_terminaux_de_recharge = itertools.count()
compteur_des_tireuses = itertools.count()
compteur_des_visiteurs = itertools.count()
compteur_des_admins = itertools.count()

# Aléa du rythme des terminaux de vente : chaque intervalle entre deux ventes est tiré
# entre 80 % et 120 % de l'intervalle moyen.
# / Sale terminal pacing jitter: each interval drawn between 80% and 120% of the mean.
ALEA_DU_RYTHME_DES_TERMINAUX = 0.20


def rythme_fixe_avec_alea(intervalle_moyen_s, alea):
    """
    Comme `constant_pacing` de Locust, mais chaque intervalle est tiré au hasard autour de
    la moyenne. Le débit moyen visé ne change pas.
    / Like Locust's constant_pacing, with each interval drawn around the mean.

    LOCALISATION : benchmark/locust/locustfile.py

    POURQUOI : avec un rythme strictement fixe, chaque terminal garde sa place dans le
    cycle d'une vente à l'autre. Si plusieurs terminaux se retrouvent alignés (au
    démarrage, ou après un ralentissement qui les a tous retenus en même temps), ils le
    restent toute la mesure : la pile reçoit des rafales, puis attend sans rien faire.
    Les temps de réponse dépendent alors de ces vagues, pas du code mesuré. L'aléa
    disperse les terminaux d'une vente à l'autre.
    / With strict pacing, aligned terminals stay aligned for the whole run (bursts, then
    idle). The jitter spreads them again at every sale.

    Comme `constant_pacing`, le retard n'est pas rattrapé : une vente plus longue que
    l'intervalle tiré enchaîne sans attendre, et le débit atteint baisse (SPEC §7.2).
    / As with constant_pacing, lateness is not caught up: achieved throughput drops.

    :param intervalle_moyen_s: intervalle moyen entre le début de deux ventes, en secondes.
    :param alea: écart maximal relatif (0.20 = de 80 % à 120 % de la moyenne).
    :return: une fonction `wait_time` pour un HttpUser.
    """

    def temps_d_attente(utilisateur):
        maintenant = time.time()

        # Premier appel : la vente vient de finir, sans attente précédente à décompter.
        # / First call: no previous wait to subtract.
        if not hasattr(utilisateur, "_debut_de_l_attente_precedente"):
            utilisateur._debut_de_l_attente_precedente = maintenant
            utilisateur._duree_de_l_attente_precedente = 0.0

        # Durée de la vente qui vient de finir = temps écoulé depuis le début de l'attente
        # précédente, moins cette attente.
        # / Duration of the sale that just ended.
        duree_de_la_vente_s = (
            maintenant
            - utilisateur._debut_de_l_attente_precedente
            - utilisateur._duree_de_l_attente_precedente
        )
        intervalle_tire_s = intervalle_moyen_s * random.uniform(1 - alea, 1 + alea)
        attente_s = max(0.0, intervalle_tire_s - duree_de_la_vente_s)

        utilisateur._debut_de_l_attente_precedente = maintenant
        utilisateur._duree_de_l_attente_precedente = attente_s
        return attente_s

    return temps_d_attente


def signaler_une_issue(environnement, type_de_mesure, nom, duree_en_ms, erreur=None):
    """
    Ajoute une ligne aux statistiques Locust (type VENTE ou TIRAGE) : le compte rendu y
    lit le geste complet et son issue.
    / Adds a line to Locust stats for a full gesture and its outcome.
    """
    environnement.events.request.fire(
        request_type=type_de_mesure,
        name=nom,
        response_time=duree_en_ms,
        response_length=0,
        exception=erreur,
        context={},
    )


def choisir_une_carte_cliente(festival):
    cartes_fed = festival["cartes_fed"]
    cartes_locales = festival["cartes_locales"]
    if cartes_locales and (random.random() > PART_DES_CARTES_FED or not cartes_fed):
        return random.choice(cartes_locales), "locale"
    return random.choice(cartes_fed)["tag"], "fed"


class TerminalDeCaisse(HttpUser):
    """S1 — un terminal LaBoutik qui vend a rythme fixe. / A register selling at a fixed pace."""

    fixed_count = len(TERMINAUX_DE_VENTE)
    wait_time = (
        rythme_fixe_avec_alea(60.0 / VENTES_PAR_MINUTE, ALEA_DU_RYTHME_DES_TERMINAUX)
        if VENTES_PAR_MINUTE > 0
        else constant(3600)
    )
    host = f"https://{commun.DOMAINE_DU_BANC}"

    def on_start(self):
        numero = next(compteur_des_terminaux)
        self.festival, terminal = TERMINAUX_DE_VENTE[numero % len(TERMINAUX_DE_VENTE)]
        # Une IP par terminal pour la mise en place : le plafond du bridge (10 par minute
        # et par IP) se mesure a part (campagne K9, SPEC §5.7).
        # / One IP per terminal for setup; the bridge cap is measured separately (K9).
        commun.preparer_une_session(self.client, commun.ip_d_un_appareil(numero))
        self.articles = self.festival["points_de_vente"][terminal["point_de_vente"]][
            "articles"
        ]
        self.caisse = commun.CaisseConnectee(
            self.client, f"https://{self.festival['domaine']}", terminal
        )
        # Les terminaux demarrent decales, comme de vrais vendeurs.
        # / Registers start staggered, like real sellers.
        gevent.sleep(random.uniform(0, 60.0 / max(VENTES_PAR_MINUTE, 0.1)))
        self.caisse.ouvrir()

    @task
    def vendre(self):
        articles_du_panier = [random.choice(self.articles)]
        debut = time.time()
        if random.random() < PART_DES_VENTES_EN_ESPECES:
            moyen_de_paiement = "espece"
            type_de_carte = "especes"
            resultat = self.caisse.vendre(articles_du_panier, "espece")
        else:
            moyen_de_paiement = "nfc"
            tag_de_la_carte, type_de_carte = choisir_une_carte_cliente(self.festival)
            resultat = self.caisse.vendre(articles_du_panier, "nfc", tag_de_la_carte)
        duree_en_ms = (time.time() - debut) * 1000
        erreur = RuntimeError(resultat) if resultat == "erreur" else None
        signaler_une_issue(
            self.environment, "VENTE", "vente complete", duree_en_ms, erreur
        )
        signaler_une_issue(
            self.environment,
            "ISSUE",
            f"vente {moyen_de_paiement} {type_de_carte} : {resultat}",
            0,
        )


class TerminalDeRecharge(HttpUser):
    """
    S1 — un terminal « Recharge » qui recharge des cartes locales a rythme fixe : un a
    trois articles de recharge, payes une fois sur deux en carte bancaire, une fois sur
    deux en especes.
    / A refill register topping up local cards at a fixed pace, card or cash.
    """

    fixed_count = len(TERMINAUX_DE_RECHARGE) if RECHARGES_PAR_MINUTE > 0 else 0
    wait_time = (
        rythme_fixe_avec_alea(60.0 / RECHARGES_PAR_MINUTE, ALEA_DU_RYTHME_DES_TERMINAUX)
        if RECHARGES_PAR_MINUTE > 0
        else constant(3600)
    )
    host = f"https://{commun.DOMAINE_DU_BANC}"

    def on_start(self):
        numero = next(compteur_des_terminaux_de_recharge)
        self.festival, terminal = TERMINAUX_DE_RECHARGE[
            numero % len(TERMINAUX_DE_RECHARGE)
        ]
        # Des IP apres celles des terminaux de vente (un appareil = une IP).
        # / IPs after the sale terminals' (one device = one IP).
        commun.preparer_une_session(
            self.client, commun.ip_d_un_appareil(len(TERMINAUX_DE_VENTE) + numero)
        )
        self.articles_de_recharge = self.festival["points_de_vente"][
            terminal["point_de_vente"]
        ]["recharges"]
        self.caisse = commun.CaisseConnectee(
            self.client, f"https://{self.festival['domaine']}", terminal
        )
        gevent.sleep(random.uniform(0, 60.0 / max(RECHARGES_PAR_MINUTE, 0.1)))
        self.caisse.ouvrir()

    @task
    def recharger(self):
        nombre_d_articles = random.randint(1, 3)
        panier = []
        for _numero in range(nombre_d_articles):
            panier.append(random.choice(self.articles_de_recharge))
        moyen_de_paiement = random.choice(["carte_bancaire", "espece"])
        tag_de_la_carte = random.choice(self.festival["cartes_locales"])
        debut = time.time()
        resultat = self.caisse.vendre(
            panier, moyen_de_paiement, tag_de_la_carte, prefixe_des_noms="recharge"
        )
        duree_en_ms = (time.time() - debut) * 1000
        erreur = RuntimeError(resultat) if resultat == "erreur" else None
        signaler_une_issue(
            self.environment, "RECHARGE", "recharge complete", duree_en_ms, erreur
        )
        signaler_une_issue(
            self.environment, "ISSUE", f"recharge {moyen_de_paiement} : {resultat}", 0
        )


class TireuseConnectee(HttpUser):
    """
    S5 — une tireuse qui sert presque sans arret, comme le Pi (SPEC §4.2, §7.3).
    / A tap pouring almost non-stop, like the Pi.
    """

    fixed_count = len(TIREUSES) if TIREUSES_ACTIVES else 0
    wait_time = constant(0)
    host = f"https://{commun.DOMAINE_DU_BANC}"

    # Delais du client, ceux du Pi (controlvanne/Pi/network/backend_client.py).
    # / Client timeouts, the Pi's.
    DELAI_POUR_UPDATE_S = 1.0
    DELAI_EVENEMENT_S = 3.0
    DELAI_AUTHORIZE_S = 4.0
    DELAI_PING_S = 5.0

    def on_start(self):
        numero = next(compteur_des_tireuses)
        self.festival, self.tireuse = TIREUSES[numero % len(TIREUSES)]
        self.adresse = f"https://{self.festival['domaine']}/controlvanne/api/tireuse"
        # Toutes les tireuses d'un festival sortent par la meme IP (la box du festival).
        # / All taps of a festival share one IP.
        commun.preparer_une_session(
            self.client, commun.ip_d_un_appareil(60000 + self.festival_numero())
        )
        self.client.headers["Authorization"] = f"Api-Key {self.tireuse['cle_api']}"
        self.carte_precedente = None
        self.ecran = None
        if ECRANS_DES_TIREUSES:
            self.ouvrir_l_ecran()
        self.client.post(
            f"{self.adresse}/ping/",
            json={"tireuse_uuid": self.tireuse["uuid"]},
            timeout=self.DELAI_PING_S,
            name="tireuse ping",
        )

    def festival_numero(self):
        return int(self.festival["schema"].split("-")[-1])

    def ouvrir_l_ecran(self):
        """
        Ouvre le WebSocket de l'ecran de cette tireuse, comme le Chromium du Pi.
        Un echec est compte (« ecran : ouverture impossible ») et le tirage continue.
        / Opens this tap's screen WebSocket; a failure is counted, pouring goes on.
        """
        def signaler(type_de_mesure, nom, duree_en_ms, erreur):
            signaler_une_issue(self.environment, type_de_mesure, nom, duree_en_ms, erreur)

        ecran = EcranDeTireuse(
            self.festival["domaine"],
            self.tireuse["uuid"],
            self.tireuse["cle_api"],
            commun.ip_d_un_appareil(60000 + self.festival_numero()),
            commun.AUTORITE_DU_BANC,
            signaler,
        )
        try:
            ecran.ouvrir()
            self.ecran = ecran
        except Exception as erreur:
            signaler_une_issue(
                self.environment, "ISSUE", f"ecran : ouverture impossible ({type(erreur).__name__})", 0
            )
            self.ecran = None

    def envoyer_un_evenement(self, type_d_evenement, tag, volume_ml, delai_s):
        return self.client.post(
            f"{self.adresse}/event/",
            json={
                "tireuse_uuid": self.tireuse["uuid"],
                "uid": tag,
                "event_type": type_d_evenement,
                "volume_ml": str(round(volume_ml, 2)),
            },
            timeout=delai_s,
            name=f"tireuse {type_d_evenement}",
        )

    @task
    def servir_un_client(self):
        tag_de_la_carte = random.choice(self.festival["cartes_fed"])["tag"]
        debut = time.time()
        reponse = self.client.post(
            f"{self.adresse}/authorize/",
            json={"tireuse_uuid": self.tireuse["uuid"], "uid": tag_de_la_carte},
            timeout=self.DELAI_AUTHORIZE_S,
            name="tireuse authorize",
        )
        autorise = False
        if reponse.status_code == 200:
            try:
                autorise = bool(reponse.json().get("authorized"))
            except ValueError:
                autorise = False
        if not autorise:
            signaler_une_issue(self.environment, "ISSUE", "tirage : refuse", 0)
            gevent.sleep(2)
            return

        # Tirage d'un demi a une pinte : 5 a 8 s, un pour_update par seconde.
        # / Pouring 5 to 8 s, one pour_update per second.
        volume_vise_ml = random.choice([250, 330, 500])
        duree_du_tirage_s = random.randint(5, 8)
        # Ecran ferme (coupure) : on le rouvre avant ce tirage / Reopen a closed screen
        if ECRANS_DES_TIREUSES and (self.ecran is None or not self.ecran.est_ouvert):
            self.ouvrir_l_ecran()
        self.envoyer_un_evenement(
            "pour_start", tag_de_la_carte, 0, self.DELAI_EVENEMENT_S
        )
        for seconde in range(1, duree_du_tirage_s + 1):
            gevent.sleep(1)
            volume_ml = volume_vise_ml * seconde / duree_du_tirage_s
            if self.ecran is not None:
                self.ecran.noter_un_envoi(volume_ml, time.time())
            self.envoyer_un_evenement(
                "pour_update", tag_de_la_carte, volume_ml, self.DELAI_POUR_UPDATE_S
            )
        if self.ecran is not None:
            self.ecran.compter_les_messages_perdus()
        reponse = self.envoyer_un_evenement(
            "pour_end", tag_de_la_carte, volume_vise_ml, self.DELAI_EVENEMENT_S
        )
        issue = (
            "servi"
            if reponse.status_code == 200
            else f"fin refusee {reponse.status_code}"
        )
        erreur = None if reponse.status_code == 200 else RuntimeError(issue)
        signaler_une_issue(
            self.environment,
            "TIRAGE",
            "tirage complet",
            (time.time() - debut) * 1000,
            erreur,
        )
        signaler_une_issue(self.environment, "ISSUE", f"tirage : {issue}", 0)

        # Le Pi voit le retrait de la carte en ~0,6 s (CHANTIER-07) : card_removed part
        # toujours, juste apres pour_end. Puis le client suivant pose sa carte (file au
        # bar : 1 a 2,5 s, parfois une vraie pause).
        # / The Pi sees removal in ~0.6 s: card_removed always follows pour_end.
        self.envoyer_un_evenement(
            "card_removed", tag_de_la_carte, 0, self.DELAI_EVENEMENT_S
        )
        if random.random() < 0.3:
            gevent.sleep(random.uniform(3.5, 6))
        else:
            gevent.sleep(random.uniform(1, 2.5))


class VisiteurAnonyme(HttpUser):
    """S6 — un visiteur qui lit des pages publiques. / A visitor reading public pages."""

    fixed_count = NOMBRE_DE_VISITEURS_WEB
    wait_time = (
        constant_pacing(60.0 / PAGES_PAR_MINUTE)
        if PAGES_PAR_MINUTE > 0
        else constant(3600)
    )
    host = f"https://{commun.DOMAINE_DU_BANC}"

    def on_start(self):
        numero = next(compteur_des_visiteurs)
        commun.preparer_une_session(
            self.client, commun.ip_d_un_appareil(30000 + numero)
        )
        self.festival = FESTIVALS[numero % len(FESTIVALS)]
        gevent.sleep(random.uniform(0, 60.0 / max(PAGES_PAR_MINUTE, 0.1)))

    @task(6)
    def accueil(self):
        self.client.get(f"https://{self.festival['domaine']}/", name="web accueil")

    @task(2)
    def agenda(self):
        self.client.get(f"https://{self.festival['domaine']}/event/", name="web agenda")

    @task(1)
    def robots(self):
        self.client.get(
            f"https://{self.festival['domaine']}/robots.txt", name="web robots.txt"
        )

    @task(1)
    def sitemap(self):
        self.client.get(
            f"https://{self.festival['domaine']}/sitemap.xml", name="web sitemap.xml"
        )


class GestionnaireDansL_admin(HttpUser):
    """
    S9 — un gestionnaire de festival qui suit sa soiree dans l'admin.
    / A festival manager following the evening in the admin.

    Connexion par code une fois, au demarrage (commun.se_connecter_par_code, code lu dans
    mailpit). Le compte est cree par preparer_banc_de_charge :
    admin-<schema>@<domaine du banc>, admin du lieu (client_admin).
    Ensuite, au rythme BANC_PAGES_ADMIN_PAR_MINUTE, il lit :
    - le tableau de bord (chiffre d'affaires des trois journees, prochains evenements) ;
    - le rapport temps reel (rapport X du service en cours) ;
    - la liste des ventes.
    Ces pages lisent beaucoup de lignes en base : c'est ici que le pilote psycopg se voit
    (TECH_DOC/SESSIONS/POSTGRES/CHANTIER-03-psycopg-binaire.md).
    / Logs in by code once, then reads the dashboard, the live report and the sales list.
    """

    fixed_count = NOMBRE_D_ADMINS
    wait_time = (
        constant_pacing(60.0 / PAGES_ADMIN_PAR_MINUTE)
        if PAGES_ADMIN_PAR_MINUTE > 0
        else constant(3600)
    )
    host = f"https://{commun.DOMAINE_DU_BANC}"

    def on_start(self):
        numero = next(compteur_des_admins)
        commun.preparer_une_session(
            self.client, commun.ip_d_un_appareil(40000 + numero)
        )
        self.festival = FESTIVALS[numero % len(FESTIVALS)]
        self.adresse_du_lieu = f"https://{self.festival['domaine']}"
        email_du_gestionnaire = (
            f"admin-{self.festival['schema']}@{commun.DOMAINE_DU_BANC}"
        )
        commun.se_connecter_par_code(
            self.client, self.adresse_du_lieu, email_du_gestionnaire, "admin"
        )
        gevent.sleep(random.uniform(0, 60.0 / max(PAGES_ADMIN_PAR_MINUTE, 0.1)))

    @task(3)
    def tableau_de_bord(self):
        self.client.get(
            f"{self.adresse_du_lieu}/admin/", name="admin tableau de bord"
        )

    @task(2)
    def rapport_temps_reel(self):
        self.client.get(
            f"{self.adresse_du_lieu}/admin/comptabilite/cloturecaisse/rapport-temps-reel/",
            name="admin rapport temps reel",
        )

    @task(2)
    def liste_des_ventes(self):
        self.client.get(
            f"{self.adresse_du_lieu}/admin/BaseBillet/vente/",
            name="admin liste des ventes",
        )


@events.init.add_listener
def afficher_le_plan(environment, **_arguments):
    print(
        f"Banc : {len(TERMINAUX_DE_VENTE)} terminaux a {VENTES_PAR_MINUTE} ventes/min, "
        f"{TireuseConnectee.fixed_count} tireuses, {NOMBRE_DE_VISITEURS_WEB} visiteurs a {PAGES_PAR_MINUTE} pages/min, "
        f"{NOMBRE_D_ADMINS} gestionnaires a {PAGES_ADMIN_PAR_MINUTE} pages/min",
        flush=True,
    )
