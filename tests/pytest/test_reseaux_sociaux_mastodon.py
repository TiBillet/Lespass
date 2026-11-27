"""
Tests de la connexion Mastodon et de l'admin des réseaux sociaux.
/ Tests of the Mastodon connection and the social networks admin.

LOCALISATION : tests/pytest/test_reseaux_sociaux_mastodon.py

Ce qui est testé :
- le client HTTP `reseaux_sociaux/mastodon.py` (requêtes simulées avec unittest.mock) ;
- l'admin du singleton : un jeton refusé n'est jamais enregistré, un jeton accepté l'est,
  chiffré, avec le nom du compte et la limite de caractères de l'instance ;
- le menu : la section « Réseaux sociaux » n'existe que module actif ;
- la page de configuration s'ouvre et n'affiche jamais le jeton.
/ What is tested: the HTTP client (mocked requests), the singleton admin, the menu,
and the configuration page.

Lancer / Run :
docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest tests/pytest/test_reseaux_sociaux_mastodon.py -q"
"""

import sys

# Le code Django vit dans /DjangoFiles à l'intérieur du conteneur.
# / Django code lives in /DjangoFiles inside the container.
sys.path.insert(0, "/DjangoFiles")

import django  # noqa: E402

django.setup()

import tempfile  # noqa: E402
from types import SimpleNamespace  # noqa: E402
from unittest.mock import MagicMock, patch  # noqa: E402

import pytest  # noqa: E402
from django.contrib.messages.storage.fallback import FallbackStorage  # noqa: E402
from django.contrib.sessions.middleware import SessionMiddleware  # noqa: E402
from django.db import connection  # noqa: E402
from django.test import RequestFactory  # noqa: E402
from django.urls import reverse  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402
from django_tenants.test.client import TenantClient  # noqa: E402

from Administration.admin.site import staff_admin_site  # noqa: E402
from AuthBillet.models import TibilletUser  # noqa: E402
from BaseBillet.models import Configuration  # noqa: E402
from reseaux_sociaux.mastodon import (  # noqa: E402
    ErreurMastodon,
    publier_sur_mastodon,
    verifier_le_jeton,
)
from reseaux_sociaux.models import ConfigurationReseauxSociaux  # noqa: E402

URL_DE_L_INSTANCE = "https://pouet.example"


def fausse_reponse(code_http, contenu_json):
    """
    Une réponse HTTP simulée : un code et un corps JSON.
    / A mocked HTTP response: a status code and a JSON body.
    """
    reponse = MagicMock()
    reponse.status_code = code_http
    reponse.json.return_value = contenu_json
    reponse.text = str(contenu_json)
    return reponse


# --- Le client HTTP Mastodon / The Mastodon HTTP client ---


def test_verifier_le_jeton_renvoie_le_compte_et_la_limite():
    """
    Le jeton est vérifié, puis l'instance annonce sa limite de caractères.
    Le nom du compte prend la forme « @nom@hôte ».
    / The token is checked, then the instance announces its character limit.
    """
    reponses_simulees = [
        fausse_reponse(200, {"acct": "lieu"}),
        fausse_reponse(200, {"configuration": {"statuses": {"max_characters": 1000}}}),
    ]
    with patch(
        "reseaux_sociaux.mastodon.requests.get", side_effect=reponses_simulees
    ) as faux_get:
        resultat = verifier_le_jeton(URL_DE_L_INSTANCE, "jeton-valide")

    assert resultat == {
        "nom_du_compte": "@lieu@pouet.example",
        "limite_de_caracteres": 1000,
    }
    assert faux_get.call_args_list[0].args[0] == (
        "https://pouet.example/api/v1/accounts/verify_credentials"
    )
    assert faux_get.call_args_list[1].args[0] == "https://pouet.example/api/v2/instance"
    # Chaque appel a un délai maximum. / Every call has a timeout.
    for appel in faux_get.call_args_list:
        assert appel.kwargs["timeout"] == 15


def test_une_instance_sans_api_v2_garde_la_limite_par_defaut():
    """
    Une instance sans /api/v2/instance (Mastodon avant 4.0, certains Akkoma ou
    Pleroma) répond 404. Le jeton reste valide, la limite reste 500.
    / An instance without /api/v2/instance answers 404: the token stays valid,
    the limit stays 500.
    """
    reponses_simulees = [
        fausse_reponse(200, {"acct": "lieu"}),
        fausse_reponse(404, {"error": "Not Found"}),
    ]
    with patch("reseaux_sociaux.mastodon.requests.get", side_effect=reponses_simulees):
        resultat = verifier_le_jeton(URL_DE_L_INSTANCE, "jeton-valide")

    assert resultat == {
        "nom_du_compte": "@lieu@pouet.example",
        "limite_de_caracteres": 500,
    }


def test_verifier_le_jeton_leve_une_erreur_si_l_instance_refuse():
    """
    Une réponse 401 lève ErreurMastodon. Le message ne contient jamais le jeton.
    / A 401 answer raises ErreurMastodon. The message never contains the token.
    """
    reponse_refusee = fausse_reponse(401, {"error": "The access token is invalid"})
    with patch("reseaux_sociaux.mastodon.requests.get", return_value=reponse_refusee):
        with pytest.raises(ErreurMastodon) as erreur:
            verifier_le_jeton(URL_DE_L_INSTANCE, "jeton-secret-refuse")

    assert "401" in str(erreur.value)
    assert "jeton-secret-refuse" not in str(erreur.value)


def test_publier_sur_mastodon_envoie_les_images_puis_le_statut():
    """
    Deux images : deux envois sur /api/v2/media, puis un seul statut qui
    porte les deux identifiants de média.
    / Two images: two uploads to /api/v2/media, then one status with both media ids.
    """
    reponses_simulees = [
        fausse_reponse(200, {"id": "media-1"}),
        fausse_reponse(200, {"id": "media-2"}),
        fausse_reponse(200, {"id": "109", "url": "https://pouet.example/@lieu/109"}),
    ]
    with tempfile.NamedTemporaryFile(suffix=".jpg") as image_1:
        with tempfile.NamedTemporaryFile(suffix=".jpg") as image_2:
            with patch(
                "reseaux_sociaux.mastodon.requests.post", side_effect=reponses_simulees
            ) as faux_post:
                resultat = publier_sur_mastodon(
                    URL_DE_L_INSTANCE,
                    "jeton-valide",
                    "Concert samedi !",
                    [image_1.name, image_2.name],
                )

    assert resultat == {"identifiant": "109", "url": "https://pouet.example/@lieu/109"}

    adresses_appelees = [appel.args[0] for appel in faux_post.call_args_list]
    assert adresses_appelees == [
        "https://pouet.example/api/v2/media",
        "https://pouet.example/api/v2/media",
        "https://pouet.example/api/v1/statuses",
    ]

    donnees_du_statut = faux_post.call_args_list[2].kwargs["data"]
    assert donnees_du_statut["status"] == "Concert samedi !"
    assert donnees_du_statut["media_ids[]"] == ["media-1", "media-2"]
    assert donnees_du_statut["visibility"] == "public"
    for appel in faux_post.call_args_list:
        assert appel.kwargs["timeout"] == 15


def test_une_image_introuvable_leve_une_erreur_mastodon():
    """
    Un fichier image absent du disque donne une ErreurMastodon lisible, qui cite
    le chemin. Rien n'est envoyé à l'instance.
    / A missing image file gives a readable ErreurMastodon; nothing is sent.
    """
    chemin_absent = "/tmp/image-qui-n-existe-pas-reseaux-sociaux.jpg"
    with patch("reseaux_sociaux.mastodon.requests.post") as faux_post:
        with pytest.raises(ErreurMastodon) as erreur_levee:
            publier_sur_mastodon(
                URL_DE_L_INSTANCE,
                "jeton-valide",
                "Concert samedi !",
                [chemin_absent],
            )

    assert "Image introuvable" in str(erreur_levee.value)
    assert chemin_absent in str(erreur_levee.value)
    faux_post.assert_not_called()


# --- L'admin et le menu / The admin and the menu ---


class TestAdminReseauxSociaux(FastTenantTestCase):
    """
    L'admin du singleton, la page de configuration et le menu, dans un lieu de test.
    / The singleton admin, the configuration page and the menu, in a test venue.
    """

    @classmethod
    def get_test_schema_name(cls):
        return "test_reseaux_sociaux_mastodon"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-reseaux-sociaux-mastodon.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test reseaux sociaux mastodon"

    def setUp(self):
        """
        Le rollback du test précédent rend le search_path au public. Le cache de
        django-solo survit au rollback : on remet le compte Mastodon à vide, puis on
        sauvegarde (ce qui réécrit aussi le cache).
        / Previous rollback reset search_path; the solo cache survives it, so the
        Mastodon account is emptied and saved (which also rewrites the cache).
        """
        connection.set_tenant(self.tenant)
        configuration = ConfigurationReseauxSociaux.get_solo()
        configuration.mastodon_url_instance = None
        configuration.mastodon_jeton = None
        configuration.mastodon_nom_du_compte = None
        configuration.mastodon_limite_de_caracteres = 500
        configuration.save()

    def _poser_l_etat_du_module(self, valeur):
        """
        get_solo() + save() : django-solo garde la configuration en cache,
        un update() laisserait ce cache périmé.
        / get_solo() + save(): django-solo caches the configuration.
        """
        configuration = Configuration.get_solo()
        configuration.module_reseaux_sociaux = valeur
        configuration.save()

    def _client_d_un_admin_du_lieu(self):
        """
        Un admin du lieu, connecté. `TibilletUser` vit dans le schéma public ;
        il est annulé avec le test.
        / A logged-in venue admin; rolled back with the test.
        """
        administrateur = TibilletUser.objects.create(
            email="admin-reseaux-sociaux@example.org",
            username="admin-reseaux-sociaux@example.org",
            is_staff=True,
            is_active=True,
        )
        administrateur.client_admin.add(self.tenant)
        client = TenantClient(self.tenant, HTTP_ACCEPT_LANGUAGE="fr")
        client.force_login(administrateur)
        return client

    def _requete_avec_messages(self):
        """
        Une requête POST qui accepte les messages de l'admin (succès, erreur).
        / A POST request that accepts admin messages.
        """
        requete = RequestFactory().post("/")
        SessionMiddleware(lambda r: None).process_request(requete)
        requete._messages = FallbackStorage(requete)
        return requete

    def _enregistrer_avec_un_nouveau_jeton(
        self, configuration, nouveau_jeton, champs_modifies=None
    ):
        """
        Appelle le save_model de l'admin avec un faux formulaire.
        `champs_modifies` joue le rôle de `form.changed_data`.
        / Calls the admin's save_model with a fake form.
        """
        if champs_modifies is None:
            champs_modifies = []
        from Administration.admin.reseaux_sociaux import (
            ConfigurationReseauxSociauxAdmin,
        )

        requete = self._requete_avec_messages()
        formulaire_factice = SimpleNamespace(
            cleaned_data={"nouveau_jeton_mastodon": nouveau_jeton},
            changed_data=champs_modifies,
        )
        admin_du_singleton = ConfigurationReseauxSociauxAdmin(
            ConfigurationReseauxSociaux, staff_admin_site
        )
        admin_du_singleton.save_model(
            requete, configuration, formulaire_factice, change=True
        )
        return requete

    def test_changer_d_instance_sans_nouveau_jeton_efface_l_ancien_jeton(self):
        """
        Le jeton d'une instance ne part jamais vers une autre. Si l'adresse change
        sans nouveau jeton, l'ancien jeton et le nom du compte sont effacés, et
        l'admin voit un avertissement.
        / A token is never sent to another server: changing the URL without a new
        token clears the old token and account name, with a warning.
        """
        configuration = ConfigurationReseauxSociaux.get_solo()
        configuration.mastodon_url_instance = URL_DE_L_INSTANCE
        configuration.set_jeton_mastodon("jeton-de-l-instance-a")
        configuration.mastodon_nom_du_compte = "@lieu@pouet.example"
        configuration.save()

        configuration.mastodon_url_instance = "https://autre-instance.example"
        requete = self._enregistrer_avec_un_nouveau_jeton(
            configuration, "", champs_modifies=["mastodon_url_instance"]
        )

        configuration_relue = ConfigurationReseauxSociaux.objects.get(
            pk=configuration.pk
        )
        assert (
            configuration_relue.mastodon_url_instance
            == "https://autre-instance.example"
        )
        assert not configuration_relue.mastodon_jeton
        assert not configuration_relue.mastodon_nom_du_compte
        niveaux_des_messages = [message.level_tag for message in requete._messages]
        assert "warning" in niveaux_des_messages

    def test_changer_d_instance_avec_un_jeton_refuse_efface_l_ancien_jeton(self):
        """
        L'adresse change et le nouveau jeton est refusé : l'ancien jeton reste
        effacé. Il ne doit jamais partir vers la nouvelle instance.
        / New URL and refused new token: the old token stays cleared.
        """
        configuration = ConfigurationReseauxSociaux.get_solo()
        configuration.mastodon_url_instance = URL_DE_L_INSTANCE
        configuration.set_jeton_mastodon("jeton-de-l-instance-a")
        configuration.mastodon_nom_du_compte = "@lieu@pouet.example"
        configuration.save()

        configuration.mastodon_url_instance = "https://autre-instance.example"
        with patch(
            "Administration.admin.reseaux_sociaux.verifier_le_jeton",
            side_effect=ErreurMastodon("Mastodon a refusé le jeton (HTTP 401)"),
        ):
            requete = self._enregistrer_avec_un_nouveau_jeton(
                configuration,
                "jeton-refuse",
                champs_modifies=["mastodon_url_instance"],
            )

        configuration_relue = ConfigurationReseauxSociaux.objects.get(
            pk=configuration.pk
        )
        assert not configuration_relue.mastodon_jeton
        assert not configuration_relue.mastodon_nom_du_compte
        niveaux_des_messages = [message.level_tag for message in requete._messages]
        assert "error" in niveaux_des_messages

    def test_un_jeton_refuse_n_est_jamais_enregistre(self):
        """
        Si l'instance refuse le jeton, le jeton n'est pas écrit en base.
        Le reste du formulaire est enregistré, et l'admin voit une erreur.
        / A refused token is never written; the rest of the form is saved.
        """
        configuration = ConfigurationReseauxSociaux.get_solo()
        configuration.mastodon_url_instance = URL_DE_L_INSTANCE
        configuration.jours_avant_le_post = 5

        with patch(
            "Administration.admin.reseaux_sociaux.verifier_le_jeton",
            side_effect=ErreurMastodon("Mastodon a refusé le jeton (HTTP 401)"),
        ):
            requete = self._enregistrer_avec_un_nouveau_jeton(
                configuration, "jeton-refuse"
            )

        configuration_relue = ConfigurationReseauxSociaux.objects.get(
            pk=configuration.pk
        )
        assert not configuration_relue.mastodon_jeton
        assert configuration_relue.jours_avant_le_post == 5
        niveaux_des_messages = [message.level_tag for message in requete._messages]
        assert "error" in niveaux_des_messages

    def test_un_jeton_accepte_est_chiffre_avec_le_compte_et_la_limite(self):
        """
        Si l'instance accepte le jeton : il est chiffré en base, avec le nom
        du compte et la limite de caractères annoncée par l'instance.
        / An accepted token is encrypted, with the account name and the limit.
        """
        configuration = ConfigurationReseauxSociaux.get_solo()
        configuration.mastodon_url_instance = URL_DE_L_INSTANCE

        with patch(
            "Administration.admin.reseaux_sociaux.verifier_le_jeton",
            return_value={
                "nom_du_compte": "@lieu@pouet.example",
                "limite_de_caracteres": 1000,
            },
        ):
            self._enregistrer_avec_un_nouveau_jeton(configuration, "jeton-accepte")

        configuration_relue = ConfigurationReseauxSociaux.objects.get(
            pk=configuration.pk
        )
        assert configuration_relue.mastodon_jeton != "jeton-accepte"
        assert configuration_relue.get_jeton_mastodon() == "jeton-accepte"
        assert configuration_relue.mastodon_nom_du_compte == "@lieu@pouet.example"
        assert configuration_relue.mastodon_limite_de_caracteres == 1000

    def test_le_menu_reseaux_sociaux_n_apparait_que_si_le_module_est_actif(self):
        """
        Le lien « Réseaux sociaux » n'existe dans la sidebar que module actif.
        La sidebar affiche un lien par module, rangé dans son domaine.
        / The "Réseaux sociaux" link exists in the sidebar only when the module is on.
        """
        from Administration.admin.dashboard import (
            DOMAINES,
            MODULE_FIELDS,
            get_sidebar_navigation,
        )

        client = self._client_d_un_admin_du_lieu()
        titre_du_module = str(MODULE_FIELDS["module_reseaux_sociaux"]["name"])

        def _liens_de_la_sidebar_par_domaine():
            """Liste les couples (domaine, lien) de la sidebar. / Lists (domain, link) pairs."""
            requete = client.get("/admin/").wsgi_request
            connection.set_tenant(self.tenant)
            navigation = get_sidebar_navigation(requete)
            couples = []
            for groupe in navigation:
                for item in groupe["items"]:
                    couples.append((str(groupe.get("title")), str(item.get("title"))))
            return couples

        # --- Module ÉTEINT : pas de lien / Module OFF: no link ---
        self._poser_l_etat_du_module(False)
        titres_des_liens = [
            titre for _domaine, titre in _liens_de_la_sidebar_par_domaine()
        ]
        assert titre_du_module not in titres_des_liens

        # --- Module ALLUMÉ : le lien apparaît dans « Réseau » / Module ON: link in "Réseau" ---
        self._poser_l_etat_du_module(True)
        couples = _liens_de_la_sidebar_par_domaine()
        assert (str(DOMAINES["lerezo"]["titre"]), titre_du_module) in couples

    def test_la_page_de_configuration_s_ouvre_sans_jamais_afficher_le_jeton(self):
        """
        Module allumé, la page du singleton répond 200. Elle propose le champ
        du nouveau jeton, mais n'affiche ni le jeton en clair ni le jeton chiffré.
        / With the module on, the singleton page answers 200 and never shows the token.
        """
        self._poser_l_etat_du_module(True)
        configuration = ConfigurationReseauxSociaux.get_solo()
        configuration.mastodon_url_instance = URL_DE_L_INSTANCE
        configuration.set_jeton_mastodon("jeton-tres-secret")
        configuration.save()

        client = self._client_d_un_admin_du_lieu()
        reponse = client.get(
            reverse(
                "staff_admin:reseaux_sociaux_configurationreseauxsociaux_changelist"
            )
        )

        assert reponse.status_code == 200
        page = reponse.content.decode()
        assert 'name="nouveau_jeton_mastodon"' in page
        assert 'name="mastodon_jeton"' not in page
        assert "jeton-tres-secret" not in page
        assert configuration.mastodon_jeton not in page

    def test_la_page_de_configuration_ne_propose_pas_de_supprimer(self):
        """
        La configuration est un singleton : sa page ne propose pas de la supprimer.
        / The configuration is a singleton: its page offers no delete button.
        """
        self._poser_l_etat_du_module(True)
        configuration = ConfigurationReseauxSociaux.get_solo()

        client = self._client_d_un_admin_du_lieu()
        reponse = client.get(
            reverse(
                "staff_admin:reseaux_sociaux_configurationreseauxsociaux_changelist"
            )
        )

        assert reponse.status_code == 200
        adresse_de_suppression = reverse(
            "staff_admin:reseaux_sociaux_configurationreseauxsociaux_delete",
            args=[configuration.pk],
        )
        assert adresse_de_suppression not in reponse.content.decode()

    def test_la_liste_des_comptes_a_mentionner_s_ouvre(self):
        """
        La liste des fiches répond 200 et propose la recherche (l'autocomplétion
        de l'onglet de l'événement en a besoin).
        / The accounts list answers 200 and has a search box.
        """
        self._poser_l_etat_du_module(True)
        client = self._client_d_un_admin_du_lieu()
        reponse = client.get(
            reverse("staff_admin:reseaux_sociaux_fichereseauxsociaux_changelist")
        )
        assert reponse.status_code == 200
        assert 'name="q"' in reponse.content.decode()

    def test_la_page_du_module_range_ses_deux_pages(self):
        """
        La page du module (lien de la sidebar) répond 200. La configuration est
        dans l'onglet « Configurer », les comptes à mentionner dans « Gérer ».
        Chaque onglet ne montre que sa page.
        / The module page answers 200 and files each page under its own tab.
        """
        self._poser_l_etat_du_module(True)
        client = self._client_d_un_admin_du_lieu()
        adresse_du_module = reverse(
            "staff_admin:page_de_module", args=["reseaux_sociaux"]
        )
        adresse_de_la_configuration = reverse(
            "staff_admin:reseaux_sociaux_configurationreseauxsociaux_changelist"
        )
        adresse_des_fiches = reverse(
            "staff_admin:reseaux_sociaux_fichereseauxsociaux_changelist"
        )

        reponse_configurer = client.get(f"{adresse_du_module}?onglet=configurer")
        assert reponse_configurer.status_code == 200
        page_configurer = reponse_configurer.content.decode()
        assert adresse_de_la_configuration in page_configurer
        assert adresse_des_fiches not in page_configurer

        reponse_gerer = client.get(f"{adresse_du_module}?onglet=gerer")
        assert reponse_gerer.status_code == 200
        page_gerer = reponse_gerer.content.decode()
        assert adresse_des_fiches in page_gerer
        assert adresse_de_la_configuration not in page_gerer
