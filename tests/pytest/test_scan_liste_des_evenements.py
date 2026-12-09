"""
Tests de la liste des événements à scanner (GET /scan/events/).
/ Tests of the list of events to scan.

LOCALISATION : tests/pytest/test_scan_liste_des_evenements.py

LA RÈGLE TESTÉE
L'application Scan liste les événements du lieu :
- publiés OU NON (un événement dépublié se scanne encore le soir même) ;
- non archivés, sans parent ;
- pas encore terminé : heure de fin pas encore passée, ou sans heure de fin et
  début dans les dernières 24 h. Un concert déjà fini n'est plus listé.
Chaque événement porte sa clé publique (`public_key_pem`), pour le scan hors ligne.
/ Lists events that are not over yet (Event.est_termine).
"""

from datetime import timedelta

import pytest
from django.utils import timezone
from django_tenants.utils import tenant_context
from rest_framework.test import APIRequestFactory

from ApiBillet.views import EventsViewSet
from BaseBillet.models import Event
from BaseBillet.views_scan import list_events as vue_liste_des_evenements
from fabriques_panier import identifiant_unique
from test_scan_instruction_au_scan import creer_un_billet_valide_avec_instruction

pytestmark = pytest.mark.django_db


def creer_un_evenement(debut, fin=None, publie=True, archive=False):
    """
    Crée un événement de test. À appeler dans un `tenant_context`.
    / Creates a test event.
    """
    return Event.objects.create(
        name=f"TEST_scan evenement {identifiant_unique()}",
        datetime=debut,
        end_datetime=fin,
        published=publie,
        archived=archive,
    )


def uuids_des_evenements_listes(cle_en_clair):
    """
    Appelle GET /scan/events/ et rend (réponse, ensemble des uuid listés).
    / Calls GET /scan/events/ and returns (response, set of listed uuids).
    """
    requete = APIRequestFactory().get(
        "/scan/events/", HTTP_AUTHORIZATION=f"Api-Key {cle_en_clair}"
    )
    reponse = vue_liste_des_evenements.as_view()(requete)
    uuids_listes = set()
    for evenement_liste in reponse.data["results"]:
        uuids_listes.add(evenement_liste["uuid"])
    return reponse, uuids_listes


def test_un_evenement_non_publie_est_liste_avec_sa_cle_publique(tenant):
    """
    Un événement dépublié de ce soir est listé, avec published false et sa clé publique.
    / An unpublished event of tonight is listed, with its public key.
    """
    with tenant_context(tenant):
        _billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        evenement_non_publie = creer_un_evenement(
            debut=timezone.now() - timedelta(hours=1), publie=False
        )
        reponse, uuids_listes = uuids_des_evenements_listes(cle_en_clair)

    assert reponse.status_code == 200
    assert str(evenement_non_publie.uuid) in uuids_listes
    evenement_liste = next(
        resultat
        for resultat in reponse.data["results"]
        if resultat["uuid"] == str(evenement_non_publie.uuid)
    )
    assert evenement_liste["published"] is False
    assert evenement_liste["public_key_pem"].startswith("-----BEGIN PUBLIC KEY-----")


def test_un_evenement_commence_il_y_a_20_heures_sans_fin_est_liste(tenant):
    """
    Une soirée commencée la veille, sans heure de fin, reste listée.
    / An event started 20 h ago without end is still listed.
    """
    with tenant_context(tenant):
        _billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        evenement_d_hier_soir = creer_un_evenement(
            debut=timezone.now() - timedelta(hours=20)
        )
        _reponse, uuids_listes = uuids_des_evenements_listes(cle_en_clair)

    assert str(evenement_d_hier_soir.uuid) in uuids_listes


def test_un_concert_deja_fini_n_est_pas_liste(tenant):
    """
    Un concert commencé il y a 6 h et fini il y a 4 h n'est plus listé.
    Son début est dans les dernières 24 h, mais son heure de fin est passée.
    / A concert that started 6 h ago and ended 4 h ago is not listed.
    """
    with tenant_context(tenant):
        _billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        concert_fini = creer_un_evenement(
            debut=timezone.now() - timedelta(hours=6),
            fin=timezone.now() - timedelta(hours=4),
        )
        _reponse, uuids_listes = uuids_des_evenements_listes(cle_en_clair)

    assert str(concert_fini.uuid) not in uuids_listes


def test_l_ancienne_route_only_futur_cache_un_concert_deja_fini(tenant, monkeypatch):
    """
    L'application Scan 1.1 lit GET /api/events?only_futur=true. Un concert fini
    n'y apparaît plus, même s'il a commencé dans les dernières 24 h.
    / The 1.1 app reads only_futur. A finished concert is no longer listed.
    """
    class SerialiseurLeger:
        """Évite de générer une clé RSA pour chaque événement du lieu."""

        def __init__(self, evenements, many=False):
            self.data = [{"uuid": str(evenement.uuid)} for evenement in evenements]

    monkeypatch.setattr("ApiBillet.views.EventSerializer", SerialiseurLeger)

    with tenant_context(tenant):
        concert_fini = creer_un_evenement(
            debut=timezone.now() - timedelta(hours=6),
            fin=timezone.now() - timedelta(hours=4),
        )
        soiree_sans_fin = creer_un_evenement(
            debut=timezone.now() - timedelta(hours=20)
        )
        requete = APIRequestFactory().get("/api/events/", {"only_futur": "true"})
        reponse = EventsViewSet.as_view({"get": "list"})(requete)
        uuids_listes = {evenement["uuid"] for evenement in reponse.data}

    assert reponse.status_code == 200
    assert str(concert_fini.uuid) not in uuids_listes
    assert str(soiree_sans_fin.uuid) in uuids_listes


def test_un_evenement_de_plus_de_24_heures_sans_fin_n_est_pas_liste(tenant):
    """
    Un événement commencé il y a 30 h, sans heure de fin, n'est plus listé.
    / An event started 30 h ago without end is not listed.
    """
    with tenant_context(tenant):
        _billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        evenement_passe = creer_un_evenement(debut=timezone.now() - timedelta(hours=30))
        _reponse, uuids_listes = uuids_des_evenements_listes(cle_en_clair)

    assert str(evenement_passe.uuid) not in uuids_listes


def test_un_evenement_de_plusieurs_jours_pas_encore_fini_est_liste(tenant):
    """
    Un festival commencé il y a 3 jours et qui finit demain est listé.
    / A multi-day event that ends tomorrow is listed.
    """
    with tenant_context(tenant):
        _billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        festival_en_cours = creer_un_evenement(
            debut=timezone.now() - timedelta(days=3),
            fin=timezone.now() + timedelta(days=1),
        )
        _reponse, uuids_listes = uuids_des_evenements_listes(cle_en_clair)

    assert str(festival_en_cours.uuid) in uuids_listes


def test_un_evenement_archive_n_est_pas_liste(tenant):
    """Un événement archivé n'est pas listé. / An archived event is not listed."""
    with tenant_context(tenant):
        _billet, cle_en_clair = creer_un_billet_valide_avec_instruction("")
        evenement_archive = creer_un_evenement(
            debut=timezone.now() + timedelta(hours=2), archive=True
        )
        _reponse, uuids_listes = uuids_des_evenements_listes(cle_en_clair)

    assert str(evenement_archive.uuid) not in uuids_listes
