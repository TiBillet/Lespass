"""
tests/pytest/test_reseaux_sociaux_mobilizon_suivi.py
La copie Mobilizon suit l'événement : création, mise à jour, annulation.
/ The Mobilizon copy follows the event: creation, update, cancellation.

LOCALISATION : tests/pytest/test_reseaux_sociaux_mobilizon_suivi.py

Code testé :
- reseaux_sociaux/signals.py : les signaux post_save et pre_delete de l'Event ;
- reseaux_sociaux/tasks.py : synchroniser_la_copie_mobilizon, annuler_l_evenement_mobilizon,
  renouveler_les_jetons_mobilizon_du_lieu ;
- reseaux_sociaux/copie_mobilizon.py : synchroniser_la_copie() ;
- reseaux_sociaux/programmation.py : synchroniser_les_publications() ne supprime jamais
  une Publication Mobilizon ;
- Administration/admin/reseaux_sociaux.py : la liste des publications de l'onglet
  « Réseaux sociaux » et l'état affiché par PublicationAdmin.

Le test tourne dans une transaction : `transaction.on_commit` ne part jamais seul. On
l'exécute avec self.captureOnCommitCallbacks(execute=True). Le `.delay` des tâches est
remplacé par la tâche elle-même : elle tourne tout de suite, dans le test.
Les appels à Mobilizon sont simulés LÀ OÙ ils sont lus (copie_mobilizon, tasks).
/ on_commit is run by captureOnCommitCallbacks; `.delay` is replaced by the task itself;
Mobilizon calls are mocked where they are looked up.

Spécification : TECH_DOC/SESSIONS/RESEAUX_SOCIAUX/CHANTIER-06-mobilizon.md (§5.3)

Lancer / Run :
docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest tests/pytest/test_reseaux_sociaux_mobilizon_suivi.py -q"
"""

import sys

# Le code Django vit dans /DjangoFiles à l'intérieur du conteneur.
# / Django code lives in /DjangoFiles inside the container.
sys.path.insert(0, "/DjangoFiles")

import django  # noqa: E402

django.setup()

from datetime import timedelta  # noqa: E402
from types import SimpleNamespace  # noqa: E402
from unittest.mock import patch  # noqa: E402

from django.db import connection  # noqa: E402
from django.utils import timezone  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402

from Administration.admin.reseaux_sociaux import (  # noqa: E402
    PreparationCommunicationInline,
    PublicationAdmin,
)
from Administration.admin.site import staff_admin_site  # noqa: E402
from BaseBillet.models import Configuration, Event  # noqa: E402
from reseaux_sociaux.mobilizon import ErreurMobilizon  # noqa: E402
from reseaux_sociaux.models import (  # noqa: E402
    ConfigurationReseauxSociaux,
    PreparationCommunication,
    Publication,
)
from reseaux_sociaux.programmation import synchroniser_les_publications  # noqa: E402
from reseaux_sociaux.tasks import (  # noqa: E402
    annuler_l_evenement_mobilizon,
    renouveler_les_jetons_mobilizon_du_lieu,
    synchroniser_la_copie_mobilizon,
)

# Le groupe choisi par le lieu de test, tel que la connexion l'enregistre.
# / The test venue's chosen group, as stored by the connection.
GROUPE_DU_LIEU = {
    "id_du_groupe": "101",
    "nom": "Le groupe du lieu",
    "nom_d_utilisateur": "groupe_du_lieu",
    "id_du_profil": "7",
    "role": "ADMINISTRATOR",
}

# Le jeton d'accès, encore valide une heure : jeton_mobilizon_valide() le renvoie
# sans appel au réseau.
# / The access token, valid for one more hour: returned without any network call.
JETON_VALIDE = "jeton-mobilizon-valide-de-test"

# Ce que renvoie le faux Mobilizon après une modification réussie.
# / What the fake Mobilizon returns after a successful update.
REPONSE_SIMULEE_DE_MOBILIZON = {
    "identifiant": "5",
    "url": "https://mobilizon.example/events/uuid-de-la-copie",
}

# L'image déjà envoyée avec la copie.
# / The image already sent with the copy.
IMAGE_DEJA_ENVOYEE = SimpleNamespace(
    path="/DjangoFiles/www/media/images/affiche.jpg",
    name="images/affiche.jpg",
)


class TestSuiviDeLaCopieMobilizon(FastTenantTestCase):
    """
    Le lieu de test : module « Réseaux sociaux » allumé, connecté à Mobilizon.
    / The test venue: social networks module on, connected to Mobilizon.
    """

    @classmethod
    def get_test_schema_name(cls):
        return "test_reseaux_sociaux_mobilizon_suivi"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-reseaux-sociaux-mobilizon-suivi.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test reseaux sociaux mobilizon suivi"

    def setUp(self):
        """
        Le rollback du test précédent a rendu le `search_path` au public. Le cache
        de django-solo survit au rollback : on réécrit ici les valeurs lues par le
        signal et la tâche, puis on sauvegarde.
        / Previous rollback reset search_path; the solo cache survives it, so the
        values read by the signal and the task are written here, then saved.
        """
        connection.set_tenant(self.tenant)

        configuration_du_lieu = Configuration.get_solo()
        configuration_du_lieu.module_reseaux_sociaux = True
        configuration_du_lieu.postal_address = None
        configuration_du_lieu.save()

        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
        configuration_reseaux.mobilizon_url_instance = "https://mobilizon.example"
        configuration_reseaux.mobilizon_client_id = "identifiant-de-l-app-de-test"
        configuration_reseaux.set_jeton_mobilizon(JETON_VALIDE)
        configuration_reseaux.set_jeton_de_renouvellement_mobilizon(
            "jeton-de-renouvellement-de-test"
        )
        configuration_reseaux.mobilizon_jeton_expire_le = timezone.now() + timedelta(
            hours=1
        )
        configuration_reseaux.mobilizon_groupes = [GROUPE_DU_LIEU]
        configuration_reseaux.mobilizon_groupe_choisi = GROUPE_DU_LIEU["id_du_groupe"]
        configuration_reseaux.save()

        # L'image de l'événement est celle déjà envoyée, sauf si le test la change.
        # get_img() lit un cache qui survit au rollback : on le remplace.
        # / The event image is the one already sent, unless the test changes it.
        remplacement_de_l_image = patch.object(
            Event, "get_img", return_value=IMAGE_DEJA_ENVOYEE
        )
        remplacement_de_l_image.start()
        self.addCleanup(remplacement_de_l_image.stop)

        # Les tâches tournent tout de suite, dans le test, au lieu de partir vers Celery.
        # / The tasks run right away, in the test, instead of going to Celery.
        remplacement_de_la_synchronisation = patch(
            "reseaux_sociaux.signals.synchroniser_la_copie_mobilizon.delay",
            side_effect=synchroniser_la_copie_mobilizon,
        )
        self.faux_lancement_de_la_synchronisation = (
            remplacement_de_la_synchronisation.start()
        )
        self.addCleanup(remplacement_de_la_synchronisation.stop)

        remplacement_de_l_annulation = patch(
            "reseaux_sociaux.signals.annuler_l_evenement_mobilizon.delay",
            side_effect=annuler_l_evenement_mobilizon,
        )
        self.faux_lancement_de_l_annulation = remplacement_de_l_annulation.start()
        self.addCleanup(remplacement_de_l_annulation.stop)

        # La création reste à la tâche des annonces : la synchronisation ne doit
        # jamais l'appeler. Chaque test le vérifie dans tearDown.
        # / Creation stays with the announcements task: never called here.
        remplacement_de_la_creation = patch(
            "reseaux_sociaux.copie_mobilizon.creer_l_evenement"
        )
        self.faux_creer = remplacement_de_la_creation.start()
        self.addCleanup(remplacement_de_la_creation.stop)

    def tearDown(self):
        self.faux_creer.assert_not_called()

    def creer_un_evenement_avec_sa_copie_publiee(self, **champs_en_plus):
        """
        Un événement publié dans dix jours, et sa copie Mobilizon publiée (id "5").
        Créés hors de captureOnCommitCallbacks : le signal de la création ne part pas.
        / A published event in ten days, with its published Mobilizon copy (id "5").
        """
        evenement = Event.objects.create(
            name="TEST_mobilizon concert",
            datetime=timezone.now() + timedelta(days=10),
            published=True,
            **champs_en_plus,
        )
        Publication.objects.create(
            event=evenement,
            reseau=Publication.RESEAU_MOBILIZON,
            format=Publication.FORMAT_EVENEMENT,
            moment=Publication.MOMENT_AVANT,
            date_prevue=timezone.now() - timedelta(days=1),
            etat=Publication.ETAT_PUBLIEE,
            identifiant_sur_le_reseau="5",
            url="https://mobilizon.example/events/uuid-de-la-copie",
            image_envoyee=IMAGE_DEJA_ENVOYEE.name,
        )
        return evenement

    def lire_la_copie(self, evenement):
        """La Publication Mobilizon de l'événement. / The event's Mobilizon row."""
        return Publication.objects.get(
            event=evenement, reseau=Publication.RESEAU_MOBILIZON
        )

    def test_publier_un_evenement_cree_une_publication_mobilizon_due(self):
        """
        Un événement publié est enregistré : une Publication Mobilizon « prévue »,
        due tout de suite, est créée. Rien ne part vers Mobilizon.
        / A published event is saved: a planned Mobilizon row, due now, is created.
        """
        with self.captureOnCommitCallbacks(execute=True):
            evenement = Event.objects.create(
                name="TEST_mobilizon nouveau concert",
                datetime=timezone.now() + timedelta(days=10),
                published=True,
            )

        copie = self.lire_la_copie(evenement)
        assert copie.etat == Publication.ETAT_PREVUE
        assert copie.format == Publication.FORMAT_EVENEMENT
        assert copie.date_prevue <= timezone.now()

    def test_deux_enregistrements_ne_creent_qu_une_publication(self):
        """
        Un événement neuf est enregistré deux fois de suite : une seule Publication
        Mobilizon.
        LIMITE : le test tourne dans un seul processus. Les deux tâches s'enchaînent
        l'une après l'autre : il ne prouve que cet enchaînement. Le verrou
        select_for_update entre deux workers n'est pas testable ici.
        / A new event saved twice in a row: a single Mobilizon row. LIMIT: one process,
        sequential tasks only; the select_for_update lock is not tested here.
        """
        with self.captureOnCommitCallbacks(execute=True):
            evenement = Event.objects.create(
                name="TEST_mobilizon double enregistrement",
                datetime=timezone.now() + timedelta(days=10),
                published=True,
            )
            evenement.save()

        assert self.faux_lancement_de_la_synchronisation.call_count == 2
        nombre_de_copies = Publication.objects.filter(
            event=evenement, reseau=Publication.RESEAU_MOBILIZON
        ).count()
        assert nombre_de_copies == 1

    def test_une_copie_en_echec_repasse_en_prevue(self):
        """
        La copie a échoué. L'événement est réenregistré : la même Publication repasse
        en « prévue », due tout de suite.
        / A failed copy: saving the event plans the same row again, due now.
        """
        evenement = self.creer_un_evenement_avec_sa_copie_publiee()
        Publication.objects.filter(event=evenement).update(
            etat=Publication.ETAT_ECHEC, date_prevue=timezone.now() - timedelta(days=1)
        )

        with self.captureOnCommitCallbacks(execute=True):
            evenement.save()

        copie = self.lire_la_copie(evenement)
        assert copie.etat == Publication.ETAT_PREVUE
        assert copie.date_prevue > timezone.now() - timedelta(minutes=1)

    def test_renommer_met_a_jour_la_meme_copie(self):
        """
        L'événement est renommé : la copie "5" est modifiée avec le nouveau nom.
        L'image n'a pas changé : elle n'est pas renvoyée.
        / Renamed event: copy "5" is updated with the new title; image not re-sent.
        """
        evenement = self.creer_un_evenement_avec_sa_copie_publiee()

        with (
            patch(
                "reseaux_sociaux.copie_mobilizon.modifier_l_evenement",
                return_value=REPONSE_SIMULEE_DE_MOBILIZON,
            ) as faux_modifier,
            patch(
                "reseaux_sociaux.copie_mobilizon.envoyer_une_image"
            ) as faux_envoi_d_image,
            self.captureOnCommitCallbacks(execute=True),
        ):
            evenement.name = "TEST_mobilizon concert renommé"
            evenement.save()

        faux_envoi_d_image.assert_not_called()
        faux_modifier.assert_called_once()
        url_envoyee, jeton_envoye, identifiant_envoye, contenu_envoye = (
            faux_modifier.call_args.args
        )
        assert url_envoyee == "https://mobilizon.example"
        assert jeton_envoye == JETON_VALIDE
        assert identifiant_envoye == "5"
        assert contenu_envoye["title"] == "TEST_mobilizon concert renommé"
        assert "picture" not in contenu_envoye

        copie = self.lire_la_copie(evenement)
        assert copie.etat == Publication.ETAT_PUBLIEE
        assert copie.mise_a_jour_le is not None
        assert copie.annulee_sur_le_reseau is False

    def test_changer_d_image_renvoie_l_image(self):
        """
        L'événement a une nouvelle image : elle est envoyée, la copie la reçoit, et
        son nom est gardé dans image_envoyee.
        / New image: it is uploaded, sent with the copy, and its name is kept.
        """
        evenement = self.creer_un_evenement_avec_sa_copie_publiee()
        nouvelle_image = SimpleNamespace(
            path="/DjangoFiles/www/media/images/nouvelle.jpg",
            name="images/nouvelle.jpg",
        )

        with (
            patch.object(Event, "get_img", return_value=nouvelle_image),
            patch(
                "reseaux_sociaux.copie_mobilizon.modifier_l_evenement",
                return_value=REPONSE_SIMULEE_DE_MOBILIZON,
            ) as faux_modifier,
            patch(
                "reseaux_sociaux.copie_mobilizon.envoyer_une_image",
                return_value="uuid-du-nouveau-media",
            ) as faux_envoi_d_image,
            self.captureOnCommitCallbacks(execute=True),
        ):
            evenement.save()

        faux_envoi_d_image.assert_called_once_with(
            "https://mobilizon.example",
            JETON_VALIDE,
            "/DjangoFiles/www/media/images/nouvelle.jpg",
            "nouvelle.jpg",
        )
        contenu_envoye = faux_modifier.call_args.args[3]
        assert contenu_envoye["picture"] == {"media_uuid": "uuid-du-nouveau-media"}
        assert self.lire_la_copie(evenement).image_envoyee == "images/nouvelle.jpg"

    def test_archiver_avant_le_debut_annule(self):
        """
        L'événement est archivé avant son début : la copie est annulée sur Mobilizon.
        / Archived before it starts: the copy is cancelled on Mobilizon.
        """
        evenement = self.creer_un_evenement_avec_sa_copie_publiee()

        with (
            patch(
                "reseaux_sociaux.copie_mobilizon.annuler_l_evenement"
            ) as faux_annuler,
            patch(
                "reseaux_sociaux.copie_mobilizon.modifier_l_evenement"
            ) as faux_modifier,
            self.captureOnCommitCallbacks(execute=True),
        ):
            evenement.archived = True
            evenement.save()

        faux_modifier.assert_not_called()
        faux_annuler.assert_called_once_with(
            "https://mobilizon.example", JETON_VALIDE, "5"
        )
        assert self.lire_la_copie(evenement).annulee_sur_le_reseau is True

    def test_archiver_apres_le_debut_n_envoie_rien(self):
        """
        L'événement a commencé, puis il est archivé : rien ne part vers Mobilizon.
        Ses abonnés ne doivent pas lire « Annulé » pour un événement qui a eu lieu.
        / Archived after it started: nothing is sent to Mobilizon.
        """
        evenement = self.creer_un_evenement_avec_sa_copie_publiee()
        Event.objects.filter(pk=evenement.pk).update(
            datetime=timezone.now() - timedelta(hours=1)
        )
        evenement.refresh_from_db()

        with (
            patch(
                "reseaux_sociaux.copie_mobilizon.annuler_l_evenement"
            ) as faux_annuler,
            patch(
                "reseaux_sociaux.copie_mobilizon.modifier_l_evenement"
            ) as faux_modifier,
            self.captureOnCommitCallbacks(execute=True),
        ):
            evenement.archived = True
            evenement.save()

        faux_annuler.assert_not_called()
        faux_modifier.assert_not_called()
        assert self.lire_la_copie(evenement).annulee_sur_le_reseau is False

    def test_supprimer_l_evenement_annule_la_copie(self):
        """
        L'événement est supprimé avant son début : sa copie "5" est annulée sur
        Mobilizon, après le commit.
        / Deleted before it starts: copy "5" is cancelled on Mobilizon after commit.
        """
        # img="" et sticker_img="" : sans eux, la suppression plante dans stdimage
        # (nom de fichier None). Même parade que tests/pytest/test_newsletter_ghost.py.
        # / Empty image names: otherwise stdimage crashes on delete (None file name).
        evenement = self.creer_un_evenement_avec_sa_copie_publiee(
            img="", sticker_img=""
        )

        with (
            patch("reseaux_sociaux.tasks.annuler_l_evenement") as faux_annuler,
            self.captureOnCommitCallbacks(execute=True),
        ):
            evenement.delete()

        self.faux_lancement_de_l_annulation.assert_called_once_with(
            "https://mobilizon.example", "5"
        )
        faux_annuler.assert_called_once_with(
            "https://mobilizon.example", JETON_VALIDE, "5"
        )

    def test_supprimer_un_evenement_commence_n_envoie_rien(self):
        """
        L'événement a commencé, puis il est supprimé : aucune annulation ne part.
        / Deleted after it started: no cancellation is sent.
        """
        # img="" et sticker_img="" : même raison que dans le test précédent.
        # / Empty image names: same reason as the previous test.
        evenement = self.creer_un_evenement_avec_sa_copie_publiee(
            img="", sticker_img=""
        )
        Event.objects.filter(pk=evenement.pk).update(
            datetime=timezone.now() - timedelta(hours=1)
        )
        evenement.refresh_from_db()

        with self.captureOnCommitCallbacks(execute=True):
            evenement.delete()

        self.faux_lancement_de_l_annulation.assert_not_called()

    def test_une_copie_d_une_autre_instance_n_est_pas_touchee(self):
        """
        La copie a été faite sur l'ancienne instance du lieu : renommer l'événement
        n'envoie rien, ni à l'ancienne instance, ni à la nouvelle.
        / A copy made on the venue's former instance: nothing is sent.
        """
        evenement = self.creer_un_evenement_avec_sa_copie_publiee()
        Publication.objects.filter(event=evenement).update(
            url="https://ancienne-instance.example/events/uuid-de-la-copie"
        )

        with (
            patch(
                "reseaux_sociaux.copie_mobilizon.modifier_l_evenement"
            ) as faux_modifier,
            patch(
                "reseaux_sociaux.copie_mobilizon.annuler_l_evenement"
            ) as faux_annuler,
            self.captureOnCommitCallbacks(execute=True),
        ):
            evenement.name = "TEST_mobilizon concert renommé"
            evenement.save()

        faux_modifier.assert_not_called()
        faux_annuler.assert_not_called()

    def test_passer_en_pas_besoin_ne_supprime_pas_la_publication_mobilizon(self):
        """
        Le statut de com' passe à « Pas besoin » : l'annonce Instagram prévue est
        supprimée, la copie Mobilizon prévue reste.
        / Communication "no need": the planned Instagram post goes, the Mobilizon copy stays.
        """
        evenement = Event.objects.create(
            name="TEST_mobilizon pas besoin",
            datetime=timezone.now() + timedelta(days=10),
            published=True,
            statut_communication=Event.COMMUNICATION_PAS_BESOIN,
        )
        for reseau, format_de_la_publication in (
            (Publication.RESEAU_INSTAGRAM, Publication.FORMAT_POST),
            (Publication.RESEAU_MOBILIZON, Publication.FORMAT_EVENEMENT),
        ):
            Publication.objects.create(
                event=evenement,
                reseau=reseau,
                format=format_de_la_publication,
                moment=Publication.MOMENT_AVANT,
                date_prevue=timezone.now() + timedelta(days=1),
                etat=Publication.ETAT_PREVUE,
            )

        synchroniser_les_publications(evenement, la_date_a_change=False)

        reseaux_restants = list(
            Publication.objects.filter(event=evenement).values_list("reseau", flat=True)
        )
        assert reseaux_restants == [Publication.RESEAU_MOBILIZON]

    def test_un_echec_de_mise_a_jour_garde_publiee_et_note_le_message(self):
        """
        Mobilizon refuse la mise à jour : la copie reste « publiée », le message est
        noté, et l'erreur remonte (Celery réessaie la tâche).
        / Update refused: the copy stays published, the message is stored, the error
        is raised.
        """
        evenement = self.creer_un_evenement_avec_sa_copie_publiee()

        with (
            patch(
                "reseaux_sociaux.copie_mobilizon.modifier_l_evenement",
                side_effect=ErreurMobilizon("Mobilizon a refusé la requête (HTTP 403)"),
            ),
            self.assertRaises(ErreurMobilizon),
            self.captureOnCommitCallbacks(execute=True),
        ):
            evenement.name = "TEST_mobilizon concert renommé"
            evenement.save()

        copie = self.lire_la_copie(evenement)
        assert copie.etat == Publication.ETAT_PUBLIEE
        assert copie.message_d_erreur == "Mobilizon a refusé la requête (HTTP 403)"

    def test_le_signal_ne_fait_rien_module_eteint_ou_mobilizon_deconnecte(self):
        """
        Module « Réseaux sociaux » éteint, puis Mobilizon sans groupe choisi : le
        signal ne lance aucune tâche.
        / Module off, then Mobilizon with no chosen group: no task is launched.
        """
        configuration_du_lieu = Configuration.get_solo()
        configuration_du_lieu.module_reseaux_sociaux = False
        configuration_du_lieu.save()
        with self.captureOnCommitCallbacks(execute=True):
            Event.objects.create(
                name="TEST_mobilizon module éteint",
                datetime=timezone.now() + timedelta(days=10),
                published=True,
            )

        configuration_du_lieu.module_reseaux_sociaux = True
        configuration_du_lieu.save()
        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
        configuration_reseaux.mobilizon_groupe_choisi = None
        configuration_reseaux.save()
        with self.captureOnCommitCallbacks(execute=True):
            Event.objects.create(
                name="TEST_mobilizon déconnecté",
                datetime=timezone.now() + timedelta(days=10),
                published=True,
            )

        self.faux_lancement_de_la_synchronisation.assert_not_called()
        assert not Publication.objects.filter(
            reseau=Publication.RESEAU_MOBILIZON
        ).exists()

    def test_le_renouvellement_quotidien_renouvelle_meme_un_jeton_valide(self):
        """
        Le jeton est encore valide une heure. Le renouvellement quotidien le renouvelle
        quand même, et enregistre les nouveaux jetons.
        / The token is still valid for one hour: the daily renewal renews it anyway.
        """
        nouvelle_expiration = timezone.now() + timedelta(hours=2)
        with patch(
            "reseaux_sociaux.copie_mobilizon.renouveler_le_jeton",
            return_value={
                "jeton": "nouveau-jeton-de-test",
                "jeton_de_renouvellement": "nouveau-jeton-de-renouvellement-de-test",
                "expire_le": nouvelle_expiration,
            },
        ) as faux_renouvellement:
            renouveler_les_jetons_mobilizon_du_lieu()

        faux_renouvellement.assert_called_once()
        configuration_en_base = ConfigurationReseauxSociaux.objects.get(
            pk=ConfigurationReseauxSociaux.singleton_instance_id
        )
        assert configuration_en_base.get_jeton_mobilizon() == "nouveau-jeton-de-test"
        assert (
            configuration_en_base.get_jeton_de_renouvellement_mobilizon()
            == "nouveau-jeton-de-renouvellement-de-test"
        )
        assert configuration_en_base.mobilizon_jeton_expire_le == nouvelle_expiration

    def test_un_lieu_deconnecte_n_est_pas_renouvele(self):
        """
        Mobilizon sans groupe choisi : le lieu n'est pas connecté, rien n'est renouvelé.
        / Mobilizon with no chosen group: not connected, nothing is renewed.
        """
        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
        configuration_reseaux.mobilizon_groupe_choisi = None
        configuration_reseaux.save()

        with patch(
            "reseaux_sociaux.copie_mobilizon.renouveler_le_jeton"
        ) as faux_renouvellement:
            renouveler_les_jetons_mobilizon_du_lieu()

        faux_renouvellement.assert_not_called()

    def test_l_onglet_affiche_l_erreur_d_une_copie_publiee(self):
        """
        La mise à jour de la copie a échoué : la copie reste « publiée », et l'onglet
        « Réseaux sociaux » affiche le message d'erreur.
        / A failed update: the copy stays published, and the tab shows the message.
        """
        evenement = self.creer_un_evenement_avec_sa_copie_publiee()
        Publication.objects.filter(event=evenement).update(
            message_d_erreur="Mobilizon a refusé la requête (HTTP 403)"
        )
        preparation = PreparationCommunication.objects.create(event=evenement)
        onglet = PreparationCommunicationInline(
            PreparationCommunication, staff_admin_site
        )

        liste_des_publications = str(onglet.publications_de_l_evenement(preparation))

        assert "Mobilizon a refusé la requête (HTTP 403)" in liste_des_publications

    def test_l_onglet_dit_annulee_sur_mobilizon(self):
        """
        La copie a été annulée sur Mobilizon : l'onglet et la liste des publications
        le disent.
        / The copy was cancelled on Mobilizon: the tab and the list say so.
        """
        evenement = self.creer_un_evenement_avec_sa_copie_publiee()
        Publication.objects.filter(event=evenement).update(annulee_sur_le_reseau=True)
        preparation = PreparationCommunication.objects.create(event=evenement)
        onglet = PreparationCommunicationInline(
            PreparationCommunication, staff_admin_site
        )

        liste_des_publications = str(onglet.publications_de_l_evenement(preparation))

        assert "Annulée sur Mobilizon" in liste_des_publications
        liste_de_l_admin = PublicationAdmin(Publication, staff_admin_site)
        etat_affiche = liste_de_l_admin.etat_de_la_publication(
            self.lire_la_copie(evenement)
        )
        assert etat_affiche == (Publication.ETAT_PUBLIEE, "Annulée sur Mobilizon")
