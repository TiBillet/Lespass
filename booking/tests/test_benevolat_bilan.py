"""
Tests du « Bilan des heures » du bénévolat : le calcul, la page et le CSV.
/ Tests of the volunteering "Hours report": computation, page and CSV.

LOCALISATION : booking/tests/test_benevolat_bilan.py

Code testé / Tested code : booking/bilan_benevolat.py,
Administration/admin/benevolat.py (PlanningBenevoleAdmin.bilan et bilan_csv)

Les données du bilan sont posées en 2004 : une année passée (tous les créneaux sont
terminés) où la base de dev n'a pas d'autre bénévolat. Elles sont supprimées à la fin.
/ Report data lives in 2004: a past year with no other volunteering in the dev DB.

Lancement / Run:
    docker exec -w /DjangoFiles lespass_django poetry run pytest booking/tests/test_benevolat_bilan.py -v
"""

import datetime
import uuid
import zoneinfo

import pytest
from django_tenants.utils import schema_context

TEST_PREFIX = "[test_benevolat_bilan]"
TENANT_SCHEMA = "lespass"
ANNEE_DU_BILAN = 2004


# ---------------------------------------------------------------------------
# Fonctions pures (sans base) / Pure functions (no database)
# ---------------------------------------------------------------------------


def test_un_creneau_de_nuit_dure_trois_heures():
    """21:00 → 00:00 finit le lendemain : 3 h, pas -21 h."""
    from booking.bilan_benevolat import duree_du_creneau_en_minutes
    from booking.models import BesoinBenevole

    creneau_de_nuit = BesoinBenevole(
        date=datetime.date(2004, 3, 5),
        heure_debut=datetime.time(21),
        heure_fin=datetime.time(0),
    )

    assert (
        duree_du_creneau_en_minutes(creneau_de_nuit, zoneinfo.ZoneInfo("Europe/Paris"))
        == 180
    )


def test_un_creneau_toute_la_journee_compte_sept_heures():
    from booking.bilan_benevolat import duree_du_creneau_en_minutes
    from booking.models import BesoinBenevole

    journee = BesoinBenevole(date=datetime.date(2004, 3, 6))

    assert (
        duree_du_creneau_en_minutes(journee, zoneinfo.ZoneInfo("Europe/Paris"))
        == 7 * 60
    )


def test_les_heures_pour_le_tableur_sont_des_decimales_a_la_francaise():
    from booking.bilan_benevolat import heures_pour_le_tableur

    assert heures_pour_le_tableur(90) == "1,5"
    assert heures_pour_le_tableur(180) == "3"
    assert heures_pour_le_tableur(20) == "0,33"


def test_les_heures_pour_l_ecran():
    from booking.bilan_benevolat import heures_pour_l_ecran

    assert heures_pour_l_ecran(90) == "1 h 30"
    assert heures_pour_l_ecran(180) == "3 h"
    assert heures_pour_l_ecran(5) == "0 h 05"


# ---------------------------------------------------------------------------
# Données en base / Database data
# ---------------------------------------------------------------------------


@pytest.fixture
def benevolat_de_2004(test_calendar):
    """
    Mars 2004 :
    - bar 18h–21h (3 h) : Alice et Bruno → 6 h
    - bar 21h–00h (3 h) : Alice → 3 h
    - ménage toute la journée (7 h) : Alice → 7 h
    Avril 2004 :
    - bar 10h–12h (2 h) : Chloé → 2 h

    Attendu / Expected :
    - mars, bar : 2 personnes, 9 h ; mars, ménage : 1 personne, 7 h ;
      mars, toutes les tâches : 2 personnes, 16 h
    - avril, bar : 1 personne, 2 h
    - l'année : 3 personnes, 18 h, 4 créneaux
    """
    from AuthBillet.models import TibilletUser
    from booking.models import (
        BesoinBenevole,
        InscriptionBenevole,
        PlanningBenevole,
        TacheBenevole,
    )

    with schema_context(TENANT_SCHEMA):
        suffixe = uuid.uuid4().hex[:8]
        planning = PlanningBenevole.objects.create(
            name=f"{TEST_PREFIX} {suffixe}",
            slug=f"test-bilan-{suffixe}",
            calendrier=test_calendar,
        )
        bar = TacheBenevole.objects.create(name=f"{TEST_PREFIX} bar {suffixe}")
        menage = TacheBenevole.objects.create(name=f"{TEST_PREFIX} menage {suffixe}")

        personnes = {}
        for prenom in ["alice", "bruno", "chloe"]:
            email = f"{prenom}{suffixe}@mock.test"
            personnes[prenom] = TibilletUser.objects.create(
                email=email,
                username=email,
                first_name=prenom.capitalize(),
                last_name="Bilantest",
            )

        bar_du_soir = BesoinBenevole.objects.create(
            planning=planning,
            tache=bar,
            date=datetime.date(2004, 3, 5),
            heure_debut=datetime.time(18),
            heure_fin=datetime.time(21),
        )
        bar_de_nuit = BesoinBenevole.objects.create(
            planning=planning,
            tache=bar,
            date=datetime.date(2004, 3, 5),
            heure_debut=datetime.time(21),
            heure_fin=datetime.time(0),
        )
        menage_journee = BesoinBenevole.objects.create(
            planning=planning,
            tache=menage,
            date=datetime.date(2004, 3, 6),
        )
        bar_d_avril = BesoinBenevole.objects.create(
            planning=planning,
            tache=bar,
            date=datetime.date(2004, 4, 10),
            heure_debut=datetime.time(10),
            heure_fin=datetime.time(12),
        )

        InscriptionBenevole.objects.create(besoin=bar_du_soir, user=personnes["alice"])
        InscriptionBenevole.objects.create(besoin=bar_du_soir, user=personnes["bruno"])
        InscriptionBenevole.objects.create(besoin=bar_de_nuit, user=personnes["alice"])
        InscriptionBenevole.objects.create(
            besoin=menage_journee, user=personnes["alice"]
        )
        InscriptionBenevole.objects.create(besoin=bar_d_avril, user=personnes["chloe"])

        yield {"bar": bar, "menage": menage, "personnes": personnes}

        # Le planning emporte ses besoins et leurs inscriptions (CASCADE).
        # / The planning takes its needs and their sign-ups along (CASCADE).
        planning.delete()
        bar.delete()
        menage.delete()
        for personne in personnes.values():
            personne.delete()


def _ligne_de_la_tache(mois, nom_de_la_tache):
    for tache in mois["taches"]:
        if tache["nom"] == nom_de_la_tache:
            return tache
    raise AssertionError(f"Tâche absente du mois : {nom_de_la_tache}")


@pytest.mark.django_db
def test_le_bilan_compte_les_heures_et_les_personnes_differentes(benevolat_de_2004):
    from booking.bilan_benevolat import bilan_du_benevolat

    with schema_context(TENANT_SCHEMA):
        bilan = bilan_du_benevolat(ANNEE_DU_BILAN)

    assert bilan["minutes"] == 18 * 60
    assert bilan["nombre_de_personnes"] == 3
    assert bilan["nombre_de_creneaux"] == 4

    # Du plus récent au plus ancien : avril, puis mars.
    # / Most recent first: April, then March.
    assert [mois["numero"] for mois in bilan["mois"]] == [4, 3]
    avril, mars = bilan["mois"]

    bar_de_mars = _ligne_de_la_tache(mars, benevolat_de_2004["bar"].name)
    assert bar_de_mars["nombre_de_personnes"] == 2
    assert bar_de_mars["minutes"] == 9 * 60
    menage_de_mars = _ligne_de_la_tache(mars, benevolat_de_2004["menage"].name)
    assert menage_de_mars["nombre_de_personnes"] == 1
    assert menage_de_mars["minutes"] == 7 * 60

    # Alice fait trois créneaux en mars : elle ne compte qu'une fois dans le mois.
    # / Alice does three slots in March: she counts once in the month.
    assert mars["nombre_de_personnes"] == 2
    assert mars["minutes"] == 16 * 60

    bar_d_avril = _ligne_de_la_tache(avril, benevolat_de_2004["bar"].name)
    assert bar_d_avril["nombre_de_personnes"] == 1
    assert bar_d_avril["minutes"] == 2 * 60


@pytest.mark.django_db
def test_un_creneau_pas_encore_termine_ne_compte_pas(benevolat_de_2004, test_calendar):
    """
    Un créneau « toute la journée » aujourd'hui finit à minuit ce soir : il n'est
    jamais terminé pendant le test. Il ne doit rien ajouter au bilan de l'année.
    / A whole-day slot today ends at midnight: never finished during the test.
    """
    from django.utils import timezone

    from BaseBillet.models import Configuration
    from booking.bilan_benevolat import bilan_du_benevolat
    from booking.models import BesoinBenevole, InscriptionBenevole

    with schema_context(TENANT_SCHEMA):
        aujourd_hui = timezone.localdate(timezone=Configuration.get_solo().get_tzinfo())
        bilan_avant = bilan_du_benevolat(aujourd_hui.year)

        creneau_du_jour = BesoinBenevole.objects.create(
            planning=benevolat_de_2004["bar"].besoins.first().planning,
            tache=benevolat_de_2004["bar"],
            date=aujourd_hui,
        )
        InscriptionBenevole.objects.create(
            besoin=creneau_du_jour, user=benevolat_de_2004["personnes"]["alice"]
        )

        bilan_apres = bilan_du_benevolat(aujourd_hui.year)

    assert bilan_apres["minutes"] == bilan_avant["minutes"]
    assert bilan_apres["nombre_de_creneaux"] == bilan_avant["nombre_de_creneaux"]


@pytest.mark.django_db
def test_la_page_du_bilan_affiche_les_totaux_sans_nom_ni_email(
    admin_client, benevolat_de_2004
):
    reponse = admin_client.get(
        f"/admin/booking/planningbenevole/bilan/?annee={ANNEE_DU_BILAN}"
    )

    assert reponse.status_code == 200
    html = reponse.content.decode()
    assert 'data-testid="bilan-benevolat-mois-3"' in html
    assert 'data-testid="bilan-benevolat-mois-4"' in html
    assert benevolat_de_2004["bar"].name in html
    assert "16 h" in html
    assert "18 h" in html
    for personne in benevolat_de_2004["personnes"].values():
        assert personne.email not in html
        assert personne.first_name not in html
    assert "Bilantest" not in html


@pytest.mark.django_db
def test_le_csv_du_bilan_donne_une_ligne_par_mois_et_par_tache(
    admin_client, benevolat_de_2004
):
    reponse = admin_client.get(
        f"/admin/booking/planningbenevole/bilan/csv/?annee={ANNEE_DU_BILAN}"
    )

    assert reponse.status_code == 200
    assert (
        reponse["Content-Disposition"]
        == f'attachment; filename="bilan-benevolat-{ANNEE_DU_BILAN}.csv"'
    )
    contenu = reponse.content.decode("utf-8")
    # Le BOM : Excel ouvre le fichier en UTF-8. / The BOM: Excel reads it as UTF-8.
    assert contenu.startswith("﻿")

    lignes = contenu.lstrip("﻿").splitlines()
    assert lignes[0] == "Année;Mois;Tâche;Nombre de personnes;Total d'heures"
    nom_du_bar = benevolat_de_2004["bar"].name
    nom_du_menage = benevolat_de_2004["menage"].name
    # Mars d'abord (du plus ancien au plus récent), puis la ligne du mois.
    # / March first (oldest first), then the month row.
    assert lignes[1:] == [
        f"2004;3;{nom_du_bar};2;9",
        f"2004;3;{nom_du_menage};1;7",
        "2004;3;Toutes les tâches;2;16",
        f"2004;4;{nom_du_bar};1;2",
        "2004;4;Toutes les tâches;1;2",
    ]
    for personne in benevolat_de_2004["personnes"].values():
        assert personne.email not in contenu


@pytest.mark.django_db
def test_une_annee_bricolee_donne_l_annee_en_cours(admin_client):
    from django.utils import timezone

    from BaseBillet.models import Configuration

    with schema_context(TENANT_SCHEMA):
        annee_en_cours = timezone.localdate(
            timezone=Configuration.get_solo().get_tzinfo()
        ).year

    for annee_bricolee in ["abc", "1999", str(annee_en_cours + 1)]:
        reponse = admin_client.get(
            f"/admin/booking/planningbenevole/bilan/?annee={annee_bricolee}"
        )
        assert reponse.status_code == 200
        assert reponse.context["bilan"]["annee"] == annee_en_cours


@pytest.mark.django_db
def test_le_bilan_est_refuse_a_un_compte_qui_n_est_pas_admin(benevolat_de_2004):
    from django.test import Client as DjangoClient

    from AuthBillet.models import TibilletUser

    with schema_context(TENANT_SCHEMA):
        email = f"pasadmin{uuid.uuid4().hex[:8]}@mock.test"
        compte_ordinaire = TibilletUser.objects.create(
            email=email, username=email, is_active=True
        )

    try:
        client = DjangoClient(HTTP_HOST="lespass.tibillet.localhost")
        client.force_login(compte_ordinaire)

        for adresse in [
            f"/admin/booking/planningbenevole/bilan/?annee={ANNEE_DU_BILAN}",
            f"/admin/booking/planningbenevole/bilan/csv/?annee={ANNEE_DU_BILAN}",
        ]:
            reponse = client.get(adresse)
            assert reponse.status_code != 200
            assert benevolat_de_2004["bar"].name not in reponse.content.decode()
    finally:
        with schema_context(TENANT_SCHEMA):
            compte_ordinaire.delete()
