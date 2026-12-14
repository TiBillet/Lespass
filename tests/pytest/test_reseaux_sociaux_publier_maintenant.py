"""
Tests du bouton « Publier maintenant » de la liste des publications.
/ Tests of the publications list's "Publier maintenant" button.

LOCALISATION : tests/pytest/test_reseaux_sociaux_publier_maintenant.py

Code testé : Administration/admin/reseaux_sociaux.py (PublicationAdmin :
raison_de_ne_pas_publier_maintenant, publier_maintenant, etat_du_bouton).

Ce qui est testé :
- une annonce prévue ou en échec est relancée, et la tâche Celery est lancée une fois ;
- les refus : événement commencé, copie Mobilizon, échec doublé par une autre annonce ;
- la route de lancement refuse le GET ;
- le fragment de suivi interroge tant que l'annonce part, et s'arrête au résultat ;
- la liste affiche le bouton.
La tâche Celery est remplacée par un faux : aucun réseau n'est appelé.
/ The Celery task is mocked: no network is called.

Lancer / Run :
docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest tests/pytest/test_reseaux_sociaux_publier_maintenant.py -q"
"""

import sys

# Le code Django vit dans /DjangoFiles à l'intérieur du conteneur.
# / Django code lives in /DjangoFiles inside the container.
sys.path.insert(0, "/DjangoFiles")

import django  # noqa: E402

django.setup()

from datetime import timedelta  # noqa: E402
from unittest.mock import patch  # noqa: E402

from django.db import connection  # noqa: E402
from django.urls import reverse  # noqa: E402
from django.utils import timezone  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402
from django_tenants.test.client import TenantClient  # noqa: E402

from AuthBillet.models import TibilletUser  # noqa: E402
from BaseBillet.models import Configuration, Event  # noqa: E402
from reseaux_sociaux.models import Publication  # noqa: E402

CHEMIN_DE_LA_TACHE = (
    "Administration.admin.reseaux_sociaux.publier_une_annonce_maintenant"
)


class TestPublierMaintenant(FastTenantTestCase):
    """
    Le bouton « Publier maintenant », dans un lieu de test.
    / The "Publier maintenant" button, in a test venue.
    """

    @classmethod
    def get_test_schema_name(cls):
        return "test_reseaux_sociaux_publier_maintenant"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-reseaux-sociaux-publier-maintenant.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test reseaux sociaux publier maintenant"

    def setUp(self):
        """
        Le rollback du test précédent rend le search_path au public. Le module est
        allumé par get_solo() + save() : django-solo garde la configuration en cache.
        / Previous rollback reset search_path; the module is turned on via save().
        """
        connection.set_tenant(self.tenant)
        configuration = Configuration.get_solo()
        configuration.module_reseaux_sociaux = True
        configuration.save()

    def _client_d_un_admin_du_lieu(self):
        """
        Un admin du lieu, connecté. `TibilletUser` vit dans le schéma public ;
        il est annulé avec le test.
        / A logged-in venue admin; rolled back with the test.
        """
        administrateur = TibilletUser.objects.create(
            email="admin-publier-maintenant@example.org",
            username="admin-publier-maintenant@example.org",
            is_staff=True,
            is_active=True,
        )
        administrateur.client_admin.add(self.tenant)
        client = TenantClient(self.tenant, HTTP_ACCEPT_LANGUAGE="fr")
        client.force_login(administrateur)
        return client

    def _creer_une_publication(
        self,
        etat,
        reseau=Publication.RESEAU_MASTODON,
        moment=Publication.MOMENT_AVANT,
        evenement=None,
        jours_avant_l_evenement=10,
    ):
        """
        Une Publication, sur un événement publié dans `jours_avant_l_evenement` jours.
        Une valeur négative donne un événement déjà commencé.
        / A Publication on a published event; a negative value means already started.
        """
        if evenement is None:
            evenement = Event.objects.create(
                name=f"TEST_publier_maintenant {etat} {reseau} {moment}",
                datetime=timezone.now() + timedelta(days=jours_avant_l_evenement),
            )
        format_de_la_publication = Publication.FORMAT_POST
        if reseau == Publication.RESEAU_MOBILIZON:
            format_de_la_publication = Publication.FORMAT_EVENEMENT
        return Publication.objects.create(
            event=evenement,
            reseau=reseau,
            format=format_de_la_publication,
            moment=moment,
            date_prevue=timezone.now() + timedelta(days=3),
            etat=etat,
            message_d_erreur="Ancienne erreur"
            if etat == Publication.ETAT_ECHEC
            else "",
        )

    def _adresse_de_lancement(self, publication):
        return reverse(
            "staff_admin:reseaux_sociaux_publication_publier_maintenant",
            args=[publication.uuid],
        )

    def _adresse_de_l_etat(self, publication):
        return reverse(
            "staff_admin:reseaux_sociaux_publication_etat_du_bouton",
            args=[publication.uuid],
        )

    # --- Lancer / Launch ---

    def test_une_annonce_prevue_part_tout_de_suite_et_le_suivi_commence(self):
        """
        Une annonce prévue dans 3 jours : sa date passe à maintenant, la tâche Celery
        est lancée une fois avec son uuid, et la réponse est le fragment de suivi.
        / A planned announcement: date set to now, task launched once, polling answer.
        """
        publication = self._creer_une_publication(Publication.ETAT_PREVUE)
        client = self._client_d_un_admin_du_lieu()

        with patch(CHEMIN_DE_LA_TACHE) as fausse_tache:
            reponse = client.post(self._adresse_de_lancement(publication))

        assert reponse.status_code == 200
        fausse_tache.delay.assert_called_once_with(str(publication.uuid))
        publication.refresh_from_db()
        assert publication.etat == Publication.ETAT_PREVUE
        assert publication.date_prevue <= timezone.now()
        fragment = reponse.content.decode()
        assert 'hx-trigger="every 2s"' in fragment
        assert self._adresse_de_l_etat(publication) in fragment

    def test_une_annonce_en_echec_est_relancee_sans_son_ancien_message(self):
        """
        Une annonce en échec, seule pour son moment : elle repasse « prévue », son
        ancien message est effacé, et la tâche est lancée.
        / A failed announcement, alone for its moment, is re-armed and launched.
        """
        publication = self._creer_une_publication(Publication.ETAT_ECHEC)
        client = self._client_d_un_admin_du_lieu()

        with patch(CHEMIN_DE_LA_TACHE) as fausse_tache:
            client.post(self._adresse_de_lancement(publication))

        fausse_tache.delay.assert_called_once_with(str(publication.uuid))
        publication.refresh_from_db()
        assert publication.etat == Publication.ETAT_PREVUE
        assert publication.message_d_erreur == ""

    def test_un_echec_double_par_une_autre_annonce_est_refuse(self):
        """
        Après un échec, la programmation a recréé une annonce prévue pour le même
        moment. Relancer l'échec publierait deux fois : refus, rien n'est lancé.
        / Another planned announcement exists for the same moment: refused.
        """
        publication_en_echec = self._creer_une_publication(Publication.ETAT_ECHEC)
        self._creer_une_publication(
            Publication.ETAT_PREVUE, evenement=publication_en_echec.event
        )
        client = self._client_d_un_admin_du_lieu()

        with patch(CHEMIN_DE_LA_TACHE) as fausse_tache:
            reponse = client.post(self._adresse_de_lancement(publication_en_echec))

        fausse_tache.delay.assert_not_called()
        publication_en_echec.refresh_from_db()
        assert publication_en_echec.etat == Publication.ETAT_ECHEC
        assert "Une autre annonce de ce moment" in reponse.content.decode()

    def test_un_evenement_commence_est_refuse(self):
        """
        L'événement a commencé : refus « Trop tard », rien n'est lancé.
        / The event has started: "Trop tard", nothing launched.
        """
        publication = self._creer_une_publication(
            Publication.ETAT_PREVUE, jours_avant_l_evenement=-1
        )
        client = self._client_d_un_admin_du_lieu()

        with patch(CHEMIN_DE_LA_TACHE) as fausse_tache:
            reponse = client.post(self._adresse_de_lancement(publication))

        fausse_tache.delay.assert_not_called()
        assert "Trop tard" in reponse.content.decode()

    def test_la_copie_mobilizon_est_refusee(self):
        """
        La copie Mobilizon a sa propre synchronisation : refus, rien n'est lancé.
        / The Mobilizon copy has its own sync: refused.
        """
        publication = self._creer_une_publication(
            Publication.ETAT_PREVUE, reseau=Publication.RESEAU_MOBILIZON
        )
        client = self._client_d_un_admin_du_lieu()

        with patch(CHEMIN_DE_LA_TACHE) as fausse_tache:
            client.post(self._adresse_de_lancement(publication))

        fausse_tache.delay.assert_not_called()

    def test_la_route_de_lancement_refuse_le_get(self):
        """
        Le lancement publie sur un réseau : un simple lien (GET) ne le déclenche pas.
        / Launching posts on a network: a GET must not trigger it.
        """
        publication = self._creer_une_publication(Publication.ETAT_PREVUE)
        client = self._client_d_un_admin_du_lieu()

        with patch(CHEMIN_DE_LA_TACHE) as fausse_tache:
            reponse = client.get(self._adresse_de_lancement(publication))

        assert reponse.status_code == 405
        fausse_tache.delay.assert_not_called()

    # --- Suivre / Poll ---

    def test_le_suivi_continue_tant_que_l_annonce_est_en_cours(self):
        """
        En cours : le fragment se redemande encore dans 2 s.
        / In progress: the fragment polls again.
        """
        publication = self._creer_une_publication(Publication.ETAT_EN_COURS)
        client = self._client_d_un_admin_du_lieu()

        fragment = client.get(self._adresse_de_l_etat(publication)).content.decode()

        assert 'hx-trigger="every 2s"' in fragment
        assert "reseaux-sociaux-publication-en-cours" in fragment

    def test_le_suivi_s_arrete_sur_le_lien_du_post_publie(self):
        """
        Publiée : le lien « Voir » du post, et plus d'interrogation.
        / Published: the "Voir" link, no more polling.
        """
        publication = self._creer_une_publication(Publication.ETAT_PUBLIEE)
        Publication.objects.filter(uuid=publication.uuid).update(
            url="https://pouet.example/@lieu/111"
        )
        client = self._client_d_un_admin_du_lieu()

        fragment = client.get(self._adresse_de_l_etat(publication)).content.decode()

        assert 'hx-trigger="every 2s"' not in fragment
        assert 'href="https://pouet.example/@lieu/111"' in fragment

    def test_le_suivi_s_arrete_sur_l_erreur_avec_le_bouton(self):
        """
        Échec : le message de l'erreur et le bouton pour réessayer, plus d'interrogation.
        / Failed: the error message and the button, no more polling.
        """
        publication = self._creer_une_publication(Publication.ETAT_ECHEC)
        client = self._client_d_un_admin_du_lieu()

        fragment = client.get(self._adresse_de_l_etat(publication)).content.decode()

        assert 'hx-trigger="every 2s"' not in fragment
        assert "Ancienne erreur" in fragment
        assert "reseaux-sociaux-bouton-publier-maintenant" in fragment

    # --- La liste / The list ---

    def test_la_liste_affiche_le_bouton_relie_au_jeton_csrf_de_la_liste(self):
        """
        La liste montre le bouton d'une annonce prévue. Il envoie le jeton CSRF du
        formulaire de la liste, et lui seul ; il se désactive dès le clic.
        / The list shows the button; it sends only the list form's CSRF token and is
        disabled on click.
        """
        self._creer_une_publication(Publication.ETAT_PREVUE)
        client = self._client_d_un_admin_du_lieu()

        page = client.get(
            reverse("staff_admin:reseaux_sociaux_publication_changelist")
        ).content.decode()

        assert 'data-testid="reseaux-sociaux-bouton-publier-maintenant"' in page
        assert "hx-include=\"#changelist-form [name='csrfmiddlewaretoken']\"" in page
        assert 'hx-params="csrfmiddlewaretoken"' in page
        assert 'hx-disabled-elt="this"' in page
        assert 'id="changelist-form"' in page
