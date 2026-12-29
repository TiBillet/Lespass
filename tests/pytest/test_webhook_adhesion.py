"""
Le webhook d'adhésion : quelle adhésion le bouton « Test » de l'admin envoie.
/ The membership webhook: which membership the admin "Test" button sends.

LOCALISATION : tests/pytest/test_webhook_adhesion.py
"""

from unittest.mock import patch

import pytest
from django.urls import reverse
from django_tenants.utils import tenant_context

from BaseBillet.models import Membership, Reservation, Webhook

pytestmark = pytest.mark.django_db

BOUTON_TEST = "staff_admin:BaseBillet_webhook_test_webhook"


def test_le_bouton_test_envoie_l_adhesion_la_plus_recente(tenant, admin_client):
    with tenant_context(tenant):
        Membership.objects.create(contribution_value=1)
        adhesion_la_plus_recente = Membership.objects.create(contribution_value=1)
        webhook = Webhook.objects.create(event=Webhook.MEMBERSHIP_V, active=True)

    with patch("Administration.admin_tenant.webhook_membership") as envoi_du_webhook:
        admin_client.get(
            reverse(BOUTON_TEST, args=[webhook.pk]), HTTP_REFERER="/admin/"
        )

    envoi_du_webhook.assert_called_once_with(adhesion_la_plus_recente.pk)


@pytest.mark.parametrize("evenement", [Webhook.MEMBERSHIP_V, Webhook.RESERVATION_V])
def test_le_bouton_test_sans_rien_a_envoyer_dit_ce_qui_manque(
    tenant, admin_client, evenement
):
    # Un lieu neuf n'a encore ni adhésion ni réservation.
    # / A new venue has no membership and no booking yet.
    with tenant_context(tenant):
        Membership.objects.update(contribution_value=None)
        Reservation.objects.update(status=Reservation.CANCELED)
        webhook = Webhook.objects.create(event=evenement, active=True)
    fiche = reverse("staff_admin:BaseBillet_webhook_change", args=[webhook.pk])

    reponse = admin_client.get(
        reverse(BOUTON_TEST, args=[webhook.pk]), HTTP_REFERER=fiche, follow=True
    )

    assert reponse.redirect_chain == [(fiche, 302)]
    assert "Rien à envoyer" in reponse.content.decode()
