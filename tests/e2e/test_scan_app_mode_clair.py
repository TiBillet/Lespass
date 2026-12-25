"""
Tests de l'application Scan sur un téléphone réglé en mode sombre.
/ Scan app tests on a phone set to dark mode.

LOCALISATION : tests/e2e/test_scan_app_mode_clair.py

L'app est en mode clair seulement. La caméra est affichée DERRIÈRE la page, qui doit
rester transparente. En mode sombre, Chromium peint un fond opaque (#121212) derrière
une page transparente : la caméra marche, mais son image est cachée.
/ The app is light only: a dark canvas would hide the camera shown behind the page.

Le banc n'a pas de vraie caméra : on mesure l'opacité de la page au centre du cadre.
/ The bench has no real camera: we measure the page opacity at the frame centre.

Lancement / Run:
    make e2e scan
    docker exec lespass_django poetry run pytest tests/e2e/test_scan_app_mode_clair.py -q
"""

# Les fixtures du banc sont importées puis demandées en paramètre : F811 à tort.
# / Bench fixtures are imported then requested as parameters: F811 is a false alarm.
# ruff: noqa: F811

import base64
import io
from pathlib import Path

import pytest
from PIL import Image
from playwright.sync_api import expect

from tests.e2e.outils_banc_scan_app import banc, serveur_du_banc  # noqa: F401 (fixtures)

pytestmark = [pytest.mark.scan]

CONFIGURATION_CORDOVA = (
    Path(__file__).resolve().parents[2] / "scan-app" / "scan-app" / "config.xml"
)


def mesurer_l_opacite_au_centre_du_cadre(page):
    """
    Rend l'opacité de la page au centre du cadre de visée : 0 (transparent) à 255 (opaque).
    / Returns the page opacity at the frame centre: 0 (transparent) to 255 (opaque).

    Le fond posé ici est celui du plugin Android, QRScanner.show() : argb(1, 0, 0, 0).
    INDISPENSABLE de garder cette valeur : avec un fond totalement transparent (0),
    Chromium ne peint jamais son fond sombre, et le test passerait toujours.
    / Same background as the Android plugin; with a zero alpha the test could never fail.
    """
    cadre = page.locator(".camera__cadre")
    expect(cadre).to_be_visible()
    position = cadre.bounding_box()
    centre_du_cadre = (
        int(position["x"] + position["width"] / 2),
        int(position["y"] + position["height"] / 2),
    )

    session_chromium = page.context.new_cdp_session(page)
    session_chromium.send(
        "Emulation.setDefaultBackgroundColorOverride",
        {"color": {"r": 0, "g": 0, "b": 0, "a": 1 / 255}},
    )
    capture = session_chromium.send("Page.captureScreenshot", {"format": "png"})
    image = Image.open(io.BytesIO(base64.b64decode(capture["data"]))).convert("RGBA")
    rouge, vert, bleu, opacite = image.getpixel(centre_du_cadre)
    return opacite


def test_telephone_en_sombre_la_camera_reste_visible_sur_l_ecran_de_scan(banc):
    """
    Téléphone en sombre, écran de scan : rien d'opaque ne couvre la caméra.
    / Dark phone, scan screen: nothing opaque covers the camera.
    """
    banc.page.emulate_media(color_scheme="dark")
    banc.ouvrir("scanner.html")
    # Sans événement choisi, la page montre son bouton. On ouvre alors la zone caméra
    # avec la fonction de l'app (scanner.js).
    # / Without an event the page shows its button: open the camera zone directly.
    expect(banc.page.locator("#startScan")).to_be_visible()
    banc.page.evaluate("() => { afficherLaZoneDeLaCamera(); QRScanner.show(); }")

    assert mesurer_l_opacite_au_centre_du_cadre(banc.page) <= 1


def test_telephone_en_sombre_la_camera_reste_visible_sur_l_ecran_d_appairage(banc):
    """
    Téléphone en sombre, écran d'appairage : rien d'opaque ne couvre la caméra.
    / Dark phone, pairing screen: nothing opaque covers the camera.
    """
    banc.page.emulate_media(color_scheme="dark")
    banc.ouvrir("pairing.html")
    banc.page.locator("#startPairing").click()

    assert mesurer_l_opacite_au_centre_du_cadre(banc.page) <= 1


def test_le_theme_android_est_clair():
    """
    config.xml demande le thème Android clair. Sans cette ligne, Cordova pose
    Theme.AppCompat.NoActionBar, qui est un thème sombre.
    / config.xml asks for the light Android theme; Cordova's default one is dark.
    """
    contenu_de_la_configuration = CONFIGURATION_CORDOVA.read_text(encoding="utf-8")
    assert (
        'name="AndroidPostSplashScreenTheme" value="@style/Theme.AppCompat.Light.NoActionBar"'
        in contenu_de_la_configuration
    )
