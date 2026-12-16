"""
Le reçu PDF d'une adhésion ne s'ouvre qu'avec l'uuid de l'adhésion.
/ A membership PDF receipt only opens with the membership uuid.

LOCALISATION : tests/pytest/test_membership_recu_pdf_par_uuid.py

Code testé : BaseBillet/views.py, MembershipMVT.invoice.
La route est publique : elle sert le lien « REQUEST RECEIPT » du mail de
confirmation (BaseBillet/tasks.py), que l'adhérent ouvre sans être connecté.
Le reçu contient le nom, l'e-mail et le montant de l'adhérent.
/ Tested code: MembershipMVT.invoice. Public route, used by the confirmation mail.

RÈGLE TESTÉE :
- l'uuid (impossible à deviner) ouvre le reçu ;
- la clé primaire entière (1, 2, 3...) ne l'ouvre pas : sinon n'importe qui
  parcourrait les reçus de tous les adhérents, un numéro après l'autre.
/ The uuid opens the receipt. The integer primary key never does.

Lancer / Run :
docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest /DjangoFiles/tests/pytest/test_membership_recu_pdf_par_uuid.py -v"
"""

from unittest import mock

import pytest
from django_tenants.utils import tenant_context

from fabriques_panier import client_connecte

pytestmark = pytest.mark.django_db

FAUX_PDF = b"%PDF-1.4 faux recu"


def creer_une_adhesion():
    """Une adhésion quelconque du lieu.
    / Any membership of the venue."""
    from BaseBillet.models import Membership

    return Membership.objects.create(last_name="TestRecuParUuid")


def ouvrir_le_recu_sans_etre_connecte(identifiant_dans_l_url):
    """
    Ouvre /memberships/<identifiant>/invoice/ en visiteur anonyme.
    La fabrication du PDF est remplacée par un faux : on teste l'accès, pas le PDF.
    / Opens the receipt URL anonymously. PDF generation is mocked.
    """
    with mock.patch(
        "BaseBillet.views.create_membership_invoice_pdf", return_value=FAUX_PDF
    ):
        return client_connecte().get(f"/memberships/{identifiant_dans_l_url}/invoice/")


def test_le_recu_s_ouvre_avec_l_uuid_de_l_adhesion(tenant):
    with tenant_context(tenant):
        adhesion = creer_une_adhesion()

        reponse = ouvrir_le_recu_sans_etre_connecte(adhesion.uuid)

        assert reponse.status_code == 200
        assert reponse.content == FAUX_PDF


def test_le_recu_ne_s_ouvre_pas_avec_la_cle_primaire_entiere(tenant):
    with tenant_context(tenant):
        adhesion = creer_une_adhesion()

        reponse = ouvrir_le_recu_sans_etre_connecte(adhesion.pk)

        assert reponse.status_code == 404
        assert reponse.content != FAUX_PDF


def test_un_uuid_inconnu_donne_une_page_introuvable(tenant):
    with tenant_context(tenant):
        reponse = ouvrir_le_recu_sans_etre_connecte(
            "00000000-0000-4000-8000-000000000000"
        )

        assert reponse.status_code == 404
