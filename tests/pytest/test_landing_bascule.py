"""
Tests de la commande qui donne le domaine racine à la landing, et qui le rend.
/ Tests of the command that gives the root domain to the landing, and gives it back.

LOCALISATION : tests/pytest/test_landing_bascule.py
Code testé : Customers/management/commands/basculer_la_racine.py
Spec : TECH_DOC/SESSIONS/LANDING_PUBLIQUE/SPEC.md

Le lieu `lespass` joue la landing. Chaque test tourne dans une transaction annulée à la
fin (`django_db`) : les domaines de la base de dev ne changent pas. La tâche Celery est
patchée : sinon, un vrai recalcul du cache SEO partirait vers le worker de dev.
/ `lespass` plays the landing. Rolled-back transactions; the Celery task is patched.
"""

import os
from io import StringIO
from unittest.mock import patch
from urllib.parse import urlparse

import pytest
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.db import connection
from django.test import Client as ClientDeTest
from django_tenants.utils import tenant_context

from Administration.management.commands.demo_data_v2 import Command as CommandeDeDemo
from AuthBillet.models import TibilletUser
from Customers.models import Client, Domain
from pages.models import Page

# Les fixtures du guichet servent à la connexion complète après la bascule.
# / The login desk fixtures, used for the full login after the switch.
from test_sso_guichet import (  # noqa: F401
    compte_connecte,
    menage,
    partir_vers_le_guichet,
    se_connecter_sur_le_guichet,
    taches_patchees,
    tenant_public,
)

pytestmark = pytest.mark.django_db

DOMAINE_RACINE = os.environ["DOMAIN"]
DOMAINE_DU_GUICHET_APRES = f"auth.{DOMAINE_RACINE}"
DOMAINE_PROVISOIRE = f"lespass.{DOMAINE_RACINE}"
DOMAINE_D_UN_LIEU = f"festival.{DOMAINE_RACINE}"


@pytest.fixture(autouse=True)
def recalcul_seo():
    # La commande tourne depuis public, comme en ligne de commande.
    # / The command runs from public, as on the command line.
    connection.set_schema_to_public()
    with patch("seo.tasks.refresh_seo_cache") as tache:
        yield tache


@pytest.fixture
def aucune_landing():
    """
    La base de dev peut déjà avoir une landing : elle redevient un lieu ordinaire.
    / The dev database may already have a landing: it becomes an ordinary venue.
    """
    Client.objects.filter(categorie=Client.LANDING).update(
        categorie=Client.SALLE_SPECTACLE
    )


@pytest.fixture
def guichet_reserve(racine_servie_par_public, tenant_public):  # noqa: F811
    """La ligne `auth.` de public, non principale. / Public's `auth.` row, not primary."""
    Domain.objects.filter(domain=DOMAINE_DU_GUICHET_APRES).delete()
    return Domain.objects.create(
        domain=DOMAINE_DU_GUICHET_APRES, tenant=tenant_public, is_primary=False
    )


@pytest.fixture
def landing(aucune_landing, guichet_reserve):
    """
    Une landing prête : catégorie posée, accueil publié, pages masquées des moteurs.
    / A ready landing: category set, home published, pages hidden from search engines.
    """
    lieu = Client.objects.get(schema_name="lespass")
    lieu.categorie = Client.LANDING
    lieu.save()
    with tenant_context(lieu):
        Page.objects.filter(est_accueil=True).delete()
        Page.objects.create(
            titre="Accueil", slug="accueil-bascule", est_accueil=True, publie=True
        )
        Page.objects.update(noindex=True)
    return lieu


def lancer(*arguments):
    """Lance la commande et rend ce qu'elle affiche. / Runs it and returns its output."""
    sortie = StringIO()
    call_command("basculer_la_racine", *arguments, stdout=sortie)
    return sortie.getvalue()


def basculer(*options, guichet=DOMAINE_DU_GUICHET_APRES):
    return lancer("basculer", "--landing", "lespass", "--guichet", guichet, *options)


def revenir(*options, provisoire=DOMAINE_PROVISOIRE):
    return lancer(
        "revenir", "--landing", "lespass", "--provisoire", provisoire, *options
    )


def photo_des_domaines():
    """{domaine: (schéma, principal)}, pour comparer avant et après. / Domain snapshot."""
    photo = {}
    for domaine in Domain.objects.select_related("tenant"):
        photo[domaine.domain] = (domaine.tenant.schema_name, domaine.is_primary)
    return photo


def pages_masquees(lieu):
    with tenant_context(lieu):
        return Page.objects.filter(noindex=True).count()


# --- preparer ---


def test_preparer_pose_la_categorie_landing(aucune_landing, tenant):
    lancer("preparer", "--landing", "lespass", "--appliquer")

    tenant.refresh_from_db()
    assert tenant.categorie == Client.LANDING


def test_preparer_a_blanc_ne_change_rien(aucune_landing, tenant):
    sortie = lancer("preparer", "--landing", "lespass")

    tenant.refresh_from_db()
    assert tenant.categorie == Client.SALLE_SPECTACLE
    assert "PASSAGE À BLANC" in sortie


def test_preparer_refuse_une_deuxieme_landing(landing):
    with pytest.raises(CommandError, match="lespass"):
        lancer("preparer", "--landing", "festival", "--appliquer")


@pytest.mark.parametrize("schema", ["public", "meta", "schema-inconnu"])
def test_preparer_refuse_un_schema_qui_n_est_pas_un_lieu(aucune_landing, schema):
    with pytest.raises(CommandError):
        lancer("preparer", "--landing", schema, "--appliquer")


# --- basculer ---


def test_basculer_donne_les_domaines_de_la_racine_a_la_landing(landing):
    basculer("--appliquer")

    domaines = photo_des_domaines()
    assert domaines[DOMAINE_RACINE] == ("lespass", True)
    assert domaines[f"www.{DOMAINE_RACINE}"] == ("lespass", False)
    assert domaines[DOMAINE_PROVISOIRE] == ("lespass", False)
    assert domaines[DOMAINE_DU_GUICHET_APRES] == ("public", True)


def test_basculer_laisse_a_public_les_autres_guichets(landing, tenant_public):  # noqa: F811
    Domain.objects.create(
        domain="auth.autre.localhost", tenant=tenant_public, is_primary=False
    )

    basculer("--appliquer")

    assert photo_des_domaines()["auth.autre.localhost"] == ("public", False)


def test_basculer_rend_les_pages_visibles_des_moteurs(landing):
    basculer("--appliquer")

    assert pages_masquees(landing) == 0


def test_basculer_a_blanc_montre_le_resultat_sans_rien_ecrire(landing, recalcul_seo):
    domaines_avant = photo_des_domaines()
    pages_masquees_avant = pages_masquees(landing)

    sortie = basculer()

    assert photo_des_domaines() == domaines_avant
    assert pages_masquees(landing) == pages_masquees_avant
    recalcul_seo.delay.assert_not_called()
    assert "PASSAGE À BLANC" in sortie
    assert f"{DOMAINE_DU_GUICHET_APRES} (principal)" in sortie


def test_basculer_vide_le_domaine_garde_en_cache_et_relance_le_seo(
    landing,
    tenant_public,  # noqa: F811
    recalcul_seo,
):
    # La clé est préfixée par le schéma courant : on l'écrit chez chacun des deux.
    # / The key is prefixed by the current schema: write it in both.
    for tenant_concerne in (landing, tenant_public):
        with tenant_context(tenant_concerne):
            cache.set(
                f"canonical_primary_domain:{tenant_concerne.schema_name}", "ancien", 60
            )

    basculer("--appliquer")

    for tenant_concerne in (landing, tenant_public):
        with tenant_context(tenant_concerne):
            cle = f"canonical_primary_domain:{tenant_concerne.schema_name}"
            assert cache.get(cle) is None
    recalcul_seo.delay.assert_called_once_with()


def test_basculer_refuse_un_lieu_non_prepare(landing):
    Client.objects.filter(pk=landing.pk).update(categorie=Client.SALLE_SPECTACLE)

    with pytest.raises(CommandError, match="preparer"):
        basculer("--appliquer")


def test_basculer_refuse_sans_accueil_publie(landing):
    with tenant_context(landing):
        Page.objects.filter(est_accueil=True).update(publie=False)

    with pytest.raises(CommandError, match="accueil"):
        basculer("--appliquer")


@pytest.mark.parametrize(
    "guichet", ["auth.inconnu.localhost", DOMAINE_RACINE, DOMAINE_D_UN_LIEU]
)
def test_basculer_refuse_un_mauvais_guichet(landing, guichet):
    domaines_avant = photo_des_domaines()

    with pytest.raises(CommandError):
        basculer("--appliquer", guichet=guichet)

    assert photo_des_domaines() == domaines_avant


def test_basculer_refuse_une_deuxieme_fois(landing):
    basculer("--appliquer")

    with pytest.raises(CommandError):
        basculer("--appliquer")


def test_apres_la_bascule_on_se_connecte_sur_un_lieu_et_sur_la_landing(
    landing,
    menage,  # noqa: F811
    taches_patchees,  # noqa: F811
):
    basculer("--appliquer")

    for domaine_du_lieu in (DOMAINE_D_UN_LIEU, DOMAINE_RACINE):
        email = menage.nouvel_email()
        client_du_lieu = ClientDeTest(HTTP_HOST=domaine_du_lieu)
        client_du_guichet = ClientDeTest(
            HTTP_HOST=DOMAINE_DU_GUICHET_APRES, REMOTE_ADDR=menage.nouvelle_ip()
        )

        reponse_du_depart, state = partir_vers_le_guichet(client_du_lieu, "/event/x/")
        assert urlparse(reponse_du_depart.url).netloc == DOMAINE_DU_GUICHET_APRES

        reponse_du_guichet = se_connecter_sur_le_guichet(
            client_du_guichet, taches_patchees["mail"], email, domaine_du_lieu, state
        )
        url_de_retour = urlparse(reponse_du_guichet["HX-Redirect"])
        assert url_de_retour.netloc == domaine_du_lieu
        client_du_lieu.get(f"{url_de_retour.path}?{url_de_retour.query}")

        compte = TibilletUser.objects.get(email=email)
        assert compte_connecte(client_du_lieu) == str(compte.pk)


# --- Les données de démo / Demo data ---


def test_la_demo_donne_la_racine_a_la_landing_une_seule_fois(
    racine_servie_par_public, recalcul_seo
):
    demo = CommandeDeDemo(stdout=StringIO())

    demo._donner_la_racine_a_la_landing()
    demo._donner_la_racine_a_la_landing()

    domaines = photo_des_domaines()
    assert domaines[DOMAINE_RACINE] == ("landing", True)
    assert domaines[DOMAINE_DU_GUICHET_APRES] == ("public", True)
    recalcul_seo.delay.assert_called_once_with()


# --- revenir ---


def test_revenir_rend_l_etat_de_depart(landing, recalcul_seo):
    domaines_avant = photo_des_domaines()
    pages_masquees_avant = pages_masquees(landing)

    basculer("--appliquer")
    revenir("--appliquer")

    assert photo_des_domaines() == domaines_avant
    assert pages_masquees(landing) == pages_masquees_avant
    assert recalcul_seo.delay.call_count == 2


def test_revenir_a_blanc_ne_change_rien(landing):
    basculer("--appliquer")
    domaines_apres_la_bascule = photo_des_domaines()

    revenir()

    assert photo_des_domaines() == domaines_apres_la_bascule
    assert pages_masquees(landing) == 0


def test_revenir_refuse_avant_la_bascule(landing):
    with pytest.raises(CommandError):
        revenir("--appliquer")


@pytest.mark.parametrize("provisoire", [DOMAINE_D_UN_LIEU, DOMAINE_RACINE])
def test_revenir_refuse_une_mauvaise_adresse_provisoire(landing, provisoire):
    basculer("--appliquer")

    with pytest.raises(CommandError):
        revenir("--appliquer", provisoire=provisoire)
