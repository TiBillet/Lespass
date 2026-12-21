"""
tests/pytest/test_reprise_de_solde_trame.py
L'assemblage des trames du lecteur 125 kHz de la borne de reprise (code du Pi).
/ Frame assembly of the takeover kiosk's 125 kHz reader (Pi code).

LOCALISATION : tests/pytest/test_reprise_de_solde_trame.py

Le module testé (controlvanne/Pi/reprise_solde/trames.py) n'importe aucune
bibliothèque matérielle : il se teste dans le conteneur. Les trames viennent du vrai
lecteur (essais du 2026-12-21) : b"0119107C37\\r", parfois coupée en deux lectures.
/ The tested module has no hardware import. Frames come from the real reader.
"""

import sys
from pathlib import Path

# Dossier du code du Pi / Pi code folder
DOSSIER_DU_CODE_DU_PI = Path(__file__).resolve().parents[2] / "controlvanne" / "Pi"
if str(DOSSIER_DU_CODE_DU_PI) not in sys.path:
    sys.path.insert(0, str(DOSSIER_DU_CODE_DU_PI))

from reprise_solde.trames import AssembleurDeTrames  # noqa: E402


def test_une_trame_complete_donne_un_uid():
    assembleur = AssembleurDeTrames()
    assert assembleur.ajouter(b"0119107C37\r") == ["0119107C37"]


def test_une_trame_coupee_en_deux_donne_un_seul_uid():
    assembleur = AssembleurDeTrames()
    assert assembleur.ajouter(b"0119107C3") == []
    assert assembleur.ajouter(b"7\r") == ["0119107C37"]


def test_une_trame_invalide_est_ignoree():
    # Du bruit lu à la mauvaise vitesse (vu à 19200 bauds).
    # / Noise read at the wrong speed.
    assembleur = AssembleurDeTrames()
    assert assembleur.ajouter(b"\x00\x98\xe0\x98\xe0\r") == []


def test_deux_trames_dans_une_lecture():
    assembleur = AssembleurDeTrames()
    assert assembleur.ajouter(b"0119107C37\r011910CEF6\r") == [
        "0119107C37",
        "011910CEF6",
    ]


def test_une_trame_trop_courte_est_ignoree_puis_la_suivante_est_lue():
    assembleur = AssembleurDeTrames()
    assert assembleur.ajouter(b"07C37\r0119107C37\r") == ["0119107C37"]
