"""
Les actions d'admin d'une adhésion suivent la même règle que l'admin Unfold.
/ Membership admin actions follow the same rule as the Unfold admin.

LOCALISATION : tests/pytest/test_membership_actions_admin_superuser.py

Code testé : BaseBillet/views.py, MembershipMVT.get_permissions, sur deux actions :
- `admin_accept` : le bouton « Valider » de la fiche adhésion (POST htmx) ;
- `admin_cancel_edit` : une des actions d'édition du formulaire d'adhésion.
/ Tested code: MembershipMVT.get_permissions, on two admin actions.

RÈGLE TESTÉE :
- admin du lieu OU superuser : l'action passe ;
- un compte connecté qui n'est ni l'un ni l'autre, ou un visiteur anonyme : 403.
La règle vient de `TenantAdminPermission` (ApiBillet/permissions.py), posée par
`get_permissions`. C'est la même règle que l'admin Unfold : si l'admin laisse
entrer quelqu'un, les boutons de la fiche doivent marcher pour lui. Les vues ne
revérifient rien : retirer une action de la liste de `get_permissions` l'ouvre à tous.
/ Venue admin OR superuser passes. Anyone else gets a 403.

Lancer / Run :
docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest /DjangoFiles/tests/pytest/test_membership_actions_admin_superuser.py -v"
"""

from unittest import mock

import pytest
from django_tenants.utils import tenant_context

from fabriques_panier import client_connecte, creer_utilisateur

pytestmark = pytest.mark.django_db


def creer_une_adhesion_en_attente_de_validation():
    """Une adhésion au statut « en attente de validation par un admin » (AW).
    / A membership waiting for admin validation (AW)."""
    from BaseBillet.models import Membership

    return Membership.objects.create(
        last_name="TestValidationSuperuser",
        status=Membership.ADMIN_WAITING,
    )


def creer_un_superuser_qui_n_est_pas_admin_du_lieu():
    """
    Un superuser absent du `client_admin` du lieu courant.
    C'est le cas d'un compte de la coopérative qui gère tous les lieux.
    / A superuser who is not in this venue's client_admin.
    """
    superuser = creer_utilisateur()
    superuser.is_superuser = True
    superuser.save(update_fields=["is_superuser"])
    return superuser


def valider_l_adhesion(client, adhesion):
    """
    Clique sur « Valider » : POST htmx vers admin_accept.
    L'envoi du mail de paiement (Celery) est remplacé par un faux.
    / Clicks "Validate": htmx POST to admin_accept. The Celery mail task is mocked.
    """
    with mock.patch("BaseBillet.views.send_membership_payment_link_user"):
        return client.post(
            f"/memberships/{adhesion.uuid}/admin_accept/",
            HTTP_HX_REQUEST="true",
        )


def test_un_superuser_non_admin_du_lieu_peut_valider_une_adhesion(tenant):
    from BaseBillet.models import Membership

    with tenant_context(tenant):
        adhesion = creer_une_adhesion_en_attente_de_validation()
        client = client_connecte(creer_un_superuser_qui_n_est_pas_admin_du_lieu())

        reponse = valider_l_adhesion(client, adhesion)

        adhesion.refresh_from_db()
        assert reponse.status_code == 200
        assert adhesion.status == Membership.ADMIN_VALID


def test_un_admin_du_lieu_peut_valider_une_adhesion(tenant):
    from BaseBillet.models import Membership

    with tenant_context(tenant):
        adhesion = creer_une_adhesion_en_attente_de_validation()
        admin_du_lieu = creer_utilisateur()
        admin_du_lieu.client_admin.add(tenant)

        reponse = valider_l_adhesion(client_connecte(admin_du_lieu), adhesion)

        adhesion.refresh_from_db()
        assert reponse.status_code == 200
        assert adhesion.status == Membership.ADMIN_VALID


def test_un_compte_connecte_non_admin_ne_peut_pas_valider_une_adhesion(tenant):
    from BaseBillet.models import Membership

    with tenant_context(tenant):
        adhesion = creer_une_adhesion_en_attente_de_validation()

        reponse = valider_l_adhesion(client_connecte(creer_utilisateur()), adhesion)

        adhesion.refresh_from_db()
        assert reponse.status_code == 403
        assert adhesion.status == Membership.ADMIN_WAITING


def test_un_visiteur_anonyme_ne_peut_pas_valider_une_adhesion(tenant):
    from BaseBillet.models import Membership

    with tenant_context(tenant):
        adhesion = creer_une_adhesion_en_attente_de_validation()

        reponse = valider_l_adhesion(client_connecte(), adhesion)

        adhesion.refresh_from_db()
        assert reponse.status_code == 403
        assert adhesion.status == Membership.ADMIN_WAITING


def test_un_superuser_non_admin_du_lieu_peut_annuler_l_edition_du_formulaire(tenant):
    with tenant_context(tenant):
        adhesion = creer_une_adhesion_en_attente_de_validation()
        client = client_connecte(creer_un_superuser_qui_n_est_pas_admin_du_lieu())

        reponse = client.get(f"/memberships/{adhesion.uuid}/admin_cancel_edit/")

        assert reponse.status_code == 200


def test_un_compte_connecte_non_admin_ne_peut_pas_annuler_l_edition_du_formulaire(
    tenant,
):
    with tenant_context(tenant):
        adhesion = creer_une_adhesion_en_attente_de_validation()

        reponse = client_connecte(creer_utilisateur()).get(
            f"/memberships/{adhesion.uuid}/admin_cancel_edit/"
        )

        assert reponse.status_code == 403
