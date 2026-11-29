"""
tests/pytest/test_reseaux_sociaux_mobilizon_copie.py
La copie des événements sur Mobilizon : le jeton d'accès valide, renouvelé sous verrou.
/ Copying events to Mobilizon: the valid access token, renewed under a lock.

LOCALISATION : tests/pytest/test_reseaux_sociaux_mobilizon_copie.py

Code testé :
- reseaux_sociaux/copie_mobilizon.py : jeton_mobilizon_valide().

L'appel à Mobilizon est simulé : on remplace `renouveler_le_jeton` LÀ OÙ il est lu,
c'est-à-dire dans reseaux_sociaux.copie_mobilizon.
/ The Mobilizon call is mocked where it is looked up: reseaux_sociaux.copie_mobilizon.

LIMITE : ces tests tournent dans une seule transaction et un seul processus. Ils ne
prouvent pas le verrou entre deux processus. Le test
test_le_jeton_est_lu_en_base_et_pas_dans_le_cache prouve que la fonction lit la ligne
EN BASE, et pas le cache de django-solo.
/ LIMIT: one transaction, one process; one test proves the row is read from the
database, not from the solo cache.

Spécification : TECH_DOC/SESSIONS/RESEAUX_SOCIAUX/CHANTIER-06-mobilizon.md (§5.2)

Lancer / Run :
docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest tests/pytest/test_reseaux_sociaux_mobilizon_copie.py -q"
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
from django.utils import timezone  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402

from reseaux_sociaux.copie_mobilizon import jeton_mobilizon_valide  # noqa: E402
from reseaux_sociaux.mobilizon import ErreurMobilizon  # noqa: E402
from reseaux_sociaux.models import ConfigurationReseauxSociaux  # noqa: E402
from root_billet.utils import fernet_encrypt  # noqa: E402

# Les valeurs enregistrées dans la configuration avant chaque test.
# / The values stored in the configuration before each test.
ANCIEN_JETON = "ancien-jeton-mobilizon-de-test"
ANCIEN_JETON_DE_RENOUVELLEMENT = "ancien-jeton-de-renouvellement-de-test"
CLE_SECRETE_DE_L_APP = "cle-secrete-de-l-app-de-test"


class JetonMobilizonValideTestCase(FastTenantTestCase):
    """
    Le lieu de test, connecté à une instance Mobilizon.
    / The test venue, connected to a Mobilizon instance.
    """

    @classmethod
    def get_test_schema_name(cls):
        return "test_reseaux_sociaux_mobilizon_copie"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-reseaux-sociaux-mobilizon-copie.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test reseaux sociaux mobilizon copie"

    def setUp(self):
        """
        Le rollback du test précédent a rendu le `search_path` au public. Le cache
        de django-solo survit au rollback : on réécrit ici toutes les valeurs Mobilizon,
        puis on sauvegarde (la base et le cache).
        / Previous rollback reset search_path; the solo cache survives it, so every
        Mobilizon value is written here, then saved (database and cache).
        """
        connection.set_tenant(self.tenant)

        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
        configuration_reseaux.mobilizon_url_instance = "https://mobilizon.example"
        configuration_reseaux.mobilizon_client_id = "identifiant-de-l-app-de-test"
        configuration_reseaux.set_client_secret_mobilizon(CLE_SECRETE_DE_L_APP)
        configuration_reseaux.set_jeton_mobilizon(ANCIEN_JETON)
        configuration_reseaux.set_jeton_de_renouvellement_mobilizon(
            ANCIEN_JETON_DE_RENOUVELLEMENT
        )
        configuration_reseaux.mobilizon_jeton_expire_le = timezone.now() + timedelta(
            hours=1
        )
        configuration_reseaux.mobilizon_renouvellement_echoue_le = None
        configuration_reseaux.save()

    def _faire_expirer_le_jeton(self):
        """
        Le jeton d'accès a expiré il y a une minute.
        / The access token expired one minute ago.
        """
        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
        configuration_reseaux.mobilizon_jeton_expire_le = timezone.now() - timedelta(
            minutes=1
        )
        configuration_reseaux.save()

    def _relire_la_configuration_en_base(self):
        """
        La configuration lue en base, jamais dans le cache de django-solo.
        / The configuration read from the database, never from the solo cache.
        """
        return ConfigurationReseauxSociaux.objects.get(
            pk=ConfigurationReseauxSociaux.singleton_instance_id
        )

    def test_un_jeton_encore_valide_n_appelle_pas_le_reseau(self):
        """
        Le jeton expire dans une heure : il est renvoyé tel quel, sans appel à Mobilizon.
        / Token expires in one hour: returned as is, no Mobilizon call.
        """
        with patch(
            "reseaux_sociaux.copie_mobilizon.renouveler_le_jeton"
        ) as faux_renouvellement:
            jeton_renvoye = jeton_mobilizon_valide()

        self.assertEqual(jeton_renvoye, ANCIEN_JETON)
        faux_renouvellement.assert_not_called()

    def test_un_jeton_expire_est_renouvele_et_les_deux_jetons_remplaces(self):
        """
        Le jeton a expiré : il est renouvelé une fois. En base, le jeton, le jeton de
        renouvellement et la date d'expiration prennent les nouvelles valeurs.
        / Expired token: renewed once; both tokens and the expiry date are replaced.
        """
        self._faire_expirer_le_jeton()
        nouvelle_date_d_expiration = timezone.now() + timedelta(hours=2)

        with patch(
            "reseaux_sociaux.copie_mobilizon.renouveler_le_jeton",
            return_value={
                "jeton": "nouveau-jeton",
                "jeton_de_renouvellement": "nouveau-jeton-de-renouvellement",
                "expire_le": nouvelle_date_d_expiration,
            },
        ) as faux_renouvellement:
            jeton_renvoye = jeton_mobilizon_valide()

        self.assertEqual(jeton_renvoye, "nouveau-jeton")
        faux_renouvellement.assert_called_once_with(
            "https://mobilizon.example",
            "identifiant-de-l-app-de-test",
            CLE_SECRETE_DE_L_APP,
            ANCIEN_JETON_DE_RENOUVELLEMENT,
        )

        configuration_en_base = self._relire_la_configuration_en_base()
        self.assertEqual(configuration_en_base.get_jeton_mobilizon(), "nouveau-jeton")
        self.assertEqual(
            configuration_en_base.get_jeton_de_renouvellement_mobilizon(),
            "nouveau-jeton-de-renouvellement",
        )
        self.assertEqual(
            configuration_en_base.mobilizon_jeton_expire_le, nouvelle_date_d_expiration
        )
        self.assertIsNone(configuration_en_base.mobilizon_renouvellement_echoue_le)

    def test_le_second_appel_relit_le_jeton_deja_renouvele(self):
        """
        Deux appels de suite. Le premier renouvelle le jeton. Le second relit le
        nouveau jeton en base et n'appelle pas Mobilizon.
        / Two calls in a row: the first renews, the second re-reads it, no network call.
        """
        self._faire_expirer_le_jeton()

        with patch(
            "reseaux_sociaux.copie_mobilizon.renouveler_le_jeton",
            return_value={
                "jeton": "nouveau-jeton",
                "jeton_de_renouvellement": "nouveau-jeton-de-renouvellement",
                "expire_le": timezone.now() + timedelta(hours=2),
            },
        ) as faux_renouvellement:
            jeton_du_premier_appel = jeton_mobilizon_valide()
            jeton_du_second_appel = jeton_mobilizon_valide()

        self.assertEqual(jeton_du_premier_appel, "nouveau-jeton")
        self.assertEqual(jeton_du_second_appel, "nouveau-jeton")
        self.assertEqual(faux_renouvellement.call_count, 1)

    def test_le_jeton_est_lu_en_base_et_pas_dans_le_cache(self):
        """
        Une autre tâche a renouvelé le jeton : la base porte le nouveau, le cache de
        django-solo garde l'ancien (expiré). La fonction renvoie le jeton de la base,
        sans appel à Mobilizon.
        / Another task renewed the token: database holds the new one, the solo cache
        the old expired one. The database token is returned, no Mobilizon call.
        """
        self._faire_expirer_le_jeton()

        # update() écrit en base sans passer par save() : le cache n'est pas touché.
        # / update() writes to the database without save(): the cache is untouched.
        ConfigurationReseauxSociaux.objects.filter(
            pk=ConfigurationReseauxSociaux.singleton_instance_id
        ).update(
            mobilizon_jeton=fernet_encrypt("jeton-renouvele-par-une-autre-tache"),
            mobilizon_jeton_expire_le=timezone.now() + timedelta(hours=1),
        )
        configuration_en_cache = ConfigurationReseauxSociaux.get_solo()
        self.assertEqual(configuration_en_cache.get_jeton_mobilizon(), ANCIEN_JETON)

        with patch(
            "reseaux_sociaux.copie_mobilizon.renouveler_le_jeton"
        ) as faux_renouvellement:
            jeton_renvoye = jeton_mobilizon_valide()

        self.assertEqual(jeton_renvoye, "jeton-renouvele-par-une-autre-tache")
        faux_renouvellement.assert_not_called()

    def test_un_refus_note_la_date_et_leve(self):
        """
        Mobilizon refuse le renouvellement : la date de l'échec est notée en base, les
        jetons restent les mêmes, et ErreurMobilizon remonte.
        / Mobilizon refuses: the failure date is stored, tokens unchanged, error raised.
        """
        self._faire_expirer_le_jeton()

        with patch(
            "reseaux_sociaux.copie_mobilizon.renouveler_le_jeton",
            side_effect=ErreurMobilizon("Mobilizon a refusé le renouvellement."),
        ):
            with self.assertRaises(ErreurMobilizon):
                jeton_mobilizon_valide()

        configuration_en_base = self._relire_la_configuration_en_base()
        self.assertIsNotNone(configuration_en_base.mobilizon_renouvellement_echoue_le)
        self.assertEqual(configuration_en_base.get_jeton_mobilizon(), ANCIEN_JETON)
        self.assertEqual(
            configuration_en_base.get_jeton_de_renouvellement_mobilizon(),
            ANCIEN_JETON_DE_RENOUVELLEMENT,
        )
