"""
Assemblage des trames du lecteur 125 kHz des anciennes cartes.
/ Frame assembly for the old cards' 125 kHz reader.

LOCALISATION : controlvanne/Pi/reprise_solde/trames.py

Le lecteur (carte « uRFID-USB », adaptateur FTDI → /dev/ttyUSB0, 9600 bauds) envoie,
tout seul, une trame par lecture : 10 caractères hexadécimaux puis un retour chariot,
ex. b"0119107C37\r". Une trame peut arriver coupée en deux lectures du port série
(observé : b"0119107C3" puis b"7\r").

Ce module n'importe AUCUNE bibliothèque matérielle : il se teste partout
(tests/pytest/test_reprise_de_solde_trame.py).
/ No hardware import: testable anywhere.
"""

CARACTERES_HEXADECIMAUX = "0123456789ABCDEF"
LONGUEUR_D_UN_IDENTIFIANT = 10
FIN_DE_TRAME = b"\r"


def est_un_identifiant_valide(texte):
    """
    Vrai si le texte est un identifiant d'ancienne carte : 10 caractères hexadécimaux.
    / True if the text is an old card id: 10 hex characters.
    """
    if len(texte) != LONGUEUR_D_UN_IDENTIFIANT:
        return False
    for caractere in texte:
        if caractere not in CARACTERES_HEXADECIMAUX:
            return False
    return True


class AssembleurDeTrames:
    """
    Reçoit les octets du port série au fil de l'eau et rend les identifiants
    complets. Le morceau d'une trame pas encore terminée est gardé pour la suite.
    / Receives serial bytes as they come, returns complete ids, keeps partial frames.
    """

    def __init__(self):
        self.octets_en_attente = b""

    def ajouter(self, octets_recus):
        """
        Ajoute des octets lus sur le port et rend la liste des identifiants complets.
        Une trame illisible (bruit, mauvaise vitesse) est ignorée.
        / Adds read bytes, returns the list of complete ids; garbage is ignored.

        :param octets_recus: bytes
        :return: liste de str (ex. ["0119107C37"])
        """
        self.octets_en_attente += octets_recus
        identifiants_complets = []

        while FIN_DE_TRAME in self.octets_en_attente:
            trame, _separateur, reste = self.octets_en_attente.partition(FIN_DE_TRAME)
            self.octets_en_attente = reste

            texte_de_la_trame = trame.decode("ascii", errors="replace").strip().upper()
            if est_un_identifiant_valide(texte_de_la_trame):
                identifiants_complets.append(texte_de_la_trame)

        # Un reste trop long sans fin de trame est du bruit : on le jette.
        # / A too long remainder without frame end is noise: dropped.
        if len(self.octets_en_attente) > 64:
            self.octets_en_attente = b""

        return identifiants_complets
