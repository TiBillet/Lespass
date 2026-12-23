"""
Auteur d'un évènement (« Créé par ») quand il est créé depuis l'admin.
/ Event author ("Créé par") when the event is created from the admin.

LOCALISATION : tests/pytest/test_admin_auteur_evenement.py

Code testé / Tested code (Administration/admin_tenant.py) :
- EventAdmin.save_model : création et modification
- EventAdmin.duplicate_day_plus_one et _duplicate_event
- EventResource.before_save_instance : import CSV

Lancer / Run : make test ARGS="tests/pytest/test_admin_auteur_evenement.py"
"""

from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.urls import reverse
from django.utils import timezone, translation
from django_tenants.utils import tenant_context

from fabriques_panier import creer_utilisateur

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _langue_par_defaut_apres_chaque_test():
    """Les signaux activent la langue du lieu sans la remettre (tests/PIEGES.md, 10.5).
    / Signals activate the venue language without resetting it."""
    yield
    translation.deactivate()


def enregistrer_dans_l_admin(evenement, utilisateur, change, monkeypatch):
    """Appelle EventAdmin.save_model comme le fait le formulaire de l'admin.
    / Calls EventAdmin.save_model the way the admin form does."""
    from Administration.admin_tenant import EventAdmin, staff_admin_site
    from BaseBillet.models import Event

    admin_des_evenements = EventAdmin(Event, staff_admin_site)
    # Les avertissements de créneau passent par les messages de la requête : hors sujet ici.
    # / Time slot warnings need request messages: out of scope here.
    monkeypatch.setattr(
        admin_des_evenements,
        "_avertir_si_le_creneau_est_deja_occupe",
        lambda request, evenement: None,
    )
    requete = SimpleNamespace(user=utilisateur)
    admin_des_evenements.save_model(requete, evenement, form=None, change=change)


def test_un_evenement_cree_dans_l_admin_a_l_admin_pour_auteur(
    admin_user, tenant, monkeypatch
):
    """Création : l'auteur est l'admin connecté. / Creation: the author is the admin."""
    from BaseBillet.models import Event

    with tenant_context(tenant):
        evenement = Event(
            name=f"Auteur {uuid4()}", datetime=timezone.now() + timedelta(days=5)
        )
        enregistrer_dans_l_admin(
            evenement, admin_user, change=False, monkeypatch=monkeypatch
        )
        evenement.refresh_from_db()
        assert evenement.created_by == admin_user


def test_modifier_une_proposition_ne_change_pas_son_auteur(
    admin_user, tenant, monkeypatch
):
    """Modification : le proposeur reste l'auteur. / Edit: the proposer stays the author."""
    from BaseBillet.models import Event

    with tenant_context(tenant):
        proposeur = creer_utilisateur()
        evenement = Event.objects.create(
            name=f"Proposition {uuid4()}",
            datetime=timezone.now() + timedelta(days=5),
            created_by=proposeur,
        )
        enregistrer_dans_l_admin(
            evenement, admin_user, change=True, monkeypatch=monkeypatch
        )
        evenement.refresh_from_db()
        assert evenement.created_by == proposeur


def test_un_doublon_et_ses_enfants_ont_l_admin_pour_auteur(
    admin_client, admin_user, tenant
):
    """Duplication depuis la liste : l'auteur est l'admin qui duplique, pas le proposeur.
    / Duplication from the list: the author is the duplicating admin, not the proposer."""
    from BaseBillet.models import Event

    with tenant_context(tenant):
        proposeur = creer_utilisateur()
        original = Event.objects.create(
            name=f"Original {uuid4()}",
            datetime=timezone.now() + timedelta(days=5),
            created_by=proposeur,
        )
        Event.objects.create(
            name=f"Enfant {uuid4()}",
            datetime=timezone.now() + timedelta(days=5),
            parent=original,
            categorie=Event.ACTION,
            created_by=proposeur,
        )
        reponse = admin_client.get(
            reverse(
                "staff_admin:BaseBillet_event_duplicate_day_plus_one",
                args=[original.pk],
            ),
            HTTP_REFERER=reverse("staff_admin:BaseBillet_event_changelist"),
        )
        assert reponse.status_code == 302

        doublon = Event.objects.exclude(pk=original.pk).get(name=original.name)
        assert doublon.created_by == admin_user
        assert doublon.children.get().created_by == admin_user
        original.refresh_from_db()
        assert original.created_by == proposeur


def test_un_evenement_importe_a_l_admin_pour_auteur(admin_user, tenant):
    """Import CSV : l'auteur des nouveaux évènements est l'admin qui importe.
    Un évènement déjà en base garde son auteur.
    / CSV import: new events get the importing admin; existing ones keep their author."""
    from tablib import Dataset

    from Administration.admin_tenant import EventResource
    from BaseBillet.models import Event

    with tenant_context(tenant):
        proposeur = creer_utilisateur()
        date_de_l_evenement = (timezone.now() + timedelta(days=5)).replace(
            microsecond=0
        )
        existant = Event.objects.create(
            name=f"Existant {uuid4()}",
            datetime=date_de_l_evenement,
            created_by=proposeur,
        )
        nom_du_nouveau = f"Nouveau {uuid4()}"
        date_en_texte = timezone.localtime(date_de_l_evenement).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        lignes = Dataset(headers=["name", "datetime", "short_description"])
        lignes.append([nom_du_nouveau, date_en_texte, "Importé"])
        lignes.append([existant.name, date_en_texte, "Importé"])

        EventResource().import_data(lignes, raise_errors=True, user=admin_user)

        assert Event.objects.get(name=nom_du_nouveau).created_by == admin_user
        existant.refresh_from_db()
        assert existant.short_description == "Importé"
        assert existant.created_by == proposeur
