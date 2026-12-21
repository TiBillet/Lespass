"""
tests/pytest/test_reprise_de_solde_api.py
L'API de la borne de reprise de solde : authentification par clé LaBoutik, réponses
HTTP, absence de CSV, entrée invalide, limite de débit, journalisation.
/ The balance takeover kiosk API: LaBoutik key auth, HTTP answers, missing CSV,
invalid input, throttle, logging.

LOCALISATION : tests/pytest/test_reprise_de_solde_api.py

Spec : TECH_DOC/SESSIONS/REPRISE_SOLDE/SPEC.md §5.5-5.6.

Le métier (laboutik/reprise_de_solde.py) est testé à part
(test_reprise_de_solde_ecriture.py) : ici il est remplacé par des doublures, pour ne
tester que la couche HTTP. Chaque test crée son propre terminal et sa propre clé :
le compteur de la limite de débit (par clé) repart donc de zéro, sans vider le cache.
/ Business logic is mocked here; each test has its own key, so the throttle counter
starts at zero without clearing the cache.
"""

import logging
import uuid as uuid_module
from datetime import datetime

import pytest
from django.test import Client as DjangoClient
from django_tenants.utils import tenant_context

from AuthBillet.models import TermUser, TibilletUser
from BaseBillet.models import LaBoutikAPIKey
from Customers.models import Client as TenantClient
from laboutik import views_reprise_de_solde
from laboutik.reprise_de_solde import (
    EtatDeLAncienneCarte,
    RepriseRefusee,
    ResultatDeReprise,
)

URL_CONSULTER = "/laboutik/reprise-solde/consulter/"
URL_REPRENDRE = "/laboutik/reprise-solde/reprendre/"
ANCIEN_UID = "0119107C37"
TAG_CARTE_TIBILLET = "4B14E7EA"


@pytest.fixture
def lieu():
    return TenantClient.objects.get(schema_name="lespass")


@pytest.fixture
def client_http():
    return DjangoClient(HTTP_HOST="lespass.tibillet.localhost")


@pytest.fixture
def en_tete_de_la_borne(lieu):
    """
    La clé d'API d'un terminal LaBoutik, comme après l'appairage par code PIN.
    / The API key of a LaBoutik terminal, as after PIN pairing.
    """
    with tenant_context(lieu):
        email_synthetique = f"{uuid_module.uuid4()}@terminals.local"
        terminal = TermUser.objects.create(
            email=email_synthetique,
            username=email_synthetique,
            first_name="Borne de reprise",
            terminal_role=TibilletUser.ROLE_LABOUTIK,
        )
        _objet_de_la_cle, cle = LaBoutikAPIKey.objects.create_key(
            name=f"borne-reprise-{uuid_module.uuid4()}",
            user=terminal,
        )
    return {"HTTP_AUTHORIZATION": f"Api-Key {cle}"}


@pytest.fixture
def csv_present(tmp_path, monkeypatch):
    chemin = tmp_path / "lespass.csv"
    chemin.write_text("N° Carte;Solde actuel\n", encoding="utf-8")
    monkeypatch.setattr(views_reprise_de_solde, "chemin_du_csv_du_lieu", lambda: chemin)
    return chemin


@pytest.fixture
def csv_absent(tmp_path, monkeypatch):
    chemin = tmp_path / "absent.csv"
    monkeypatch.setattr(views_reprise_de_solde, "chemin_du_csv_du_lieu", lambda: chemin)
    return chemin


@pytest.mark.django_db
def test_consulter_sans_cle_est_refuse(client_http, csv_present):
    reponse = client_http.post(
        URL_CONSULTER, {"ancien_uid": ANCIEN_UID}, content_type="application/json"
    )
    assert reponse.status_code in (401, 403)


@pytest.mark.django_db
def test_consulter_une_carte_a_reprendre_rend_le_montant(
    client_http, en_tete_de_la_borne, csv_present, monkeypatch
):
    anciens_uid_recus = []

    def etat_simule(ancien_uid):
        anciens_uid_recus.append(ancien_uid)
        return EtatDeLAncienneCarte(statut="a_reprendre", montant_en_centimes=2350)

    monkeypatch.setattr(views_reprise_de_solde, "etat_de_l_ancienne_carte", etat_simule)

    reponse = client_http.post(
        URL_CONSULTER,
        {"ancien_uid": " 0119107c37 "},
        content_type="application/json",
        **en_tete_de_la_borne,
    )

    assert reponse.status_code == 200
    assert reponse.json()["statut"] == "a_reprendre"
    assert reponse.json()["montant_en_centimes"] == 2350
    # L'identifiant est normalisé avant d'arriver au métier.
    # / The id is normalized before reaching the business code.
    assert anciens_uid_recus == [ANCIEN_UID]


@pytest.mark.django_db
def test_consulter_une_carte_deja_reprise_rend_la_date_et_la_carte(
    client_http, en_tete_de_la_borne, csv_present, monkeypatch
):
    monkeypatch.setattr(
        views_reprise_de_solde,
        "etat_de_l_ancienne_carte",
        lambda ancien_uid: EtatDeLAncienneCarte(
            statut="deja_reprise",
            date_de_reprise=datetime(2026, 12, 21, 14, 30),
            numero_de_la_carte_creditee="4B14E7EA",
        ),
    )

    reponse = client_http.post(
        URL_CONSULTER,
        {"ancien_uid": ANCIEN_UID},
        content_type="application/json",
        **en_tete_de_la_borne,
    )

    assert reponse.status_code == 200
    assert reponse.json()["statut"] == "deja_reprise"
    assert reponse.json()["date_de_reprise"].startswith("2026-12-21T14:30")
    assert reponse.json()["numero_de_la_carte_creditee"] == "4B14E7EA"


@pytest.mark.django_db
def test_reprendre_rend_le_nouveau_solde(
    client_http, en_tete_de_la_borne, csv_present, monkeypatch
):
    appels_recus = []

    def reprise_simulee(ancien_uid, tag_id, ip):
        appels_recus.append((ancien_uid, tag_id))
        return ResultatDeReprise(
            montant_en_centimes=2350,
            numero_de_la_carte="4B14E7EA",
            nouveau_solde_tlf_en_centimes=4100,
            uuid_de_la_vente=str(uuid_module.uuid4()),
        )

    monkeypatch.setattr(views_reprise_de_solde, "reprendre_le_solde", reprise_simulee)

    reponse = client_http.post(
        URL_REPRENDRE,
        {"ancien_uid": ANCIEN_UID, "tag_id": "4b14e7ea"},
        content_type="application/json",
        **en_tete_de_la_borne,
    )

    assert reponse.status_code == 200
    assert reponse.json() == {
        "statut": "reprise_faite",
        "montant_en_centimes": 2350,
        "numero_de_la_carte": "4B14E7EA",
        "nouveau_solde_tlf_en_centimes": 4100,
    }
    assert appels_recus == [(ANCIEN_UID, TAG_CARTE_TIBILLET)]


@pytest.mark.django_db
def test_reprendre_une_carte_deja_reprise_rend_409_deja_reprise(
    client_http, en_tete_de_la_borne, csv_present, monkeypatch
):
    def reprise_refusee(ancien_uid, tag_id, ip):
        raise RepriseRefusee("deja_reprise")

    monkeypatch.setattr(views_reprise_de_solde, "reprendre_le_solde", reprise_refusee)

    reponse = client_http.post(
        URL_REPRENDRE,
        {"ancien_uid": ANCIEN_UID, "tag_id": TAG_CARTE_TIBILLET},
        content_type="application/json",
        **en_tete_de_la_borne,
    )

    assert reponse.status_code == 409
    assert reponse.json() == {"statut": "deja_reprise"}


@pytest.mark.django_db
def test_sans_csv_consulter_rend_404(client_http, en_tete_de_la_borne, csv_absent):
    reponse = client_http.post(
        URL_CONSULTER,
        {"ancien_uid": ANCIEN_UID},
        content_type="application/json",
        **en_tete_de_la_borne,
    )
    assert reponse.status_code == 404


@pytest.mark.django_db
def test_sans_csv_reprendre_rend_404(client_http, en_tete_de_la_borne, csv_absent):
    reponse = client_http.post(
        URL_REPRENDRE,
        {"ancien_uid": ANCIEN_UID, "tag_id": TAG_CARTE_TIBILLET},
        content_type="application/json",
        **en_tete_de_la_borne,
    )
    assert reponse.status_code == 404


@pytest.mark.django_db
@pytest.mark.parametrize(
    "ancien_uid_mal_forme", ["0119107C3", "0119107C37A", "ZZZZZZZZZZ", ""]
)
def test_un_ancien_uid_mal_forme_rend_400(
    client_http, en_tete_de_la_borne, csv_present, ancien_uid_mal_forme
):
    reponse = client_http.post(
        URL_CONSULTER,
        {"ancien_uid": ancien_uid_mal_forme},
        content_type="application/json",
        **en_tete_de_la_borne,
    )
    assert reponse.status_code == 400


@pytest.mark.django_db
def test_au_dela_de_20_appels_par_minute_la_cle_est_freinee(
    client_http, en_tete_de_la_borne, csv_present, monkeypatch
):
    monkeypatch.setattr(
        views_reprise_de_solde,
        "etat_de_l_ancienne_carte",
        lambda ancien_uid: EtatDeLAncienneCarte(statut="inconnue"),
    )

    codes_des_reponses = []
    for _numero_de_l_appel in range(21):
        reponse = client_http.post(
            URL_CONSULTER,
            {"ancien_uid": ANCIEN_UID},
            content_type="application/json",
            **en_tete_de_la_borne,
        )
        codes_des_reponses.append(reponse.status_code)

    assert codes_des_reponses[:20] == [200] * 20
    assert codes_des_reponses[20] == 429


@pytest.mark.django_db
def test_consulter_une_carte_inconnue_journalise_un_avertissement(
    client_http, en_tete_de_la_borne, csv_present, monkeypatch, caplog
):
    monkeypatch.setattr(
        views_reprise_de_solde,
        "etat_de_l_ancienne_carte",
        lambda ancien_uid: EtatDeLAncienneCarte(statut="inconnue"),
    )

    with caplog.at_level(logging.WARNING):
        reponse = client_http.post(
            URL_CONSULTER,
            {"ancien_uid": ANCIEN_UID},
            content_type="application/json",
            **en_tete_de_la_borne,
        )

    assert reponse.status_code == 200
    assert reponse.json()["statut"] == "inconnue"
    assert f"ancienne carte inconnue {ANCIEN_UID}" in caplog.text


@pytest.mark.django_db
def test_au_dela_de_30_cartes_inconnues_par_heure_la_borne_est_bloquee(
    client_http, en_tete_de_la_borne, csv_present, monkeypatch
):
    """
    Les identifiants des anciennes cartes se suivent : une clé volée pourrait les
    balayer. Une vraie borne ne voit presque jamais de carte inconnue : au-delà de 30
    par heure, la clé est bloquée, même pour une carte connue.
    / Old card ids are grouped: beyond 30 unknown cards per hour, the key is blocked.
    """
    # La limite de 20 appels par minute est levée : on teste l'autre garde.
    # / The 20/min throttle is lifted: we test the other guard.
    monkeypatch.setattr(
        views_reprise_de_solde.RepriseDeSoldeThrottle, "rate", "1000/min"
    )
    monkeypatch.setattr(
        views_reprise_de_solde,
        "etat_de_l_ancienne_carte",
        lambda ancien_uid: EtatDeLAncienneCarte(statut="inconnue"),
    )
    for _numero_de_l_essai in range(30):
        reponse = client_http.post(
            URL_CONSULTER,
            {"ancien_uid": ANCIEN_UID},
            content_type="application/json",
            **en_tete_de_la_borne,
        )
        assert reponse.status_code == 200

    monkeypatch.setattr(
        views_reprise_de_solde,
        "etat_de_l_ancienne_carte",
        lambda ancien_uid: EtatDeLAncienneCarte(
            statut="a_reprendre", montant_en_centimes=2350
        ),
    )
    reponse_de_consulter = client_http.post(
        URL_CONSULTER,
        {"ancien_uid": ANCIEN_UID},
        content_type="application/json",
        **en_tete_de_la_borne,
    )
    reponse_de_reprendre = client_http.post(
        URL_REPRENDRE,
        {"ancien_uid": ANCIEN_UID, "tag_id": TAG_CARTE_TIBILLET},
        content_type="application/json",
        **en_tete_de_la_borne,
    )

    assert reponse_de_consulter.status_code == 429
    assert reponse_de_consulter.json() == {"statut": "trop_de_cartes_inconnues"}
    assert reponse_de_reprendre.status_code == 429


@pytest.mark.django_db
def test_une_carte_connue_ne_compte_pas_comme_inconnue(
    client_http, en_tete_de_la_borne, csv_present, monkeypatch
):
    monkeypatch.setattr(
        views_reprise_de_solde.RepriseDeSoldeThrottle, "rate", "1000/min"
    )
    monkeypatch.setattr(
        views_reprise_de_solde,
        "etat_de_l_ancienne_carte",
        lambda ancien_uid: EtatDeLAncienneCarte(
            statut="a_reprendre", montant_en_centimes=2350
        ),
    )
    codes_des_reponses = []
    for _numero_de_l_essai in range(35):
        reponse = client_http.post(
            URL_CONSULTER,
            {"ancien_uid": ANCIEN_UID},
            content_type="application/json",
            **en_tete_de_la_borne,
        )
        codes_des_reponses.append(reponse.status_code)

    assert codes_des_reponses == [200] * 35


@pytest.mark.django_db
def test_une_carte_au_solde_nul_ne_compte_pas_comme_inconnue(
    client_http, en_tete_de_la_borne, csv_present, monkeypatch
):
    # Une ancienne carte présente dans l'export avec 0,00 € est CONNUE : elle répond
    # « solde_nul » et ne rapproche pas la borne du blocage. L'export compte beaucoup
    # de cartes à zéro.
    # / A known card with a zero balance answers "solde_nul" and is not counted.
    monkeypatch.setattr(
        views_reprise_de_solde.RepriseDeSoldeThrottle, "rate", "1000/min"
    )
    monkeypatch.setattr(
        views_reprise_de_solde,
        "etat_de_l_ancienne_carte",
        lambda ancien_uid: EtatDeLAncienneCarte(
            statut="solde_nul", montant_en_centimes=0
        ),
    )
    statuts_des_reponses = []
    for _numero_de_l_essai in range(35):
        reponse = client_http.post(
            URL_CONSULTER,
            {"ancien_uid": ANCIEN_UID},
            content_type="application/json",
            **en_tete_de_la_borne,
        )
        statuts_des_reponses.append((reponse.status_code, reponse.json()["statut"]))

    assert statuts_des_reponses == [(200, "solde_nul")] * 35
