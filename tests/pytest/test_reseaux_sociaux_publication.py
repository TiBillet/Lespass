"""
tests/pytest/test_reseaux_sociaux_publication.py
La publication des annonces Mastodon à leur date, par la tâche Celery.
/ Publishing the Mastodon announcements at their date, by the Celery task.

LOCALISATION : tests/pytest/test_reseaux_sociaux_publication.py

Code testé :
- reseaux_sociaux/publication.py : publier_une_annonce() (succès, échec, garde-fous) ;
- reseaux_sociaux/tasks.py : publier_les_annonces_dues_du_lieu() (seules les annonces dues).

La boucle sur les lieux (publier_les_annonces_dues) n'est pas testée ici : les tests
tournent dans un seul lieu de test.
/ The venue loop is not tested here: tests run in one test venue.

L'appel à Mastodon est simulé : on remplace `publier_sur_mastodon` LÀ OÙ il est lu,
c'est-à-dire dans reseaux_sociaux.publication.
/ The Mastodon call is mocked where it is looked up: reseaux_sociaux.publication.

Spécification : TECH_DOC/SESSIONS/RESEAUX_SOCIAUX/SPEC.md (§7.7 et §7.8)

Lancer / Run :
docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest tests/pytest/test_reseaux_sociaux_publication.py -q"
"""

import sys

# Le code Django vit dans /DjangoFiles à l'intérieur du conteneur.
# / Django code lives in /DjangoFiles inside the container.
sys.path.insert(0, "/DjangoFiles")

import django  # noqa: E402

django.setup()

import os  # noqa: E402
import shutil  # noqa: E402
import tempfile  # noqa: E402
from datetime import timedelta  # noqa: E402
from types import SimpleNamespace  # noqa: E402
from unittest.mock import MagicMock, patch  # noqa: E402

from django.db import connection  # noqa: E402
from django.test import override_settings  # noqa: E402
from django.utils import timezone  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402

from AuthBillet.models import TibilletUser  # noqa: E402
from BaseBillet.models import Carrousel, Configuration, Event  # noqa: E402
from reseaux_sociaux.mastodon import ErreurMastodon  # noqa: E402
from reseaux_sociaux.models import (  # noqa: E402
    ConfigurationReseauxSociaux,
    PreparationCommunication,
    Publication,
)
from reseaux_sociaux.publication import (  # noqa: E402
    publier_une_annonce,
    texte_final,
)
from reseaux_sociaux.tasks import publier_les_annonces_dues_du_lieu  # noqa: E402

# Ce que renvoie le faux Mastodon après une publication réussie.
# / What the fake Mastodon returns after a successful publication.
REPONSE_SIMULEE_DE_MASTODON = {
    "identifiant": "109876543210",
    "url": "https://pouet.example/@lieu/109876543210",
}


class PublicationTestCase(FastTenantTestCase):
    """
    Le lieu de test, avec Mastodon connecté et Instagram non connecté.
    / The test venue, with Mastodon connected and Instagram not connected.
    """

    @classmethod
    def get_test_schema_name(cls):
        return "test_reseaux_sociaux_publication"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-reseaux-sociaux-publication.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test reseaux sociaux publication"

    def setUp(self):
        """
        Le rollback du test précédent a rendu le `search_path` au public. Le cache
        de django-solo survit au rollback : on réécrit ici les valeurs lues par la
        publication, puis on sauvegarde.
        / Previous rollback reset search_path; the solo cache survives it, so the
        values read by the publishing are written here, then saved.
        """
        connection.set_tenant(self.tenant)

        configuration_du_lieu = Configuration.get_solo()
        configuration_du_lieu.fuseau_horaire = "Europe/Paris"
        configuration_du_lieu.save()

        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
        configuration_reseaux.mastodon_url_instance = "https://pouet.example"
        configuration_reseaux.set_jeton_mastodon("jeton-mastodon-de-test")
        configuration_reseaux.instagram_identifiant_utilisateur = None
        configuration_reseaux.instagram_jeton = None
        configuration_reseaux.save()

        # Pas d'image : Mastodon part en texte seul. get_img() lit un cache qui
        # survit au rollback ; on le remplace pour que le test ne dépende pas de lui.
        # / No image: Mastodon goes text only. get_img() is replaced (its cache survives rollback).
        remplacement_de_l_image = patch.object(Event, "get_img", return_value=None)
        remplacement_de_l_image.start()
        self.addCleanup(remplacement_de_l_image.stop)

        # Aucun e-mail ne part pendant les tests : l'envoi est remplacé, et les tests
        # de l'alerte lisent ses appels dans self.faux_envoi_d_email.
        # / No email is sent during tests; alert tests read self.faux_envoi_d_email.
        remplacement_de_l_email = patch(
            "reseaux_sociaux.publication.send_email_generique"
        )
        self.faux_envoi_d_email = remplacement_de_l_email.start()
        self.addCleanup(remplacement_de_l_email.stop)

    def creer_un_evenement_programme(self):
        """
        Un événement publié, dans dix jours, au statut « Programmée ».
        / A published event, ten days from now, "scheduled".
        """
        return Event.objects.create(
            name="TEST_publication concert",
            datetime=timezone.now() + timedelta(days=10),
            published=True,
            statut_communication=Event.COMMUNICATION_PROGRAMMEE,
        )

    def creer_une_preparation_avec_une_mention(self, evenement):
        """
        Les trois textes, et un compte Mastodon à mentionner.
        / The three texts, and one Mastodon account to mention.
        """
        preparation = PreparationCommunication.objects.create(
            event=evenement,
            texte_instagram="Concert samedi ! {mentions}",
            texte_mastodon="Concert samedi avec {mentions}",
            texte_relance_mastodon="C'est ce soir ! {mentions}",
            mentions_mastodon="artiste@pouet.example",
        )
        return preparation

    def creer_une_publication_mastodon(self, evenement, moment, date_prevue):
        """
        Une Publication Mastodon « prévue ». / A planned Mastodon Publication.
        """
        return Publication.objects.create(
            event=evenement,
            reseau=Publication.RESEAU_MASTODON,
            format=Publication.FORMAT_POST,
            moment=moment,
            date_prevue=date_prevue,
            etat=Publication.ETAT_PREVUE,
        )

    def lire_le_statut_en_base(self, evenement):
        """Le statut relu en base. / The status read back from the database."""
        return Event.objects.get(pk=evenement.pk).statut_communication


class TestPublierUneAnnonce(PublicationTestCase):
    """
    publier_une_annonce() : succès, échec, et les cas où rien ne doit partir.
    / publier_une_annonce(): success, failure, and the cases where nothing must go.
    """

    def test_une_annonce_mastodon_publiee_garde_son_lien(self):
        """
        Mastodon accepte le post : la Publication passe à « publiée », avec le lien
        du post et la date de traitement.
        / Mastodon accepts the post: the Publication is published, with its link.
        """
        evenement = self.creer_un_evenement_programme()
        self.creer_une_preparation_avec_une_mention(evenement)
        publication = self.creer_une_publication_mastodon(
            evenement,
            Publication.MOMENT_AVANT,
            timezone.now() - timedelta(minutes=1),
        )

        with patch(
            "reseaux_sociaux.publication.publier_sur_mastodon",
            return_value=REPONSE_SIMULEE_DE_MASTODON,
        ):
            publier_une_annonce(publication.uuid)

        publication.refresh_from_db()
        assert publication.etat == Publication.ETAT_PUBLIEE
        assert publication.url == REPONSE_SIMULEE_DE_MASTODON["url"]
        assert (
            publication.identifiant_sur_le_reseau
            == REPONSE_SIMULEE_DE_MASTODON["identifiant"]
        )
        assert publication.traitee_le is not None

    def test_le_texte_envoye_contient_les_mentions_remplacees(self):
        """
        Le texte envoyé à Mastodon a ses mentions remplacées : « @nom@instance ».
        / The text sent to Mastodon has its mentions replaced.
        """
        evenement = self.creer_un_evenement_programme()
        self.creer_une_preparation_avec_une_mention(evenement)
        publication = self.creer_une_publication_mastodon(
            evenement,
            Publication.MOMENT_AVANT,
            timezone.now() - timedelta(minutes=1),
        )

        with patch(
            "reseaux_sociaux.publication.publier_sur_mastodon",
            return_value=REPONSE_SIMULEE_DE_MASTODON,
        ) as faux_publier_sur_mastodon:
            publier_une_annonce(publication.uuid)

        texte_envoye = faux_publier_sur_mastodon.call_args.kwargs["texte"]
        assert "@artiste@pouet.example" in texte_envoye
        assert "{mentions}" not in texte_envoye

    def test_un_echec_remet_l_evenement_en_attente(self):
        """
        Mastodon refuse le post : la Publication passe à « échec » avec le message,
        et l'événement revient à « Com' à faire ».
        / Mastodon refuses: the Publication fails with its message, the event goes back to pending.
        """
        evenement = self.creer_un_evenement_programme()
        self.creer_une_preparation_avec_une_mention(evenement)
        publication = self.creer_une_publication_mastodon(
            evenement,
            Publication.MOMENT_AVANT,
            timezone.now() - timedelta(minutes=1),
        )

        with patch(
            "reseaux_sociaux.publication.publier_sur_mastodon",
            side_effect=ErreurMastodon("401"),
        ):
            publier_une_annonce(publication.uuid)

        publication.refresh_from_db()
        assert publication.etat == Publication.ETAT_ECHEC
        assert "401" in publication.message_d_erreur
        assert publication.traitee_le is not None
        assert self.lire_le_statut_en_base(evenement) == Event.COMMUNICATION_A_FAIRE

    def test_l_echec_du_post_d_annonce_previent_les_admins_par_email(self):
        """
        Le post « avant l'événement » échoue : un e-mail part vers les admins du lieu,
        avec le nom de l'événement, l'erreur et le lien vers son onglet.
        / The "before" post fails: an email goes to the venue admins.
        """
        administrateur = TibilletUser.objects.create(
            email="admin-alerte-publication@example.org",
            username="admin-alerte-publication@example.org",
        )
        administrateur.client_admin.add(self.tenant)
        evenement = self.creer_un_evenement_programme()
        self.creer_une_preparation_avec_une_mention(evenement)
        publication = self.creer_une_publication_mastodon(
            evenement,
            Publication.MOMENT_AVANT,
            timezone.now() - timedelta(minutes=1),
        )

        with patch(
            "reseaux_sociaux.publication.publier_sur_mastodon",
            side_effect=ErreurMastodon("Le jeton est refusé (HTTP 401)"),
        ):
            publier_une_annonce(publication.uuid)

        self.faux_envoi_d_email.assert_called_once()
        appel = self.faux_envoi_d_email.call_args.kwargs
        assert "admin-alerte-publication@example.org" in appel["email"]
        valeurs_du_tableau = list(appel["context"]["table_info"].values())
        assert "TEST_publication concert" in valeurs_du_tableau
        assert "Le jeton est refusé (HTTP 401)" in valeurs_du_tableau
        assert appel["context"]["button"]["url"].endswith(
            f"/admin/BaseBillet/event/{evenement.pk}/change/#preparation_communication"
        )

    def test_trop_tard_pour_le_post_d_annonce_previent_aussi_les_admins(self):
        """
        Le post « avant l'événement » devient dû après le début de l'événement : il
        passe en échec « Trop tard », et les admins sont prévenus.
        / A too-late "before" post fails and warns the admins too.
        """
        administrateur = TibilletUser.objects.create(
            email="admin-alerte-trop-tard@example.org",
            username="admin-alerte-trop-tard@example.org",
        )
        administrateur.client_admin.add(self.tenant)
        evenement = self.creer_un_evenement_programme()
        Event.objects.filter(pk=evenement.pk).update(
            datetime=timezone.now() - timedelta(hours=1)
        )
        self.creer_une_preparation_avec_une_mention(evenement)
        publication = self.creer_une_publication_mastodon(
            evenement,
            Publication.MOMENT_AVANT,
            timezone.now() - timedelta(minutes=1),
        )

        with patch("reseaux_sociaux.publication.publier_sur_mastodon") as faux_publier:
            publier_une_annonce(publication.uuid)

        faux_publier.assert_not_called()
        self.faux_envoi_d_email.assert_called_once()

    def test_ni_la_relance_ni_un_succes_n_envoient_d_email(self):
        """
        L'échec de la relance du jour J n'envoie pas d'e-mail, ni une publication
        réussie : seul le post d'annonce prévient les admins.
        / Neither a failed J-day reminder nor a success sends an email.
        """
        # Un admin existe : sans lui, aucun e-mail ne partirait de toute façon.
        # / An admin exists: without one, no email could go anyway.
        administrateur = TibilletUser.objects.create(
            email="admin-sans-alerte@example.org",
            username="admin-sans-alerte@example.org",
        )
        administrateur.client_admin.add(self.tenant)
        evenement = self.creer_un_evenement_programme()
        self.creer_une_preparation_avec_une_mention(evenement)
        relance = self.creer_une_publication_mastodon(
            evenement,
            Publication.MOMENT_JOUR_J,
            timezone.now() - timedelta(minutes=1),
        )
        annonce = self.creer_une_publication_mastodon(
            evenement,
            Publication.MOMENT_AVANT,
            timezone.now() - timedelta(minutes=2),
        )

        with patch(
            "reseaux_sociaux.publication.publier_sur_mastodon",
            side_effect=ErreurMastodon("500"),
        ):
            publier_une_annonce(relance.uuid)
        with patch(
            "reseaux_sociaux.publication.publier_sur_mastodon",
            return_value=REPONSE_SIMULEE_DE_MASTODON,
        ):
            publier_une_annonce(annonce.uuid)

        self.faux_envoi_d_email.assert_not_called()

    def test_la_derniere_annonce_publiee_passe_l_evenement_a_faite(self):
        """
        L'événement « Programmée » n'a plus aucune annonce prévue après la
        publication : son statut passe à « Faite ».
        / The scheduled event has no planned announcement left: it becomes "done".
        """
        evenement = self.creer_un_evenement_programme()
        self.creer_une_preparation_avec_une_mention(evenement)
        publication = self.creer_une_publication_mastodon(
            evenement,
            Publication.MOMENT_AVANT,
            timezone.now() - timedelta(minutes=1),
        )

        with patch(
            "reseaux_sociaux.publication.publier_sur_mastodon",
            return_value=REPONSE_SIMULEE_DE_MASTODON,
        ):
            publier_une_annonce(publication.uuid)

        assert self.lire_le_statut_en_base(evenement) == Event.COMMUNICATION_FAITE

    def test_une_annonce_deja_traitee_n_est_pas_republiee(self):
        """
        Une Publication déjà « publiée » ne repart jamais.
        / An already published Publication never goes again.
        """
        evenement = self.creer_un_evenement_programme()
        self.creer_une_preparation_avec_une_mention(evenement)
        publication = self.creer_une_publication_mastodon(
            evenement,
            Publication.MOMENT_AVANT,
            timezone.now() - timedelta(minutes=1),
        )
        Publication.objects.filter(uuid=publication.uuid).update(
            etat=Publication.ETAT_PUBLIEE
        )

        with patch(
            "reseaux_sociaux.publication.publier_sur_mastodon",
            return_value=REPONSE_SIMULEE_DE_MASTODON,
        ) as faux_publier_sur_mastodon:
            publier_une_annonce(publication.uuid)

        faux_publier_sur_mastodon.assert_not_called()

    def test_un_evenement_archive_n_est_pas_annonce(self):
        """
        L'événement a été archivé sans passer par la fiche admin (update()) : rien
        ne part, ses annonces prévues sont supprimées, il revient à « Com' à faire ».
        / The event was archived outside the admin page: nothing goes, planned
        announcements are deleted, back to pending.
        """
        evenement = self.creer_un_evenement_programme()
        self.creer_une_preparation_avec_une_mention(evenement)
        publication = self.creer_une_publication_mastodon(
            evenement,
            Publication.MOMENT_AVANT,
            timezone.now() - timedelta(minutes=1),
        )
        Event.objects.filter(pk=evenement.pk).update(archived=True)

        with patch(
            "reseaux_sociaux.publication.publier_sur_mastodon",
            return_value=REPONSE_SIMULEE_DE_MASTODON,
        ) as faux_publier_sur_mastodon:
            publier_une_annonce(publication.uuid)

        faux_publier_sur_mastodon.assert_not_called()
        nombre_d_annonces_prevues = Publication.objects.filter(
            event=evenement, etat=Publication.ETAT_PREVUE
        ).count()
        assert nombre_d_annonces_prevues == 0
        assert self.lire_le_statut_en_base(evenement) == Event.COMMUNICATION_A_FAIRE

    def test_mastodon_deconnecte_met_l_annonce_en_echec(self):
        """
        Le compte Mastodon a été déconnecté après la programmation : rien ne part,
        la Publication passe à « échec » avec un message lisible, et l'événement
        revient à « Com' à faire ».
        / Mastodon disconnected after scheduling: nothing goes, the Publication fails
        with a readable message, the event goes back to pending.
        """
        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
        configuration_reseaux.mastodon_jeton = None
        configuration_reseaux.save()

        evenement = self.creer_un_evenement_programme()
        self.creer_une_preparation_avec_une_mention(evenement)
        publication = self.creer_une_publication_mastodon(
            evenement,
            Publication.MOMENT_AVANT,
            timezone.now() - timedelta(minutes=1),
        )

        with patch(
            "reseaux_sociaux.publication.publier_sur_mastodon",
            return_value=REPONSE_SIMULEE_DE_MASTODON,
        ) as faux_publier_sur_mastodon:
            publier_une_annonce(publication.uuid)

        faux_publier_sur_mastodon.assert_not_called()
        publication.refresh_from_db()
        assert publication.etat == Publication.ETAT_ECHEC
        assert "Mastodon n'est pas connecté" in publication.message_d_erreur
        assert self.lire_le_statut_en_base(evenement) == Event.COMMUNICATION_A_FAIRE

    def test_les_images_sont_le_fichier_d_origine_puis_le_carrousel_dans_l_ordre_4_au_plus(
        self,
    ):
        """
        Les images envoyées : le fichier de get_img() d'abord, puis le carrousel
        trié par `order`, 4 images au plus en tout.
        / Images sent: the get_img() file first, then the carousel by `order`, 4 at most.
        """
        evenement = self.creer_un_evenement_programme()
        self.creer_une_preparation_avec_une_mention(evenement)
        publication = self.creer_une_publication_mastodon(
            evenement,
            Publication.MOMENT_AVANT,
            timezone.now() - timedelta(minutes=1),
        )

        # Cinq diapositives créées dans le désordre. Le nom du fichier suffit :
        # aucun fichier n'est lu, publier_sur_mastodon est simulé.
        # / Five slides created out of order. Only the file name is needed.
        for ordre_de_la_diapositive in [50, 10, 40, 20, 30]:
            diapositive = Carrousel.objects.create(
                img=f"images/diapo-ordre-{ordre_de_la_diapositive}.jpg",
                order=ordre_de_la_diapositive,
            )
            evenement.carrousel.add(diapositive)

        image_principale_simulee = SimpleNamespace(
            path="/DjangoFiles/www/media/images/image-principale.jpg"
        )
        with patch.object(Event, "get_img", return_value=image_principale_simulee):
            with patch(
                "reseaux_sociaux.publication.publier_sur_mastodon",
                return_value=REPONSE_SIMULEE_DE_MASTODON,
            ) as faux_publier_sur_mastodon:
                publier_une_annonce(publication.uuid)

        chemins_envoyes = faux_publier_sur_mastodon.call_args.kwargs[
            "chemins_des_images"
        ]
        noms_des_fichiers_envoyes = []
        for chemin in chemins_envoyes:
            noms_des_fichiers_envoyes.append(os.path.basename(chemin))
        assert noms_des_fichiers_envoyes == [
            "image-principale.jpg",
            "diapo-ordre-10.jpg",
            "diapo-ordre-20.jpg",
            "diapo-ordre-30.jpg",
        ]


    def test_une_image_en_double_n_est_envoyee_qu_une_fois_sur_mastodon(self):
        """
        L'affiche est aussi dans la galerie (même contenu, autre nom), et une image de
        la galerie y est deux fois : chaque image ne part qu'une fois, et les doublons
        ne prennent pas de place parmi les 4.
        / The poster is also in the gallery, and a gallery image is there twice: each
        image is sent once, duplicates take no slot among the 4.
        """
        evenement = self.creer_un_evenement_programme()
        self.creer_une_preparation_avec_une_mention(evenement)
        publication = self.creer_une_publication_mastodon(
            evenement,
            Publication.MOMENT_AVANT,
            timezone.now() - timedelta(minutes=1),
        )

        dossier_media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, dossier_media, True)
        reglage_du_media = override_settings(MEDIA_ROOT=dossier_media)
        reglage_du_media.enable()
        self.addCleanup(reglage_du_media.disable)
        dossier_des_images = os.path.join(dossier_media, "images")
        os.makedirs(dossier_des_images)

        # Le contenu de chaque fichier : deux fichiers au même contenu sont un doublon.
        # / Each file's content: two files with the same content are duplicates.
        contenus_des_fichiers = {
            "affiche.jpg": b"contenu-affiche",
            "affiche_Xy12Zt.jpg": b"contenu-affiche",
            "scene.jpg": b"contenu-scene",
            "scene_copie.jpg": b"contenu-scene",
            "public.jpg": b"contenu-public",
            "bar.jpg": b"contenu-bar",
            "loge.jpg": b"contenu-loge",
        }
        for nom_du_fichier, contenu in contenus_des_fichiers.items():
            with open(os.path.join(dossier_des_images, nom_du_fichier), "wb") as fichier:
                fichier.write(contenu)

        ordre_de_la_galerie = [
            "affiche_Xy12Zt.jpg",
            "scene.jpg",
            "scene_copie.jpg",
            "public.jpg",
            "bar.jpg",
            "loge.jpg",
        ]
        rang = 0
        for nom_du_fichier in ordre_de_la_galerie:
            rang += 1
            diapositive = Carrousel.objects.create(
                img=f"images/{nom_du_fichier}", order=rang
            )
            evenement.carrousel.add(diapositive)

        image_principale_simulee = SimpleNamespace(
            path=os.path.join(dossier_des_images, "affiche.jpg")
        )
        with patch.object(Event, "get_img", return_value=image_principale_simulee):
            with patch(
                "reseaux_sociaux.publication.publier_sur_mastodon",
                return_value=REPONSE_SIMULEE_DE_MASTODON,
            ) as faux_publier_sur_mastodon:
                publier_une_annonce(publication.uuid)

        chemins_envoyes = faux_publier_sur_mastodon.call_args.kwargs[
            "chemins_des_images"
        ]
        noms_des_fichiers_envoyes = []
        for chemin in chemins_envoyes:
            noms_des_fichiers_envoyes.append(os.path.basename(chemin))
        assert noms_des_fichiers_envoyes == [
            "affiche.jpg",
            "scene.jpg",
            "public.jpg",
            "bar.jpg",
        ]

    def test_une_annonce_prise_n_est_pas_reprise_pendant_l_appel_au_reseau(self):
        """
        Pendant l'appel au réseau, l'annonce est déjà « En cours » en base. Un second
        passage lancé à ce moment-là ne la publie pas une seconde fois.
        / During the network call the announcement is already "in progress": a second
        run started at that moment does not publish it again.
        """
        evenement = self.creer_un_evenement_programme()
        self.creer_une_preparation_avec_une_mention(evenement)
        publication = self.creer_une_publication_mastodon(
            evenement,
            Publication.MOMENT_AVANT,
            timezone.now() - timedelta(minutes=1),
        )
        etats_vus_pendant_l_appel = []

        def publier_et_relancer_un_second_passage(**arguments):
            etats_vus_pendant_l_appel.append(
                Publication.objects.get(uuid=publication.uuid).etat
            )
            publier_une_annonce(publication.uuid)
            return REPONSE_SIMULEE_DE_MASTODON

        with patch(
            "reseaux_sociaux.publication.publier_sur_mastodon",
            side_effect=publier_et_relancer_un_second_passage,
        ) as faux_publier_sur_mastodon:
            publier_une_annonce(publication.uuid)

        assert faux_publier_sur_mastodon.call_count == 1
        assert etats_vus_pendant_l_appel == [Publication.ETAT_EN_COURS]
        publication.refresh_from_db()
        assert publication.etat == Publication.ETAT_PUBLIEE

    def test_une_annonce_en_cours_n_est_jamais_reprise(self):
        """
        Une annonce restée « En cours » (worker arrêté pendant l'appel) et dont la
        date est passée ne repart jamais : elle a peut-être déjà été publiée.
        / An announcement left "in progress" never goes again, even when due.
        """
        evenement = self.creer_un_evenement_programme()
        self.creer_une_preparation_avec_une_mention(evenement)
        publication = self.creer_une_publication_mastodon(
            evenement,
            Publication.MOMENT_AVANT,
            timezone.now() - timedelta(minutes=30),
        )
        Publication.objects.filter(uuid=publication.uuid).update(
            etat=Publication.ETAT_EN_COURS
        )

        with patch(
            "reseaux_sociaux.publication.publier_sur_mastodon",
            return_value=REPONSE_SIMULEE_DE_MASTODON,
        ) as faux_publier_sur_mastodon:
            publier_les_annonces_dues_du_lieu()
            publier_une_annonce(publication.uuid)

        faux_publier_sur_mastodon.assert_not_called()
        publication.refresh_from_db()
        assert publication.etat == Publication.ETAT_EN_COURS

    def test_une_annonce_due_apres_le_debut_de_l_evenement_ne_part_pas(self):
        """
        L'événement a déjà commencé : l'annonce passe à « échec » (« Trop tard »),
        sans appel au réseau. L'événement ne revient pas à « Com' à faire » :
        sans autre annonce prévue, il passe à « Faite ».
        / The event has started: the announcement fails ("too late") without any
        network call; the event becomes "done", not "pending".
        """
        evenement = Event.objects.create(
            name="TEST_publication concert commencé",
            datetime=timezone.now() - timedelta(minutes=5),
            published=True,
            statut_communication=Event.COMMUNICATION_PROGRAMMEE,
        )
        self.creer_une_preparation_avec_une_mention(evenement)
        publication = self.creer_une_publication_mastodon(
            evenement,
            Publication.MOMENT_JOUR_J,
            timezone.now() - timedelta(minutes=10),
        )

        with patch(
            "reseaux_sociaux.publication.publier_sur_mastodon",
            return_value=REPONSE_SIMULEE_DE_MASTODON,
        ) as faux_publier_sur_mastodon:
            publier_une_annonce(publication.uuid)

        faux_publier_sur_mastodon.assert_not_called()
        publication.refresh_from_db()
        assert publication.etat == Publication.ETAT_ECHEC
        assert publication.message_d_erreur == "Trop tard : l'événement a commencé."
        assert self.lire_le_statut_en_base(evenement) == Event.COMMUNICATION_FAITE

    def test_un_statut_mastodon_sans_url_est_enregistre_publie(self):
        """
        Mastodon publie le statut mais renvoie `"url": null` : la Publication est
        enregistrée « publiée », avec un lien vide. Un échec ici ferait republier
        l'annonce à la reprogrammation.
        / Mastodon publishes but answers "url": null: the Publication is saved as
        published with an empty link.
        """
        evenement = self.creer_un_evenement_programme()
        self.creer_une_preparation_avec_une_mention(evenement)
        publication = self.creer_une_publication_mastodon(
            evenement,
            Publication.MOMENT_AVANT,
            timezone.now() - timedelta(minutes=1),
        )
        reponse_du_statut = MagicMock()
        reponse_du_statut.status_code = 200
        reponse_du_statut.json.return_value = {"id": "109876543210", "url": None}
        reponse_du_statut.text = '{"id": "109876543210", "url": null}'

        with patch(
            "reseaux_sociaux.mastodon.requests.post", return_value=reponse_du_statut
        ):
            publier_une_annonce(publication.uuid)

        publication.refresh_from_db()
        assert publication.etat == Publication.ETAT_PUBLIEE
        assert publication.url == ""
        assert publication.identifiant_sur_le_reseau == "109876543210"

    def test_l_image_du_post_passe_avant_l_image_de_l_evenement_sur_mastodon(self):
        """
        L'image du post (image_post) remplie : elle est la première image envoyée à
        Mastodon, à la place de l'image de l'événement, puis le carrousel.
        / A filled post image is the first image sent to Mastodon, instead of the
        event's image, then the carousel.
        """
        evenement = self.creer_un_evenement_programme()
        preparation = self.creer_une_preparation_avec_une_mention(evenement)
        preparation.image_post = "reseaux_sociaux/remplacements/image-du-post.jpg"
        preparation.save()
        diapositive = Carrousel.objects.create(
            img="images/diapo-ordre-10.jpg", order=10
        )
        evenement.carrousel.add(diapositive)
        publication = self.creer_une_publication_mastodon(
            evenement,
            Publication.MOMENT_AVANT,
            timezone.now() - timedelta(minutes=1),
        )

        image_principale_simulee = SimpleNamespace(
            path="/DjangoFiles/www/media/images/image-principale.jpg"
        )
        with patch.object(Event, "get_img", return_value=image_principale_simulee):
            with patch(
                "reseaux_sociaux.publication.publier_sur_mastodon",
                return_value=REPONSE_SIMULEE_DE_MASTODON,
            ) as faux_publier_sur_mastodon:
                publier_une_annonce(publication.uuid)

        chemins_envoyes = faux_publier_sur_mastodon.call_args.kwargs[
            "chemins_des_images"
        ]
        noms_des_fichiers_envoyes = []
        for chemin in chemins_envoyes:
            noms_des_fichiers_envoyes.append(os.path.basename(chemin))
        assert noms_des_fichiers_envoyes == ["image-du-post.jpg", "diapo-ordre-10.jpg"]

    def test_le_texte_final_n_a_pas_de_lignes_vides_en_trop(self):
        """
        Des mentions vides laissent des lignes vides : le texte final n'en garde
        qu'une entre deux paragraphes, et aucune au début ni à la fin. Les retours
        « \\r\\n » envoyés par le navigateur sont traités comme des « \\n ».
        / Empty mentions leave blank lines: the final text keeps one between two
        paragraphs, none at the start or the end.
        """
        evenement = self.creer_un_evenement_programme()
        PreparationCommunication.objects.create(
            event=evenement,
            texte_instagram="",
            texte_mastodon="\nConcert samedi\r\n\r\n{mentions}\r\n\r\nInfos et billets\n\n\n",
            texte_relance_mastodon="",
        )
        publication = self.creer_une_publication_mastodon(
            evenement,
            Publication.MOMENT_AVANT,
            timezone.now() - timedelta(minutes=1),
        )

        assert texte_final(publication) == "Concert samedi\n\nInfos et billets"


class TestPublierLesAnnoncesDuesDuLieu(PublicationTestCase):
    """
    publier_les_annonces_dues_du_lieu() : seules les annonces dont la date est passée.
    / publier_les_annonces_dues_du_lieu(): only the announcements whose date has passed.
    """

    def test_seules_les_annonces_dues_partent(self):
        """
        Une annonce prévue dans le passé, une dans le futur : un seul envoi.
        / One planned in the past, one in the future: a single sending.
        """
        evenement = self.creer_un_evenement_programme()
        self.creer_une_preparation_avec_une_mention(evenement)
        self.creer_une_publication_mastodon(
            evenement,
            Publication.MOMENT_AVANT,
            timezone.now() - timedelta(minutes=1),
        )
        self.creer_une_publication_mastodon(
            evenement,
            Publication.MOMENT_JOUR_J,
            timezone.now() + timedelta(days=9),
        )

        with patch(
            "reseaux_sociaux.publication.publier_sur_mastodon",
            return_value=REPONSE_SIMULEE_DE_MASTODON,
        ) as faux_publier_sur_mastodon:
            publier_les_annonces_dues_du_lieu()

        assert faux_publier_sur_mastodon.call_count == 1

    def test_une_annonce_qui_plante_ne_bloque_pas_les_suivantes(self):
        """
        La première annonce due plante sur une erreur inattendue : la suivante part
        quand même. L'erreur est journalisée (Sentry la reçoit).
        / The first due announcement crashes unexpectedly: the next one still goes.
        """
        evenement = self.creer_un_evenement_programme()
        self.creer_une_preparation_avec_une_mention(evenement)
        annonce_qui_plante = self.creer_une_publication_mastodon(
            evenement,
            Publication.MOMENT_AVANT,
            timezone.now() - timedelta(minutes=2),
        )
        annonce_suivante = self.creer_une_publication_mastodon(
            evenement,
            Publication.MOMENT_JOUR_J,
            timezone.now() - timedelta(minutes=1),
        )

        with patch(
            "reseaux_sociaux.publication.publier_sur_mastodon",
            side_effect=[RuntimeError("panne inattendue"), REPONSE_SIMULEE_DE_MASTODON],
        ) as faux_publier_sur_mastodon:
            publier_les_annonces_dues_du_lieu()

        assert faux_publier_sur_mastodon.call_count == 2
        annonce_suivante.refresh_from_db()
        assert annonce_suivante.etat == Publication.ETAT_PUBLIEE
        # L'annonce qui a planté reste « En cours » : elle a peut-être été publiée,
        # elle n'est donc jamais reprise automatiquement.
        # / The crashed announcement stays "in progress": it is never retried.
        annonce_qui_plante.refresh_from_db()
        assert annonce_qui_plante.etat == Publication.ETAT_EN_COURS
