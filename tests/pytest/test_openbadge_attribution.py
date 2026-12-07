"""
Donner un badge, et l'envoyer vers Brevo et Ghost.
/ Giving a badge, and pushing it to Brevo and Ghost.

LOCALISATION : tests/pytest/test_openbadge_attribution.py

Code testé / Tested code : openbadge/services.py, openbadge/signals.py
(lancer_l_envoi_vers_brevo_et_ghost), openbadge/tasks.py (envoyer_le_badge_vers_brevo_et_ghost)
Spec : TECH_DOC/SESSIONS/OPENBADGE/SPEC.md (§5.2, §5.4)

Chaque test est marqué `django_db` : transaction annulée à la fin.
La Configuration n'est jamais enregistrée : `configuration_modifiee` la change en mémoire.
Brevo et Ghost ne sont jamais appelés pour de vrai : le SDK et send_to_ghost_email sont simulés.
/ Rolled back; Configuration changed in memory only; Brevo and Ghost are mocked.

Lancer / Run : make test ARGS="tests/pytest/test_openbadge_attribution.py"
"""

from types import SimpleNamespace
from unittest import mock

import pytest
from django_tenants.utils import tenant_context

from fabriques_panier import (
    configuration_modifiee,
    creer_utilisateur,
    identifiant_unique,
    noms_des_taches,
    taches_celery_enregistrees,
)

pytestmark = pytest.mark.django_db


def creer_un_badge(**autres_champs):
    from openbadge.models import Badge

    return Badge.objects.create(
        nom=f"TEST_badge {identifiant_unique()}", **autres_champs
    )


def donner(personne, badge):
    from openbadge.models import AttributionDeBadge
    from openbadge.services import attribuer_un_badge

    return attribuer_un_badge(personne, badge, AttributionDeBadge.ADMIN)


# ---------------------------------------------------------------------------
# Le service / The service
# ---------------------------------------------------------------------------


def test_attribuer_cree_une_ligne(tenant):
    from openbadge.models import AttributionDeBadge

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        badge = creer_un_badge()
        personne = creer_utilisateur()

        attribution = donner(personne, badge)

        assert attribution is not None
        assert (
            AttributionDeBadge.objects.filter(badge=badge, user=personne).count() == 1
        )


def test_attribuer_deux_fois_ne_cree_qu_une_ligne(tenant):
    from openbadge.models import AttributionDeBadge

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        badge = creer_un_badge()
        personne = creer_utilisateur()

        donner(personne, badge)
        donner(personne, badge)

        assert (
            AttributionDeBadge.objects.filter(badge=badge, user=personne).count() == 1
        )


def test_module_eteint_rien_n_est_attribue(tenant):
    from openbadge.models import AttributionDeBadge

    with tenant_context(tenant), configuration_modifiee(module_openbadge=False):
        badge = creer_un_badge()
        personne = creer_utilisateur()

        attribution = donner(personne, badge)

        assert attribution is None
        assert not AttributionDeBadge.objects.filter(badge=badge).exists()


def test_user_none_rien_n_est_attribue(tenant):
    from openbadge.models import AttributionDeBadge

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        badge = creer_un_badge()

        attribution = donner(None, badge)

        assert attribution is None
        assert not AttributionDeBadge.objects.filter(badge=badge).exists()


def test_la_creation_programme_l_envoi_apres_commit(
    tenant, django_capture_on_commit_callbacks
):
    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        badge = creer_un_badge()
        personne = creer_utilisateur()

        with taches_celery_enregistrees() as taches_demandees:
            with django_capture_on_commit_callbacks(execute=True):
                donner(personne, badge)
                # Avant le commit, rien n'est parti. / Nothing sent before commit.
                assert taches_demandees == []

        assert noms_des_taches(taches_demandees) == [
            "envoyer_le_badge_vers_brevo_et_ghost"
        ]


def test_une_attribution_deja_detenue_ne_relance_pas_l_envoi(
    tenant, django_capture_on_commit_callbacks
):
    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        badge = creer_un_badge()
        personne = creer_utilisateur()
        donner(personne, badge)

        with taches_celery_enregistrees() as taches_demandees:
            with django_capture_on_commit_callbacks(execute=True):
                donner(personne, badge)

        assert taches_demandees == []


# ---------------------------------------------------------------------------
# L'envoi vers Brevo et Ghost / The Brevo and Ghost push
# ---------------------------------------------------------------------------


def faux_sdk_brevo():
    """
    Un faux client Brevo : create_folder rend l'id 11, create_list rend l'id 22.
    / A fake Brevo client: folder id 11, list id 22.
    """
    api_des_contacts = mock.MagicMock()
    api_des_contacts.create_folder.return_value = SimpleNamespace(id=11)
    api_des_contacts.create_list.return_value = SimpleNamespace(id=22)
    return api_des_contacts


def configurations_brevo_et_ghost(brevo_actif, ghost_actif):
    """
    Remplace get_solo de BrevoConfig et GhostConfig, sans rien enregistrer.
    La ligne BrevoConfig existe bien en base : le verrou select_for_update la relit.

    INDISPENSABLE, set_to_cache neutralisé : django-solo met en cache (memcached) chaque
    BrevoConfig enregistré. Le rollback du test n'annule pas ce cache : sans ce patch, le
    serveur live lirait une fausse clé ou un faux id de dossier.
    / Patches get_solo of both configs. set_to_cache is disabled: the solo cache is not
    rolled back and would leak to the live server.
    """
    from BaseBillet.models import BrevoConfig, GhostConfig

    brevo_config = BrevoConfig.get_solo()
    brevo_config.api_key = "cle-chiffree-factice" if brevo_actif else None
    ghost_config = SimpleNamespace(
        ghost_url="https://ghost.example" if ghost_actif else "",
        ghost_key="cle" if ghost_actif else "",
    )
    return [
        mock.patch.object(BrevoConfig, "get_solo", return_value=brevo_config),
        mock.patch.object(BrevoConfig, "get_api_key", return_value="cle-en-clair"),
        mock.patch.object(BrevoConfig, "set_to_cache"),
        mock.patch.object(GhostConfig, "get_solo", return_value=ghost_config),
    ]


def envoyer(attribution, brevo_actif=True, ghost_actif=True):
    """
    Lance la tâche d'envoi pour de vrai (sans worker), Brevo et Ghost simulés.
    Rend (le faux client Brevo, le faux send_to_ghost_email).
    / Runs the push task synchronously, with Brevo and Ghost mocked.
    """
    import sib_api_v3_sdk

    from openbadge.tasks import envoyer_le_badge_vers_brevo_et_ghost

    api_des_contacts = faux_sdk_brevo()
    patches = configurations_brevo_et_ghost(brevo_actif, ghost_actif)
    for patch_a_activer in patches:
        patch_a_activer.start()
    try:
        with (
            mock.patch.object(
                sib_api_v3_sdk, "ContactsApi", return_value=api_des_contacts
            ),
            mock.patch("openbadge.tasks.send_to_ghost_email") as faux_envoi_ghost,
        ):
            envoyer_le_badge_vers_brevo_et_ghost(str(attribution.uuid))
    finally:
        for patch_a_arreter in patches:
            patch_a_arreter.stop()
    return api_des_contacts, faux_envoi_ghost


def test_brevo_cree_dossier_et_liste_une_seule_fois(tenant):
    from BaseBillet.models import BrevoConfig
    from openbadge.models import Badge

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        BrevoConfig.objects.filter(pk=BrevoConfig.get_solo().pk).update(
            brevo_folder_id=None
        )
        badge = creer_un_badge()
        premiere_attribution = donner(creer_utilisateur(), badge)
        seconde_attribution = donner(creer_utilisateur(), badge)

        premier_client, _faux_ghost = envoyer(premiere_attribution)
        second_client, _faux_ghost = envoyer(seconde_attribution)

        assert premier_client.create_folder.call_count == 1
        assert premier_client.create_list.call_count == 1
        assert second_client.create_folder.call_count == 0
        assert second_client.create_list.call_count == 0
        assert Badge.objects.get(pk=badge.pk).brevo_list_id == 22
        assert (
            BrevoConfig.objects.get(pk=BrevoConfig.get_solo().pk).brevo_folder_id == 11
        )

        contact_envoye = second_client.create_contact.call_args.args[0]
        assert contact_envoye.email == seconde_attribution.user.email
        assert contact_envoye.list_ids == [22]
        assert contact_envoye.update_enabled is True


def test_ghost_recoit_l_etiquette_du_badge(tenant):
    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        badge = creer_un_badge()
        personne = creer_utilisateur(prenom="Lucie", nom="Martin")
        attribution = donner(personne, badge)

        _client_brevo, faux_envoi_ghost = envoyer(attribution, brevo_actif=False)

        faux_envoi_ghost.assert_called_once_with(
            personne.email, "Lucie Martin", etiquettes_en_plus=[badge.nom]
        )


def test_sans_cle_brevo_ni_ghost_la_tache_ne_fait_rien(tenant):
    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        attribution = donner(creer_utilisateur(), creer_un_badge())

        client_brevo, faux_envoi_ghost = envoyer(
            attribution, brevo_actif=False, ghost_actif=False
        )

        faux_envoi_ghost.assert_not_called()
        client_brevo.create_contact.assert_not_called()
