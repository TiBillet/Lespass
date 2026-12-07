"""
La commande des badges de démonstration (create_openbadge_fixtures).
/ The demo badges command.

LOCALISATION : tests/pytest/test_openbadge_fixtures.py

Code testé / Tested code : openbadge/management/commands/create_openbadge_fixtures.py

S'appuie sur les données de démo du lieu `lespass` (create_booking_fixtures, lancé par
demo_data_v2) : le planning « festival » et ses inscriptions, les comptes d'Arthur et
de Marvin. La Configuration n'est jamais enregistrée : `configuration_modifiee` la change
en mémoire. Chaque test est marqué `django_db` : transaction annulée à la fin.
/ Relies on the `lespass` demo data. Configuration changed in memory only. Rolled back.

Lancer / Run : make test ARGS="tests/pytest/test_openbadge_fixtures.py"
"""

import io

import pytest
from django.core.management import call_command
from django_tenants.utils import tenant_context

from fabriques_panier import configuration_modifiee, taches_celery_enregistrees

pytestmark = pytest.mark.django_db

NOMS_DES_BADGES_DE_DEMO = [
    "Bénévole du festival",
    "Équipe du bar",
    "Adhérent·e",
    "Apprenant·e",
    "Réparateur·rice",
    "Cuisinier·e",
]


def effacer_les_badges_de_demo():
    """
    Part d'un lieu sans badges de démo : la base de dev les contient peut-être déjà.
    Tout est annulé à la fin du test.
    / Start without demo badges (the dev DB may hold them). Rolled back.
    """
    from openbadge.models import AttributionDeBadge, Badge

    badges_de_demo = Badge.objects.filter(nom__in=NOMS_DES_BADGES_DE_DEMO)
    AttributionDeBadge.objects.filter(badge__in=badges_de_demo).delete()
    badges_de_demo.delete()


def test_la_commande_cree_les_badges_les_relie_et_les_donne(tenant):
    from booking.models import InscriptionBenevole, PlanningBenevole
    from openbadge.models import AttributionDeBadge, Badge, DemandeDeBadge

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        effacer_les_badges_de_demo()
        with taches_celery_enregistrees():
            call_command("create_openbadge_fixtures", stdout=io.StringIO())

        noms_des_badges = set(Badge.objects.values_list("nom", flat=True))
        assert set(NOMS_DES_BADGES_DE_DEMO) <= noms_des_badges

        benevole_du_festival = Badge.objects.get(nom="Bénévole du festival")
        planning_du_festival = PlanningBenevole.objects.get(slug="festival")
        assert benevole_du_festival in planning_du_festival.badges_a_donner.all()

        # Chaque bénévole inscrit au festival a reçu le badge (le rattrapage).
        # / Every festival volunteer got the badge (catch-up).
        benevoles_du_festival = set(
            InscriptionBenevole.objects.filter(
                besoin__planning=planning_du_festival
            ).values_list("user_id", flat=True)
        )
        detenteurs = set(
            AttributionDeBadge.objects.filter(badge=benevole_du_festival).values_list(
                "user_id", flat=True
            )
        )
        assert benevoles_du_festival
        assert benevoles_du_festival <= detenteurs

        assert DemandeDeBadge.objects.filter(
            badge__nom="Cuisinier·e",
            user__email="arthur.dent@example.org",
            statut=DemandeDeBadge.EN_ATTENTE,
        ).exists()


def test_la_commande_relancee_ne_cree_rien_de_plus(tenant):
    from openbadge.models import AttributionDeBadge, Badge, DemandeDeBadge

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        effacer_les_badges_de_demo()
        with taches_celery_enregistrees():
            call_command("create_openbadge_fixtures", stdout=io.StringIO())
            nombres_apres_le_premier_lancement = (
                Badge.objects.count(),
                AttributionDeBadge.objects.count(),
                DemandeDeBadge.objects.count(),
            )
            call_command("create_openbadge_fixtures", stdout=io.StringIO())

        nombres_apres_le_second_lancement = (
            Badge.objects.count(),
            AttributionDeBadge.objects.count(),
            DemandeDeBadge.objects.count(),
        )
    assert nombres_apres_le_second_lancement == nombres_apres_le_premier_lancement
