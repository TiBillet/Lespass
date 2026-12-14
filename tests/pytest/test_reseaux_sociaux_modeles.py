"""
Tests des modèles de l'app reseaux_sociaux et du drapeau de module.
/ Tests of the reseaux_sociaux models and the module flag.

LOCALISATION : tests/pytest/test_reseaux_sociaux_modeles.py
"""

import sys

# Le code Django vit dans /DjangoFiles à l'intérieur du conteneur.
# / Django code lives in /DjangoFiles inside the container.
sys.path.insert(0, "/DjangoFiles")

import django  # noqa: E402

django.setup()

from datetime import time, timedelta  # noqa: E402

from django.db import connection  # noqa: E402
from django.utils import timezone  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402

from BaseBillet.models import Configuration, Event  # noqa: E402
from reseaux_sociaux.models import ConfigurationReseauxSociaux, Publication  # noqa: E402


class TestModelesReseauxSociaux(FastTenantTestCase):
    @classmethod
    def get_test_schema_name(cls):
        return "test_reseaux_sociaux_modeles"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-reseaux-sociaux-modeles.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test reseaux sociaux modeles"

    def setUp(self):
        # Le rollback du test précédent rend le search_path au public.
        # / The previous rollback resets the search_path to public.
        connection.set_tenant(self.tenant)

    def test_le_jeton_mastodon_est_chiffre_en_base(self):
        configuration = ConfigurationReseauxSociaux()
        configuration.set_jeton_mastodon("secret-123")
        configuration.save()
        configuration.refresh_from_db()
        self.assertNotEqual(configuration.mastodon_jeton, "secret-123")
        self.assertEqual(configuration.get_jeton_mastodon(), "secret-123")

    def test_le_jeton_instagram_est_chiffre_en_base(self):
        configuration = ConfigurationReseauxSociaux()
        configuration.set_jeton_instagram("secret-456")
        configuration.save()
        configuration.refresh_from_db()
        self.assertNotEqual(configuration.instagram_jeton, "secret-456")
        self.assertEqual(configuration.get_jeton_instagram(), "secret-456")

    def test_un_compte_sans_jeton_n_est_pas_connecte(self):
        configuration = ConfigurationReseauxSociaux()
        self.assertIs(configuration.mastodon_est_connecte(), False)
        self.assertIs(configuration.instagram_est_connecte(), False)

    def test_un_compte_avec_jeton_est_connecte(self):
        configuration = ConfigurationReseauxSociaux()
        configuration.mastodon_url_instance = "https://mastodon.example.org"
        configuration.set_jeton_mastodon("a")
        configuration.instagram_identifiant_utilisateur = "123"
        configuration.set_jeton_instagram("b")
        self.assertIs(configuration.mastodon_est_connecte(), True)
        self.assertIs(configuration.instagram_est_connecte(), True)

    def test_le_rythme_par_defaut_est_celui_de_la_spec(self):
        configuration = ConfigurationReseauxSociaux()
        self.assertEqual(configuration.jours_avant_le_post, 7)
        self.assertEqual(configuration.heure_du_post, time(12, 0))
        self.assertEqual(configuration.heure_story_veille, time(16, 0))
        self.assertEqual(configuration.heure_story_jour_j, time(10, 0))
        self.assertEqual(configuration.heure_relance_mastodon, time(10, 0))

    def test_le_module_reseaux_sociaux_est_eteint_par_defaut(self):
        # Défaut du champ, jamais get_solo() : la valeur du lieu peut être activée.
        # / Field default, never get_solo(): the venue value may be enabled.
        champ = Configuration._meta.get_field("module_reseaux_sociaux")
        self.assertIs(champ.default, False)

    def test_les_secrets_mobilizon_sont_chiffres_en_base(self):
        # Le secret de l'app et les deux jetons ne sont jamais en clair en base.
        # / The app secret and both tokens are never stored in plain text.
        configuration = ConfigurationReseauxSociaux()
        configuration.set_client_secret_mobilizon("secret-de-l-app")
        configuration.set_jeton_mobilizon("jeton-d-acces")
        configuration.set_jeton_de_renouvellement_mobilizon("jeton-de-renouvellement")
        configuration.save()
        configuration.refresh_from_db()

        self.assertNotEqual(configuration.mobilizon_client_secret, "secret-de-l-app")
        self.assertNotEqual(configuration.mobilizon_jeton, "jeton-d-acces")
        self.assertNotEqual(
            configuration.mobilizon_jeton_de_renouvellement, "jeton-de-renouvellement"
        )
        self.assertEqual(configuration.get_client_secret_mobilizon(), "secret-de-l-app")
        self.assertEqual(configuration.get_jeton_mobilizon(), "jeton-d-acces")
        self.assertEqual(
            configuration.get_jeton_de_renouvellement_mobilizon(),
            "jeton-de-renouvellement",
        )

    def test_mobilizon_n_est_connecte_qu_avec_un_groupe_choisi(self):
        # Sans groupe choisi, on ne sait pas où publier : pas connecté.
        # / Without a chosen group, there is nowhere to publish: not connected.
        configuration = ConfigurationReseauxSociaux()
        configuration.mobilizon_url_instance = "https://mobilizon.example.org"
        configuration.set_jeton_de_renouvellement_mobilizon("jeton-de-renouvellement")
        self.assertIs(configuration.mobilizon_est_connecte(), False)

        configuration.mobilizon_groupe_choisi = "4"
        self.assertIs(configuration.mobilizon_est_connecte(), True)

        # Sans adresse d'instance : pas connecté.
        # / Without an instance address: not connected.
        configuration.mobilizon_url_instance = None
        self.assertIs(configuration.mobilizon_est_connecte(), False)

        # Sans jeton de renouvellement : pas connecté.
        # / Without a refresh token: not connected.
        configuration.mobilizon_url_instance = "https://mobilizon.example.org"
        configuration.mobilizon_jeton_de_renouvellement = None
        self.assertIs(configuration.mobilizon_est_connecte(), False)

    def test_le_groupe_choisi_se_lit_dans_la_liste(self):
        configuration = ConfigurationReseauxSociaux()
        configuration.mobilizon_groupes = [
            {
                "id_du_groupe": "4",
                "nom": "Le lieu de test",
                "nom_d_utilisateur": "lieu_de_test",
                "id_du_profil": "2",
                "role": "ADMINISTRATOR",
            },
        ]
        # Le groupe choisi est dans la liste : on le retrouve.
        # / The chosen group is in the list: it is found.
        configuration.mobilizon_groupe_choisi = "4"
        self.assertEqual(configuration.groupe_mobilizon_choisi()["id_du_groupe"], "4")

        # Un groupe choisi absent de la liste ne rend rien.
        # / A chosen group missing from the list returns nothing.
        configuration.mobilizon_groupe_choisi = "99"
        self.assertIsNone(configuration.groupe_mobilizon_choisi())

    def test_publication_accepte_mobilizon_et_evenement(self):
        evenement = Event.objects.create(
            name="TEST_modeles publication mobilizon",
            datetime=timezone.now() + timedelta(days=10),
        )
        publication_mobilizon = Publication(
            event=evenement,
            reseau=Publication.RESEAU_MOBILIZON,
            format=Publication.FORMAT_EVENEMENT,
            moment=Publication.MOMENT_AVANT,
            date_prevue=timezone.now(),
        )
        # full_clean lève une ValidationError si un choix est refusé.
        # / full_clean raises a ValidationError if a choice is refused.
        publication_mobilizon.full_clean()
        self.assertEqual(publication_mobilizon.reseau, "mobilizon")
        self.assertEqual(publication_mobilizon.format, "evenement")
