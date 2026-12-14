"""
Envoyeur des événements au serveur, dans un fil à part.
/ Sends events to the server, in a separate thread.

LOCALISATION : controlvanne/Pi/network/envoyeur_d_evenements.py

POURQUOI : la boucle de la tireuse (controllers/tibeer_controller.py) lit la
carte et pilote la vanne. Elle ne doit jamais attendre le réseau : un appel
bloqué (Wi-Fi qui décroche, DNS lent) laisserait la vanne ouverte après le
retrait de la carte. La boucle DÉPOSE donc ses événements ici et continue.
Ce fil les envoie au serveur, un par un, DANS L'ORDRE où ils ont été déposés.
/ The tap loop must never wait for the network: it drops its events here and
moves on. This thread sends them one by one, in order.

Spec : TECH_DOC/SESSIONS/CONTROLVANNE/CHANTIER-08-boucle-locale-et-fil-reseau.md

FLUX :
  boucle → envoyer() → liste d'attente → fil → client.send_event() → serveur

UN SEUL VERROU (une Condition) protège la liste d'attente et l'indicateur
« envoi en cours ». est_libre() et attendre_que_tout_soit_parti() regardent
les deux ensemble : un événement est « parti » quand il a quitté la liste ET
que son envoi est fini (réussi ou en erreur).
/ One lock protects both the waiting list and the "sending" flag.
"""

import threading

from utils.exceptions import BackendError
from utils.logger import logger


class EnvoyeurDEvenements:
    """
    Envoie les événements (pour_start, pour_update, pour_end, card_removed) au
    serveur, dans l'ordre, depuis un fil à part.
    / Sends events to the server, in order, from a separate thread.

    Rien n'est envoyé tant que demarrer() n'a pas été appelé.
    / Nothing is sent until demarrer() is called.
    """

    def __init__(self, client):
        self.client = client
        self.verrou = threading.Condition()
        self.evenements_en_attente = []
        self.envoi_en_cours = False

    def demarrer(self):
        """Lance le fil d'envoi. daemon : il ne bloque jamais l'arrêt du programme.
        / Starts the sending thread (daemon: never blocks program exit)."""
        fil = threading.Thread(
            target=self._boucle_d_envoi, name="envoyeur", daemon=True
        )
        fil.start()

    def envoyer(self, event_type, uid, volume_ml, carte_a_retirer=False):
        """
        Dépose un événement et rend la main tout de suite. Les valeurs sont
        copiées maintenant : l'événement part tel qu'il a été décidé.
        carte_a_retirer : vrai pour le pour_end du minuteur d'inactivité (vanne
        fermée carte encore posée) ; l'écran demande alors de retirer la carte.
        / Drops an event and returns at once. Values are captured now.
        """
        with self.verrou:
            self.evenements_en_attente.append((event_type, uid, volume_ml, carte_a_retirer))
            self.verrou.notify_all()

    def est_libre(self):
        """Vrai si rien n'attend et rien n'est en cours d'envoi.
        / True if nothing is waiting and nothing is being sent."""
        with self.verrou:
            return not self.evenements_en_attente and not self.envoi_en_cours

    def attendre_que_tout_soit_parti(self, delai_max_s=None):
        """
        Attend que tous les événements déposés soient partis (envoyés ou en
        erreur). Sans délai maximal, attend aussi longtemps qu'il faut.
        / Waits until every dropped event is gone (sent or failed).

        :return: True si tout est parti, False si le délai est dépassé
        """
        with self.verrou:
            return self.verrou.wait_for(
                lambda: not self.evenements_en_attente and not self.envoi_en_cours,
                timeout=delai_max_s,
            )

    def _boucle_d_envoi(self):
        """Fil d'envoi : prend le plus ancien événement, l'envoie, recommence.
        / Thread: takes the oldest event, sends it, starts again."""
        while True:
            with self.verrou:
                self.verrou.wait_for(lambda: self.evenements_en_attente)
                evenement = self.evenements_en_attente.pop(0)
                self.envoi_en_cours = True
            try:
                self._envoyer_maintenant(evenement)
            finally:
                # La vraie protection est le « except Exception » de
                # _envoyer_maintenant : aucune erreur n'en sort. Ce finally est une
                # bretelle : si l'indicateur restait vrai, est_libre() resterait faux
                # et la boucle attendrait sans fin avant le badge suivant.
                # / Real guard: _envoyer_maintenant lets no error out. This finally
                # is a backup: a stuck flag would block the next badge forever.
                with self.verrou:
                    self.envoi_en_cours = False
                    self.verrou.notify_all()

    def _envoyer_maintenant(self, evenement):
        """
        Envoie un événement et journalise le résultat. Aucune erreur ne sort :
        un événement perdu est couvert par le serveur (plancher du dernier
        volume reçu, clôture des sessions orphelines au badge suivant).
        / Sends one event and logs the result. No error escapes.
        """
        event_type, uid, volume_ml, carte_a_retirer = evenement
        try:
            # carte_a_retirer n'est passé que s'il est vrai (pour_end du minuteur) :
            # les autres appels gardent la forme courte de send_event.
            # / carte_a_retirer is passed only when true (timer pour_end).
            if carte_a_retirer:
                resultat = self.client.send_event(
                    event_type, uid, volume_ml, carte_a_retirer=True
                )
            else:
                resultat = self.client.send_event(event_type, uid, volume_ml)
            # Dans le try : une réponse inattendue (par ex. du JSON qui n'est pas
            # un objet) ne doit pas tuer le fil. / Inside the try: an odd answer
            # must not kill the thread.
            if event_type == "pour_end" and resultat:
                montant = resultat.get("montant_centimes", 0)
                transaction = resultat.get("transaction_id", "?")
                logger.info(f"Facture: {montant}cts, transaction #{transaction}")
        except BackendError as e:
            logger.warning(f"{event_type} echoue (on continue): {e}")
        except Exception:
            # Erreur imprévue (réponse 200 qui n'est pas du JSON, ou pas un objet) :
            # on la trace en entier et on passe à l'événement suivant. Sinon le fil
            # mourrait, et plus rien ne partirait vers l'écran ni la facture.
            # / Unexpected error: log it with its trace and go on.
            logger.exception(f"{event_type} : erreur imprevue (on continue)")
