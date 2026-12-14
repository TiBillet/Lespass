"""
Controleur principal de la tireuse connectee.
/ Main controller for the connected beer tap.

LOCALISATION : controlvanne/Pi/controllers/tibeer_controller.py

Machine a etats :
1. Attente badge → rfid.read_uid()
2. Nouvelle carte → client.authorize(uid) → ouvrir vanne si autorise
3. Service en cours → "pour_update" depose chaque seconde
4. Volume max atteint → fermer vanne, deposer "pour_end"
4 bis. 5 minutes sans debit → fermer vanne, deposer "pour_end" (carte a retirer)
5. Carte retiree → fermer vanne, deposer "pour_end" puis "card_removed"

DEUX FILS (TECH_DOC/SESSIONS/CONTROLVANNE/CHANTIER-08-boucle-locale-et-fil-reseau.md) :
- cette boucle lit la carte et pilote la vanne. Elle n'attend JAMAIS l'envoi d'un
  evenement : elle le DEPOSE dans l'envoyeur (network/envoyeur_d_evenements.py),
  qui l'envoie au serveur depuis son propre fil, dans l'ordre ;
- seule attente reseau restante : authorize, vanne fermee (on ne peut pas
  ouvrir sans la reponse).
/ Two threads: this loop reads the card and drives the valve, never waiting for
event sending (the sender thread does it, in order). Only authorize is awaited,
valve closed.
"""

import time

# Le lecteur NFC, la vanne, le débitmètre et le client du serveur ne sont PAS
# importés ici : main.py les crée et les passe au constructeur. Les importer
# chargerait pigpio et mfrc522, et le contrôleur ne pourrait plus être testé
# sans Raspberry Pi (voir tests/pytest/test_controlvanne_pi_controleur.py).
# / Hardware and client are NOT imported here: main.py builds them and passes
# them to the constructor. Importing them would load pigpio and mfrc522.
from network.envoyeur_d_evenements import EnvoyeurDEvenements
from utils.logger import logger
from utils.exceptions import BackendError

# Nombre de tours de boucle SANS lecture de la carte, a la suite, avant de la
# considerer comme retiree. Sans carte, un tour dure environ 0,22 s (deux demandes
# au lecteur ~116 ms + pause de 100 ms) : la vanne se coupe donc environ 0,6 s
# apres le retrait.
# On compte des TOURS et pas des secondes : pendant authorize (seul appel
# reseau que la boucle attend), le lecteur n'est pas interroge. Avec un delai en
# secondes, un authorize lent ferait croire au retrait. Un tour compte seulement
# quand le lecteur a vraiment ete interroge.
# La double lecture du RC522 (hardware/rfid_reader.py) lit une carte posee a
# chaque tour : 3 tours rates de suite veulent dire que la carte est partie.
# / Number of loop turns in a row WITHOUT reading the card before it counts as
# removed (~0.6 s). Turns, not seconds: during a server call the loop does not
# read the card, so a time-based delay would be fooled by a slow network call.
NOMBRE_DE_TOURS_SANS_CARTE_AVANT_RETRAIT = 3

# Frequence d'envoi des events pour_update (secondes)
# / Frequency of pour_update events (seconds)
UPDATE_INTERVAL_S = 1.0

# Pause avant un nouvel essai de authorize() apres une erreur reseau (secondes).
# 2,5 s => au plus ~21 essais/min, sous le plafond serveur de 30 authorize/min
# par cle (AuthorizeTireuseThrottle) : au-dela, le serveur repondrait 429 et
# la carte resterait bloquee.
# / Pause before retrying authorize() after a network error (seconds).
# 2.5 s => at most ~21 tries/min, below the server cap of 30 authorize/min.
AUTHORIZE_RETRY_DELAY_S = 2.5

# A l'arret, temps maximal laisse aux derniers evenements (pour_end,
# card_removed) pour partir. Au-dela, on quitte : le serveur clot la session
# orpheline au badge suivant, avec le dernier volume recu. A garder sous le
# delai d'arret de systemd (90 s par defaut).
# / On stop, max time for the last events to leave (keep under systemd's 90 s).
DELAI_MAX_ATTENTE_A_L_ARRET_S = 10.0

# Avant authorize, la boucle attend que les evenements deja deposes soient
# partis (sinon un pour_end en retard pourrait tomber sur la nouvelle session).
# Elle attend sans fin, mais ecrit une alerte dans le journal a chaque tranche
# de ce delai : une tireuse bloquee se voit dans la supervision.
# / Before authorize, wait for queued events; log a warning every N seconds.
DELAI_ENTRE_DEUX_ALERTES_D_ATTENTE_S = 5.0

# Vanne ouverte sans debit pendant ce temps (secondes) : on la ferme. Une vanne
# ouverte chauffe. Vaut pour tous les services (client, gerant, rincage,
# etalonnage). La carte restee posee ne rouvre pas la vanne : il faut la retirer.
# / Valve open with no flow for this long: close it (an open valve heats up).
DELAI_SANS_DEBIT_AVANT_FERMETURE_S = 300


class TibeerController:
    """
    Boucle principale : lecture RFID + controle vanne + communication serveur.
    / Main loop: RFID read + valve control + server communication.
    """

    def __init__(self, rfid, valve, flow_meter, client, envoyeur=None):
        self.rfid = rfid
        self.valve = valve
        self.flow_meter = flow_meter
        self.client = client
        # Envoie les evenements au serveur depuis un fil a part. Les tests en
        # passent un faux, synchrone. / Sends events from its own thread.
        self.envoyeur = envoyeur if envoyeur is not None else EnvoyeurDEvenements(client)
        # cleanup() est appele deux fois a l'arret (fin de run(), puis main.py) :
        # le nettoyage ne se fait qu'une fois. / cleanup() runs only once.
        self.nettoyage_fait = False

        # Etat du systeme / System state
        self.current_uid = None
        # Tours de boucle sans lecture de la carte courante, a la suite
        # / Loop turns in a row without reading the current card
        self.tours_sans_carte = 0
        self.session_id = None
        self.is_serving = False
        self.session_start_vol = 0.0
        self.allowed_ml = 0.0
        self.last_update_ts = 0
        self.running = True

        # Minuteur d'inactivite : heure du dernier debit vu, et volume servi a ce
        # moment-la. Poses a l'ouverture de la vanne (voir _fermer_si_inactif).
        # / Inactivity timer: time of the last flow seen, and the volume then.
        self.dernier_debit_ts = 0.0
        self.dernier_volume_vu_ml = 0.0

        # Vrai quand le dernier authorize a échoué sur une erreur réseau, ou quand
        # la carte n'a pas été relue juste avant l'ouverture de la vanne.
        # La carte reste la carte courante (current_uid) : son retrait envoie
        # donc bien card_removed. Tant que c'est vrai, la boucle relance authorize.
        # / True after a network error on authorize, or when the card was not re-read
        # before opening the valve: the loop retries authorize.
        self.authorize_a_refaire = False

    def run(self):
        """Boucle principale : un tour environ toutes les 0,16 s carte posée
        (lecture ~60 ms + pause de 100 ms), ~0,22 s sans carte. Aucun envoi
        d'événement ne la ralentit (envoyeur dans son propre fil).
        / Main loop: one turn about every 0.16-0.22 s; event sending never slows it."""
        logger.info("Controleur demarre. En attente de badge...")
        self.envoyeur.demarrer()

        try:
            while self.running:
                uid = self.rfid.read_uid()
                now = time.time()

                # Mise a jour du debitmetre a chaque iteration
                # / Update flow meter every iteration
                self.flow_meter.update()

                # Plafond contrôlé à CHAQUE tour, carte présente ou pendant les
                # tours sans lecture avant le retrait. Le débordement au-delà du plafond
                # n'est pas facturé : c'est une perte pour le lieu.
                # / Cap checked on EVERY turn, card present or during the missed-read turns.
                # Overflow beyond the cap is not billed: a loss for the venue.
                if self.is_serving:
                    self._fermer_si_plafond_atteint()

                # Minuteur d'inactivite, APRES le plafond : le plafond a pu fermer
                # la vanne dans ce meme tour (is_serving est alors faux).
                # / Inactivity timer, AFTER the cap (it may have closed the valve).
                if self.is_serving:
                    self._fermer_si_inactif(now)

                if uid:
                    # --- Carte presente ---
                    self.tours_sans_carte = 0

                    if uid != self.current_uid or self.authorize_a_refaire:
                        # Nouvelle carte, ou nouvel essai d'authorize (erreur réseau,
                        # ou carte pas relue avant l'ouverture).
                        # / New card, or authorize retry.
                        logger.info(f"Nouveau badge detecte: {uid}")
                        if self.is_serving:
                            self._end_session_actions()
                        self.current_uid = uid
                        self._handle_new_session(uid)
                    elif self.is_serving:
                        # Meme carte, service en cours
                        # / Same card, serving
                        self._handle_pouring_loop(now)
                else:
                    # --- Pas de carte ---
                    if self.current_uid is not None:
                        self.tours_sans_carte += 1
                        if self.tours_sans_carte >= NOMBRE_DE_TOURS_SANS_CARTE_AVANT_RETRAIT:
                            logger.info(f"Badge {self.current_uid} retire.")
                            self._handle_card_removal()

                time.sleep(0.1)

        except KeyboardInterrupt:
            logger.info("Arret manuel.")
        finally:
            self.cleanup()

    def _handle_new_session(self, uid):
        """Badge detecte → demande autorisation au serveur.
        / Badge detected → request authorization from server."""
        self.authorize_a_refaire = False

        # INDISPENSABLE : attendre que les evenements deja deposes soient partis
        # AVANT authorize. Sinon un pour_end ou un pour_update en retard de la
        # session precedente pourrait arriver apres ce authorize, tomber sur la
        # NOUVELLE session de la meme carte et la facturer avec l'ancien volume.
        # La vanne est fermee pendant cette attente. Pas de delai maximal : l'ordre
        # passe avant tout. Une alerte part dans le journal a chaque tranche.
        # / MUST wait for queued events BEFORE authorize (ordering = correct bill).
        while not self.envoyeur.attendre_que_tout_soit_parti(
            delai_max_s=DELAI_ENTRE_DEUX_ALERTES_D_ATTENTE_S
        ):
            logger.warning("Evenements encore en attente d'envoi : authorize retarde.")

        try:
            auth = self.client.authorize(uid)
        except BackendError as e:
            logger.error(f"Erreur backend authorize: {e} — nouvel essai a la prochaine lecture.")
            self.is_serving = False
            self.session_id = None
            # La carte reste la carte courante. Si elle est retirée, card_removed
            # part et l'écran revient à « En attente ». Si elle reste posée, la
            # boucle relance authorize à la lecture suivante. Le serveur clôt
            # lui-même la session orpheline au prochain authorize.
            # La pause garde les essais sous la limite du serveur
            # (voir AUTHORIZE_RETRY_DELAY_S).
            # / The card stays current: its removal sends card_removed; while it stays,
            # the loop retries authorize after a pause.
            self.authorize_a_refaire = True
            time.sleep(AUTHORIZE_RETRY_DELAY_S)
            return

        if auth.get("authorized") is True:
            # --- Autorise ---

            # Relire la carte AVANT d'ouvrir la vanne. authorize peut durer plusieurs
            # secondes (reseau) : la carte a pu partir pendant ce temps. Sans cette
            # relecture, la vanne s'ouvrirait pour une carte absente, et la biere
            # tiree serait facturee a cette carte.
            # Carte absente (ou autre carte) : on n'ouvre pas, et on redemande
            # authorize a la prochaine lecture de cette carte. Si elle est vraiment
            # partie, la boucle envoie card_removed : le serveur clot la session a
            # 0 ml, sans facture.
            # / Re-read the card BEFORE opening: it may have left during authorize.
            # If absent, do not open and re-authorize on its next read.
            if self.rfid.read_uid() != uid:
                logger.warning(f"Badge {uid} absent apres l'autorisation : vanne non ouverte.")
                self.is_serving = False
                self.session_id = None
                self.authorize_a_refaire = True
                return

            self.session_id = auth.get("session_id")
            self.allowed_ml = float(auth.get("allowed_ml", 0))

            # Appliquer le facteur de calibration envoyé par le serveur.
            # Une calibration faite dans l'admin compte ainsi dès ce badge.
            # À faire AVANT la photo du volume de départ (juste en dessous) :
            # volume_l() recalcule tout le compteur avec le facteur courant.
            # Changer le facteur après la photo fausserait le volume servi.
            # / Apply the calibration factor sent by the server, BEFORE the start
            # snapshot below: volume_l() recomputes the whole counter with it.
            facteur_de_calibration = auth.get("calibration_factor")
            if facteur_de_calibration:
                self.flow_meter.set_calibration_factor(facteur_de_calibration)

            # Reset debitmetre (snapshot du volume actuel)
            # / Reset flow meter (snapshot of current volume)
            self.session_start_vol = self.flow_meter.volume_l() * 1000.0

            # Ouvrir la vanne / Open valve
            self.valve.open()
            self.is_serving = True

            # Le minuteur d'inactivite part de l'ouverture
            # / The inactivity timer starts at opening
            self.dernier_debit_ts = time.time()
            self.dernier_volume_vu_ml = 0.0

            solde = auth.get("solde_centimes", 0)
            logger.info(
                f"Autorise. Session {self.session_id}. "
                f"Solde {solde}cts. Max {self.allowed_ml:.0f}ml. Vanne ouverte."
            )

            # Informer le serveur (pour l'ecran). Depose, pas attendu : la vanne
            # est ouverte, la boucle doit continuer a surveiller carte et plafond.
            # / Notify the server (screen). Dropped, not awaited.
            self.envoyeur.envoyer("pour_start", uid, 0)
            self.last_update_ts = time.time()

        else:
            # --- Refuse ---
            message = auth.get("message", "Non autorise")
            logger.warning(f"Badge {uid} refuse: {message}")
            self.is_serving = False
            self.session_id = None

    def _fermer_si_plafond_atteint(self):
        """Ferme la vanne et dépose pour_end si le volume autorisé est atteint.
        / Closes the valve and drops pour_end if the allowed volume is reached.

        Appelée à chaque tour de boucle pendant un service (voir run()).
        La vanne est fermée AVANT de déposer pour_end. Si pour_end se perd, le
        serveur clôt la session au retrait de la carte (card_removed) ou au badge
        suivant, avec le dernier volume reçu.
        / Called on every loop turn while serving. Valve closed BEFORE pour_end.
        """
        served_ml = (self.flow_meter.volume_l() * 1000.0) - self.session_start_vol
        plafond_atteint = self.allowed_ml > 0 and served_ml >= self.allowed_ml
        if not plafond_atteint:
            return

        logger.warning(f"Volume max atteint ({self.allowed_ml:.0f}ml). Fermeture vanne.")
        self.valve.close()
        self.is_serving = False
        self.envoyeur.envoyer("pour_end", self.current_uid, served_ml)

    def _fermer_si_inactif(self, now):
        """Ferme la vanne si rien n'a coule depuis 5 minutes.
        / Closes the valve if nothing has flowed for 5 minutes.

        Appelée à chaque tour de boucle pendant un service, après
        _fermer_si_plafond_atteint() (voir run()).
        Une vanne ouverte chauffe : on ne la laisse pas ouverte pour une carte
        oubliée sur le lecteur. pour_end part avec carte_a_retirer : l'écran
        affiche « Retirez la carte » jusqu'au card_removed. La carte restée posée
        ne rouvre pas la vanne (run() : même carte, is_serving faux → rien).
        / Called every serving turn after the cap check. pour_end carries
        carte_a_retirer; the card left on the reader does not reopen the valve.
        """
        served_ml = (self.flow_meter.volume_l() * 1000.0) - self.session_start_vol
        if served_ml > self.dernier_volume_vu_ml:
            self.dernier_volume_vu_ml = served_ml
            self.dernier_debit_ts = now
            return

        duree_sans_debit_s = now - self.dernier_debit_ts
        if duree_sans_debit_s < DELAI_SANS_DEBIT_AVANT_FERMETURE_S:
            return

        logger.warning(
            f"Aucun debit depuis {duree_sans_debit_s:.0f} s : fermeture de la vanne. "
            f"La carte doit etre retiree."
        )
        self.valve.close()
        self.is_serving = False
        self.envoyeur.envoyer(
            "pour_end", self.current_uid, served_ml, carte_a_retirer=True
        )

    def _handle_pouring_loop(self, now):
        """Pendant le service : dépose le volume pour le serveur, au plus une fois par
        seconde. Le plafond, lui, est contrôlé à chaque tour par _fermer_si_plafond_atteint().
        / During service: drops the volume for the server, at most once per second."""
        if (now - self.last_update_ts) < UPDATE_INTERVAL_S:
            return

        # Envoyeur occupé (réseau lent) : on saute ce tour, sans toucher à
        # last_update_ts. Le pour_update partira au premier tour où l'envoyeur est
        # libre, avec le volume du moment. Les mises à jour ne s'empilent jamais.
        # / Sender busy: skip this turn (last_update_ts untouched); never pile up.
        if not self.envoyeur.est_libre():
            return

        served_ml = (self.flow_meter.volume_l() * 1000.0) - self.session_start_vol
        self.envoyeur.envoyer("pour_update", self.current_uid, served_ml)
        self.last_update_ts = now

    def _handle_card_removal(self):
        """Carte retiree → fermer la vanne, envoyer les events de fin.
        / Card removed → close valve, send end events."""
        if self.is_serving:
            self._end_session_actions()

        # Envoyer card_removed dans tous les cas : avec ou sans session.
        # Sans session (carte refusee) : permet au kiosk de revenir a "En attente".
        # / Send card_removed in all cases: with or without session.
        # Without session (refused card): lets the kiosk go back to "Waiting".
        if self.current_uid is not None:
            self.envoyeur.envoyer("card_removed", self.current_uid, 0)

        self.current_uid = None
        self.session_id = None
        self.allowed_ml = 0.0
        self.authorize_a_refaire = False
        self.tours_sans_carte = 0

    def _end_session_actions(self):
        """Ferme la vanne et dépose le bilan final (pour_end).
        Le montant facturé est journalisé par l'envoyeur, à la réponse du serveur.
        / Closes the valve and drops the final report (pour_end)."""
        self.valve.close()
        logger.info("Vanne fermee (fin session).")

        if self.current_uid:
            served_ml = (self.flow_meter.volume_l() * 1000.0) - self.session_start_vol
            logger.info(f"Volume final: {served_ml:.1f} ml")
            self.envoyeur.envoyer("pour_end", self.current_uid, served_ml)

        self.is_serving = False

    def cleanup(self):
        """Arret propre : fermer la vanne D'ABORD, deposer la cloture de la session
        (pour_end, card_removed), puis laisser aux evenements au plus
        DELAI_MAX_ATTENTE_A_L_ARRET_S pour partir.
        Sans cloture, un arret (systemctl stop, reboot) pendant un service laisse
        la session « en cours » sur le serveur, et le kiosk fige sur la carte.
        Appele deux fois a l'arret (fin de run(), puis main.py) : une seule fois utile.
        / Clean shutdown: valve closed FIRST, session closing dropped, then at most
        DELAI_MAX_ATTENTE_A_L_ARRET_S for events to leave. Runs only once."""
        if self.nettoyage_fait:
            return
        self.nettoyage_fait = True
        logger.info("Nettoyage des ressources...")
        try:
            self.valve.close()
        except Exception:
            pass
        if self.current_uid is not None:
            try:
                logger.info(f"Session en cours (badge {self.current_uid}) : cloture avant arret.")
                self._handle_card_removal()
            except Exception as e:
                logger.error(f"Cloture de session a l'arret echouee: {e}")
        try:
            if not self.envoyeur.attendre_que_tout_soit_parti(
                delai_max_s=DELAI_MAX_ATTENTE_A_L_ARRET_S
            ):
                logger.warning("Arret : des evenements n'ont pas pu partir (reseau).")
        finally:
            # Meme si un second signal interrompt l'attente : liberer le materiel.
            # / Even if a second signal interrupts the wait: release the hardware.
            try:
                # ferme la vanne, puis pi.stop()
                self.valve.cleanup()
            except Exception:
                pass
            try:
                self.flow_meter.cleanup()  # cb.cancel(), puis pi.stop()
            except Exception:
                pass
