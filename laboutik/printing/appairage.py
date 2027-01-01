"""
Cree l'imprimante integree d'une tablette Sunmi, au moment de son appairage.
/ Creates a Sunmi tablet's built-in printer when it is paired.

LOCALISATION : laboutik/printing/appairage.py

FLUX :
1. L'application Android envoie le code PIN (discovery/views.py:_remplir_le_terminal).
2. L'en-tete User-Agent de cette requete contient le modele de la tablette. Android l'ecrit
   lui-meme : l'application n'a rien a envoyer de plus.
   Exemple : « Mozilla/5.0 (Linux; Android 11; V2s Build/RQ3A.210705.001; wv) … »
3. Une tablette Sunmi a une imprimante integree : on la cree, et la tablette en est l'hote.
4. La largeur du papier est une supposition. L'admin demande de la verifier.

Le modele n'est pas enregistre : seule la largeur du papier compte.
/ The model comes from the User-Agent, written by Android itself. It is not stored: only
the paper width matters, and the admin asks the manager to check it.
"""

import logging
import re

from django.utils.translation import gettext as _

from laboutik.models import Printer

logger = logging.getLogger(__name__)

# Le modele est le dernier morceau avant « Build/ ». / The last part before "Build/".
MODELE_DANS_LE_USER_AGENT = re.compile(r";\s*([^;()]+?)\s+Build/")

# Les familles de tablettes Sunmi a imprimante : V2, V2s, V3, V3_MIX, D3 MINI…
# Apres le nom de famille, il faut un espace, un tiret, un souligne ou la fin. Sans cela,
# un telephone vivo « V2031 » passerait pour une Sunmi V2.
# / Sunmi families with a printer. The separator rules out a vivo phone such as "V2031".
MODELE_DE_TABLETTE_SUNMI = re.compile(r"^(V[23]S?|D[23]S?)([ _-].*)?$", re.IGNORECASE)


def modele_de_la_tablette(user_agent):
    """
    Le modele ecrit par Android dans le User-Agent, ou "" s'il n'y en a pas.
    / The model Android writes in the User-Agent, or "".
    """
    trouve = MODELE_DANS_LE_USER_AGENT.search(user_agent or "")
    if trouve is None:
        return ""
    return trouve.group(1)


def largeur_de_papier_supposee(modele):
    """
    La largeur de papier la plus probable pour ce modele, ou None si on ne sait pas.
    / The most likely paper width for this model, or None when unknown.

    Le D3 mini existe en 57 et en 80 mm selon sa generation : on ne sait pas.
    / The D3 mini comes in 57 or 80 mm depending on its generation: unknown.
    """
    modele_normalise = modele.upper().replace("-", "_").replace(" ", "_")
    if modele_normalise == "V2S":
        return Printer.PAPIER_57_MM
    if modele_normalise == "V3_MIX":
        return Printer.PAPIER_80_MM
    return None


def creer_l_imprimante_integree(terminal, user_agent):
    """
    Cree l'imprimante integree de cette tablette, si c'est une Sunmi.
    / Creates this tablet's built-in printer, if it is a Sunmi.

    A appeler dans le schema du lieu, apres l'appairage du terminal.

    - Un nouvel appairage reprend l'imprimante deja portee par ce terminal : pas de doublon.
    - L'imprimante choisie par le gestionnaire pour les tickets n'est jamais remplacee.

    :param terminal: laboutik.Terminal qu'on vient d'appairer
    :param user_agent: l'en-tete User-Agent de la requete d'appairage
    :return: laboutik.Printer, ou None si la tablette n'est pas une Sunmi
    """
    modele = modele_de_la_tablette(user_agent)
    if not MODELE_DE_TABLETTE_SUNMI.match(modele):
        logger.info(
            f"[PRINT] Appairage de {terminal.name} : modele « {modele} », "
            f"pas d'imprimante integree creee"
        )
        return None

    largeur_supposee = largeur_de_papier_supposee(modele)
    imprimante = Printer.objects.filter(host=terminal).first()

    if imprimante is None:
        imprimante = Printer.objects.create(
            name=_("Imprimante de %(tablette)s") % {"tablette": terminal.name[:80]},
            printer_type=Printer.SUNMI_INNER,
            # Dans le doute, 57 mm : un ticket etroit reste lisible sur du papier large.
            # / When unsure, 57 mm: a narrow ticket stays readable on wide paper.
            dots_per_line=largeur_supposee or Printer.PAPIER_57_MM,
            papier_a_verifier=True,
            host=terminal,
        )
    elif largeur_supposee and imprimante.dots_per_line != largeur_supposee:
        # Le terminal a change d'appareil, et le papier n'a plus la meme largeur.
        # / The terminal moved to another device with a different paper width.
        imprimante.dots_per_line = largeur_supposee
        imprimante.papier_a_verifier = True
        imprimante.save(update_fields=["dots_per_line", "papier_a_verifier"])

    if terminal.printer_id is None:
        terminal.printer = imprimante
        terminal.save(update_fields=["printer"])

    logger.info(
        f"[PRINT] Appairage de {terminal.name} : modele « {modele} », imprimante "
        f"{imprimante.name}, papier {imprimante.get_dots_per_line_display()} a verifier"
    )
    return imprimante
