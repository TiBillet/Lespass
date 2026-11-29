"""
Tests de la fiche utilisateur de l'admin quand l'URL ne contient pas un UUID.
/ Tests of the admin user page when the URL does not hold a UUID.

LOCALISATION : tests/pytest/test_admin_fiche_utilisateur_url_invalide.py

RÈGLE TESTÉE (Administration/admin_tenant.py, HumanUserAdmin.changeform_view)
`HumanUserAdmin` n'a pas de page d'export. Une URL comme
/admin/AuthBillet/humanuser/export/ tombe donc sur la page de modification,
avec `object_id = "export"`. Ce n'est pas un UUID.
Django affiche alors « cet objet n'existe pas » et redirige vers l'accueil de l'admin.
Les encarts évènements et adhésions n'ont rien à préparer : aucune erreur n'est
écrite dans les logs (sinon Sentry reçoit une fausse alerte).
/ A non-UUID object_id (e.g. "export") redirects without logging an error.

Lancer / Run : make test ARGS="tests/pytest/test_admin_fiche_utilisateur_url_invalide.py"
"""

import logging
from types import SimpleNamespace

import pytest
from django_tenants.utils import tenant_context

from test_caracterisation_en_ligne import creer_un_administrateur_du_lieu

pytestmark = pytest.mark.django_db

# URL que Django fabrique quand on demande /admin/AuthBillet/humanuser/export/ :
# il la redirige vers la page de modification de l'objet « export ».
# / URL Django builds for /admin/AuthBillet/humanuser/export/.
URL_DE_LA_FICHE_UTILISATEUR_SANS_UUID = "/admin/AuthBillet/humanuser/export/change/"


@pytest.fixture(autouse=True)
def _langue_par_defaut_apres_chaque_test():
    """Les vues activent une langue sans la remettre (tests/PIEGES.md, 10.5).
    / Views activate a language without resetting it."""
    from django.utils import translation

    yield
    translation.deactivate()


@pytest.fixture
def lieu(tenant):
    """
    Le lieu `lespass`.
    / The `lespass` venue.
    """
    with tenant_context(tenant):
        yield SimpleNamespace(tenant=tenant)


def test_fiche_utilisateur_sans_uuid_redirige_sans_ecrire_d_erreur(lieu, caplog):
    """
    L'admin du lieu ouvre /humanuser/export/change/. Django redirige vers l'accueil
    de l'admin, et aucune erreur n'est écrite par `Administration.admin_tenant`.
    / The venue admin opens /humanuser/export/change/: redirect, no error logged.
    """
    client_de_l_admin = creer_un_administrateur_du_lieu(lieu)

    with caplog.at_level(logging.ERROR, logger="Administration.admin_tenant"):
        reponse = client_de_l_admin.get(URL_DE_LA_FICHE_UTILISATEUR_SANS_UUID)

    assert reponse.status_code == 302

    erreurs_de_l_admin = []
    for enregistrement in caplog.records:
        if enregistrement.name == "Administration.admin_tenant":
            if enregistrement.levelno >= logging.ERROR:
                erreurs_de_l_admin.append(enregistrement.getMessage())
    assert erreurs_de_l_admin == []
