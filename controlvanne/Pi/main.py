#!/usr/bin/env python3
"""
Point d'entree du client Pi tireuse connectee.
/ Entry point for the connected tap Pi client.

LOCALISATION : controlvanne/Pi/main.py

Demarrage :
1. Verif credentials — si absents, arret avec message (lancer make claim PIN=<code>)
2. Init hardware (RFID, vanne, debitmetre)
3. Ping serveur (verif connectivite + config tireuse)
4. Auth kiosk : obtenir un token a usage unique
5. Ecrire l'URL de demarrage kiosk dans /tmp/tibeer_kiosk_url
6. Signaler a xinitrc que Chromium peut demarrer (/tmp/tibeer_cookie_ready)
7. Boucle controleur (lecture RFID + controle vanne + API)
"""

import os
import signal
import sys

from dotenv import load_dotenv
load_dotenv()

from utils.logger import logger
from config.settings import SERVER_URL, API_KEY, TIREUSE_UUID, SYSTEMD_NOTIFY
from hardware.rfid_reader import RFIDReader
from hardware.valve import Valve
from hardware.flow_meter import FlowMeter
from network.backend_client import BackendClient
from controllers.tibeer_controller import TibeerController

def _on_sigterm(signum, frame):
    """systemd (systemctl stop, reboot) envoie SIGTERM. On le traite comme Ctrl+C
    pour passer par le meme chemin d'arret : finally → cleanup() → vanne fermee.
    / systemd sends SIGTERM on stop/reboot. Treat it like Ctrl+C so the same
    shutdown path runs: finally → cleanup() → valve closed."""
    raise KeyboardInterrupt

# Fichier d'etat du demarrage. git-update.sh le cree, main.py y ajoute ses lignes,
# xinitrc.bash l'affiche a l'ecran avant d'ouvrir la page de la tireuse.
# / Startup status file: created by git-update.sh, appended here, shown by xinitrc.bash.
FICHIER_ETAT_DEMARRAGE = "/tmp/tibeer_demarrage.txt"


def noter_etat_demarrage(ligne):
    """Ajoute une ligne a la page d'etat du demarrage.
    Un echec d'ecriture ne doit jamais empecher la tireuse de demarrer.
    / Appends a line to the startup status page. A write failure must never
    stop the tap from starting."""
    try:
        with open(FICHIER_ETAT_DEMARRAGE, "a") as fichier_etat:
            fichier_etat.write(ligne + "\n")
    except OSError as e:
        logger.warning(f"Impossible d'ecrire {FICHIER_ETAT_DEMARRAGE}: {e}")


def main():
    """Point d'entree du programme. / Program entry point."""
    logger.info("Demarrage TiBeer...")

    # 1. Verifier que le Pi est appaire (API_KEY + TIREUSE_UUID presents dans .env).
    #    Si non appaire, arreter avec un message clair.
    #    L'appairage se fait en SSH via : make claim PIN=<code> [SERVER=<url>]
    #    Le code PIN est visible dans Admin → Tireuses → Taps (colonne PIN code).
    # / Check that the Pi is paired (API_KEY + TIREUSE_UUID present in .env).
    #   If not paired, exit with a clear message.
    #   Pairing is done via SSH: make claim PIN=<code> [SERVER=<url>]
    if API_KEY in ("changeme", "", None) or not TIREUSE_UUID:
        logger.error(
            "Pi non appaire. Lancer depuis le Pi en SSH :\n"
            "  make claim PIN=<code> [SERVER=<url>]\n"
            "Le code PIN est visible dans Admin → Tireuses → Taps (colonne PIN code)."
        )
        noter_etat_demarrage("Appairage : Pi NON appairé — lancer make claim PIN=<code> en SSH")
        sys.exit(1)

    # 2. Init hardware / Init hardware
    logger.info("Init hardware...")
    rfid = RFIDReader()
    valve = Valve()
    flow_meter = FlowMeter()
    client = BackendClient()

    # 3. Ping serveur / Ping server
    logger.info("Ping serveur...")
    try:
        ping_result = client.ping()
        if ping_result.get("status") == "pong":
            tireuse_config = ping_result.get("tireuse", {})
            nom = tireuse_config.get("nom", "?")
            logger.info(f"Serveur OK. Tireuse: {nom}")
            noter_etat_demarrage(f"Serveur : OK — tireuse « {nom} »")
            calibration = tireuse_config.get("calibration_factor")
            if calibration:
                flow_meter.set_calibration_factor(calibration)
                logger.info(f"Facteur calibration mis a jour: {calibration}")
        else:
            logger.warning(f"Ping: {ping_result.get('message', 'erreur')}")
            noter_etat_demarrage(f"Serveur : réponse inattendue ({ping_result.get('message', 'erreur')})")
    except Exception as e:
        logger.warning(f"Ping echoue (on continue): {e}")
        noter_etat_demarrage(f"Serveur : injoignable ({e})")

    # 4. Auth kiosk : obtenir un token a usage unique
    logger.info("Auth kiosk...")
    kiosk_url = f"{SERVER_URL}/controlvanne/kiosk/{TIREUSE_UUID}/"
    try:
        session_key, kiosk_token = client.auth_kiosk()
        kiosk_start_url = f"{kiosk_url}?kiosk_token={kiosk_token}"
        logger.info("Auth kiosk OK")
        noter_etat_demarrage("Écran : authentifié")
    except Exception as e:
        logger.warning(f"Auth kiosk echoue (kiosk sans auth): {e}")
        noter_etat_demarrage(f"Écran : NON authentifié ({e})")
        kiosk_start_url = kiosk_url

    # 5. Ecrire l'URL de demarrage pour xinitrc
    try:
        with open("/tmp/tibeer_kiosk_url", "w") as f:
            f.write(kiosk_start_url)
    except Exception as e:
        logger.warning(f"Impossible d'ecrire /tmp/tibeer_kiosk_url: {e}")

    # 6. Signal pour .xinitrc : le kiosk peut demarrer
    open("/tmp/tibeer_cookie_ready", "w").close()
    logger.info(f"Kiosk URL finale : {kiosk_url}")

    # 7. Notification systemd
    if SYSTEMD_NOTIFY:
        try:
            import systemd.daemon
            systemd.daemon.notify("READY=1")
        except ImportError:
            logger.warning("Module python-systemd manquant.")

    # 8. Boucle controleur
    controller = TibeerController(rfid, valve, flow_meter, client)
    signal.signal(signal.SIGTERM, _on_sigterm)
    try:
        controller.run()
    except KeyboardInterrupt:
        logger.info("Arret demande (SIGINT/SIGTERM).")
    except Exception as e:
        logger.error(f"Erreur fatale: {e}", exc_info=True)
        sys.exit(1)
    finally:
        controller.cleanup()
        logger.info("Processus termine.")


if __name__ == "__main__":
    main()
