"""
Tests de la landing : un lieu ordinaire qui peut porter le domaine racine.
/ Landing tests: an ordinary venue that can own the root domain.

LOCALISATION : tests/pytest/test_landing_racine.py
Code testé :
- Customers/models.py : catégorie `LANDING`, `tenant_de_la_racine()` ;
- Administration/nettoyage_des_lieux.py : critère 1 ;
- BaseBillet/views.py : `construire_le_cache_des_lieux_fedow()` ;
- onboard/views.py : `_redirect_to_root_if_tenant()`.
Spec : TECH_DOC/SESSIONS/LANDING_PUBLIQUE/SPEC.md

Ici, le lieu `lespass` joue le rôle de la landing : on lui donne le domaine racine.
Chaque test tourne dans une transaction annulée à la fin (`django_db`) : les domaines
de la base de dev ne changent pas.
/ `lespass` plays the landing. Each test runs in a rolled-back transaction.
"""

import os
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import pytest
from django.contrib.auth import get_user_model
from django.test import Client as ClientDeTest
from django_tenants.utils import get_public_schema_name, tenant_context

from Administration.nettoyage_des_lieux import raison_du_critere_1_categorie
from Customers.models import Client, Domain, tenant_de_la_racine

pytestmark = pytest.mark.django_db

DOMAINE_RACINE = os.environ["DOMAIN"]
ADRESSE_DU_WIZARD = "/onboard/identity/"


@pytest.fixture
def lieu_lespass():
    """Le lieu qui joue la landing. / The venue playing the landing."""
    return Client.objects.get(schema_name="lespass")


@pytest.fixture
def domaine_ordinaire_de_lespass(lieu_lespass):
    """
    L'adresse habituelle de lespass, lue AVANT qu'il reçoive la racine.
    / The usual address of lespass, read BEFORE it gets the root domain.
    """
    return lieu_lespass.get_primary_domain().domain


@pytest.fixture
def landing_sur_la_racine(lieu_lespass, domaine_ordinaire_de_lespass):
    """
    Donne le domaine racine à lespass, comme le fera la bascule.
    / Gives the root domain to lespass, as the switch will do.
    """
    domaine_racine = Domain.objects.get(domain=DOMAINE_RACINE)
    domaine_racine.tenant = lieu_lespass
    domaine_racine.is_primary = True
    domaine_racine.save()
    return lieu_lespass


# --- Catégorie / Category ---


def test_la_landing_n_est_jamais_proposee_a_la_suppression():
    raisons_de_garder_la_landing = raison_du_critere_1_categorie(
        {"categorie": Client.LANDING}
    )
    assert raisons_de_garder_la_landing != []


def test_un_lieu_ordinaire_n_est_pas_protege_par_sa_categorie():
    raisons = raison_du_critere_1_categorie({"categorie": Client.SALLE_SPECTACLE})
    assert raisons == []


def test_la_landing_figure_dans_les_lieux_connus_de_fedow(lieu_lespass):
    from BaseBillet.views import construire_le_cache_des_lieux_fedow
    from fedow_connect.models import FedowConfig

    with tenant_context(lieu_lespass):
        uuid_fedow_de_la_landing = str(FedowConfig.get_solo().fedow_place_uuid)

    # Les autres lieux sont retirés du parcours, dont la landing de la base de dev :
    # seul celui-ci est regardé.
    # / Other venues, including the dev landing, are taken out: only this one matters.
    Client.objects.filter(
        categorie__in=[Client.SALLE_SPECTACLE, Client.LANDING]
    ).update(categorie=Client.FESTIVAL)
    Client.objects.filter(pk=lieu_lespass.pk).update(categorie=Client.LANDING)

    # Le cache est le vrai memcached de dev : on n'y écrit pas.
    # / The cache is the real dev memcached: no write.
    with patch("BaseBillet.views.cache.set"):
        infos_des_lieux = construire_le_cache_des_lieux_fedow()

    assert list(infos_des_lieux.keys()) == [uuid_fedow_de_la_landing]


# --- Tenant de la racine / Root tenant ---


def test_avant_la_bascule_la_racine_appartient_au_schema_public(
    racine_servie_par_public,
):
    assert tenant_de_la_racine().schema_name == get_public_schema_name()


def test_apres_la_bascule_la_racine_appartient_a_la_landing(landing_sur_la_racine):
    assert tenant_de_la_racine() == landing_sur_la_racine


# --- Wizard ---


def test_avant_la_bascule_le_schema_public_sert_le_wizard():
    reponse = ClientDeTest(HTTP_HOST=DOMAINE_RACINE).get(ADRESSE_DU_WIZARD)
    assert reponse.status_code == 200


def test_avant_la_bascule_un_lieu_renvoie_vers_la_racine(domaine_ordinaire_de_lespass):
    reponse = ClientDeTest(HTTP_HOST=domaine_ordinaire_de_lespass).get(
        f"{ADRESSE_DU_WIZARD}?invite=abc"
    )
    assert reponse.status_code == 302
    assert reponse["Location"] == (
        f"https://{DOMAINE_RACINE}{ADRESSE_DU_WIZARD}?invite=abc"
    )


def test_apres_la_bascule_la_landing_sert_le_wizard(landing_sur_la_racine):
    reponse = ClientDeTest(HTTP_HOST=DOMAINE_RACINE).get(ADRESSE_DU_WIZARD)
    assert reponse.status_code == 200


def test_apres_la_bascule_un_autre_lieu_renvoie_vers_la_landing(landing_sur_la_racine):
    autre_lieu = Client.objects.get(schema_name="meta")
    domaine_de_l_autre_lieu = autre_lieu.get_primary_domain().domain

    reponse = ClientDeTest(HTTP_HOST=domaine_de_l_autre_lieu).get(ADRESSE_DU_WIZARD)

    assert reponse.status_code == 302
    assert reponse["Location"] == f"https://{DOMAINE_RACINE}{ADRESSE_DU_WIZARD}"


def test_apres_la_bascule_le_schema_public_renvoie_vers_la_landing(
    landing_sur_la_racine,
):
    # Le guichet garde le schéma public : son domaine ne doit plus servir le wizard.
    # / The login desk keeps the public schema: it must not serve the wizard.
    tenant_public = Client.objects.get(schema_name=get_public_schema_name())
    domaine_du_guichet = f"auth-de-test.{DOMAINE_RACINE}"
    Domain.objects.create(
        domain=domaine_du_guichet, tenant=tenant_public, is_primary=True
    )

    reponse = ClientDeTest(HTTP_HOST=domaine_du_guichet).get(ADRESSE_DU_WIZARD)

    assert reponse.status_code == 302
    assert reponse["Location"] == f"https://{DOMAINE_RACINE}{ADRESSE_DU_WIZARD}"


def test_apres_la_bascule_une_personne_connectee_le_reste_sur_la_landing(
    landing_sur_la_racine,
):
    autre_lieu = Client.objects.get(schema_name="meta")
    domaine_de_l_autre_lieu = autre_lieu.get_primary_domain().domain
    Utilisateur = get_user_model()
    personne = Utilisateur.objects.create(
        email="landing-wizard@test.local",
        username="landing-wizard@test.local",
        espece=Utilisateur.TYPE_HUM,
        is_active=True,
        email_valid=True,
    )
    navigateur_sur_le_lieu = ClientDeTest(HTTP_HOST=domaine_de_l_autre_lieu)
    navigateur_sur_le_lieu.force_login(personne)

    renvoi_vers_la_landing = navigateur_sur_le_lieu.get(ADRESSE_DU_WIZARD)
    adresse_de_renvoi = urlparse(renvoi_vers_la_landing["Location"])
    assert adresse_de_renvoi.netloc == DOMAINE_RACINE
    assert "sso" in parse_qs(adresse_de_renvoi.query)

    navigateur_sur_la_landing = ClientDeTest(HTTP_HOST=DOMAINE_RACINE)
    navigateur_sur_la_landing.get(
        f"{adresse_de_renvoi.path}?{adresse_de_renvoi.query}"
    )
    assert navigateur_sur_la_landing.session["_auth_user_id"] == str(personne.pk)
