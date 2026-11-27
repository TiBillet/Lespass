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

from datetime import time  # noqa: E402

from django.db import connection  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402

from BaseBillet.models import Configuration  # noqa: E402
from reseaux_sociaux.models import ConfigurationReseauxSociaux  # noqa: E402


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
