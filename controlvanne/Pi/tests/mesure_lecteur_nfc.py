#!/usr/bin/env python3
"""
Mesure des lectures ratées du lecteur NFC, carte posée sans bouger.
/ Measures the NFC reader's missed reads, card held still.

LOCALISATION : controlvanne/Pi/tests/mesure_lecteur_nfc.py

À QUOI ÇA SERT
Vérifier que le lecteur voit une carte posée à chaque tour. Le contrôleur
(controllers/tibeer_controller.py) déclare la carte retirée après
NOMBRE_DE_TOURS_SANS_CARTE_AVANT_RETRAIT tours sans lecture, à la suite (3).
Ce script mesure les lectures ratées et les « trous » : le temps entre deux
lectures réussies, carte toujours posée. Plusieurs tours ratés de suite, carte
posée, couperaient la vanne en plein service.
/ Checks the reader sees a present card on every turn, and measures the gaps
between two successful reads.

Par défaut, même lecture que le contrôleur : RFIDReader.read_uid() (double
lecture sur le RC522), un tour toutes les 100 ms. Le lecteur ne sert qu'à un
programme à la fois : il faut arrêter le service de la tireuse pendant la mesure.
/ By default, same read path as the controller. Stop the tap service meanwhile.

LANCER (sur le Pi, en SSH) :
    sudo systemctl stop tibeer
    cd ~/tibeer/controlvanne/Pi && .venv/bin/python tests/mesure_lecteur_nfc.py 60
    cd ~/tibeer/controlvanne/Pi && .venv/bin/python tests/mesure_lecteur_nfc.py 60 une
    sudo systemctl start tibeer

MODE « une » (RC522 seulement) : une seule demande par tour, comme avant la
double lecture. Pour comparer : la carte posée y est lue une fois sur deux.
/ "une" mode (RC522 only): a single request per turn, as before the double read.
"""

import os
import sys
import time

# Le code du Pi (hardware/, config/, utils/) est un dossier au-dessus de tests/.
# Copié ailleurs (/tmp), le script retrouve le dossier habituel du Pi.
# / The Pi code is one folder above tests/; from elsewhere, use the usual Pi folder.
DOSSIER_DU_CODE_DU_PI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
if not os.path.isdir(os.path.join(DOSSIER_DU_CODE_DU_PI, "hardware")):
    DOSSIER_DU_CODE_DU_PI = "/home/sysop/tibeer/controlvanne/Pi"
sys.path.insert(0, DOSSIER_DU_CODE_DU_PI)
os.chdir(DOSSIER_DU_CODE_DU_PI)  # pour que le .env soit trouvé / so .env is found

from hardware.rfid_reader import RFIDReader  # noqa: E402

# Même rythme que la boucle du contrôleur / Same pace as the controller loop
PAUSE_ENTRE_DEUX_LECTURES_S = 0.1

# Bornes des tranches de l'histogramme des trous (secondes)
# / Gap histogram bucket limits (seconds)
TRANCHES_S = [0.15, 0.3, 0.5, 1.0, 2.0, 3.0]


def centile(valeurs_triees, pourcentage):
    """Valeur au centile demandé (liste triée) / Value at percentile (sorted list)."""
    if not valeurs_triees:
        return 0.0
    rang = min(
        len(valeurs_triees) - 1,
        int(round(pourcentage / 100 * (len(valeurs_triees) - 1))),
    )
    return valeurs_triees[rang]


def main():
    duree_de_la_mesure_s = float(sys.argv[1]) if len(sys.argv) > 1 else 60.0
    mode_une_seule_demande = len(sys.argv) > 2 and sys.argv[2] == "une"

    lecteur = RFIDReader()
    print("Pose la carte sur le lecteur et ne la bouge plus. Début dans 3 s…")
    time.sleep(3)
    libelle_du_mode = (
        "une seule demande" if mode_une_seule_demande else "comme le contrôleur"
    )
    print(f"Mesure pendant {duree_de_la_mesure_s:.0f} s, mode {libelle_du_mode}…")

    debut = time.monotonic()
    nombre_de_tours = 0
    nombre_de_lectures_reussies = 0
    heure_de_la_derniere_lecture = None
    trous_s = []
    cartes_vues = set()
    durees_de_lecture_ms = []

    while time.monotonic() - debut < duree_de_la_mesure_s:
        debut_de_la_lecture = time.monotonic()
        if mode_une_seule_demande:
            uid = lecteur._une_demande_rc522()
        else:
            uid = lecteur.read_uid()
        maintenant = time.monotonic()
        durees_de_lecture_ms.append((maintenant - debut_de_la_lecture) * 1000)
        nombre_de_tours += 1
        if uid:
            nombre_de_lectures_reussies += 1
            cartes_vues.add(uid)
            # Trou = temps depuis la lecture réussie précédente
            # / Gap = time since the previous successful read
            if heure_de_la_derniere_lecture is not None:
                trous_s.append(maintenant - heure_de_la_derniere_lecture)
            heure_de_la_derniere_lecture = maintenant
        time.sleep(PAUSE_ENTRE_DEUX_LECTURES_S)

    nombre_de_lectures_ratees = nombre_de_tours - nombre_de_lectures_reussies
    pourcentage_rate = 100 * nombre_de_lectures_ratees / max(nombre_de_tours, 1)
    print()
    print(
        f"Tours : {nombre_de_tours}, lectures réussies : {nombre_de_lectures_reussies}, "
        f"ratées : {nombre_de_lectures_ratees} ({pourcentage_rate:.0f} %)"
    )
    print(f"Cartes vues : {', '.join(sorted(cartes_vues)) or 'aucune'}")
    durees_triees = sorted(durees_de_lecture_ms)
    print(
        f"Durée d'une lecture : médiane {centile(durees_triees, 50):.0f} ms, "
        f"max {durees_triees[-1]:.0f} ms"
    )
    if not trous_s:
        print("Moins de deux lectures réussies : aucun trou à mesurer.")
        return

    trous_tries = sorted(trous_s)
    print(
        f"Trous entre deux lectures : médiane {centile(trous_tries, 50):.2f} s, "
        f"95 % {centile(trous_tries, 95):.2f} s, 99 % {centile(trous_tries, 99):.2f} s, "
        f"max {trous_tries[-1]:.2f} s"
    )

    print("Répartition des trous :")
    borne_basse = 0.0
    for borne_haute in TRANCHES_S:
        nombre = sum(1 for trou in trous_s if borne_basse < trou <= borne_haute)
        print(f"  {borne_basse:4.2f} à {borne_haute:4.2f} s : {nombre}")
        borne_basse = borne_haute
    nombre_au_dela = sum(1 for trou in trous_s if trou > TRANCHES_S[-1])
    print(f"  plus de {TRANCHES_S[-1]:.2f} s : {nombre_au_dela}")


if __name__ == "__main__":
    main()
