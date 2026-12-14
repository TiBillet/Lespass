"""
Contrat de l'application Scan 1.2 : listes des événements et des billets, changer de lieu.
/ The Scan app 1.2 contract: event and ticket lists, change venue.

LOCALISATION : tests/e2e/test_scan_app_listes.py

Règles de TECH_DOC/SESSIONS/SCAN_APP/SPEC-V1.2.md (R1, lots B et C, §7) et de
DESIGN-V1.2.md (« Afficher « Aucun résultat » quand le chargement a échoué : c'est un
bandeau d'erreur »). Les écrans des lots B et C sont trouvés par les data-testid des
maquettes (scan-app/design/maquettes/).

Un test rouge veut dire « cette règle n'est pas encore tenue par l'app ». Aucun skip.
/ A red test means the app does not hold the rule yet. Nothing skipped.

Lancement / Run:
    make e2e scan
"""

# Les fixtures du banc sont importées de outils_banc_scan_app.py, puis demandées en
# paramètre des tests : ruff y voit une redéfinition (F811), à tort.
# / Bench fixtures are imported then requested as test parameters: F811 is a false alarm.
# ruff: noqa: F811

import re

import pytest
from playwright.sync_api import expect

from tests.e2e.outils_banc_scan_app import (  # noqa: F401 (fixtures pytest)
    banc,
    billetterie_du_banc,
    serveur_du_banc,
)


# Famille de tests : `make e2e scan` (liste : make help, ou pytest.ini).
# / Test family: `make e2e scan`.
pytestmark = [pytest.mark.scan]


def test_sans_scan_events_la_liste_des_evenements_passe_par_l_ancienne_route(
    banc, billetterie_du_banc
):
    """
    R1 : un serveur ancien n'a pas GET /scan/events/ (404). L'app lit alors
    GET /api/events?only_futur=true et montre quand même l'événement de test.
    / Old server without /scan/events/: the app falls back to /api/events.
    """
    banc.forcer_une_reponse("/scan/events/", 404, corps='{"detail": "Not found."}')

    banc.appairer(billetterie_du_banc.url_d_appairage)

    ligne_de_l_evenement = banc.page.locator(
        "#events-list li", has_text=billetterie_du_banc.nom_de_l_evenement
    )
    expect(ligne_de_l_evenement).to_be_visible(timeout=15_000)
    assert banc.requetes_vers("/api/events", methode="GET"), (
        "Pas de repli sur /api/events."
    )


def test_un_billet_annule_dans_la_liste_n_a_pas_de_bouton_valider(
    banc, billetterie_du_banc
):
    """
    A4/U5 : un billet annulé apparaît comme « Annulé », sans bouton « Valider ».
    / A cancelled ticket shows « Annulé » with no « Valider » button.
    """
    banc.appairer(billetterie_du_banc.url_d_appairage)
    banc.choisir_l_evenement(billetterie_du_banc.nom_de_l_evenement)
    banc.ouvrir_la_liste_des_billets()

    banc.page.locator("#search").fill("Chloe")
    ligne_du_billet_annule = banc.page.locator(
        "#reservation-list li", has_text=billetterie_du_banc.nom_de_famille
    ).filter(has_text="Chloe")

    expect(ligne_du_billet_annule).to_be_visible(timeout=15_000)
    expect(ligne_du_billet_annule).to_contain_text(re.compile("annulé", re.IGNORECASE))
    expect(ligne_du_billet_annule.get_by_role("button", name="Valider")).to_have_count(
        0
    )


def test_la_liste_des_billets_avec_le_serveur_coupe_affiche_une_panne_et_non_une_liste_vide(
    banc, billetterie_du_banc
):
    """
    U5 et DA : le serveur ne répond pas. La liste dit qu'elle n'a pas pu charger les
    billets (bandeau d'erreur), et ne dit pas « Aucun résultat » (ce serait faux).
    / Server down: the list says so, it never claims « no result ».
    """
    banc.appairer(billetterie_du_banc.url_d_appairage)
    banc.choisir_l_evenement(billetterie_du_banc.nom_de_l_evenement)
    banc.couper_le_serveur()

    banc.ouvrir_la_liste_des_billets()

    expect(banc.page.locator("body")).to_contain_text(
        re.compile("Impossible de charger|Pas de réponse du serveur"), timeout=15_000
    )
    expect(banc.page.locator("#reservation-list")).not_to_contain_text(
        re.compile("aucun", re.IGNORECASE)
    )


def test_changer_de_lieu_avec_un_billet_en_attente_demande_confirmation(
    banc, billetterie_du_banc
):
    """
    #536 : « Changer de lieu » depuis la liste des événements, avec un billet accepté
    hors ligne pas encore envoyé. L'écran dit qu'1 billet en attente serait perdu et
    demande confirmation. Confirmé : retour à l'appairage, la clé est effacée.
    data-testid des maquettes 02-evenements.html et 10-changer-de-lieu.html.
    / #536: change venue with a pending ticket asks for confirmation, then back to pairing.
    """
    banc.ouvrir_le_scanner_de_l_evenement(billetterie_du_banc)
    banc.passer_en_mode_avion()
    banc.presenter_un_qr(billetterie_du_banc.qr_valide_1)
    expect(banc.ecran_de_retour()).to_contain_text(
        re.compile("hors ligne", re.IGNORECASE), timeout=15_000
    )

    banc.ouvrir("events.html")
    banc.page.locator('[data-testid="evenements-changer-lieu"]').click(timeout=10_000)

    bandeau_des_billets_en_attente = banc.page.locator(
        '[data-testid="bandeau-billets-en-attente"]'
    )
    expect(bandeau_des_billets_en_attente).to_be_visible(timeout=10_000)
    expect(bandeau_des_billets_en_attente).to_contain_text("1")

    banc.page.locator('[data-testid="changer-lieu-confirmer"]').click()

    banc.page.wait_for_url(re.compile(r"/(pairing|index)\.html"), timeout=10_000)
    assert banc.page.evaluate("() => localStorage.getItem('apiKey')") is None
