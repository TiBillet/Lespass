"""
Flux RSS des évènements : seuls les évènements visibles du public y sont.
/ Events RSS feed: only events the public may see are listed.

LOCALISATION : tests/pytest/test_rss_evenements_publics.py

Le test tourne sur la base dev, dans une transaction annulée à la fin
(pytest.mark.django_db) : les évènements créés disparaissent.
/ Runs on the dev database inside a rolled-back transaction.
"""

from datetime import timedelta

import pytest
from django.utils import timezone
from django_tenants.utils import tenant_context

from fabriques_panier import identifiant_unique, taches_celery_enregistrees

pytestmark = pytest.mark.django_db


def test_le_flux_rss_ne_montre_que_les_evenements_publies_et_non_archives(tenant):
    """
    Dedans : un évènement publié.
    Dehors : un évènement non publié, un évènement archivé.
    / In: a published event. Out: an unpublished event, an archived event.
    """
    from BaseBillet.models import Event
    from tibrss.views import LatestEntriesEvent

    dans_dix_jours = timezone.now() + timedelta(days=10)
    suffixe = identifiant_unique()

    with tenant_context(tenant), taches_celery_enregistrees():
        evenement_publie = Event.objects.create(
            name=f"TEST_rss publie {suffixe}",
            datetime=dans_dix_jours,
            published=True,
        )
        evenement_non_publie = Event.objects.create(
            name=f"TEST_rss non publie {suffixe}",
            datetime=dans_dix_jours,
            published=False,
        )
        evenement_archive = Event.objects.create(
            name=f"TEST_rss archive {suffixe}",
            datetime=dans_dix_jours,
            published=True,
            archived=True,
        )

        pk_du_flux = [evenement.pk for evenement in LatestEntriesEvent().items()]

    assert evenement_publie.pk in pk_du_flux
    assert evenement_non_publie.pk not in pk_du_flux
    assert evenement_archive.pk not in pk_du_flux
