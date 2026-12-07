"""
« Mon compte » : mes badges, la demande de badge, le mail aux admins, le récap du matin.
/ "My account": my badges, badge request, admin mail, morning recap.

LOCALISATION : tests/pytest/test_openbadge_mon_compte.py

Code testé / Tested code : BaseBillet/views.py (MyAccount.openbadges, MyAccount.demander_openbadge),
openbadge/serializers.py, Administration/recap_quotidien.py (_rubrique_demandes_de_badge)
Spec : TECH_DOC/SESSIONS/OPENBADGE/SPEC.md (§5.5, §5.7)

Client de test sur le lieu `lespass`. La Configuration n'est jamais enregistrée :
`configuration_modifiee` la change en mémoire. Chaque test est marqué `django_db`.
/ Test client on `lespass`. Configuration changed in memory only. Rolled back.

Lancer / Run : make test ARGS="tests/pytest/test_openbadge_mon_compte.py"
"""

from datetime import timedelta

import pytest
from django.test import Client
from django.utils import timezone
from django_tenants.utils import tenant_context

from fabriques_panier import (
    configuration_modifiee,
    creer_utilisateur,
    identifiant_unique,
    noms_des_taches,
    taches_celery_enregistrees,
)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _langue_par_defaut_apres_chaque_test():
    """Les vues activent la langue du lieu sans la remettre (tests/PIEGES.md, 10.5).
    / Views activate the venue language without resetting it."""
    from django.utils import translation

    yield
    translation.deactivate()


@pytest.fixture(autouse=True)
def _fedow_simule():
    """
    MyAccount.dispatch crée le portefeuille de la personne chez Fedow si elle n'en a pas.
    Fedow n'est pas joignable en test : on le simule. Ce n'est pas l'objet de ces tests.
    / MyAccount.dispatch creates the wallet at Fedow; Fedow is mocked here.
    """
    from unittest import mock

    with mock.patch("BaseBillet.views.FedowAPI"):
        yield


def navigateur(utilisateur):
    """Client connecté sur `lespass`, en français. / Logged-in client on `lespass`, in French."""
    client = Client(HTTP_HOST="lespass.tibillet.localhost", HTTP_ACCEPT_LANGUAGE="fr")
    client.force_login(utilisateur)
    return client


def creer_un_badge(**autres_champs):
    from openbadge.models import Badge

    return Badge.objects.create(
        nom=f"TEST_badge {identifiant_unique()}", **autres_champs
    )


def adresse_de_la_demande(badge):
    return f"/my_account/{badge.uuid}/demander_openbadge/"


# ---------------------------------------------------------------------------
# La page « Mes badges » / The "My badges" page
# ---------------------------------------------------------------------------


def test_page_mes_badges_404_si_module_eteint(tenant):
    with tenant_context(tenant), configuration_modifiee(module_openbadge=False):
        reponse = navigateur(creer_utilisateur()).get("/my_account/openbadges/")

    assert reponse.status_code == 404


def test_page_mes_badges_liste_les_badges_recus_et_les_reclamables(tenant):
    from openbadge.models import AttributionDeBadge

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        badge_recu = creer_un_badge()
        badge_reclamable = creer_un_badge(peut_etre_reclame=True)
        badge_reserve_a_l_equipe = creer_un_badge(peut_etre_reclame=False)
        personne = creer_utilisateur()
        AttributionDeBadge.objects.create(badge=badge_recu, user=personne)

        reponse = navigateur(personne).get("/my_account/openbadges/")

    contenu = reponse.content.decode()
    assert reponse.status_code == 200
    assert f'data-testid="openbadge-badge-recu-{badge_recu.uuid}"' in contenu
    assert f'data-testid="openbadge-bouton-demander-{badge_reclamable.uuid}"' in contenu
    assert badge_reserve_a_l_equipe.nom not in contenu


# ---------------------------------------------------------------------------
# La demande / The request
# ---------------------------------------------------------------------------


def test_demander_un_badge_cree_la_demande_et_programme_le_mail(
    tenant, django_capture_on_commit_callbacks
):
    from openbadge.models import DemandeDeBadge

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        badge = creer_un_badge(peut_etre_reclame=True)
        personne = creer_utilisateur()

        with taches_celery_enregistrees() as taches_demandees:
            with django_capture_on_commit_callbacks(execute=True):
                reponse = navigateur(personne).post(adresse_de_la_demande(badge))

        assert reponse.status_code == 200
        assert (
            f'data-testid="openbadge-demande-envoyee-{badge.uuid}"'
            in reponse.content.decode()
        )
        assert DemandeDeBadge.objects.filter(
            badge=badge, user=personne, statut=DemandeDeBadge.EN_ATTENTE
        ).exists()
        assert noms_des_taches(taches_demandees) == [
            "envoyer_le_mail_de_demande_aux_admins"
        ]


def test_demander_un_badge_non_reclamable_refuse_422(tenant):
    from openbadge.models import DemandeDeBadge

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        badge = creer_un_badge(peut_etre_reclame=False)
        personne = creer_utilisateur()

        reponse = navigateur(personne).post(adresse_de_la_demande(badge))

        assert reponse.status_code == 422
        assert not DemandeDeBadge.objects.filter(badge=badge).exists()


def test_demander_un_badge_deja_detenu_refuse_422(tenant):
    from openbadge.models import AttributionDeBadge, DemandeDeBadge

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        badge = creer_un_badge(peut_etre_reclame=True)
        personne = creer_utilisateur()
        AttributionDeBadge.objects.create(badge=badge, user=personne)

        reponse = navigateur(personne).post(adresse_de_la_demande(badge))

        assert reponse.status_code == 422
        assert not DemandeDeBadge.objects.filter(badge=badge).exists()


def test_seconde_demande_en_attente_refusee_422(tenant):
    from openbadge.models import DemandeDeBadge

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        badge = creer_un_badge(peut_etre_reclame=True)
        personne = creer_utilisateur()
        client = navigateur(personne)

        with taches_celery_enregistrees():
            client.post(adresse_de_la_demande(badge))
            seconde_reponse = client.post(adresse_de_la_demande(badge))

        assert seconde_reponse.status_code == 422
        assert DemandeDeBadge.objects.filter(badge=badge, user=personne).count() == 1


def test_le_mail_aux_admins_se_rend_sans_erreur(tenant):
    from unittest import mock

    from openbadge.models import DemandeDeBadge
    from openbadge.tasks import envoyer_le_mail_de_demande_aux_admins

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        badge = creer_un_badge(peut_etre_reclame=True)
        demande = DemandeDeBadge.objects.create(badge=badge, user=creer_utilisateur())

        with mock.patch("openbadge.tasks.send_email_generique") as faux_envoi:
            envoyer_le_mail_de_demande_aux_admins(str(demande.uuid))

        assert faux_envoi.call_count >= 1
        contexte_du_mail = faux_envoi.call_args.kwargs["context"]
        assert badge.nom in contexte_du_mail["main_text"]


# ---------------------------------------------------------------------------
# Le récap du matin / The morning recap
# ---------------------------------------------------------------------------


def test_rubrique_du_recap_liste_les_demandes_de_la_periode(tenant):
    from Administration.recap_quotidien import _rubrique_demandes_de_badge
    from openbadge.models import DemandeDeBadge

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        badge = creer_un_badge(peut_etre_reclame=True)
        personne = creer_utilisateur(prenom="Lucie", nom="Martin")
        DemandeDeBadge.objects.create(badge=badge, user=personne)
        maintenant = timezone.now()

        rubrique = _rubrique_demandes_de_badge(
            maintenant - timedelta(hours=1),
            maintenant + timedelta(hours=1),
            "lespass.example",
        )

    assert rubrique["cle"] == "demandes_de_badge"
    assert rubrique["nombre"] >= 1
    textes_des_lignes = [ligne["texte"] for ligne in rubrique["lignes"]]
    assert f"Lucie Martin — {badge.nom}" in textes_des_lignes


def test_rubrique_du_recap_absente_si_module_eteint(tenant):
    from Administration.recap_quotidien import _rubrique_demandes_de_badge
    from openbadge.models import DemandeDeBadge

    with tenant_context(tenant), configuration_modifiee(module_openbadge=False):
        badge = creer_un_badge(peut_etre_reclame=True)
        DemandeDeBadge.objects.create(badge=badge, user=creer_utilisateur())
        maintenant = timezone.now()

        rubrique = _rubrique_demandes_de_badge(
            maintenant - timedelta(hours=1),
            maintenant + timedelta(hours=1),
            "lespass.example",
        )

    assert rubrique is None
