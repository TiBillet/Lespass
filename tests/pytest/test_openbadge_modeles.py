"""
Les modèles de l'app openbadge : le module, les contraintes d'unicité, la couleur.
/ The openbadge models: module flag, uniqueness constraints, colour.

LOCALISATION : tests/pytest/test_openbadge_modeles.py

Code testé / Tested code : openbadge/models.py, BaseBillet/models.py (module_openbadge)
Spec : TECH_DOC/SESSIONS/OPENBADGE/SPEC.md (§5.1)

Chaque test est marqué `django_db` : transaction annulée à la fin, rien ne reste en base.
/ Each test is rolled back.

Lancer / Run : make test ARGS="tests/pytest/test_openbadge_modeles.py"
"""

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django_tenants.utils import tenant_context

from fabriques_panier import creer_utilisateur, identifiant_unique

pytestmark = pytest.mark.django_db


def creer_un_badge(**autres_champs):
    """Un badge au nom unique. / A badge with a unique name."""
    from openbadge.models import Badge

    return Badge.objects.create(
        nom=f"TEST_badge {identifiant_unique()}", **autres_champs
    )


def test_module_openbadge_defaut_false():
    """
    On lit le DÉFAUT DU CHAMP, jamais get_solo() : la Configuration du lieu porte la
    valeur réelle, qu'un gestionnaire peut allumer depuis l'admin.
    / Read the field's default, never get_solo().
    """
    from BaseBillet.models import Configuration

    assert Configuration._meta.get_field("module_openbadge").default is False


def test_une_seule_attribution_par_badge_et_personne(tenant):
    from openbadge.models import AttributionDeBadge

    with tenant_context(tenant):
        badge = creer_un_badge()
        personne = creer_utilisateur()
        AttributionDeBadge.objects.create(badge=badge, user=personne)

        # Le savepoint garde la transaction du test utilisable après l'erreur.
        # / The savepoint keeps the test transaction usable after the error.
        with pytest.raises(IntegrityError):
            with transaction.atomic():
                AttributionDeBadge.objects.create(badge=badge, user=personne)


def test_une_seule_demande_en_attente_par_badge_et_personne(tenant):
    from openbadge.models import DemandeDeBadge

    with tenant_context(tenant):
        badge = creer_un_badge(peut_etre_reclame=True)
        personne = creer_utilisateur()
        DemandeDeBadge.objects.create(badge=badge, user=personne)

        with pytest.raises(IntegrityError):
            with transaction.atomic():
                DemandeDeBadge.objects.create(badge=badge, user=personne)


def test_une_demande_refusee_n_empeche_pas_d_en_refaire_une(tenant):
    from openbadge.models import DemandeDeBadge

    with tenant_context(tenant):
        badge = creer_un_badge(peut_etre_reclame=True)
        personne = creer_utilisateur()
        DemandeDeBadge.objects.create(
            badge=badge, user=personne, statut=DemandeDeBadge.REFUSEE
        )

        nouvelle_demande = DemandeDeBadge.objects.create(badge=badge, user=personne)

        assert nouvelle_demande.statut == DemandeDeBadge.EN_ATTENTE


def test_couleur_refuse_un_format_invalide(tenant):
    from openbadge.models import Badge

    with tenant_context(tenant):
        badge_mal_colore = Badge(
            nom=f"TEST_badge {identifiant_unique()}", couleur="rouge"
        )

        with pytest.raises(ValidationError):
            badge_mal_colore.full_clean()
