"""
Tests de la connexion Mobilizon : le bouton de l'admin, le retour OAuth et la copie des
événements à venir.
/ Tests of the Mobilizon connection: the admin button, the OAuth callback and the copy of
upcoming events.

LOCALISATION : tests/pytest/test_reseaux_sociaux_mobilizon_connexion.py

Code testé :
- Administration/admin/reseaux_sociaux.py : connecter_mobilizon, l'onglet « Mobilizon »,
  save_model (changement d'instance, aucun jeton réécrit) ;
- reseaux_sociaux/views.py : RetourMobilizonViewSet ;
- reseaux_sociaux/copie_mobilizon.py : copier_les_evenements_a_venir(),
  creer_le_groupe_du_lieu() et identifiant_de_groupe_depuis_le_nom() ;
- le bouton « Créer le groupe » de l'onglet « Mobilizon ».

Les appels à Mobilizon sont simulés : on remplace les fonctions du client LÀ OÙ elles
sont lues (dans l'admin et dans la vue de retour).
/ Mobilizon calls are mocked where they are looked up (admin and callback view).

Spécification : TECH_DOC/SESSIONS/RESEAUX_SOCIAUX/CHANTIER-06-mobilizon.md (§5.1, §5.2,
§5.2 bis)

Lancer / Run :
docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest tests/pytest/test_reseaux_sociaux_mobilizon_connexion.py -q"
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
from urllib.parse import parse_qs, urlparse  # noqa: E402

from django.contrib.messages.storage.fallback import FallbackStorage  # noqa: E402
from django.contrib.sessions.middleware import SessionMiddleware  # noqa: E402
from django.db import connection  # noqa: E402
from django.test import RequestFactory  # noqa: E402
from django.utils import timezone  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402
from django_tenants.test.client import TenantClient  # noqa: E402

from Administration.admin.site import staff_admin_site  # noqa: E402
from AuthBillet.models import TibilletUser  # noqa: E402
from BaseBillet.models import Configuration, Event, PostalAddress  # noqa: E402
from reseaux_sociaux.copie_mobilizon import (  # noqa: E402
    creer_le_groupe_du_lieu,
    identifiant_de_groupe_depuis_le_nom,
)
from reseaux_sociaux.mobilizon import ErreurMobilizon, adresse_d_autorisation  # noqa: E402
from reseaux_sociaux.models import ConfigurationReseauxSociaux, Publication  # noqa: E402
from reseaux_sociaux.views import RetourMobilizonViewSet  # noqa: E402
from root_billet.utils import fernet_encrypt  # noqa: E402

URL_DE_L_INSTANCE = "https://mobilizon.example"
ID_DE_L_APP = "identifiant-de-l-app-de-test"
CLE_SECRETE_DE_L_APP = "cle-secrete-de-l-app-de-test"
JETON_D_ACCES = "jeton-d-acces-de-test"
JETON_DE_RENOUVELLEMENT = "jeton-de-renouvellement-de-test"
UUID_D_UN_AUTRE_LIEU = "0b6f1a2e-3c4d-4e5f-8a9b-0c1d2e3f4a5b"

ADRESSE_DE_LA_CONFIGURATION = "/admin/reseaux_sociaux/configurationreseauxsociaux/"
ADRESSE_DE_LA_CONNEXION = ADRESSE_DE_LA_CONFIGURATION + "connecter-mobilizon/"
ADRESSE_DE_LA_CREATION_DU_GROUPE = ADRESSE_DE_LA_CONFIGURATION + "creer-groupe-mobilizon/"

GROUPE_DU_LIEU = {
    "id_du_groupe": "101",
    "nom": "Le groupe du lieu",
    "nom_d_utilisateur": "groupe_du_lieu",
    "id_du_profil": "7",
    "role": "ADMINISTRATOR",
}
AUTRE_GROUPE = {
    "id_du_groupe": "202",
    "nom": "Un autre groupe",
    "nom_d_utilisateur": "autre_groupe",
    "id_du_profil": "7",
    "role": "MODERATOR",
}


GROUPE_CREE_PAR_LESPASS = {
    "id_du_groupe": "303",
    "nom": "La Raffinerie",
    "nom_d_utilisateur": "la_raffinerie",
    "id_du_profil": "7",
    "role": "ADMINISTRATOR",
}


def test_l_identifiant_du_groupe_est_tire_du_nom():
    """
    L'identifiant du groupe (preferredUsername) vient du nom du lieu : minuscules,
    sans accents, lettres, chiffres et « _ » seulement.
    / The group username comes from the venue name: lowercase, no accents.
    """
    assert identifiant_de_groupe_depuis_le_nom("La Raffinerie — Savanna") == (
        "la_raffinerie_savanna"
    )


def etat_extrait_de_l_adresse(adresse):
    """
    Le paramètre `state` d'une adresse d'autorisation.
    / The `state` parameter of an authorization URL.
    """
    return parse_qs(urlparse(adresse).query)["state"][0]


class TestConnexionMobilizonDuLieu(FastTenantTestCase):
    """
    Le bouton, la vue de retour et l'onglet « Mobilizon », dans un lieu de test.
    / The button, the callback view and the "Mobilizon" tab, in a test venue.
    """

    @classmethod
    def get_test_schema_name(cls):
        return "test_reseaux_sociaux_mobilizon_connexion"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-reseaux-sociaux-mobilizon-connexion.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test reseaux sociaux mobilizon connexion"

    def setUp(self):
        """
        Le rollback du test précédent rend le search_path au public. Le cache de
        django-solo survit au rollback : on remet toutes les valeurs Mobilizon à vide,
        sauf l'adresse de l'instance, puis on sauvegarde (la base et le cache).
        / Previous rollback reset search_path; the solo cache survives it, so every
        Mobilizon value is emptied (except the instance URL), then saved.
        """
        connection.set_tenant(self.tenant)
        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
        configuration_reseaux.mobilizon_url_instance = URL_DE_L_INSTANCE
        configuration_reseaux.mobilizon_client_id = None
        configuration_reseaux.mobilizon_client_secret = None
        configuration_reseaux.mobilizon_adresse_de_retour = None
        configuration_reseaux.mobilizon_jeton = None
        configuration_reseaux.mobilizon_jeton_de_renouvellement = None
        configuration_reseaux.mobilizon_jeton_expire_le = None
        configuration_reseaux.mobilizon_groupes = []
        configuration_reseaux.mobilizon_groupe_choisi = None
        configuration_reseaux.mobilizon_renouvellement_echoue_le = None
        configuration_reseaux.save()

    # --- Outils des tests / Test helpers ---

    def _adresse_de_retour_attendue(self):
        """
        L'adresse de retour sur le domaine principal du lieu de test.
        / The callback URL on the test venue's primary domain.
        """
        domaine_principal_du_lieu = self.tenant.get_primary_domain().domain
        return f"https://{domaine_principal_du_lieu}/reseaux-sociaux/mobilizon/retour/"

    def _enregistrer_l_app_dans_la_configuration(self):
        """
        L'app de Lespass est déjà enregistrée sur l'instance, avec la bonne adresse
        de retour.
        / Lespass' app is already registered on the instance, with the right callback.
        """
        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
        configuration_reseaux.mobilizon_client_id = ID_DE_L_APP
        configuration_reseaux.set_client_secret_mobilizon(CLE_SECRETE_DE_L_APP)
        configuration_reseaux.mobilizon_adresse_de_retour = (
            self._adresse_de_retour_attendue()
        )
        configuration_reseaux.save()

    def _connecter_completement(self):
        """
        Un lieu connecté : app, jetons, un groupe choisi.
        / A connected venue: app, tokens, a chosen group.
        """
        self._enregistrer_l_app_dans_la_configuration()
        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
        configuration_reseaux.set_jeton_mobilizon(JETON_D_ACCES)
        configuration_reseaux.set_jeton_de_renouvellement_mobilizon(
            JETON_DE_RENOUVELLEMENT
        )
        configuration_reseaux.mobilizon_jeton_expire_le = timezone.now() + timedelta(
            hours=8
        )
        configuration_reseaux.mobilizon_groupes = [GROUPE_DU_LIEU]
        configuration_reseaux.mobilizon_groupe_choisi = GROUPE_DU_LIEU["id_du_groupe"]
        configuration_reseaux.save()
        return configuration_reseaux

    def _relire_la_configuration_en_base(self):
        """
        La configuration lue en base, jamais dans le cache de django-solo.
        / The configuration read from the database, never from the solo cache.
        """
        connection.set_tenant(self.tenant)
        return ConfigurationReseauxSociaux.objects.get(
            pk=ConfigurationReseauxSociaux.singleton_instance_id
        )

    def _client_d_un_admin_du_lieu(self):
        """
        Un admin du lieu, connecté. `TibilletUser` vit dans le schéma public ;
        il est annulé avec le test.
        / A logged-in venue admin; rolled back with the test.
        """
        administrateur = TibilletUser.objects.create(
            email="admin-mobilizon@example.org",
            username="admin-mobilizon@example.org",
            is_staff=True,
            is_active=True,
        )
        administrateur.client_admin.add(self.tenant)
        client = TenantClient(self.tenant, HTTP_ACCEPT_LANGUAGE="fr")
        client.force_login(administrateur)
        return client

    def _etat_signe_pour(self, uuid_du_lieu):
        """
        Un `state` signé comme celui que Mobilizon renvoie, pour un lieu.
        / A signed state, like the one Mobilizon sends back, for a venue.
        """
        return etat_extrait_de_l_adresse(
            adresse_d_autorisation(
                URL_DE_L_INSTANCE,
                ID_DE_L_APP,
                self._adresse_de_retour_attendue(),
                uuid_du_lieu,
            )
        )

    def _revenir_de_mobilizon(self, groupes_lus, etat_signe=None):
        """
        Appelle la vue de retour comme Mobilizon le fait : un GET avec `code` et
        `state`. L'échange du code et la lecture des groupes sont simulés.
        / Calls the callback view like Mobilizon does; code exchange and group
        reading are mocked.

        :return: (réponse, faux échange du code)
        """
        if etat_signe is None:
            etat_signe = self._etat_signe_pour(str(self.tenant.uuid))
        jetons_simules = {
            "jeton": JETON_D_ACCES,
            "jeton_de_renouvellement": JETON_DE_RENOUVELLEMENT,
            "expire_le": timezone.now() + timedelta(hours=8),
        }
        requete = RequestFactory().get(
            "/reseaux-sociaux/mobilizon/retour/",
            {"code": "code-d-autorisation", "state": etat_signe},
        )
        vue_de_retour = RetourMobilizonViewSet.as_view({"get": "list"})
        with (
            patch(
                "reseaux_sociaux.views.echanger_le_code_mobilizon",
                return_value=jetons_simules,
            ) as faux_echange,
            patch(
                "reseaux_sociaux.views.lire_les_groupes_mobilizon",
                return_value=groupes_lus,
            ),
        ):
            reponse = vue_de_retour(requete)
        return reponse, faux_echange

    def _requete_avec_messages(self):
        """
        Une requête POST qui accepte les messages de l'admin.
        / A POST request that accepts admin messages.
        """
        requete = RequestFactory().post("/")
        SessionMiddleware(lambda r: None).process_request(requete)
        requete._messages = FallbackStorage(requete)
        return requete

    def _enregistrer_par_l_admin(self, configuration_reseaux, champs_modifies):
        """
        Appelle le save_model de l'admin avec un faux formulaire.
        `champs_modifies` joue le rôle de `form.changed_data`.
        / Calls the admin's save_model with a fake form.
        """
        from Administration.admin.reseaux_sociaux import (
            ConfigurationReseauxSociauxAdmin,
        )

        formulaire_factice = SimpleNamespace(
            cleaned_data={}, changed_data=champs_modifies
        )
        admin_du_singleton = ConfigurationReseauxSociauxAdmin(
            ConfigurationReseauxSociaux, staff_admin_site
        )
        requete = self._requete_avec_messages()
        admin_du_singleton.save_model(
            requete,
            configuration_reseaux,
            formulaire_factice,
            change=True,
        )
        return requete

    # --- Le bouton « Connecter Mobilizon » / The "Connecter Mobilizon" button ---

    def test_connecter_enregistre_l_app_une_seule_fois_puis_redirige(self):
        """
        Deux clics sur « Connecter Mobilizon » : l'app n'est enregistrée qu'au premier.
        Les deux fois, la personne part vers la page d'autorisation de l'instance.
        / Two clicks: the app is registered once; both go to the authorization page.
        """
        client = self._client_d_un_admin_du_lieu()

        with patch(
            "Administration.admin.reseaux_sociaux.enregistrer_l_app",
            return_value=(ID_DE_L_APP, CLE_SECRETE_DE_L_APP),
        ) as faux_enregistrement:
            premiere_reponse = client.get(ADRESSE_DE_LA_CONNEXION)
            seconde_reponse = client.get(ADRESSE_DE_LA_CONNEXION)

        assert faux_enregistrement.call_count == 1
        arguments_de_l_enregistrement = faux_enregistrement.call_args.args
        assert arguments_de_l_enregistrement[0] == URL_DE_L_INSTANCE
        assert arguments_de_l_enregistrement[2] == self._adresse_de_retour_attendue()
        for reponse in (premiere_reponse, seconde_reponse):
            assert reponse.status_code == 302
            assert reponse["Location"].startswith(
                f"{URL_DE_L_INSTANCE}/oauth/authorize"
            )

        configuration_relue = self._relire_la_configuration_en_base()
        assert configuration_relue.mobilizon_client_id == ID_DE_L_APP
        assert configuration_relue.mobilizon_client_secret != CLE_SECRETE_DE_L_APP
        assert configuration_relue.get_client_secret_mobilizon() == CLE_SECRETE_DE_L_APP
        assert (
            configuration_relue.mobilizon_adresse_de_retour
            == self._adresse_de_retour_attendue()
        )

    def test_une_adresse_de_retour_differente_reenregistre_l_app(self):
        """
        L'adresse de retour est figée dans l'app. Si celle du lieu a changé (nouveau
        domaine principal), une nouvelle app est enregistrée.
        / The callback is fixed in the app: a changed callback registers a new app.
        """
        self._enregistrer_l_app_dans_la_configuration()
        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
        configuration_reseaux.mobilizon_adresse_de_retour = (
            "https://ancien-domaine.example/reseaux-sociaux/mobilizon/retour/"
        )
        configuration_reseaux.save()
        client = self._client_d_un_admin_du_lieu()

        with patch(
            "Administration.admin.reseaux_sociaux.enregistrer_l_app",
            return_value=("nouvelle-app", "nouvelle-cle"),
        ) as faux_enregistrement:
            reponse = client.get(ADRESSE_DE_LA_CONNEXION)

        assert faux_enregistrement.call_count == 1
        assert reponse.status_code == 302
        configuration_relue = self._relire_la_configuration_en_base()
        assert configuration_relue.mobilizon_client_id == "nouvelle-app"
        assert (
            configuration_relue.mobilizon_adresse_de_retour
            == self._adresse_de_retour_attendue()
        )

    # --- La vue de retour / The callback view ---

    def test_le_retour_enregistre_les_jetons_chiffres_et_choisit_le_seul_groupe(self):
        """
        Un `state` valide et un seul groupe : les jetons sont chiffrés en base, le
        groupe est choisi d'office, et la personne revient à la configuration avec
        ?mobilizon=connecte. Le code est échangé avec l'adresse de retour de l'app.
        / A valid state and one group: encrypted tokens, the group is chosen, back to
        the configuration with ?mobilizon=connecte.
        """
        self._enregistrer_l_app_dans_la_configuration()

        reponse, faux_echange = self._revenir_de_mobilizon([GROUPE_DU_LIEU])

        assert reponse.status_code == 302
        assert (
            reponse["Location"] == f"{ADRESSE_DE_LA_CONFIGURATION}?mobilizon=connecte"
        )
        assert faux_echange.call_args.args == (
            URL_DE_L_INSTANCE,
            ID_DE_L_APP,
            CLE_SECRETE_DE_L_APP,
            "code-d-autorisation",
            self._adresse_de_retour_attendue(),
        )
        configuration_relue = self._relire_la_configuration_en_base()
        assert configuration_relue.mobilizon_jeton != JETON_D_ACCES
        assert configuration_relue.get_jeton_mobilizon() == JETON_D_ACCES
        assert (
            configuration_relue.get_jeton_de_renouvellement_mobilizon()
            == JETON_DE_RENOUVELLEMENT
        )
        assert configuration_relue.mobilizon_jeton_expire_le is not None
        assert configuration_relue.mobilizon_groupes == [GROUPE_DU_LIEU]
        assert (
            configuration_relue.mobilizon_groupe_choisi
            == GROUPE_DU_LIEU["id_du_groupe"]
        )
        assert configuration_relue.mobilizon_est_connecte() is True

    def test_le_retour_avec_le_state_d_un_autre_lieu_est_refuse(self):
        """
        Un `state` valide mais signé pour un autre lieu : page d'erreur 400, aucun
        appel à Mobilizon, rien d'écrit.
        / A state signed for another venue: error 400, no call, nothing written.
        """
        self._enregistrer_l_app_dans_la_configuration()

        reponse, faux_echange = self._revenir_de_mobilizon(
            [GROUPE_DU_LIEU], etat_signe=self._etat_signe_pour(UUID_D_UN_AUTRE_LIEU)
        )

        assert reponse.status_code == 400
        faux_echange.assert_not_called()
        configuration_relue = self._relire_la_configuration_en_base()
        assert configuration_relue.mobilizon_jeton is None

    def test_plusieurs_groupes_laissent_le_choix_au_lieu(self):
        """
        Plusieurs groupes : aucun n'est choisi d'office. Le menu de l'onglet
        « Mobilizon » propose les deux.
        / Several groups: none is chosen; the tab's menu offers both.
        """
        self._enregistrer_l_app_dans_la_configuration()

        reponse, _faux_echange = self._revenir_de_mobilizon(
            [GROUPE_DU_LIEU, AUTRE_GROUPE]
        )

        assert reponse.status_code == 302
        configuration_relue = self._relire_la_configuration_en_base()
        assert not configuration_relue.mobilizon_groupe_choisi
        assert configuration_relue.mobilizon_groupes == [GROUPE_DU_LIEU, AUTRE_GROUPE]

        page = self._client_d_un_admin_du_lieu().get(ADRESSE_DE_LA_CONFIGURATION)
        contenu_de_la_page = page.content.decode()
        assert page.status_code == 200
        assert 'name="mobilizon_groupe_choisi"' in contenu_de_la_page
        assert f'value="{GROUPE_DU_LIEU["id_du_groupe"]}"' in contenu_de_la_page
        assert f'value="{AUTRE_GROUPE["id_du_groupe"]}"' in contenu_de_la_page
        assert GROUPE_DU_LIEU["nom"] in contenu_de_la_page
        assert AUTRE_GROUPE["nom"] in contenu_de_la_page

    def test_la_connexion_copie_les_evenements_a_venir(self):
        """
        À la connexion, chaque événement copiable reçoit une Publication Mobilizon due
        tout de suite. Un événement passé, privé, sous-événement, non publié, archivé
        ou externe n'en a pas.
        / On connection, each copiable event gets a Mobilizon Publication due now;
        past, private, child, unpublished, archived and external events do not.
        """
        self._enregistrer_l_app_dans_la_configuration()
        dans_dix_jours = timezone.now() + timedelta(days=10)
        evenement_a_venir = Event.objects.create(
            name="TEST_mobilizon à venir", datetime=dans_dix_jours
        )
        Event.objects.create(
            name="TEST_mobilizon passé", datetime=timezone.now() - timedelta(days=1)
        )
        Event.objects.create(
            name="TEST_mobilizon privé", datetime=dans_dix_jours, private=True
        )
        Event.objects.create(
            name="TEST_mobilizon sous-événement",
            datetime=dans_dix_jours,
            parent=evenement_a_venir,
        )
        Event.objects.create(
            name="TEST_mobilizon non publié", datetime=dans_dix_jours, published=False
        )
        Event.objects.create(
            name="TEST_mobilizon archivé", datetime=dans_dix_jours, archived=True
        )
        Event.objects.create(
            name="TEST_mobilizon externe", datetime=dans_dix_jours, is_external=True
        )

        moment_du_retour = timezone.now()
        self._revenir_de_mobilizon([GROUPE_DU_LIEU])

        connection.set_tenant(self.tenant)
        publications_mobilizon = Publication.objects.filter(
            reseau=Publication.RESEAU_MOBILIZON
        )
        assert publications_mobilizon.count() == 1
        publication_creee = publications_mobilizon.get()
        assert publication_creee.event_id == evenement_a_venir.pk
        assert publication_creee.format == Publication.FORMAT_EVENEMENT
        assert publication_creee.moment == Publication.MOMENT_AVANT
        assert publication_creee.etat == Publication.ETAT_PREVUE
        assert publication_creee.date_prevue >= moment_du_retour
        assert publication_creee.date_prevue <= timezone.now()

    # --- L'enregistrement de la configuration / Saving the configuration ---

    def test_choisir_le_groupe_dans_le_menu_de_l_admin_copie_les_evenements(self):
        """
        Un vrai POST de la page de configuration : le lieu choisit un groupe parmi
        deux dans le menu. Le groupe est enregistré en base, et l'événement à venir
        reçoit sa Publication Mobilizon. Tous les champs du formulaire sont postés.
        / A real admin POST picks one of two groups: the group is stored and the
        upcoming event gets its Mobilizon Publication.
        """
        configuration_reseaux = self._connecter_completement()
        configuration_reseaux.mobilizon_groupes = [GROUPE_DU_LIEU, AUTRE_GROUPE]
        configuration_reseaux.mobilizon_groupe_choisi = None
        configuration_reseaux.save()
        evenement_a_venir = Event.objects.create(
            name="TEST_mobilizon menu", datetime=timezone.now() + timedelta(days=10)
        )
        client = self._client_d_un_admin_du_lieu()

        donnees_du_formulaire = {
            "mastodon_url_instance": "",
            "nouveau_jeton_mastodon": "",
            "instagram_id_de_l_app": "",
            "nouvelle_cle_secrete_instagram": "",
            "mobilizon_url_instance": URL_DE_L_INSTANCE,
            "mobilizon_groupe_choisi": AUTRE_GROUPE["id_du_groupe"],
            "jours_avant_le_post": "7",
            "heure_du_post": "12:00:00",
            "heure_story_veille": "16:00:00",
            "heure_story_jour_j": "10:00:00",
            "heure_relance_mastodon": "10:00:00",
            "mode_des_images": ConfigurationReseauxSociaux.MODE_FLOU,
            "modele_texte_instagram": "{nom}",
            "modele_texte_mastodon": "{nom} {lien}",
            "modele_texte_relance_mastodon": "{nom} {lien}",
        }
        reponse = client.post(ADRESSE_DE_LA_CONFIGURATION, donnees_du_formulaire)

        # 302 : le formulaire est valide. 200 : la page revient avec des erreurs.
        # / 302: valid form. 200: the page comes back with errors.
        assert reponse.status_code == 302, reponse.content.decode()[:2000]
        configuration_relue = self._relire_la_configuration_en_base()
        assert (
            configuration_relue.mobilizon_groupe_choisi == AUTRE_GROUPE["id_du_groupe"]
        )
        assert (
            configuration_relue.get_jeton_de_renouvellement_mobilizon()
            == JETON_DE_RENOUVELLEMENT
        )
        publications_mobilizon = Publication.objects.filter(
            reseau=Publication.RESEAU_MOBILIZON
        )
        assert publications_mobilizon.count() == 1
        assert publications_mobilizon.get().event_id == evenement_a_venir.pk

    def test_changer_d_instance_efface_l_app_les_jetons_et_le_groupe(self):
        """
        Un jeton ne part jamais vers une autre instance : changer l'adresse efface
        l'app, les jetons, les groupes et le groupe choisi.
        / A token never goes to another instance: a new URL clears everything.
        """
        configuration_reseaux = self._connecter_completement()

        configuration_reseaux.mobilizon_url_instance = "https://autre-instance.example"
        requete = self._enregistrer_par_l_admin(
            configuration_reseaux, champs_modifies=["mobilizon_url_instance"]
        )

        niveaux_des_messages = [message.level_tag for message in requete._messages]
        assert "warning" in niveaux_des_messages
        configuration_relue = self._relire_la_configuration_en_base()
        assert configuration_relue.mobilizon_url_instance == (
            "https://autre-instance.example"
        )
        assert configuration_relue.mobilizon_client_id is None
        assert configuration_relue.mobilizon_client_secret is None
        assert configuration_relue.mobilizon_adresse_de_retour is None
        assert configuration_relue.mobilizon_jeton is None
        assert configuration_relue.mobilizon_jeton_de_renouvellement is None
        assert configuration_relue.mobilizon_jeton_expire_le is None
        assert configuration_relue.mobilizon_groupes == []
        assert configuration_relue.mobilizon_groupe_choisi is None
        assert configuration_relue.mobilizon_est_connecte() is False

    def test_la_premiere_adresse_d_instance_n_affiche_pas_d_avertissement(self):
        """
        Au premier enregistrement de l'adresse, aucune connexion n'existait : pas
        d'avertissement « la connexion précédente est effacée ».
        / First instance URL: no previous connection, so no warning.
        """
        configuration_reseaux = self._relire_la_configuration_en_base()
        assert configuration_reseaux.mobilizon_client_id is None

        configuration_reseaux.mobilizon_url_instance = URL_DE_L_INSTANCE
        requete = self._enregistrer_par_l_admin(
            configuration_reseaux, champs_modifies=["mobilizon_url_instance"]
        )

        niveaux_des_messages = [message.level_tag for message in requete._messages]
        assert "warning" not in niveaux_des_messages

    def test_enregistrer_la_configuration_ne_reecrit_pas_le_jeton_mobilizon(self):
        """
        Un renouvellement Mobilizon écrit un nouveau jeton EN BASE pendant que l'admin
        travaille sur un objet lu avant. L'admin ne doit écrire que les champs de son
        formulaire : le nouveau jeton de renouvellement reste en base, et le cache de
        django-solo ne garde pas l'ancien.
        / A Mobilizon renewal writes a new token in the DATABASE while the admin holds
        an object read before: the admin writes its form fields only.
        """
        self._connecter_completement()
        configuration_lue_par_l_admin = self._relire_la_configuration_en_base()

        nouveau_jeton_de_renouvellement = "jeton-renouvele-pendant-l-edition"
        ConfigurationReseauxSociaux.objects.filter(
            pk=ConfigurationReseauxSociaux.singleton_instance_id
        ).update(
            mobilizon_jeton_de_renouvellement=fernet_encrypt(
                nouveau_jeton_de_renouvellement
            )
        )

        configuration_lue_par_l_admin.jours_avant_le_post = 3
        self._enregistrer_par_l_admin(
            configuration_lue_par_l_admin, champs_modifies=["jours_avant_le_post"]
        )

        configuration_relue = self._relire_la_configuration_en_base()
        assert configuration_relue.jours_avant_le_post == 3
        assert (
            configuration_relue.get_jeton_de_renouvellement_mobilizon()
            == nouveau_jeton_de_renouvellement
        )
        configuration_du_cache = ConfigurationReseauxSociaux.get_solo()
        assert (
            configuration_du_cache.get_jeton_de_renouvellement_mobilizon()
            == nouveau_jeton_de_renouvellement
        )

    def test_la_page_n_affiche_jamais_le_secret_ni_les_jetons(self):
        """
        La page de configuration n'affiche ni la clé secrète de l'app, ni les jetons,
        en clair ou chiffrés.
        / The configuration page never shows the app secret nor the tokens.
        """
        configuration_reseaux = self._connecter_completement()

        page = self._client_d_un_admin_du_lieu().get(ADRESSE_DE_LA_CONFIGURATION)
        contenu_de_la_page = page.content.decode()

        assert page.status_code == 200
        assert "reseaux-sociaux-bouton-connecter-mobilizon" in contenu_de_la_page
        for valeur_secrete in (
            CLE_SECRETE_DE_L_APP,
            JETON_D_ACCES,
            JETON_DE_RENOUVELLEMENT,
            configuration_reseaux.mobilizon_client_secret,
            configuration_reseaux.mobilizon_jeton,
            configuration_reseaux.mobilizon_jeton_de_renouvellement,
        ):
            assert valeur_secrete not in contenu_de_la_page
        assert 'name="mobilizon_jeton"' not in contenu_de_la_page
        assert 'name="mobilizon_client_secret"' not in contenu_de_la_page

    # --- Créer le groupe depuis Lespass / Creating the group from Lespass ---

    def _connecter_sans_groupe(self):
        """
        Un lieu connecté (app, jetons valides 8 h) mais sans aucun groupe où publier.
        / A connected venue (app, tokens valid 8 h) with no group to publish in.
        """
        configuration_reseaux = self._connecter_completement()
        configuration_reseaux.mobilizon_groupes = []
        configuration_reseaux.mobilizon_groupe_choisi = None
        configuration_reseaux.save()

    def _donner_un_nom_et_une_adresse_au_lieu(self):
        """
        Le nom, la description courte et l'adresse du lieu (Configuration de BaseBillet).
        Le cache de django-solo survit au rollback : il est vidé à la fin du test.
        / The venue's name, short description and address; the solo cache is cleared
        at the end of the test, as it survives the rollback.
        """
        self.addCleanup(Configuration.clear_cache)
        adresse_du_lieu = PostalAddress.objects.create(
            street_address="1 rue du Test",
            address_locality="Saint-Denis",
            postal_code="97400",
            address_country="France",
        )
        configuration_du_lieu = Configuration.get_solo()
        configuration_du_lieu.organisation = "La Raffinerie"
        configuration_du_lieu.short_description = "Un tiers-lieu culturel"
        configuration_du_lieu.postal_address = adresse_du_lieu
        configuration_du_lieu.save()

    def test_creer_le_groupe_du_lieu_le_choisit_et_copie_les_evenements(self):
        """
        Lespass crée le groupe avec le nom, la description courte et l'adresse du lieu,
        relit les groupes, choisit le nouveau, et l'événement à venir reçoit sa
        Publication Mobilizon. Le jeton de renouvellement n'est pas touché.
        / Lespass creates the group from the venue data, re-reads the groups, picks the
        new one, and the upcoming event gets its Mobilizon Publication.
        """
        self._connecter_sans_groupe()
        self._donner_un_nom_et_une_adresse_au_lieu()
        evenement_a_venir = Event.objects.create(
            name="TEST_mobilizon groupe créé",
            datetime=timezone.now() + timedelta(days=10),
        )

        with (
            patch(
                "reseaux_sociaux.copie_mobilizon.creer_un_groupe",
                return_value={
                    "id_du_groupe": "303",
                    "nom_d_utilisateur": "la_raffinerie",
                },
            ) as fausse_creation,
            patch(
                "reseaux_sociaux.copie_mobilizon.lire_les_groupes",
                return_value=[GROUPE_CREE_PAR_LESPASS],
            ),
        ):
            id_du_groupe_cree = creer_le_groupe_du_lieu()

        assert id_du_groupe_cree == "303"
        assert fausse_creation.call_args.args == (
            URL_DE_L_INSTANCE,
            JETON_D_ACCES,
            "la_raffinerie",
            "La Raffinerie",
            "Un tiers-lieu culturel",
            {
                "street": "1 rue du Test",
                "locality": "Saint-Denis",
                "postalCode": "97400",
                "country": "France",
            },
        )
        configuration_relue = self._relire_la_configuration_en_base()
        assert configuration_relue.mobilizon_groupes == [GROUPE_CREE_PAR_LESPASS]
        assert configuration_relue.mobilizon_groupe_choisi == "303"
        assert (
            configuration_relue.get_jeton_de_renouvellement_mobilizon()
            == JETON_DE_RENOUVELLEMENT
        )
        assert ConfigurationReseauxSociaux.get_solo().mobilizon_groupe_choisi == "303"
        publications_mobilizon = Publication.objects.filter(
            reseau=Publication.RESEAU_MOBILIZON
        )
        assert publications_mobilizon.count() == 1
        assert publications_mobilizon.get().event_id == evenement_a_venir.pk

    def test_un_identifiant_pris_reessaie_avec_le_suffixe(self):
        """
        L'identifiant tiré du nom est déjà pris sur l'instance : Lespass réessaie une
        fois avec le suffixe « _tibillet ».
        / The username is already taken: Lespass retries once with "_tibillet".
        """
        self._connecter_sans_groupe()
        self._donner_un_nom_et_une_adresse_au_lieu()

        with (
            patch(
                "reseaux_sociaux.copie_mobilizon.creer_un_groupe",
                side_effect=[
                    ErreurMobilizon("Mobilizon a refusé la requête : déjà pris"),
                    {
                        "id_du_groupe": "304",
                        "nom_d_utilisateur": "la_raffinerie_tibillet",
                    },
                ],
            ) as fausse_creation,
            patch(
                "reseaux_sociaux.copie_mobilizon.lire_les_groupes",
                return_value=[],
            ),
        ):
            id_du_groupe_cree = creer_le_groupe_du_lieu()

        assert id_du_groupe_cree == "304"
        assert fausse_creation.call_count == 2
        assert fausse_creation.call_args_list[0].args[2] == "la_raffinerie"
        assert fausse_creation.call_args_list[1].args[2] == "la_raffinerie_tibillet"

    def test_le_bouton_n_apparait_que_sans_groupe(self):
        """
        Le bouton « Créer le groupe » n'apparaît que si Mobilizon est connecté (jeton
        de renouvellement) et qu'aucun groupe ne permet de publier.
        / The "Créer le groupe" button only shows when connected without any group.
        """
        identifiant_du_bouton = "reseaux-sociaux-bouton-creer-groupe-mobilizon"
        client = self._client_d_un_admin_du_lieu()

        page_sans_connexion = client.get(ADRESSE_DE_LA_CONFIGURATION)
        assert identifiant_du_bouton not in page_sans_connexion.content.decode()

        # Le bouton appartient au formulaire séparé, rendu hors du formulaire de la
        # page : il n'est pas le bouton par défaut de la touche Entrée.
        # / The button belongs to the separate form, not the page form.
        self._connecter_sans_groupe()
        page_sans_groupe = client.get(ADRESSE_DE_LA_CONFIGURATION).content.decode()
        assert identifiant_du_bouton in page_sans_groupe
        assert 'form="formulaire-creer-groupe-mobilizon"' in page_sans_groupe
        assert 'id="formulaire-creer-groupe-mobilizon"' in page_sans_groupe
        assert "formaction" not in page_sans_groupe

        self._connecter_completement()
        page_avec_groupe = client.get(ADRESSE_DE_LA_CONFIGURATION)
        assert identifiant_du_bouton not in page_avec_groupe.content.decode()

    def test_la_route_de_creation_du_groupe_n_accepte_que_le_post(self):
        """
        La route « Créer le groupe » refuse le GET. Un POST d'un admin du lieu crée le
        groupe, puis revient à la page de configuration.
        / The route refuses GET; an admin POST creates the group and goes back.
        """
        client = self._client_d_un_admin_du_lieu()

        with patch(
            "Administration.admin.reseaux_sociaux.creer_le_groupe_du_lieu",
            return_value="303",
        ) as fausse_creation:
            reponse_au_get = client.get(ADRESSE_DE_LA_CREATION_DU_GROUPE)
            reponse_au_post = client.post(ADRESSE_DE_LA_CREATION_DU_GROUPE)

        assert reponse_au_get.status_code == 405
        assert reponse_au_post.status_code == 302
        assert reponse_au_post["Location"] == ADRESSE_DE_LA_CONFIGURATION
        assert fausse_creation.call_count == 1
