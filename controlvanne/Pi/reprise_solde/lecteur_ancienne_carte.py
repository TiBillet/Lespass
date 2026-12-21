"""
Le lecteur 125 kHz des anciennes cartes, branché en USB (FTDI → /dev/ttyUSB0).
/ The old cards' 125 kHz reader, USB (FTDI → /dev/ttyUSB0).

LOCALISATION : controlvanne/Pi/reprise_solde/lecteur_ancienne_carte.py

Le lecteur parle seul, à 9600 bauds : rien n'est jamais envoyé sur le port.
L'utilisateur du Pi doit être dans le groupe `dialout`.
/ The reader talks on its own at 9600 baud; nothing is ever written to the port.
"""

import time

import serial

from reprise_solde.trames import AssembleurDeTrames


class LecteurAncienneCarte:
    """
    Lit les identifiants des anciennes cartes posées sur le lecteur.
    / Reads the ids of old cards put on the reader.
    """

    def __init__(self, port="/dev/ttyUSB0", vitesse=9600):
        self.liaison_serie = serial.Serial(port, vitesse, timeout=0.1)
        self.assembleur = AssembleurDeTrames()

    def lire_un_uid(self, delai_max_en_secondes):
        """
        Attend une ancienne carte, au plus `delai_max_en_secondes`.
        / Waits for an old card, at most `delai_max_en_secondes`.

        :param delai_max_en_secondes: float
        :return: str (ex. "0119107C37") ou None si aucune carte n'a été lue
        """
        fin_de_l_attente = time.monotonic() + delai_max_en_secondes
        while time.monotonic() < fin_de_l_attente:
            octets_recus = self.liaison_serie.read(64)
            if not octets_recus:
                continue
            identifiants = self.assembleur.ajouter(octets_recus)
            if identifiants:
                return identifiants[-1]
        return None

    def vider(self):
        """
        Jette les trames déjà reçues (une carte restée posée en envoie toutes les
        ~1,4 s) : la lecture suivante ne voit que les cartes posées après.
        / Drops already received frames.
        """
        self.liaison_serie.reset_input_buffer()
        self.assembleur = AssembleurDeTrames()
