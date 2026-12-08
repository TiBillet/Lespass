"""
Contrat de l'application Scan 1.2 : le hors ligne et la synchro (lot D), sur le banc.
/ The Scan app 1.2 contract: offline mode and sync (lot D), on the bench.

LOCALISATION : tests/e2e/test_scan_app_hors_ligne.py

Règles de TECH_DOC/SESSIONS/SCAN_APP/SPEC-V1.2.md (§3 lot D, §7) :
- hors ligne, un billet est accepté si sa signature est bonne pour l'événement choisi et
  si cet appareil ne l'a jamais vu ; il est gardé « en_attente » ;
- panne réseau = statut négatif du plugin, délai dépassé, 502/503/504, ou réponse
  illisible (page de connexion d'un wifi) : l'app bascule sur la vérification locale ;
- la synchro est silencieuse et verrouillée. Elle marque « synchronise » après
  ticket_scanned, ou ticket_already_scanned par CET appareil ; « rejete » pour un autre
  refus (compteur affiché) ; un 403 garde le billet « en_attente » et arrête la synchro.

DEUX PANNES SIMULÉES PAR LE BANC :
- banc.passer_en_mode_avion() : plus de réseau du tout (navigator.onLine faux, événement
  offline, requêtes en échec). Les pages de l'app se chargent quand même, comme les
  fichiers locaux du téléphone.
- banc.couper_le_serveur() : le téléphone a du réseau, le serveur ne répond pas.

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
    STATUT_ANNULE,
    STATUT_NON_SCANNE,
    STATUT_SCANNE,
    attendre_le_statut_du_billet,
    banc,
    billetterie_du_banc,
    changer_le_billet_en_base,
    lire_le_billet,
    serveur_du_banc,
)


# Famille de tests : `make e2e scan` (liste : make help, ou pytest.ini).
# / Test family: `make e2e scan`.
pytestmark = [pytest.mark.scan]

# Le délai des requêtes de l'app est de 8 s (spec, J6). Le serveur simulé répond après
# 10 s : l'app doit abandonner avant.
# / The app's request timeout is 8 s; the simulated server answers after 10 s.
DELAI_DU_SERVEUR_LENT_EN_MS = 10_000

# Un QR qui n'est pas un billet : refusé, sans réseau comme avec.
# / A QR that is not a ticket.
QR_QUI_N_EST_PAS_UN_BILLET = "ceci-n-est-pas-un-billet"


def verifier_l_ecran_valide_hors_ligne(banc):
    """
    L'écran de retour dit « valide » et « hors ligne » (titre, ou pastille de la
    maquette 08-scan-valide-hors-ligne.html), jamais « refusé ».
    / The feedback screen says « valid » and « offline », never « refused ».
    """
    banc.attendre_l_ecran_de_retour()
    expect(banc.ecran_de_retour()).to_contain_text(re.compile("valide", re.IGNORECASE))
    expect(banc.ecran_de_retour()).to_contain_text(
        re.compile("hors ligne", re.IGNORECASE)
    )
    expect(banc.titre_du_retour()).not_to_contain_text(
        re.compile("refus", re.IGNORECASE)
    )


def attendre_l_etat_du_billet_hors_ligne(
    banc, uuid_du_billet, etat_attendu, delai_ms=20_000
):
    """
    Attend que l'app range ce billet hors ligne dans cet état (en_attente, synchronise,
    rejete), lu par sa fonction lireLesBilletsHorsLigne (db.js).
    / Waits until the app stores this offline ticket in the given state.
    """
    banc.page.wait_for_function(
        """([uuid, etat]) => lireLesBilletsHorsLigne().then(
               (billets) => billets.some((b) => b.uuid === uuid && b.etat === etat))""",
        arg=[uuid_du_billet, etat_attendu],
        timeout=delai_ms,
        polling=500,
    )


def accepter_un_billet_en_mode_avion(banc, billetterie_du_banc, qr_du_billet):
    """
    Scanner ouvert avec du réseau, puis mode avion, puis billet présenté : accepté
    « hors ligne ». Attend que l'écran vert se ferme et que la caméra reparte.
    / Scanner opened online, airplane mode, ticket accepted offline.
    """
    banc.passer_en_mode_avion()
    banc.presenter_un_qr(qr_du_billet)
    verifier_l_ecran_valide_hors_ligne(banc)
    expect(banc.ecran_de_retour()).to_be_hidden(timeout=6_000)
    banc.attendre_que_l_app_attende_un_qr(delai_ms=5_000)


# ---------------------------------------------------------------------------
# Accepté hors ligne / Accepted offline
# ---------------------------------------------------------------------------


def test_en_mode_avion_un_billet_valide_est_accepte_puis_synchronise_au_retour_du_reseau(
    banc, billetterie_du_banc, django_db_blocker
):
    """
    Sans réseau, un billet à la signature valide est accepté (« valide, hors ligne »)
    et gardé en attente : le serveur ne le voit pas. Au retour du réseau, la synchro
    l'envoie : il passe « scanné » en base, par CET appareil.
    / Offline-accepted ticket, synced when the network comes back.
    """
    banc.ouvrir_le_scanner_de_l_evenement(billetterie_du_banc)
    accepter_un_billet_en_mode_avion(
        banc, billetterie_du_banc, billetterie_du_banc.qr_valide_1
    )
    statut_hors_ligne, _appareil = lire_le_billet(
        django_db_blocker, billetterie_du_banc.uuid_valide_1
    )
    assert statut_hors_ligne == STATUT_NON_SCANNE

    banc.quitter_le_mode_avion()

    statut_apres_la_synchro = attendre_le_statut_du_billet(
        django_db_blocker, billetterie_du_banc.uuid_valide_1, STATUT_SCANNE, secondes=30
    )
    assert statut_apres_la_synchro == STATUT_SCANNE
    _statut, appareil_qui_a_scanne = lire_le_billet(
        django_db_blocker, billetterie_du_banc.uuid_valide_1
    )
    assert appareil_qui_a_scanne == billetterie_du_banc.uuid_de_l_appareil


def test_en_mode_avion_un_billet_deja_accepte_par_cet_appareil_est_refuse(
    banc, billetterie_du_banc
):
    """
    Hors ligne, un billet déjà accepté par cet appareil est refusé quand il revient
    plus tard (un autre QR a été lu entre-temps), avec la raison « déjà scanné sur cet
    appareil ».
    / Offline, a ticket already accepted by this device is refused later.
    """
    banc.ouvrir_le_scanner_de_l_evenement(billetterie_du_banc)
    accepter_un_billet_en_mode_avion(
        banc, billetterie_du_banc, billetterie_du_banc.qr_valide_2
    )

    # Un autre QR lu entre-temps : le billet n'est plus « encore devant la caméra ».
    # / Another QR read meanwhile: the ticket is no longer « still in front of the camera ».
    banc.presenter_un_qr(QR_QUI_N_EST_PAS_UN_BILLET)
    banc.attendre_l_ecran_de_retour()
    banc.toucher_l_ecran_de_retour()

    banc.presenter_un_qr(billetterie_du_banc.qr_valide_2)

    banc.attendre_l_ecran_de_retour()
    expect(banc.titre_du_retour()).to_have_text("REFUSÉ", use_inner_text=True)
    expect(banc.details_du_retour()).to_contain_text("déjà scanné sur cet appareil")


def test_l_ecran_de_scan_rouvert_en_mode_avion_scanne_hors_ligne(
    banc, billetterie_du_banc
):
    """
    L'écran de scan est rouvert sans réseau (l'app redémarre au milieu de la soirée) :
    il affiche l'événement choisi, et un billet valide est accepté hors ligne.
    / The scan screen reopened offline shows the event and accepts tickets offline.
    """
    banc.appairer(billetterie_du_banc.url_d_appairage)
    banc.choisir_l_evenement(billetterie_du_banc.nom_de_l_evenement)
    banc.passer_en_mode_avion()

    banc.ouvrir("scanner.html")

    expect(banc.page.locator("body")).to_contain_text(
        billetterie_du_banc.nom_de_l_evenement, timeout=10_000
    )
    banc.demarrer_le_scan()
    banc.presenter_un_qr(billetterie_du_banc.qr_valide_1)
    verifier_l_ecran_valide_hors_ligne(banc)


# ---------------------------------------------------------------------------
# Panne pendant un scan en ligne (§7) / Outage during an online scan
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("code_de_panne", ["-1", "-2", "-3"])
def test_serveur_injoignable_le_scan_bascule_sur_la_verification_locale(
    banc, billetterie_du_banc, django_db_blocker, code_de_panne
):
    """
    Le téléphone a du réseau (navigator.onLine vrai) mais la requête échoue avec un
    statut négatif du plugin (-1 erreur, -2 TLS, -3 hôte introuvable). L'app bascule
    sur la vérification locale : « valide, hors ligne ». Le serveur n'a rien vu.
    / Negative plugin status while online: local verification.
    """
    banc.ouvrir_le_scanner_de_l_evenement(billetterie_du_banc)
    banc.couper_le_serveur(code_de_panne)

    banc.presenter_un_qr(billetterie_du_banc.qr_valide_1)

    verifier_l_ecran_valide_hors_ligne(banc)
    statut_en_base, _appareil = lire_le_billet(
        django_db_blocker, billetterie_du_banc.uuid_valide_1
    )
    assert statut_en_base == STATUT_NON_SCANNE


def test_un_502_du_serveur_bascule_sur_la_verification_locale(
    banc, billetterie_du_banc
):
    """§7 : un 502 (proxy sans serveur derrière) compte comme une panne réseau."""
    banc.ouvrir_le_scanner_de_l_evenement(billetterie_du_banc)
    banc.forcer_une_reponse(
        "/scan/ticket/", 502, corps="Bad Gateway", type_de_contenu="text/html"
    )

    banc.presenter_un_qr(billetterie_du_banc.qr_valide_1)

    verifier_l_ecran_valide_hors_ligne(banc)


def test_une_page_de_connexion_wifi_en_200_bascule_sur_la_verification_locale(
    banc, billetterie_du_banc
):
    """
    §7 : un wifi à page de connexion répond 200 avec du HTML au lieu du JSON du
    serveur. La réponse est illisible : l'app bascule sur la vérification locale.
    / A captive portal answers 200 HTML: unreadable answer, local verification.
    """
    banc.ouvrir_le_scanner_de_l_evenement(billetterie_du_banc)
    banc.forcer_une_reponse(
        "/scan/ticket/",
        200,
        corps="<html><body>Connectez-vous au wifi du lieu</body></html>",
        type_de_contenu="text/html",
    )

    banc.presenter_un_qr(billetterie_du_banc.qr_valide_1)

    verifier_l_ecran_valide_hors_ligne(banc)


def test_serveur_trop_lent_le_scan_bascule_sur_la_verification_locale_apres_8_secondes(
    banc, billetterie_du_banc, django_db_blocker
):
    """
    J6 et §7 : chaque requête a un délai de 8 s. Un serveur qui répond après 10 s compte
    comme une panne : l'app bascule sur la vérification locale.
    / Every request has an 8 s timeout; a 10 s server counts as an outage.
    """
    banc.ouvrir_le_scanner_de_l_evenement(billetterie_du_banc)
    banc.ralentir_le_serveur(DELAI_DU_SERVEUR_LENT_EN_MS)

    banc.presenter_un_qr(billetterie_du_banc.qr_valide_1)

    expect(banc.ecran_de_retour()).to_contain_text(
        re.compile("hors ligne", re.IGNORECASE), timeout=15_000
    )

    # Le relais envoie quand même la requête après 10 s, comme un vrai réseau lent : le
    # serveur scanne le billet. On attend ce scan tardif avant le nettoyage des données.
    # / The relay still sends the request after 10 s; wait for that late scan.
    attendre_le_statut_du_billet(
        django_db_blocker, billetterie_du_banc.uuid_valide_1, STATUT_SCANNE, secondes=20
    )


# ---------------------------------------------------------------------------
# Synchro (§7) / Sync
# ---------------------------------------------------------------------------


def test_la_synchro_d_un_billet_annule_entre_temps_le_rejette_et_affiche_le_compteur(
    banc, billetterie_du_banc, django_db_blocker
):
    """
    Un billet accepté hors ligne est annulé dans l'admin avant la synchro. Le serveur
    refuse (ticket_canceled) : le billet passe « rejete » et le portier voit
    « 1 billet hors ligne refusé par le serveur ».
    / A ticket cancelled before sync is rejected and counted.
    """
    banc.ouvrir_le_scanner_de_l_evenement(billetterie_du_banc)
    accepter_un_billet_en_mode_avion(
        banc, billetterie_du_banc, billetterie_du_banc.qr_valide_1
    )
    changer_le_billet_en_base(
        django_db_blocker, billetterie_du_banc.uuid_valide_1, STATUT_ANNULE
    )

    banc.quitter_le_mode_avion()

    attendre_l_etat_du_billet_hors_ligne(
        banc, billetterie_du_banc.uuid_valide_1, "rejete"
    )
    expect(banc.page.locator("body")).to_contain_text(
        "1 billet hors ligne refusé", timeout=10_000
    )


def test_la_synchro_d_un_billet_deja_scanne_par_cet_appareil_le_marque_synchronise(
    banc, billetterie_du_banc, django_db_blocker
):
    """
    Le serveur a déjà reçu ce billet de CET appareil (requête partie juste avant la
    panne). La synchro reçoit ticket_already_scanned avec scanned_by = cet appareil :
    le billet passe « synchronise », sans compteur de refus.
    / Already scanned by this very device: marked synced, not rejected.
    """
    banc.ouvrir_le_scanner_de_l_evenement(billetterie_du_banc)
    accepter_un_billet_en_mode_avion(
        banc, billetterie_du_banc, billetterie_du_banc.qr_valide_1
    )
    changer_le_billet_en_base(
        django_db_blocker,
        billetterie_du_banc.uuid_valide_1,
        STATUT_SCANNE,
        uuid_de_l_appareil_qui_scanne=billetterie_du_banc.uuid_de_l_appareil,
    )

    banc.quitter_le_mode_avion()

    attendre_l_etat_du_billet_hors_ligne(
        banc, billetterie_du_banc.uuid_valide_1, "synchronise"
    )
    expect(banc.page.locator("body")).not_to_contain_text("hors ligne refusé")


def test_un_403_pendant_la_synchro_garde_le_billet_en_attente(
    banc, billetterie_du_banc, django_db_blocker
):
    """
    §7 : la synchro reçoit 403 (clé refusée, ou pare-feu). Le billet reste
    « en_attente », la clé reste dans l'app, et l'app propose de refaire l'appairage.
    Quand le 403 cesse et que le réseau revient, le billet part enfin.
    Le 403 est imposé par le banc : une clé révoquée ne peut pas être rétablie
    (rest_framework_api_key l'interdit), et un pare-feu répond aussi 403.
    / A 403 during sync keeps the ticket pending; it is sent once the 403 stops.
    """
    banc.ouvrir_le_scanner_de_l_evenement(billetterie_du_banc)
    accepter_un_billet_en_mode_avion(
        banc, billetterie_du_banc, billetterie_du_banc.qr_valide_1
    )
    banc.forcer_une_reponse(
        "/scan/ticket/", 403, corps='{"detail": "Invalid API key."}'
    )

    banc.quitter_le_mode_avion()

    expect(
        banc.page.get_by_text(re.compile("appairage", re.IGNORECASE)).first
    ).to_be_visible(timeout=15_000)
    attendre_l_etat_du_billet_hors_ligne(
        banc, billetterie_du_banc.uuid_valide_1, "en_attente"
    )
    assert banc.requetes_vers("/scan/ticket/"), "La synchro n'est pas partie."
    assert banc.page.evaluate("() => localStorage.getItem('apiKey')")
    statut_en_base, _appareil = lire_le_billet(
        django_db_blocker, billetterie_du_banc.uuid_valide_1
    )
    assert statut_en_base == STATUT_NON_SCANNE

    banc.regler_le_banc("/__banc__/forcer?effacer=1")
    banc.passer_en_mode_avion()
    banc.quitter_le_mode_avion()

    assert (
        attendre_le_statut_du_billet(
            django_db_blocker,
            billetterie_du_banc.uuid_valide_1,
            STATUT_SCANNE,
            secondes=30,
        )
        == STATUT_SCANNE
    )


def test_la_synchro_verrouillee_n_envoie_jamais_deux_fois_le_meme_billet(
    banc, billetterie_du_banc, django_db_blocker
):
    """
    Deux billets acceptés hors ligne. Le réseau revient, avec un serveur lent (1,5 s),
    et l'événement « online » arrive trois fois de suite : trois synchros veulent partir
    en même temps. Le verrou n'en laisse passer qu'une : chaque billet est envoyé une
    seule fois.
    / Three concurrent sync triggers; the lock sends each ticket exactly once.
    """
    banc.ouvrir_le_scanner_de_l_evenement(billetterie_du_banc)
    accepter_un_billet_en_mode_avion(
        banc, billetterie_du_banc, billetterie_du_banc.qr_valide_1
    )
    banc.presenter_un_qr(billetterie_du_banc.qr_valide_2)
    verifier_l_ecran_valide_hors_ligne(banc)
    banc.ralentir_le_serveur(1_500)
    banc.effacer_le_journal_des_requetes()

    banc.quitter_le_mode_avion()
    banc.page.evaluate(
        """() => {
            window.dispatchEvent(new Event('online'));
            window.dispatchEvent(new Event('online'));
        }"""
    )

    for uuid_du_billet in (
        billetterie_du_banc.uuid_valide_1,
        billetterie_du_banc.uuid_valide_2,
    ):
        assert (
            attendre_le_statut_du_billet(
                django_db_blocker, uuid_du_billet, STATUT_SCANNE, secondes=30
            )
            == STATUT_SCANNE
        )
    # Laisse arriver un éventuel envoi en double. / Let a possible duplicate arrive.
    banc.page.wait_for_timeout(4_000)

    envois_de_scan = banc.requetes_vers("/scan/ticket/")
    corps_envoyes = [envoi["corps"] for envoi in envois_de_scan]
    assert len(envois_de_scan) == 2, f"Envois : {corps_envoyes}"
    assert len(set(corps_envoyes)) == 2
