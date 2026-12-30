"""
Le webhook d'adhésion : quand il part, et ce que le bouton « Test » de l'admin envoie.
/ The membership webhook: when it is sent, and what the admin "Test" button sends.

LOCALISATION : tests/pytest/test_webhook_adhesion.py
"""

from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest
from django.urls import reverse
from django.utils import timezone
from django_tenants.utils import tenant_context

from BaseBillet.models import Membership, Reservation, Webhook
from fabriques_panier import creer_adhesion, creer_utilisateur, taches_celery_enregistrees
from QrcodeCashless.services import terminer_la_liaison_de_la_carte
from test_admin_adhesion_formulaire_invalide import _LecteurDesChampsDuFormulaire

pytestmark = pytest.mark.django_db

BOUTON_TEST = "staff_admin:BaseBillet_webhook_test_webhook"


@pytest.mark.parametrize(
    "jours",
    # Un renouvellement, et une date de fin rapprochée dans l'admin.
    # / A renewal, and an end date moved earlier in the admin.
    [365, -30],
)
def test_changer_l_echeance_envoie_un_seul_webhook(
    tenant, django_capture_on_commit_callbacks, jours
):
    with tenant_context(tenant), taches_celery_enregistrees() as taches_demandees:
        adhesion = Membership.objects.create(deadline=timezone.now() + timedelta(days=60))

        with django_capture_on_commit_callbacks(execute=True):
            adhesion.deadline += timedelta(days=jours)
            adhesion.save()

    assert taches_demandees == [("webhook_membership", (adhesion.pk,))]


def test_relier_une_carte_anonyme_a_un_compte_envoie_un_webhook(
    tenant, django_capture_on_commit_callbacks
):
    # Une adhésion prise en caisse avec une carte anonyme n'a pas encore de nom.
    # / A membership taken at the register with an anonymous card has no name yet.
    with tenant_context(tenant), taches_celery_enregistrees() as taches_demandees:
        adhesion = Membership.objects.create(
            card_number="AB12CD34", deadline=timezone.now() + timedelta(days=60)
        )

        with django_capture_on_commit_callbacks(execute=True):
            terminer_la_liaison_de_la_carte(
                MagicMock(), creer_utilisateur(), {"number_printed": "AB12CD34"}
            )

    assert taches_demandees == [("webhook_membership", (adhesion.pk,))]


def test_afficher_une_adhesion_expiree_n_envoie_aucun_webhook(
    tenant, admin_client, django_capture_on_commit_callbacks
):
    # Issue 256 : une ancienne adhésion n'a pas d'échéance en base. Sa fiche la calcule et
    # l'enregistre.
    # / An old membership has no deadline yet: its page computes and saves it.
    with tenant_context(tenant):
        adhesion = Membership.objects.create(
            price=creer_adhesion().tarif,
            last_contribution=timezone.now() - timedelta(days=800),
        )

    with taches_celery_enregistrees() as taches_demandees:
        with django_capture_on_commit_callbacks(execute=True):
            admin_client.get(
                reverse("staff_admin:BaseBillet_membership_change", args=[adhesion.pk])
            )

    with tenant_context(tenant):
        adhesion.refresh_from_db()
    assert adhesion.deadline < timezone.now()
    assert taches_demandees == []


def test_corriger_un_nom_dans_l_admin_n_envoie_aucun_webhook(
    tenant, admin_client, django_capture_on_commit_callbacks
):
    # Une échéance calculée a des secondes, que la fiche n'affiche pas.
    # / A computed deadline has seconds, which the page does not show.
    with tenant_context(tenant):
        adhesion = Membership.objects.create(deadline=timezone.now().replace(second=59))

    # Comme un navigateur : la fiche est renvoyée telle qu'affichée, avec un autre nom.
    # / Like a browser: the page is sent back as displayed, with another name.
    fiche = reverse("staff_admin:BaseBillet_membership_change", args=[adhesion.pk])
    lecteur = _LecteurDesChampsDuFormulaire()
    lecteur.feed(admin_client.get(fiche).content.decode())
    donnees_envoyees = {**lecteur.donnees_envoyees, "last_name": "Lovelace"}

    with taches_celery_enregistrees() as taches_demandees:
        with django_capture_on_commit_callbacks(execute=True):
            reponse = admin_client.post(fiche, donnees_envoyees)

    assert reponse.status_code == 302
    assert taches_demandees == []


def test_le_bouton_test_envoie_l_adhesion_la_plus_recente(tenant, admin_client):
    with tenant_context(tenant):
        Membership.objects.create(contribution_value=1)
        adhesion_la_plus_recente = Membership.objects.create(contribution_value=1)
        webhook = Webhook.objects.create(event=Webhook.MEMBERSHIP_V, active=True)

    with patch("Administration.admin_tenant.appeler_un_webhook") as appel_du_webhook:
        admin_client.get(
            reverse(BOUTON_TEST, args=[webhook.pk]), HTTP_REFERER="/admin/"
        )

    appel_du_webhook.assert_called_once_with(webhook, adhesion_la_plus_recente.pk)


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
