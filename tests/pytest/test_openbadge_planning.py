"""
Les pastilles de badges et leur légende sur le planning public des bénévoles.
/ Badge dots and their legend on the public volunteer planning.

LOCALISATION : tests/pytest/test_openbadge_planning.py

Code testé / Tested code : booking/benevolat.py (badges_des_personnes_inscrites,
case_du_besoin, construire_le_planning), partials besoin.html et zone.html
Spec : TECH_DOC/SESSIONS/OPENBADGE/SPEC.md (§5.8)

La Configuration n'est jamais enregistrée : `configuration_modifiee` la change en mémoire.
Chaque test est marqué `django_db` : transaction annulée à la fin.
/ Configuration changed in memory only. Rolled back.

Lancer / Run : make test ARGS="tests/pytest/test_openbadge_planning.py"
"""

import datetime
from types import SimpleNamespace

import pytest
from django.contrib.auth.models import AnonymousUser
from django.db import connection
from django.test import Client
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from django_tenants.utils import tenant_context

from fabriques_panier import (
    configuration_modifiee,
    creer_utilisateur,
    identifiant_unique,
    taches_celery_enregistrees,
)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _langue_par_defaut_apres_chaque_test():
    from django.utils import translation

    yield
    translation.deactivate()


def planning_avec_un_besoin():
    """Un planning publié et un besoin dans 2 jours. / A published planning, a need in 2 days."""
    from BaseBillet.models import Configuration
    from booking.models import BesoinBenevole, PlanningBenevole, TacheBenevole

    identifiant = identifiant_unique()
    fuseau_du_lieu = Configuration.get_solo().get_tzinfo()
    aujourd_hui = timezone.now().astimezone(fuseau_du_lieu).date()
    planning = PlanningBenevole.objects.create(
        name=f"TEST_badge planning {identifiant}",
        slug=f"test-badge-{identifiant}",
        published=True,
    )
    tache = TacheBenevole.objects.create(name=f"TEST_badge cuisine {identifiant}")
    besoin = BesoinBenevole.objects.create(
        planning=planning,
        tache=tache,
        date=aujourd_hui + datetime.timedelta(days=2),
        heure_debut=datetime.time(18, 0),
        heure_fin=datetime.time(21, 0),
        nombre_souhaite=5,
    )
    return SimpleNamespace(planning=planning, besoin=besoin)


def inscrire_une_personne_avec_un_badge(besoin, badge, prenom="Lucie"):
    from booking.models import InscriptionBenevole
    from openbadge.models import AttributionDeBadge

    personne = creer_utilisateur(prenom=prenom)
    AttributionDeBadge.objects.create(badge=badge, user=personne)
    InscriptionBenevole.objects.create(besoin=besoin, user=personne)
    return personne


def creer_un_badge(couleur="#C62828"):
    from openbadge.models import Badge

    return Badge.objects.create(
        nom=f"TEST_badge {identifiant_unique()}", couleur=couleur
    )


def test_case_du_besoin_porte_les_badges_de_la_personne(tenant):
    from booking.benevolat import construire_le_planning

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        with taches_celery_enregistrees():
            lieu = planning_avec_un_besoin()
            badge_cuisinier = creer_un_badge()
            inscrire_une_personne_avec_un_badge(lieu.besoin, badge_cuisinier)

            zone = construire_le_planning(lieu.planning, AnonymousUser())

    case = zone["jours"][0]["cases"][0]
    assert case["personnes"][0]["badges"] == [badge_cuisinier]
    assert zone["legende_des_badges"] == [badge_cuisinier]


def test_case_sans_badges_si_module_eteint(tenant):
    from booking.benevolat import construire_le_planning

    with tenant_context(tenant), configuration_modifiee(module_openbadge=False):
        with taches_celery_enregistrees():
            lieu = planning_avec_un_besoin()
            inscrire_une_personne_avec_un_badge(lieu.besoin, creer_un_badge())

            zone = construire_le_planning(lieu.planning, AnonymousUser())

    case = zone["jours"][0]["cases"][0]
    assert case["personnes"][0]["badges"] == []
    assert zone["legende_des_badges"] == []


def test_la_page_publique_affiche_la_pastille_et_la_legende(tenant):
    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        with taches_celery_enregistrees():
            lieu = planning_avec_un_besoin()
            badge_cuisinier = creer_un_badge(couleur="#123456")
            inscrire_une_personne_avec_un_badge(lieu.besoin, badge_cuisinier)

            client = Client(
                HTTP_HOST="lespass.tibillet.localhost", HTTP_ACCEPT_LANGUAGE="fr"
            )
            reponse = client.get(f"/booking/benevolat/{lieu.planning.slug}/")

    contenu = reponse.content.decode()
    assert reponse.status_code == 200
    assert 'data-testid="benevolat-pastille-badge"' in contenu
    assert 'data-testid="benevolat-legende-badges"' in contenu
    assert "background-color:#123456" in contenu
    assert badge_cuisinier.nom in contenu


def test_le_nombre_de_requetes_ne_grossit_pas_avec_les_badges(tenant):
    from booking.benevolat import construire_le_planning

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        with taches_celery_enregistrees():
            lieu = planning_avec_un_besoin()
            badge = creer_un_badge()
            inscrire_une_personne_avec_un_badge(lieu.besoin, badge, prenom="Une")

            with CaptureQueriesContext(connection) as requetes_avec_une_personne:
                construire_le_planning(lieu.planning, AnonymousUser())

            for prenom in ["Deux", "Trois", "Quatre"]:
                inscrire_une_personne_avec_un_badge(
                    lieu.besoin, creer_un_badge(), prenom=prenom
                )

            with CaptureQueriesContext(connection) as requetes_avec_quatre_personnes:
                construire_le_planning(lieu.planning, AnonymousUser())

    assert len(requetes_avec_quatre_personnes) == len(requetes_avec_une_personne)
