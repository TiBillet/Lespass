"""
Le webhook d'une réservation ne part QU'APRÈS le COMMIT de la transaction.
/ The booking webhook is only dispatched AFTER the transaction COMMIT.

LOCALISATION : tests/pytest/test_webhook_reservation_on_commit.py
Code testé / Tested code : reservation_paid (BaseBillet/signals.py)

Même règle que pour l'adhésion (test_webhook_membership_on_commit.py) : le worker Celery a
sa propre connexion à la base, et ne voit pas la réservation avant le COMMIT.
/ Same rule as for memberships: the Celery worker cannot see the booking before COMMIT.
"""

import pytest
from django.db import transaction
from django_tenants.utils import tenant_context

from BaseBillet.models import Product, Reservation
from fabriques_panier import (
    creer_evenement_avec_tarif,
    creer_utilisateur,
    identifiant_unique,
    noms_des_taches,
    taches_celery_enregistrees,
)
from fabriques_reservation import creer_reservation_api

pytestmark = pytest.mark.django_db


def test_webhook_d_une_reservation_par_l_api_part_apres_le_commit(
    tenant, api_client, auth_headers, django_capture_on_commit_callbacks
):
    with tenant_context(tenant):
        atelier = creer_evenement_avec_tarif(categorie=Product.FREERES)

        with taches_celery_enregistrees() as taches_avant_le_commit:
            with django_capture_on_commit_callbacks() as rappels_du_commit:
                creer_reservation_api(
                    api_client,
                    auth_headers,
                    str(atelier.evenement.uuid),
                    str(atelier.tarif.uuid),
                    f"test+webhook{identifiant_unique()}@mock.test",
                )
        assert "webhook_reservation" not in noms_des_taches(taches_avant_le_commit)

        # On joue les rappels : c'est ce que fait le COMMIT réel.
        # / Run the callbacks: this is what the real COMMIT does.
        with taches_celery_enregistrees() as taches_du_commit:
            for rappel in rappels_du_commit:
                rappel()
        reservation = Reservation.objects.get(event=atelier.evenement)
        assert taches_du_commit.count(("webhook_reservation", (reservation.pk,))) == 1


def test_webhook_d_une_reservation_annulee_ne_part_pas(
    tenant, django_capture_on_commit_callbacks
):
    # Un encaissement en échec annule la transaction : la réservation n'existera jamais.
    # / A failed settlement rolls the transaction back: the booking will never exist.
    with tenant_context(tenant), taches_celery_enregistrees() as taches_demandees:
        reservation = Reservation(
            user_commande=creer_utilisateur(),
            event=creer_evenement_avec_tarif(categorie=Product.FREERES).evenement,
        )
        with django_capture_on_commit_callbacks(execute=True):
            with pytest.raises(RuntimeError), transaction.atomic():
                reservation.save()
                reservation.status = Reservation.FREERES_USERACTIV
                reservation.save()
                raise RuntimeError("encaissement en échec")

    assert "webhook_reservation" not in noms_des_taches(taches_demandees)
