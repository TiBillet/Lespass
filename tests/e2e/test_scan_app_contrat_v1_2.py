"""
Contrat de l'application Scan 1.2 : l'écran de scan, vérifié dans Chromium sur le banc.
/ The Scan app 1.2 contract: the scan screen, checked in Chromium on the bench.

LOCALISATION : tests/e2e/test_scan_app_contrat_v1_2.py

Chaque test reprend une règle de TECH_DOC/SESSIONS/SCAN_APP/SPEC-V1.2.md (sections 3 et 7)
ou de DESIGN-V1.2.md. Ces tests sont écrits PENDANT le travail sur l'app
(scan-app/scan-app/www/) : un test rouge veut dire « cette règle n'est pas encore tenue ».
Aucun test n'est sauté ni marqué xfail : le rouge reste visible.
/ Each test is a rule of the V1.2 spec. Red means the app does not hold it yet.

Les autres fichiers du contrat : test_scan_app_hors_ligne.py, test_scan_app_appairage.py,
test_scan_app_listes.py. Le banc : scan-app/banc/README.md.

Lancement / Run:
    make e2e scan
    make e2e-visible scan
"""

# Les fixtures du banc sont importées de outils_banc_scan_app.py, puis demandées en
# paramètre des tests : ruff y voit une redéfinition (F811), à tort.
# / Bench fixtures are imported then requested as test parameters: F811 is a false alarm.
# ruff: noqa: F811

import re
import time

import pytest
from playwright.sync_api import expect

from tests.e2e.outils_banc_scan_app import (  # noqa: F401 (fixtures pytest)
    PRENOM_PIEGE_XSS,
    STATUT_ANNULE,
    STATUT_NON_SCANNE,
    STATUT_SCANNE,
    attendre_le_statut_du_billet,
    banc,
    billetterie_du_banc,
    lire_le_billet,
    serveur_du_banc,
)


# Famille de tests : `make e2e scan` (liste : make help, ou pytest.ini).
# / Test family: `make e2e scan`.
pytestmark = [pytest.mark.scan]

# Les écrans rouge et orange restent jusqu'au toucher. On vérifie qu'ils sont encore
# là après 7 s : bien plus que les 2 s de l'écran vert.
# / Red and orange screens stay until touched; checked again after 7 s.
DUREE_MINIMUM_DES_ECRANS_AU_TOUCHER_EN_SECONDES = 7

# Règle décidée pour un billet tenu devant la caméra : le dernier billet accepté est
# ignoré en silence tant qu'aucun autre QR n'a été lu, pendant 60 s au plus.
# On le représente après 6 s : plus que l'ancienne fenêtre de 5 s.
# / Rule: the last accepted ticket is silently ignored until another QR is read, max 60 s.
ATTENTE_AVANT_DE_REPRESENTER_LE_MEME_QR_EN_SECONDES = 6


def nombre_d_appels_au_scan(banc):
    """Combien de fois l'app a appelé QRScanner.scan(). / How many scan() calls."""
    nombre = 0
    for entree in banc.journal_du_scanner():
        if entree["action"] == "scan":
            nombre = nombre + 1
    return nombre


def attendre_au_moins(secondes, depuis):
    """Attend que `secondes` se soient écoulées depuis l'instant `depuis` (monotonic)."""
    reste = secondes - (time.monotonic() - depuis)
    if reste > 0:
        time.sleep(reste)


def verifier_que_l_ecran_reste_jusqu_au_toucher(banc):
    """
    L'écran de retour est encore là après 7 s mesurées, et l'app n'attend pas de QR
    tant qu'il est affiché (la caméra ne repart qu'au toucher).
    / The screen is still there after a measured 7 s, and no scan is pending meanwhile.
    """
    instant_d_apparition = time.monotonic()
    assert not banc.l_app_attend_un_qr(), "La caméra est relancée avant le toucher."
    attendre_au_moins(
        DUREE_MINIMUM_DES_ECRANS_AU_TOUCHER_EN_SECONDES, instant_d_apparition
    )
    expect(banc.ecran_de_retour()).to_be_visible()
    assert not banc.l_app_attend_un_qr(), "La caméra est relancée avant le toucher."


# ---------------------------------------------------------------------------
# Retour de scan (U1, J7) / Scan feedback
# ---------------------------------------------------------------------------


def test_un_billet_refuse_reste_affiche_jusqu_au_toucher(
    banc, billetterie_du_banc, django_db_blocker
):
    """
    U1 : un billet annulé donne l'écran rouge, titre exact « REFUSÉ », avec la raison
    (« Billet annulé. ») dans les détails. Il reste au moins 7 s, la caméra ne repart
    pas avant le toucher, puis repart au toucher.
    / A cancelled ticket: « REFUSÉ » with its reason, until touched.
    """
    banc.ouvrir_le_scanner_de_l_evenement(billetterie_du_banc)

    banc.presenter_un_qr(billetterie_du_banc.qr_annule)

    banc.attendre_l_ecran_de_retour()
    expect(banc.titre_du_retour()).to_have_text("REFUSÉ", use_inner_text=True)
    expect(banc.details_du_retour()).to_contain_text("Billet annulé")
    verifier_que_l_ecran_reste_jusqu_au_toucher(banc)

    banc.toucher_l_ecran_de_retour()
    expect(banc.ecran_de_retour()).to_be_hidden()
    banc.attendre_que_l_app_attende_un_qr(delai_ms=5_000)

    statut_en_base, _appareil = lire_le_billet(
        django_db_blocker, billetterie_du_banc.uuid_annule
    )
    assert statut_en_base == STATUT_ANNULE


def test_un_billet_avec_instruction_affiche_l_ecran_orange_jusqu_au_toucher(
    banc, billetterie_du_banc, django_db_blocker
):
    """
    U1 : un billet dont le tarif porte une instruction est accepté avec l'écran orange
    (classe de la DA `retour-scan--consigne`, ou `retour-instruction` avant le thème),
    mot « Consigne » (DESIGN-V1.2.md, maquette 07) et l'instruction. Il reste jusqu'au toucher.
    / Orange screen with the instruction, until touched.
    """
    banc.ouvrir_le_scanner_de_l_evenement(billetterie_du_banc)

    banc.presenter_un_qr(billetterie_du_banc.qr_avec_instruction)

    banc.attendre_l_ecran_de_retour()
    expect(banc.ecran_de_retour()).to_have_class(
        re.compile(r"retour-scan--consigne|retour-instruction")
    )
    expect(banc.titre_du_retour()).to_have_text("CONSIGNE", use_inner_text=True)
    expect(banc.ecran_de_retour()).to_contain_text(
        billetterie_du_banc.instruction_du_tarif_enfant
    )
    verifier_que_l_ecran_reste_jusqu_au_toucher(banc)

    banc.toucher_l_ecran_de_retour()
    expect(banc.ecran_de_retour()).to_be_hidden()
    banc.attendre_que_l_app_attende_un_qr(delai_ms=5_000)

    statut_en_base = attendre_le_statut_du_billet(
        django_db_blocker, billetterie_du_banc.uuid_avec_instruction, STATUT_SCANNE
    )
    assert statut_en_base == STATUT_SCANNE


def test_un_billet_valide_ferme_l_ecran_vert_seul_et_relance_le_scan(
    banc, billetterie_du_banc, django_db_blocker
):
    """
    U1 : un billet valide, seul dans sa réservation, donne l'écran vert, titre exact
    « VALIDE », qui se ferme seul. La caméra repart sans geste du portier. (Avec d'autres
    billets dans la réservation, l'écran reste pour proposer « Valider les N autres ».)
    / Valid ticket: « VALIDE », closes by itself, scanning resumes alone.
    """
    banc.ouvrir_le_scanner_de_l_evenement(billetterie_du_banc)

    banc.presenter_un_qr(billetterie_du_banc.qr_seul)

    banc.attendre_l_ecran_de_retour()
    expect(banc.titre_du_retour()).to_have_text("VALIDE", use_inner_text=True)
    expect(banc.ecran_de_retour()).to_be_hidden(timeout=6_000)
    banc.attendre_que_l_app_attende_un_qr(delai_ms=5_000)

    statut_en_base = attendre_le_statut_du_billet(
        django_db_blocker, billetterie_du_banc.uuid_seul, STATUT_SCANNE
    )
    assert statut_en_base == STATUT_SCANNE


# ---------------------------------------------------------------------------
# Relance du scanner et billet tenu devant la caméra (lot A)
# / Scanner relaunch and ticket held in front of the camera
# ---------------------------------------------------------------------------


def test_le_scanner_est_relance_apres_un_refus_touche(banc, billetterie_du_banc):
    """
    Lot A : après un refus (billet d'un autre événement, raison dans les détails),
    l'app n'attend pas de QR avant le toucher. Le toucher relance la caméra : nouvel
    appel à QRScanner.scan(), sans retoucher « Lancer le scan ».
    / After a refusal, touching the red screen relaunches the scanner.
    """
    banc.ouvrir_le_scanner_de_l_evenement(billetterie_du_banc)

    banc.presenter_un_qr(billetterie_du_banc.qr_autre_evenement)
    banc.attendre_l_ecran_de_retour()
    expect(banc.titre_du_retour()).to_have_text("REFUSÉ", use_inner_text=True)
    expect(banc.details_du_retour()).to_contain_text("autre événement")
    assert not banc.l_app_attend_un_qr()
    appels_au_scan_avant_le_toucher = nombre_d_appels_au_scan(banc)

    banc.toucher_l_ecran_de_retour()

    banc.attendre_que_l_app_attende_un_qr(delai_ms=5_000)
    assert nombre_d_appels_au_scan(banc) > appels_au_scan_avant_le_toucher


def test_le_meme_billet_relu_juste_apres_son_acceptation_est_ignore_en_silence(
    banc, billetterie_du_banc
):
    """
    Règle décidée : le dernier billet accepté est ignoré en silence tant qu'aucun autre
    QR n'a été lu (60 s au plus). Relu 6 s après : pas d'écran, pas de requête, et la
    caméra attend de nouveau.
    / The last accepted ticket read again 6 s later: no screen, no request, scanning again.
    """
    banc.ouvrir_le_scanner_de_l_evenement(billetterie_du_banc)
    banc.presenter_un_qr(billetterie_du_banc.qr_seul)
    expect(banc.titre_du_retour()).to_have_text(
        "VALIDE", use_inner_text=True, timeout=15_000
    )
    expect(banc.ecran_de_retour()).to_be_hidden(timeout=6_000)
    banc.attendre_que_l_app_attende_un_qr(delai_ms=5_000)

    time.sleep(ATTENTE_AVANT_DE_REPRESENTER_LE_MEME_QR_EN_SECONDES)
    banc.presenter_un_qr(billetterie_du_banc.qr_seul)
    banc.page.wait_for_timeout(2_000)

    expect(banc.ecran_de_retour()).to_be_hidden()
    assert len(banc.requetes_vers("/scan/ticket/")) == 1
    banc.attendre_que_l_app_attende_un_qr(delai_ms=5_000)


def test_un_billet_tenu_10_secondes_devant_la_camera_donne_un_seul_envoi_sans_ecran_rouge(
    banc, billetterie_du_banc, django_db_blocker
):
    """
    Un billet reste devant la caméra 10 s : le décodeur le relit à chaque relance. Un
    seul envoi au serveur, et jamais l'écran rouge « déjà scanné ».
    / A ticket held 10 s in front of the camera: one request, never a red screen.
    """
    banc.ouvrir_le_scanner_de_l_evenement(billetterie_du_banc)
    # Note chaque titre affiché sur l'écran de retour pendant les 10 s.
    # / Records every title shown on the feedback screen.
    banc.page.evaluate(
        """() => {
            window.__titresVus = [];
            const titre = document.querySelector('#scan-titre');
            new MutationObserver(() => window.__titresVus.push(titre.innerText))
                .observe(titre, {childList: true, characterData: true, subtree: true});
        }"""
    )

    banc.presenter_en_continu(billetterie_du_banc.qr_seul, 10)

    titres_vus = banc.page.evaluate("() => window.__titresVus")
    for titre in titres_vus:
        assert "REFUS" not in titre.upper(), f"Écran rouge affiché : {titres_vus}"
    assert len(banc.requetes_vers("/scan/ticket/")) == 1
    statut_en_base, _appareil = lire_le_billet(
        django_db_blocker, billetterie_du_banc.uuid_seul
    )
    assert statut_en_base == STATUT_SCANNE


# ---------------------------------------------------------------------------
# Erreur du serveur (§7) / Server error
# ---------------------------------------------------------------------------


def test_un_500_du_serveur_affiche_une_erreur_sans_basculer_hors_ligne(
    banc, billetterie_du_banc, django_db_blocker
):
    """
    §7 : un 500 n'est pas une panne réseau. L'app affiche une erreur du serveur, ne
    vérifie pas le billet en local et ne le garde pas « en attente ».
    / A 500 is not an outage: error shown, no offline check, nothing kept pending.
    """
    banc.ouvrir_le_scanner_de_l_evenement(billetterie_du_banc)
    banc.forcer_une_reponse("/scan/ticket/", 500, corps='{"error": "boum"}')

    banc.presenter_un_qr(billetterie_du_banc.qr_valide_1)

    banc.attendre_l_ecran_de_retour()
    expect(banc.ecran_de_retour()).to_contain_text("Erreur du serveur")
    expect(banc.ecran_de_retour()).not_to_contain_text(
        re.compile("hors ligne", re.IGNORECASE)
    )
    assert banc.lire_les_billets_hors_ligne() == []
    statut_en_base, _appareil = lire_le_billet(
        django_db_blocker, billetterie_du_banc.uuid_valide_1
    )
    assert statut_en_base == STATUT_NON_SCANNE


# ---------------------------------------------------------------------------
# Compteur et réservation (#538, #539) / Counter and reservation
# ---------------------------------------------------------------------------


def test_le_compteur_montre_les_billets_scannes_apres_un_scan(
    banc, billetterie_du_banc
):
    """
    #538 : l'écran de scan montre « X / Y scannés » (POST /scan/event_stats/), mis à
    jour après chaque scan. Billets valides de l'événement : 5. Après un scan : 1 / 5.
    data-testid de la maquette 03-scan-attente.html.
    / #538: « X / Y scanned » counter, refreshed after each scan.
    """
    banc.ouvrir_le_scanner_de_l_evenement(billetterie_du_banc)

    banc.presenter_un_qr(billetterie_du_banc.qr_seul)
    expect(banc.ecran_de_retour()).to_be_hidden(timeout=15_000)

    expect(banc.page.locator('[data-testid="compteur-scannes"]')).to_have_text(
        "1", timeout=10_000
    )
    expect(banc.page.locator('[data-testid="compteur-valides"]')).to_contain_text(
        str(billetterie_du_banc.nombre_de_billets_valides)
    )


def test_valider_les_autres_billets_de_la_reservation(
    banc, billetterie_du_banc, django_db_blocker
):
    """
    #539 : après le scan valide d'un billet d'une réservation de plusieurs billets,
    l'écran propose « Valider les N autres billets » (N = remaining_count = 3 :
    Bruno, Dora, le prénom piégé ; le billet annulé ne compte pas). Le toucher ouvre
    la confirmation « Faire entrer les 3 autres billets ? » ; « Non » revient au
    bouton, « Oui, valider » valide la réservation (POST /scan/validate_reservation/).
    Le billet annulé reste annulé.
    data-testid de la maquette 05-scan-valide.html.
    / #539: the button asks for confirmation, then validates the rest of the reservation.
    """
    banc.ouvrir_le_scanner_de_l_evenement(billetterie_du_banc)

    banc.presenter_un_qr(billetterie_du_banc.qr_valide_1)
    bouton_valider_la_reservation = banc.page.locator(
        '[data-testid="retour-scan-valider-reservation"]'
    )
    question_de_la_confirmation = banc.page.locator(
        '[data-testid="retour-scan-question-reservation"]'
    )
    expect(bouton_valider_la_reservation).to_be_visible(timeout=15_000)
    expect(bouton_valider_la_reservation).to_contain_text("3")

    # « Non » : rien n'est validé, le bouton revient.
    # / "No": nothing validated, the button comes back.
    bouton_valider_la_reservation.click()
    expect(question_de_la_confirmation).to_have_text(
        "Faire entrer les 3 autres billets ?"
    )
    banc.page.locator('[data-testid="retour-scan-annuler-reservation"]').click()
    expect(question_de_la_confirmation).to_be_hidden()
    expect(bouton_valider_la_reservation).to_be_visible()

    # « Oui, valider » ignore un toucher arrivé moins de 500 ms après l'ouverture
    # (protection contre le double toucher) : on attend avant de confirmer.
    # / "Yes" ignores taps within 500 ms of opening (double-tap guard): wait first.
    bouton_valider_la_reservation.click()
    banc.page.wait_for_timeout(600)
    banc.page.locator('[data-testid="retour-scan-confirmer-reservation"]').click()

    for uuid_du_billet in (
        billetterie_du_banc.uuid_valide_2,
        billetterie_du_banc.uuid_avec_instruction,
        billetterie_du_banc.uuid_piege_xss,
    ):
        assert (
            attendre_le_statut_du_billet(
                django_db_blocker, uuid_du_billet, STATUT_SCANNE
            )
            == STATUT_SCANNE
        )
    statut_du_billet_annule, _appareil = lire_le_billet(
        django_db_blocker, billetterie_du_banc.uuid_annule
    )
    assert statut_du_billet_annule == STATUT_ANNULE


# ---------------------------------------------------------------------------
# Caméra (lot A) / Camera
# ---------------------------------------------------------------------------


def test_une_camera_refusee_affiche_un_message_et_garde_le_bouton_lancer_le_scan(
    banc, billetterie_du_banc
):
    """
    Lot A : la permission caméra est refusée (CAMERA_ACCESS_DENIED). L'app ne plante
    pas : un message parle de la caméra, et le bouton « Lancer le scan » reste visible.
    / Camera denied: a camera message, the start button stays.
    """
    banc.appairer(billetterie_du_banc.url_d_appairage)
    banc.choisir_l_evenement(billetterie_du_banc.nom_de_l_evenement)
    banc.refuser_la_camera()
    banc.ouvrir("scanner.html")

    bouton_lancer_le_scan = banc.page.locator("#startScan")
    expect(bouton_lancer_le_scan).to_be_visible(timeout=10_000)
    bouton_lancer_le_scan.click()

    expect(
        banc.page.get_by_text(re.compile("caméra", re.IGNORECASE)).first
    ).to_be_visible(timeout=10_000)
    expect(bouton_lancer_le_scan).to_be_visible()
    assert not banc.l_app_attend_un_qr()


# ---------------------------------------------------------------------------
# Sécurité (S1) / Security
# ---------------------------------------------------------------------------


def test_aucun_nom_piege_n_est_insere_comme_du_html(banc, billetterie_du_banc):
    """
    S1 : les noms viennent des acheteurs et des organisateurs. L'app les écrit comme du
    texte, jamais comme du HTML. Le nom d'un événement et le prénom d'un billet valent
    « <img src=x onerror=window.__xss=1> » :
    - le texte s'affiche tel quel ;
    - aucune balise <img> n'est créée ;
    - window.__xss reste vide.
    La CSP des pages bloque aussi le onerror : vérifier l'absence de balise <img> attrape
    une injection même quand la CSP la neutralise.
    / Trapped names must be shown as text: no <img> element, no window.__xss.
    """
    banc.appairer(billetterie_du_banc.url_d_appairage)

    # Liste des événements : l'autre événement porte un nom piégé.
    # / Event list: the other event has a trapped name.
    ligne_piegee = banc.page.locator("#events-list li", has_text=PRENOM_PIEGE_XSS)
    expect(ligne_piegee).to_be_visible(timeout=15_000)
    expect(banc.page.locator("#events-list img")).to_have_count(0)
    assert banc.valeur_xss_de_la_page() is None

    # Liste des billets : un billet porte le prénom piégé.
    # / Ticket list: one ticket has the trapped first name.
    banc.choisir_l_evenement(billetterie_du_banc.nom_de_l_evenement)
    banc.ouvrir_la_liste_des_billets()
    billet_piege = banc.page.locator("#reservation-list li", has_text=PRENOM_PIEGE_XSS)
    expect(billet_piege).to_be_visible(timeout=15_000)
    expect(banc.page.locator("#reservation-list img")).to_have_count(0)
    assert banc.valeur_xss_de_la_page() is None

    # Écran de retour du scan : le nom du billet scanné y est affiché (U2).
    # / Scan feedback shows the scanned ticket's name.
    banc.ouvrir("scanner.html")
    banc.demarrer_le_scan()
    banc.presenter_un_qr(billetterie_du_banc.qr_piege_xss)
    banc.attendre_l_ecran_de_retour()
    expect(banc.page.locator("#scan-feedback img")).to_have_count(0)
    assert banc.valeur_xss_de_la_page() is None


def test_le_nom_piege_d_un_evenement_s_affiche_en_texte_sur_l_ecran_de_scan(
    banc, billetterie_du_banc
):
    """
    S1 : l'écran de scan affiche le nom de l'événement choisi. Choisi avec un nom
    piégé, le nom s'affiche tel quel, sans balise <img> dans la page.
    / The scan screen shows a trapped event name as text.
    """
    banc.appairer(billetterie_du_banc.url_d_appairage)
    banc.choisir_l_evenement(billetterie_du_banc.nom_de_l_autre_evenement)

    expect(banc.page.locator("body")).to_contain_text(PRENOM_PIEGE_XSS, timeout=10_000)
    expect(banc.page.locator("body img[src='x']")).to_have_count(0)
    assert banc.valeur_xss_de_la_page() is None
