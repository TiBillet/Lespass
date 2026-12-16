"""
tests/pytest/test_reseaux_sociaux_statut.py
Le statut de communication d'un événement : valeur par défaut, choix proposés
dans l'admin selon le module « Réseaux sociaux », remise à zéro à la duplication.
/ An event's communication status: default value, choices offered in the admin
depending on the social networks module, reset on duplication.

LOCALISATION : tests/pytest/test_reseaux_sociaux_statut.py

Code testé :
- BaseBillet/models.py : Event.statut_communication et ses constantes COMMUNICATION_*
- Administration/admin_tenant.py : EventAdmin.formfield_for_choice_field(),
  EventAdmin._duplicate_event()

Spécification : TECH_DOC/SESSIONS/RESEAUX_SOCIAUX/SPEC.md (§7.3)

Lancer / Run : make test ARGS="tests/pytest/test_reseaux_sociaux_statut.py"
"""

import sys

# Le code Django vit dans /DjangoFiles a l'interieur du conteneur.
# / Django code lives in /DjangoFiles inside the container.
sys.path.insert(0, "/DjangoFiles")

import django  # noqa: E402

django.setup()

from datetime import timedelta  # noqa: E402

from django.db import connection  # noqa: E402
from django.test import RequestFactory  # noqa: E402
from django.utils import timezone  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402

from Administration.admin_tenant import EventAdmin, staff_admin_site  # noqa: E402
from AuthBillet.models import TibilletUser  # noqa: E402
from BaseBillet.models import Configuration, Event  # noqa: E402
from reseaux_sociaux.models import PreparationCommunication  # noqa: E402


class StatutDeCommunicationTestCase(FastTenantTestCase):
    """
    Le lieu de test, avec un admin et une requête pour appeler l'admin des événements.
    / The test venue, with an admin and a request to call the event admin.
    """

    @classmethod
    def get_test_schema_name(cls):
        return "test_reseaux_sociaux_statut"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-reseaux-sociaux-statut.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test reseaux sociaux statut"

    def setUp(self):
        """
        Le rollback du test précédent a rendu le `search_path` au public : on se
        replace dans le schéma du lieu de test.
        / Previous rollback reset search_path: switch back to the test venue.
        """
        connection.set_tenant(self.tenant)

        adresse_de_l_admin = "admin-statut-com@example.org"
        self.administrateur = TibilletUser.objects.create(
            email=adresse_de_l_admin,
            username=adresse_de_l_admin,
            is_superuser=True,
        )
        self.requete_de_l_admin = RequestFactory().get("/admin/BaseBillet/event/")
        self.requete_de_l_admin.user = self.administrateur

    def regler_le_module_reseaux_sociaux(self, module_actif):
        """
        Allume ou éteint le module « Réseaux sociaux » du lieu de test.
        / Turns the venue's social networks module on or off.
        """
        configuration = Configuration.get_solo()
        configuration.module_reseaux_sociaux = module_actif
        configuration.save()

    def valeurs_proposees_pour_le_statut(self):
        """
        Les valeurs du menu « Statut de la com' » de l'admin, sans l'option vide.
        / The admin's status menu values, without the empty option.
        """
        admin_des_evenements = EventAdmin(Event, staff_admin_site)
        champ_du_formulaire = admin_des_evenements.formfield_for_choice_field(
            Event._meta.get_field("statut_communication"),
            self.requete_de_l_admin,
        )
        valeurs_proposees = []
        for valeur, _libelle in champ_du_formulaire.choices:
            if valeur != "":
                valeurs_proposees.append(valeur)
        return valeurs_proposees

    def test_un_nouvel_evenement_n_a_pas_besoin_de_com(self):
        """
        Un événement créé sans préciser le statut est « Pas besoin de com' ».
        / A new event without an explicit status needs no communication.
        """
        evenement = Event.objects.create(
            name="TEST_statut_com nouvel evenement",
            datetime=timezone.now() + timedelta(days=10),
        )
        evenement.refresh_from_db()
        assert evenement.statut_communication == "N"
        assert evenement.statut_communication == Event.COMMUNICATION_PAS_BESOIN

    def test_sans_le_module_pas_besoin_a_faire_et_publiee_sont_proposes(self):
        """
        Module éteint : « Pas besoin », « Com' à faire » et « Publiée ».
        « À programmer », « Programmée » et « En erreur » ne sont pas proposés :
        sans le module, rien ne publie.
        / Module off: "No need", "To do" and "Published" only.
        """
        self.regler_le_module_reseaux_sociaux(False)

        # Précondition : aucun événement du lieu n'a un statut du module. Sinon les
        # six choix restent proposés (tests suivants).
        # / Precondition: no event of the venue has a module status.
        aucun_evenement_avec_un_statut_du_module = not Event.objects.filter(
            statut_communication__in=[
                Event.COMMUNICATION_A_PROGRAMMER,
                Event.COMMUNICATION_PROGRAMMEE,
                Event.COMMUNICATION_EN_ERREUR,
            ]
        ).exists()
        assert aucun_evenement_avec_un_statut_du_module

        assert self.valeurs_proposees_pour_le_statut() == ["N", "A", "F"]

    def test_sans_le_module_un_statut_programme_existant_reste_propose(self):
        """
        Module éteint, mais un événement du lieu est déjà « Programmée » : les
        six statuts restent proposés. Sinon le menu n'aurait pas sa valeur et
        l'enregistrement remettrait le statut à « Pas besoin » sans prévenir.
        / Module off but an event is already scheduled: the six statuses stay.
        """
        self.regler_le_module_reseaux_sociaux(False)
        Event.objects.create(
            name="TEST_statut_com evenement deja programme",
            datetime=timezone.now() + timedelta(days=10),
            statut_communication=Event.COMMUNICATION_PROGRAMMEE,
        )
        assert self.valeurs_proposees_pour_le_statut() == ["N", "A", "R", "P", "F", "E"]

    def test_sans_le_module_un_statut_en_erreur_existant_reste_propose(self):
        """
        Module éteint, mais un événement du lieu est « En erreur » : les six
        statuts restent proposés, pour ne pas effacer ce statut à l'enregistrement.
        / Module off but an event is in error: the six statuses stay.
        """
        self.regler_le_module_reseaux_sociaux(False)
        Event.objects.create(
            name="TEST_statut_com evenement en erreur",
            datetime=timezone.now() + timedelta(days=10),
            statut_communication=Event.COMMUNICATION_EN_ERREUR,
        )
        assert self.valeurs_proposees_pour_le_statut() == ["N", "A", "R", "P", "F", "E"]

    def test_avec_le_module_les_six_statuts_sont_proposes(self):
        """
        Module allumé : les six statuts sont proposés, dans l'ordre.
        / Module on: the six statuses are offered, in order.
        """
        self.regler_le_module_reseaux_sociaux(True)
        assert self.valeurs_proposees_pour_le_statut() == ["N", "A", "R", "P", "F", "E"]

    def test_un_evenement_duplique_repart_sans_besoin_de_com(self):
        """
        Le doublon d'un événement « Programmée » repart à « Pas besoin de com' ».
        Sinon il naîtrait « Programmée », sans aucune publication.
        / The duplicate of a scheduled event starts again with "no need".
        """
        evenement_source = Event.objects.create(
            name="TEST_statut_com evenement programme",
            datetime=timezone.now() + timedelta(days=10),
            statut_communication=Event.COMMUNICATION_PROGRAMMEE,
        )

        admin_des_evenements = EventAdmin(Event, staff_admin_site)
        evenement_duplique = admin_des_evenements._duplicate_event(
            evenement_source, date_adjustment="week"
        )

        evenement_duplique.refresh_from_db()
        evenement_source.refresh_from_db()
        assert evenement_duplique.pk != evenement_source.pk
        assert evenement_duplique.statut_communication == "N"
        assert evenement_source.statut_communication == "P"

    def test_les_enfants_dupliques_repartent_sans_besoin_de_com(self):
        """
        Le doublon d'un enfant (bénévolat, catégorie ACTION) « Programmée » repart
        lui aussi à « Pas besoin de com' ».
        / The duplicate of a scheduled ACTION child also starts again with "no need".
        """
        evenement_source = Event.objects.create(
            name="TEST_statut_com evenement parent",
            datetime=timezone.now() + timedelta(days=10),
        )
        Event.objects.create(
            name="TEST_statut_com enfant programme",
            datetime=timezone.now() + timedelta(days=10),
            parent=evenement_source,
            categorie=Event.ACTION,
            statut_communication=Event.COMMUNICATION_PROGRAMMEE,
        )

        admin_des_evenements = EventAdmin(Event, staff_admin_site)
        evenement_duplique = admin_des_evenements._duplicate_event(
            evenement_source, date_adjustment="week"
        )

        enfants_dupliques = Event.objects.filter(parent=evenement_duplique)
        assert enfants_dupliques.count() == 1
        assert enfants_dupliques.first().statut_communication == "N"

    def test_le_doublon_garde_les_mentions_et_regenere_les_textes(self):
        """
        Le doublon reprend les comptes à mentionner de l'original. Ses textes sont
        régénérés depuis les modèles : le texte modifié à la main de l'original ne
        le suit pas. Les publications de l'original ne sont pas recopiées.
        / The duplicate keeps the mentions; its texts are regenerated from templates.
        """
        evenement_source = Event.objects.create(
            name="TEST_statut_com evenement avec mentions",
            datetime=timezone.now() + timedelta(days=10),
        )
        PreparationCommunication.objects.create(
            event=evenement_source,
            texte_mastodon="Texte retouché à la main",
            mentions_instagram="@artiste",
            mentions_mastodon="@artiste@pouet.example",
        )

        admin_des_evenements = EventAdmin(Event, staff_admin_site)
        evenement_duplique = admin_des_evenements._duplicate_event(
            evenement_source, date_adjustment="week"
        )

        preparation_du_doublon = PreparationCommunication.objects.get(
            event=evenement_duplique
        )
        assert preparation_du_doublon.mentions_instagram == "@artiste"
        assert preparation_du_doublon.mentions_mastodon == "@artiste@pouet.example"
        assert preparation_du_doublon.texte_mastodon != "Texte retouché à la main"
        assert evenement_duplique.publications_reseaux_sociaux.count() == 0
