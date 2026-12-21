"""
La borne de reprise de solde : écran plein écran + deux lecteurs.
/ The balance takeover kiosk: full-screen display + two readers.

LOCALISATION : controlvanne/Pi/reprise_solde/borne.py

Lancement (depuis controlvanne/Pi/, avec le Python de la tireuse) :
    DISPLAY=:0 .venv/bin/python -m reprise_solde.borne

PARCOURS (piloté par un bénévole ou le barman) :
1. « Posez l'ANCIENNE carte » : le lecteur 125 kHz (USB) lit son identifiant.
2. La borne demande au serveur l'état de cette carte (consulter) :
   - à reprendre → affiche le solde et « Posez la carte TiBillet » (30 s max) ;
   - sinon → affiche la raison (inconnue, déjà reprise le …, solde nul…).
3. La carte TiBillet est lue par le RC522 : la borne demande la reprise (reprendre)
   et affiche le résultat (montant crédité, nouveau solde) ou le refus.
4. Retour à l'attente quand l'ancienne carte a été retirée (aucune trame depuis
   3 s) : une carte restée posée ne relance pas le parcours.

Pas de bouton « Valider » : le bénévole lit le montant, puis pose la carte TiBillet.

ARCHITECTURE : les lectures (série, SPI, réseau) bloquent. Elles tournent dans un
fil d'exécution à part ; l'écran tkinter lit une file de messages toutes les 100 ms
(`root.after`). Tkinter n'est jamais touché depuis le fil des lectures.
/ Blocking reads run in a worker thread; the tkinter screen polls a queue.

Spec : TECH_DOC/SESSIONS/REPRISE_SOLDE/SPEC.md §5.8
"""

import logging
import queue
import threading
import time
import tkinter
from datetime import datetime
from pathlib import Path

from reprise_solde.client_reprise import ClientReprise
from reprise_solde.lecteur_ancienne_carte import LecteurAncienneCarte

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("reprise_solde")

# Le fichier écrit par l'appairage, et le port du lecteur 125 kHz (adaptateur FTDI).
# / The file written by pairing, and the 125 kHz reader port.
FICHIER_DE_CONFIGURATION = Path(__file__).resolve().parent / ".env"
PORT_DU_LECTEUR_125_KHZ = "/dev/ttyUSB0"

# Les délais du parcours : temps pour poser la carte TiBillet, durée d'affichage d'un
# résultat, et silence du lecteur 125 kHz qui veut dire « ancienne carte retirée »
# (une carte posée renvoie sa trame toutes les ~1,4 s).
# / Flow delays: time to put the TiBillet card, result display time, and reader
# silence meaning "old card removed".
DELAI_POUR_POSER_LA_CARTE_TIBILLET_EN_SECONDES = 30
DUREE_D_AFFICHAGE_D_UN_RESULTAT_EN_SECONDES = 5
SILENCE_QUI_VEUT_DIRE_CARTE_RETIREE_EN_SECONDES = 3

# L'habillage de l'écran, d'après la DA V2 (TECH_DOC/DESIGN/design-V2/) : fond Sable
# avec les volutes brun-sable, et une carte centrée dont la couleur de marque dit
# l'étape (Loséyan attente, Violet en cours, Zanana « posez la carte TiBillet »,
# Chouchou succès, Letchi refus). Les images sont fabriquées une fois pour un écran
# 1920 × 1080 (images/) ; les polices Unbounded et Luciole sont dans polices/.
# / Screen styling from the V2 brand guide: Sable background with volutes, and a
# centred card whose brand colour tells the step.
DOSSIER_DES_IMAGES = Path(__file__).resolve().parent / "images"
COULEUR_DU_FOND = "#f4ede0"
CARTE_ATTENTE = "attente"
CARTE_EN_COURS = "en_cours"
CARTE_A_POSER = "a_poser"
CARTE_SUCCES = "succes"
CARTE_ERREUR = "erreur"

# La couleur du texte sur chaque carte : blanc, sauf sur Zanana (jaune), où l'encre
# reste lisible.
# / Text colour per card: white, except ink on the yellow card.
COULEUR_DU_TEXTE_PAR_CARTE = {
    CARTE_ATTENTE: "#ffffff",
    CARTE_EN_COURS: "#ffffff",
    CARTE_A_POSER: "#17141a",
    CARTE_SUCCES: "#ffffff",
    CARTE_ERREUR: "#ffffff",
}

# Les phrases affichées pour chaque refus ou erreur (clé = "statut" du serveur ou
# du client HTTP).
# / Displayed sentence for each refusal or error.
PHRASES_DES_REFUS = {
    "inconnue": "Ancienne carte inconnue.\nElle n'a pas de solde à reprendre.",
    "ancienne_carte_inconnue": "Ancienne carte inconnue.\nElle n'a pas de solde à reprendre.",
    "solde_nul": "Le solde de cette ancienne carte est nul.\nRien à reprendre.",
    "carte_tibillet_inconnue": "Carte TiBillet inconnue.\nEssayez une autre carte TiBillet.",
    "configuration_incomplete": "La reprise n'est pas configurée sur le serveur.\nPrévenez un responsable.",
    "serveur_injoignable": "Serveur injoignable.\nVérifiez le réseau et réessayez.",
    "trop_d_essais": "Trop d'essais.\nAttendez une minute.",
    "trop_de_cartes_inconnues": "Trop de cartes inconnues en une heure.\nLa borne est bloquée. Prévenez un responsable.",
    "borne_non_autorisee": "Borne non autorisée.\nElle doit être appairée à nouveau.",
    "pas_de_reprise": "Aucune reprise de solde n'est prévue pour ce lieu.",
    "erreur_serveur": "Erreur du serveur.\nPrévenez un responsable.",
}


def euros(montant_en_centimes):
    """
    Écrit un montant en euros, à la française : 2350 → « 23,50 € ».
    / Formats cents as French euros.
    """
    if montant_en_centimes is None:
        return "?"
    euros_entiers, centimes = divmod(int(montant_en_centimes), 100)
    return f"{euros_entiers},{centimes:02d} €"


def phrase_de_deja_reprise(reponse):
    """
    La phrase d'une ancienne carte déjà reprise, avec la date et la carte créditée.
    / The sentence for an already taken over card, with date and credited card.
    """
    phrase = "Cette ancienne carte a DÉJÀ été reprise"
    date_de_reprise = reponse.get("date_de_reprise")
    if date_de_reprise:
        # Le serveur envoie l'heure en UTC : on l'affiche à l'heure locale du Pi.
        # / The server sends UTC: shown in the Pi's local time.
        moment = datetime.fromisoformat(date_de_reprise).astimezone()
        phrase += f"\nle {moment:%d/%m/%Y à %H:%M}"
    numero_de_la_carte = reponse.get("numero_de_la_carte_creditee")
    if numero_de_la_carte:
        phrase += f"\nsur la carte TiBillet {numero_de_la_carte}"
    return phrase + "."


def lire_la_configuration():
    """
    Lit reprise_solde/.env (écrit par reprise_solde/appairage.py) : SERVER_URL,
    API_KEY, SSL_VERIFY. Lu à la main : le .env de la tireuse (controlvanne/Pi/.env)
    est chargé par d'autres modules et ne doit pas s'y mélanger.
    / Reads reprise_solde/.env by hand, separate from the tap's .env.
    """
    if not FICHIER_DE_CONFIGURATION.exists():
        raise SystemExit(
            "Borne non appairée : lancer d'abord\n"
            "  python3 -m reprise_solde.appairage <PIN> <URL_DU_SERVEUR>"
        )
    configuration = {}
    for ligne in FICHIER_DE_CONFIGURATION.read_text().splitlines():
        if "=" in ligne and not ligne.strip().startswith("#"):
            cle, _egal, valeur = ligne.partition("=")
            configuration[cle.strip()] = valeur.strip()
    return configuration


class Ecran:
    """
    La fenêtre plein écran : le fond Sable, une carte de couleur centrée, et sur la
    carte un titre (Unbounded) et un message (Luciole), centrés.
    / Full-screen window: Sable background, a centred colour card, centred title and
    message on it.

    Tout est posé sur un Canvas, au centre de l'écran : la mise en page reste centrée
    quelle que soit la taille de l'écran (les images sont centrées, pas étirées).
    / Everything sits on a Canvas, at the screen centre.
    """

    def __init__(self, racine):
        self.racine = racine
        racine.title("Reprise de solde")
        racine.configure(background=COULEUR_DU_FOND)
        racine.attributes("-fullscreen", True)
        racine.config(cursor="none")
        # Échap quitte (maintenance au clavier). / Escape quits.
        racine.bind("<Escape>", lambda _evenement: racine.destroy())

        largeur_de_l_ecran = racine.winfo_screenwidth()
        hauteur_de_l_ecran = racine.winfo_screenheight()
        centre_x = largeur_de_l_ecran // 2
        centre_y = hauteur_de_l_ecran // 2

        self.canvas = tkinter.Canvas(
            racine,
            width=largeur_de_l_ecran,
            height=hauteur_de_l_ecran,
            background=COULEUR_DU_FOND,
            highlightthickness=0,
        )
        self.canvas.pack(fill="both", expand=True)

        # Les images restent en mémoire sur l'objet : sans référence Python, tkinter
        # les efface de l'écran.
        # / Images are kept on the object: without a Python reference, tkinter drops them.
        self.image_du_fond = tkinter.PhotoImage(
            file=str(DOSSIER_DES_IMAGES / "fond.png")
        )
        self.images_des_cartes = {}
        for nom_de_la_carte in COULEUR_DU_TEXTE_PAR_CARTE:
            self.images_des_cartes[nom_de_la_carte] = tkinter.PhotoImage(
                file=str(DOSSIER_DES_IMAGES / f"carte_{nom_de_la_carte}.png")
            )

        self.canvas.create_image(centre_x, centre_y, image=self.image_du_fond)
        self.carte = self.canvas.create_image(
            centre_x, centre_y, image=self.images_des_cartes[CARTE_ATTENTE]
        )
        largeur_du_texte = self.images_des_cartes[CARTE_ATTENTE].width() - 160
        self.titre = self.canvas.create_text(
            centre_x,
            centre_y - 120,
            font=("Unbounded", 52, "bold"),
            width=largeur_du_texte,
            justify="center",
            anchor="center",
        )
        self.message = self.canvas.create_text(
            centre_x,
            centre_y + 110,
            font=("Luciole", 34),
            width=largeur_du_texte,
            justify="center",
            anchor="center",
        )

    def afficher(self, titre, message, nom_de_la_carte):
        """
        Change la carte (sa couleur dit l'étape), le titre et le message. Appelée
        SEULEMENT depuis le fil de tkinter (voir `main`).
        / Updates card, title and message; only from the tkinter thread.
        """
        couleur_du_texte = COULEUR_DU_TEXTE_PAR_CARTE[nom_de_la_carte]
        self.canvas.itemconfigure(
            self.carte, image=self.images_des_cartes[nom_de_la_carte]
        )
        self.canvas.itemconfigure(self.titre, text=titre, fill=couleur_du_texte)
        self.canvas.itemconfigure(self.message, text=message, fill=couleur_du_texte)


class Parcours:
    """
    Le parcours d'une reprise, dans le fil des lectures. Il n'écrit jamais dans
    tkinter : il pose (titre, message, couleur) dans la file de l'écran.
    / The takeover flow, in the reader thread; it only posts to the screen queue.
    """

    def __init__(
        self, file_de_l_ecran, client, lecteur_ancienne_carte, lecteur_tibillet
    ):
        self.file_de_l_ecran = file_de_l_ecran
        self.client = client
        self.lecteur_ancienne_carte = lecteur_ancienne_carte
        self.lecteur_tibillet = lecteur_tibillet

    def afficher(self, titre, message, couleur):
        self.file_de_l_ecran.put((titre, message, couleur))

    def afficher_l_attente(self):
        self.afficher(
            "Posez l'ANCIENNE carte",
            "sur le lecteur des anciennes cartes",
            CARTE_ATTENTE,
        )

    def attendre_la_carte_tibillet(self):
        """
        Lit le RC522 jusqu'à une carte, au plus 30 s.
        / Polls the RC522 for a card, 30 s max.

        :return: str (UID, ex. "4B14E7EA") ou None
        """
        fin_de_l_attente = (
            time.monotonic() + DELAI_POUR_POSER_LA_CARTE_TIBILLET_EN_SECONDES
        )
        while time.monotonic() < fin_de_l_attente:
            uid_de_la_carte = self.lecteur_tibillet.read_uid()
            if uid_de_la_carte:
                return uid_de_la_carte
            time.sleep(0.1)
        return None

    def attendre_un_lecteur_tibillet_vide(self):
        """
        Attend qu'aucune carte ne soit posée sur le lecteur TiBillet : 3 lectures
        vides de suite.
        / Waits until the TiBillet reader is empty (3 empty reads in a row).

        INDISPENSABLE : le RC522 rend l'UID à chaque lecture tant que la carte est
        posée. Sans cette attente, une carte TiBillet oubliée par le client précédent
        recevrait aussitôt le solde du client suivant, sans que le bénévole ait lu le
        montant. Une reprise ne s'annule pas.
        / ESSENTIAL: a TiBillet card left on the reader would otherwise receive the
        next customer's balance at once. A takeover cannot be undone.
        """
        lectures_vides_de_suite = 0
        while lectures_vides_de_suite < 3:
            if self.lecteur_tibillet.read_uid():
                lectures_vides_de_suite = 0
                self.afficher(
                    "Retirez la carte TiBillet",
                    "Une carte TiBillet est déjà posée sur le lecteur.",
                    CARTE_ERREUR,
                )
            else:
                lectures_vides_de_suite += 1
            time.sleep(0.1)

    def attendre_le_retrait(self, ancien_uid):
        """
        Attend que l'ancienne carte soit retirée : aucune trame d'elle depuis 3 s.
        Une AUTRE ancienne carte posée entre-temps compte aussi comme un retrait.
        / Waits until the old card is removed (no frame for 3 s).
        """
        dernier_signe_de_la_carte = time.monotonic()
        while (
            time.monotonic() - dernier_signe_de_la_carte
            < SILENCE_QUI_VEUT_DIRE_CARTE_RETIREE_EN_SECONDES
        ):
            uid_lu = self.lecteur_ancienne_carte.lire_un_uid(0.5)
            if uid_lu == ancien_uid:
                dernier_signe_de_la_carte = time.monotonic()
            elif uid_lu is not None:
                return

    def montrer_un_resultat(self, titre, message, couleur):
        self.afficher(titre, message, couleur)
        time.sleep(DUREE_D_AFFICHAGE_D_UN_RESULTAT_EN_SECONDES)

    def une_reprise(self):
        """Un passage complet : de l'ancienne carte au résultat. / One full pass."""
        self.afficher_l_attente()
        self.lecteur_ancienne_carte.vider()
        ancien_uid = None
        while ancien_uid is None:
            ancien_uid = self.lecteur_ancienne_carte.lire_un_uid(1.0)
        logger.info(f"Ancienne carte lue : {ancien_uid}")

        self.afficher(
            "Recherche du solde…", f"Ancienne carte {ancien_uid}", CARTE_EN_COURS
        )
        etat = self.client.consulter(ancien_uid)
        statut = etat["statut"]

        if statut == "deja_reprise":
            self.montrer_un_resultat(
                "Déjà reprise", phrase_de_deja_reprise(etat), CARTE_ERREUR
            )
        elif statut != "a_reprendre":
            self.montrer_un_resultat(
                "Reprise impossible",
                PHRASES_DES_REFUS.get(statut, f"Erreur : {statut}"),
                CARTE_ERREUR,
            )
        else:
            self.reprendre_vers_une_carte_tibillet(
                ancien_uid, etat["montant_en_centimes"]
            )

        self.attendre_le_retrait(ancien_uid)

    def reprendre_vers_une_carte_tibillet(self, ancien_uid, montant_en_centimes):
        """
        Affiche le solde, attend une carte TiBillet (lecteur vide d'abord), demande
        la reprise au serveur et affiche le résultat.
        / Shows the balance, waits for a TiBillet card, asks the server, shows result.
        """
        self.attendre_un_lecteur_tibillet_vide()
        self.afficher(
            f"Solde : {euros(montant_en_centimes)}",
            f"Ancienne carte {ancien_uid}\n\nPosez maintenant la carte TiBillet\nsur le lecteur TiBillet",
            CARTE_A_POSER,
        )
        uid_de_la_carte_tibillet = self.attendre_la_carte_tibillet()
        if uid_de_la_carte_tibillet is None:
            self.montrer_un_resultat(
                "Temps écoulé",
                "Aucune carte TiBillet posée.\nRecommencez avec l'ancienne carte.",
                CARTE_ERREUR,
            )
            return

        self.afficher(
            "Reprise en cours…",
            f"Carte TiBillet {uid_de_la_carte_tibillet}",
            CARTE_EN_COURS,
        )
        resultat = self.client.reprendre(ancien_uid, uid_de_la_carte_tibillet)
        statut = resultat["statut"]
        logger.info(f"Reprise {ancien_uid} → {uid_de_la_carte_tibillet} : {statut}")

        if statut == "reprise_faite":
            self.montrer_un_resultat(
                f"✔ {euros(resultat['montant_en_centimes'])} crédités",
                f"sur la carte TiBillet {resultat['numero_de_la_carte']}\n"
                f"Nouveau solde : {euros(resultat['nouveau_solde_tlf_en_centimes'])}",
                CARTE_SUCCES,
            )
        elif statut == "deja_reprise":
            self.montrer_un_resultat(
                "Déjà reprise", phrase_de_deja_reprise(resultat), CARTE_ERREUR
            )
        else:
            self.montrer_un_resultat(
                "Reprise impossible",
                PHRASES_DES_REFUS.get(statut, f"Erreur : {statut}"),
                CARTE_ERREUR,
            )

    def tourner(self):
        """
        Enchaîne les passages sans fin. Une erreur imprévue est journalisée et
        affichée, puis la borne repart à l'attente.
        / Endless loop of passes; an unexpected error is logged and shown.
        """
        while True:
            try:
                self.une_reprise()
            except Exception:
                logger.exception("Erreur imprévue pendant une reprise")
                self.montrer_un_resultat(
                    "Erreur de la borne",
                    "Recommencez avec l'ancienne carte.",
                    CARTE_ERREUR,
                )


def main():
    """
    Lance la borne : lit la configuration, ouvre les deux lecteurs, démarre le fil
    du parcours et la boucle de l'écran tkinter.
    / Starts the kiosk: config, both readers, flow thread, tkinter loop.
    """
    configuration = lire_la_configuration()
    client = ClientReprise(
        configuration["SERVER_URL"],
        configuration["API_KEY"],
        verifier_le_certificat=configuration.get("SSL_VERIFY", "True").lower()
        != "false",
    )

    # Le RC522 est importé ici : la bibliothèque n'existe que sur le Pi.
    # / RC522 imported here: the library only exists on the Pi.
    from hardware.rfid_reader import RFIDReader

    lecteur_tibillet = RFIDReader()
    lecteur_ancienne_carte = LecteurAncienneCarte(PORT_DU_LECTEUR_125_KHZ)

    racine = tkinter.Tk()
    ecran = Ecran(racine)
    file_de_l_ecran = queue.Queue()

    parcours = Parcours(
        file_de_l_ecran, client, lecteur_ancienne_carte, lecteur_tibillet
    )
    threading.Thread(target=parcours.tourner, daemon=True).start()

    def lire_la_file_de_l_ecran():
        while not file_de_l_ecran.empty():
            titre, message, couleur = file_de_l_ecran.get()
            ecran.afficher(titre, message, couleur)
        racine.after(100, lire_la_file_de_l_ecran)

    lire_la_file_de_l_ecran()
    racine.mainloop()


if __name__ == "__main__":
    main()
