"""
tests/pytest/test_reseaux_sociaux_mobilizon_copie.py
La copie des événements sur Mobilizon : le jeton d'accès valide, renouvelé sous verrou.
/ Copying events to Mobilizon: the valid access token, renewed under a lock.

LOCALISATION : tests/pytest/test_reseaux_sociaux_mobilizon_copie.py

Code testé :
- reseaux_sociaux/copie_mobilizon.py : jeton_mobilizon_valide(), contenu_de_la_copie(),
  publier_la_copie_mobilizon() ;
- reseaux_sociaux/publication.py : la branche Mobilizon de publier_une_annonce().

Les appels à Mobilizon sont simulés : on remplace les fonctions du client LÀ OÙ elles
sont lues, c'est-à-dire dans reseaux_sociaux.copie_mobilizon.
/ The Mobilizon calls are mocked where they are looked up: reseaux_sociaux.copie_mobilizon.

LIMITE : ces tests tournent dans une seule transaction et un seul processus. Ils ne
prouvent pas le verrou entre deux processus. Le test
test_le_jeton_est_lu_en_base_et_pas_dans_le_cache prouve que la fonction lit la ligne
EN BASE, et pas le cache de django-solo.
/ LIMIT: one transaction, one process; one test proves the row is read from the
database, not from the solo cache.

Spécification : TECH_DOC/SESSIONS/RESEAUX_SOCIAUX/CHANTIER-06-mobilizon.md (§5.2, §5.3)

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
from decimal import Decimal  # noqa: E402
from types import SimpleNamespace  # noqa: E402
from unittest.mock import patch  # noqa: E402

from django.db import connection  # noqa: E402
from django.utils import timezone  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402

from AuthBillet.models import TibilletUser  # noqa: E402
from BaseBillet.models import Configuration, Event, PostalAddress, Tag  # noqa: E402
from reseaux_sociaux.copie_mobilizon import (  # noqa: E402
    contenu_de_la_copie,
    jeton_mobilizon_valide,
)
from reseaux_sociaux.mobilizon import ErreurMobilizon  # noqa: E402
from reseaux_sociaux.models import (  # noqa: E402
    ConfigurationReseauxSociaux,
    PreparationCommunication,
    Publication,
)
from reseaux_sociaux.publication import publier_une_annonce  # noqa: E402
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

# Ce que renvoie le faux Mobilizon après une création ou une modification réussie.
# / What the fake Mobilizon returns after a successful creation or update.
REPONSE_SIMULEE_DE_MOBILIZON = {
    "identifiant": "42",
    "url": "https://mobilizon.example/events/uuid-de-la-copie",
}


class CopieMobilizonTestCase(FastTenantTestCase):
    """
    Le lieu de test, connecté à Mobilizon, avec son groupe choisi.
    / The test venue, connected to Mobilizon, with its chosen group.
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
        de django-solo survit au rollback : on réécrit ici les valeurs lues par la
        copie, puis on sauvegarde.
        / Previous rollback reset search_path; the solo cache survives it, so the
        values read by the copy are written here, then saved.
        """
        connection.set_tenant(self.tenant)

        # Pas d'adresse du lieu : Event.save() la donnerait à chaque événement sans
        # adresse. Chaque test choisit l'adresse de son événement.
        # / No venue address: Event.save() would give it to every event without one.
        configuration_du_lieu = Configuration.get_solo()
        configuration_du_lieu.fuseau_horaire = "Europe/Paris"
        configuration_du_lieu.postal_address = None
        configuration_du_lieu.save()

        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
        configuration_reseaux.mobilizon_url_instance = "https://mobilizon.example"
        configuration_reseaux.mobilizon_client_id = "identifiant-de-l-app-de-test"
        configuration_reseaux.set_client_secret_mobilizon(CLE_SECRETE_DE_L_APP)
        configuration_reseaux.set_jeton_mobilizon(JETON_VALIDE)
        configuration_reseaux.set_jeton_de_renouvellement_mobilizon(
            ANCIEN_JETON_DE_RENOUVELLEMENT
        )
        configuration_reseaux.mobilizon_jeton_expire_le = timezone.now() + timedelta(
            hours=1
        )
        configuration_reseaux.mobilizon_renouvellement_echoue_le = None
        configuration_reseaux.mobilizon_groupes = [GROUPE_DU_LIEU]
        configuration_reseaux.mobilizon_groupe_choisi = GROUPE_DU_LIEU["id_du_groupe"]
        configuration_reseaux.mastodon_url_instance = None
        configuration_reseaux.mastodon_jeton = None
        configuration_reseaux.save()

        # Pas d'image par défaut. get_img() lit un cache qui survit au rollback ; on le
        # remplace pour que le test ne dépende pas de lui.
        # / No image by default; get_img() is replaced (its cache survives rollback).
        remplacement_de_l_image = patch.object(Event, "get_img", return_value=None)
        remplacement_de_l_image.start()
        self.addCleanup(remplacement_de_l_image.stop)

        # Aucun e-mail ne part pendant les tests. Les tests de l'alerte lisent les
        # appels dans self.faux_envoi_d_email.
        # / No email is sent during tests; alert tests read self.faux_envoi_d_email.
        remplacement_de_l_email = patch(
            "reseaux_sociaux.publication.send_email_generique"
        )
        self.faux_envoi_d_email = remplacement_de_l_email.start()
        self.addCleanup(remplacement_de_l_email.stop)

    def creer_un_evenement_programme(self, **champs_en_plus):
        """
        Un événement publié, dans dix jours, au statut de com' « Programmée ».
        / A published event, ten days from now, communication "scheduled".
        """
        return Event.objects.create(
            name="TEST_mobilizon concert",
            datetime=timezone.now() + timedelta(days=10),
            published=True,
            statut_communication=Event.COMMUNICATION_PROGRAMMEE,
            **champs_en_plus,
        )

    def creer_une_publication_mobilizon(self, evenement):
        """
        La Publication Mobilizon « prévue », due tout de suite.
        / The planned Mobilizon Publication, due now.
        """
        return Publication.objects.create(
            event=evenement,
            reseau=Publication.RESEAU_MOBILIZON,
            format=Publication.FORMAT_EVENEMENT,
            moment=Publication.MOMENT_AVANT,
            date_prevue=timezone.now() - timedelta(minutes=1),
            etat=Publication.ETAT_PREVUE,
        )

    def lire_le_statut_en_base(self, evenement):
        """Le statut de com' relu en base. / The status read back from the database."""
        return Event.objects.get(pk=evenement.pk).statut_communication


class TestContenuDeLaCopie(CopieMobilizonTestCase):
    """
    contenu_de_la_copie() : les champs envoyés à Mobilizon (tableau du §5.3).
    / contenu_de_la_copie(): the fields sent to Mobilizon (table of §5.3).
    """

    def test_le_contenu_suit_le_tableau_de_la_spec(self):
        """
        Un événement complet : adresse avec coordonnées, fin, tag, image envoyée.
        / A full event: address with coordinates, end, tag, image sent.
        """
        adresse = PostalAddress.objects.create(
            name="La salle des fêtes",
            street_address="1 rue de la Paix",
            address_locality="Marseille",
            postal_code="13001",
            address_country="France",
            latitude=Decimal("43.296482"),
            longitude=Decimal("5.369780"),
        )
        evenement = self.creer_un_evenement_programme(
            long_description="<p>Un <strong>grand</strong> concert.</p>",
            end_datetime=timezone.now() + timedelta(days=10, hours=3),
            postal_address=adresse,
        )
        tag_concert = Tag.objects.create(name="Concert", slug="concert")
        evenement.tag.add(tag_concert)
        evenement.refresh_from_db()

        contenu = contenu_de_la_copie(evenement, "7", "101", "uuid-du-media")

        assert contenu["organizerActorId"] == "7"
        assert contenu["attributedToId"] == "101"
        assert contenu["title"] == "TEST_mobilizon concert"
        assert contenu["description"] == "<p>Un <strong>grand</strong> concert.</p>"
        assert contenu["beginsOn"] == evenement.datetime.isoformat()
        assert contenu["endsOn"] == evenement.end_datetime.isoformat()
        assert contenu["physicalAddress"] == {
            "street": "1 rue de la Paix",
            "locality": "Marseille",
            "postalCode": "13001",
            "country": "France",
            "description": "La salle des fêtes",
            "geom": f"{adresse.longitude};{adresse.latitude}",
        }
        assert contenu["physicalAddress"]["geom"] == "5.369780;43.296482"
        assert contenu["picture"] == {"media_uuid": "uuid-du-media"}
        assert contenu["tags"] == ["Concert"]
        assert contenu["visibility"] == "PUBLIC"
        assert contenu["status"] == "CONFIRMED"
        assert contenu["draft"] is False
        assert contenu["joinOptions"] == "EXTERNAL"
        assert contenu["externalParticipationUrl"] == evenement.full_url
        assert evenement.full_url
        assert contenu["metadata"] == [
            {
                "key": "tibillet:event_uuid",
                "value": str(evenement.uuid),
                "type": "STRING",
            }
        ]
        assert contenu["metadata"][0]["value"] == str(evenement.uuid)

    def test_sans_adresse_ni_fin_ni_image_les_champs_sont_omis(self):
        """
        Pas d'adresse, pas de fin, pas d'image : les champs ne sont pas envoyés.
        / No address, no end, no image: the fields are not sent.
        """
        evenement = self.creer_un_evenement_programme()

        contenu = contenu_de_la_copie(evenement, "7", "101", None)

        assert "physicalAddress" not in contenu
        assert "endsOn" not in contenu
        assert "picture" not in contenu
        assert contenu["tags"] == []

    def test_une_adresse_sans_coordonnees_n_envoie_pas_de_geom(self):
        """
        Une adresse sans latitude ni longitude : l'adresse part, sans `geom`.
        / An address without coordinates: the address is sent, without `geom`.
        """
        adresse = PostalAddress.objects.create(
            street_address="1 rue de la Paix",
            address_locality="Marseille",
            postal_code="13001",
            address_country="France",
        )
        evenement = self.creer_un_evenement_programme(postal_address=adresse)

        contenu = contenu_de_la_copie(evenement, "7", "101", None)

        assert contenu["physicalAddress"]["locality"] == "Marseille"
        assert "geom" not in contenu["physicalAddress"]

    def test_une_adresse_sans_rue_prend_son_nom_comme_rue(self):
        """
        Sans rue, Mobilizon affiche « ville, région, pays », avec « undefined » pour une
        région absente. Le nom de l'adresse sert de rue : Mobilizon n'affiche alors que
        les champs remplis.
        La région absente n'est pas envoyée.
        / No street: the address name is the street; a missing region is not sent.
        """
        adresse = PostalAddress.objects.create(
            name="En bas de chez moi",
            street_address="",
            address_locality="Villeurbanne",
            postal_code="69100",
            address_country="FR",
        )
        evenement = self.creer_un_evenement_programme(postal_address=adresse)

        contenu = contenu_de_la_copie(evenement, "7", "101", None)

        assert contenu["physicalAddress"]["street"] == "En bas de chez moi"
        assert contenu["physicalAddress"]["description"] == "En bas de chez moi"
        assert "region" not in contenu["physicalAddress"]

    def test_la_region_part_quand_elle_est_connue(self):
        """
        Une adresse avec sa région : la région part à Mobilizon.
        / An address with its region: the region is sent.
        """
        adresse = PostalAddress.objects.create(
            street_address="1 rue de la Paix",
            address_locality="Marseille",
            address_region="Provence-Alpes-Côte d'Azur",
            postal_code="13001",
            address_country="France",
        )
        evenement = self.creer_un_evenement_programme(postal_address=adresse)

        contenu = contenu_de_la_copie(evenement, "7", "101", None)

        assert contenu["physicalAddress"]["street"] == "1 rue de la Paix"
        assert contenu["physicalAddress"]["region"] == "Provence-Alpes-Côte d'Azur"

    def test_les_tags_trop_courts_ou_trop_longs_sont_ecartes(self):
        """
        Mobilizon refuse un tag de moins de 2 ou de plus de 40 caractères : « a » et un
        tag de 45 caractères sont écartés, « Concert » est gardé.
        / Tags under 2 or over 40 chars are left out; a normal tag is kept.
        """
        evenement = self.creer_un_evenement_programme()
        evenement.tag.add(
            Tag.objects.create(name="a", slug="a"),
            Tag.objects.create(name="x" * 45, slug="x" * 45),
            Tag.objects.create(name="Concert", slug="concert"),
        )

        contenu = contenu_de_la_copie(evenement, "7", "101", None)

        assert contenu["tags"] == ["Concert"]

    def test_sans_description_la_description_courte_est_echappee_en_html(self):
        """
        Pas de description longue : la description courte, échappée, dans un <p>.
        / No long description: the short one, escaped, inside a <p>.
        """
        evenement = self.creer_un_evenement_programme(short_description="a < b")

        contenu = contenu_de_la_copie(evenement, "7", "101", None)

        assert contenu["description"] == "<p>a &lt; b</p>"

    def test_sans_aucune_description_le_nom_sert_de_description(self):
        """
        Ni description longue ni courte : le nom, dans un <p> (le champ est obligatoire).
        / Neither description: the name, inside a <p> (the field is required).
        """
        evenement = self.creer_un_evenement_programme()

        contenu = contenu_de_la_copie(evenement, "7", "101", None)

        assert contenu["description"] == "<p>TEST_mobilizon concert</p>"


class TestPublierLaCopieMobilizon(CopieMobilizonTestCase):
    """
    publier_une_annonce() sur une Publication Mobilizon : créer, reprendre, échouer.
    / publier_une_annonce() on a Mobilizon Publication: create, take over, fail.
    """

    def test_la_copie_est_creee_avec_l_image_et_publiee(self):
        """
        Aucune copie sur Mobilizon : l'image part, puis l'événement est créé avec elle.
        La Publication est « publiée », avec l'id, le lien et le nom de l'image.
        / No copy yet: the image is sent, then the event is created with it.
        """
        evenement = self.creer_un_evenement_programme()
        publication = self.creer_une_publication_mobilizon(evenement)
        image_simulee = SimpleNamespace(
            path="/DjangoFiles/www/media/images/affiche.jpg",
            name="images/affiche.jpg",
        )

        with (
            patch.object(Event, "get_img", return_value=image_simulee),
            patch(
                "reseaux_sociaux.copie_mobilizon.chercher_la_copie", return_value=None
            ) as faux_chercher,
            patch(
                "reseaux_sociaux.copie_mobilizon.envoyer_une_image",
                return_value="uuid-du-media",
            ) as faux_envoi_d_image,
            patch(
                "reseaux_sociaux.copie_mobilizon.creer_l_evenement",
                return_value=REPONSE_SIMULEE_DE_MOBILIZON,
            ) as faux_creer,
        ):
            publier_une_annonce(publication.uuid)

        faux_chercher.assert_called_once_with(
            "https://mobilizon.example",
            JETON_VALIDE,
            "groupe_du_lieu",
            evenement.uuid,
        )
        faux_envoi_d_image.assert_called_once_with(
            "https://mobilizon.example",
            JETON_VALIDE,
            "/DjangoFiles/www/media/images/affiche.jpg",
            "affiche.jpg",
        )
        url_envoyee, jeton_envoye, contenu_envoye = faux_creer.call_args.args
        assert url_envoyee == "https://mobilizon.example"
        assert jeton_envoye == JETON_VALIDE
        assert contenu_envoye["picture"] == {"media_uuid": "uuid-du-media"}
        assert contenu_envoye["organizerActorId"] == "7"
        assert contenu_envoye["attributedToId"] == "101"

        publication.refresh_from_db()
        assert publication.etat == Publication.ETAT_PUBLIEE
        assert publication.identifiant_sur_le_reseau == "42"
        assert publication.url == "https://mobilizon.example/events/uuid-de-la-copie"
        assert publication.image_envoyee == "images/affiche.jpg"
        assert publication.traitee_le is not None

    def test_une_copie_deja_presente_est_reprise_pas_recreee(self):
        """
        Mobilizon a déjà une copie qui porte l'uuid de l'événement : elle est modifiée
        avec tout le contenu, et aucune seconde copie n'est créée.
        / A copy already holds the event uuid: it is updated, none is created.
        """
        evenement = self.creer_un_evenement_programme()
        publication = self.creer_une_publication_mobilizon(evenement)
        copie_trouvee = {
            "identifiant": "7",
            "url": "https://mobilizon.example/events/copie-existante",
        }

        with (
            patch(
                "reseaux_sociaux.copie_mobilizon.chercher_la_copie",
                return_value=copie_trouvee,
            ),
            patch(
                "reseaux_sociaux.copie_mobilizon.modifier_l_evenement",
                return_value=copie_trouvee,
            ) as faux_modifier,
            patch("reseaux_sociaux.copie_mobilizon.creer_l_evenement") as faux_creer,
        ):
            publier_une_annonce(publication.uuid)

        faux_creer.assert_not_called()
        faux_modifier.assert_called_once()
        url_envoyee, jeton_envoye, identifiant_envoye, contenu_envoye = (
            faux_modifier.call_args.args
        )
        assert identifiant_envoye == "7"
        # Le contenu complet : sans `tags`, updateEvent effacerait les tags.
        # / The full content: without `tags`, updateEvent would clear the tags.
        assert contenu_envoye["tags"] == []
        assert contenu_envoye["title"] == "TEST_mobilizon concert"

        publication.refresh_from_db()
        assert publication.etat == Publication.ETAT_PUBLIEE
        assert publication.identifiant_sur_le_reseau == "7"
        assert publication.url == "https://mobilizon.example/events/copie-existante"

    def test_un_echec_ne_touche_pas_le_statut_de_com_et_previent_les_admins(self):
        """
        Mobilizon refuse la création : la Publication est en échec, avec le message.
        Le statut de com' reste « Programmée », et un e-mail part vers les admins.
        / Mobilizon refuses: failure with the message, status unchanged, admins emailed.
        """
        administrateur = TibilletUser.objects.create(
            email="admin-alerte-mobilizon@example.org",
            username="admin-alerte-mobilizon@example.org",
        )
        administrateur.client_admin.add(self.tenant)
        evenement = self.creer_un_evenement_programme()
        publication = self.creer_une_publication_mobilizon(evenement)

        with (
            patch(
                "reseaux_sociaux.copie_mobilizon.chercher_la_copie", return_value=None
            ),
            patch(
                "reseaux_sociaux.copie_mobilizon.creer_l_evenement",
                side_effect=ErreurMobilizon("Mobilizon a refusé la requête (HTTP 403)"),
            ),
        ):
            publier_une_annonce(publication.uuid)

        publication.refresh_from_db()
        assert publication.etat == Publication.ETAT_ECHEC
        assert publication.message_d_erreur == "Mobilizon a refusé la requête (HTTP 403)"
        assert publication.traitee_le is not None
        assert self.lire_le_statut_en_base(evenement) == Event.COMMUNICATION_PROGRAMMEE

        self.faux_envoi_d_email.assert_called_once()
        appel = self.faux_envoi_d_email.call_args.kwargs
        assert "admin-alerte-mobilizon@example.org" in appel["email"]
        assert "Mobilizon" in appel["context"]["main_text"]
        valeurs_du_tableau = list(appel["context"]["table_info"].values())
        assert "TEST_mobilizon concert" in valeurs_du_tableau
        assert "Mobilizon a refusé la requête (HTTP 403)" in valeurs_du_tableau

    def test_une_copie_mobilizon_n_a_pas_besoin_de_preparation(self):
        """
        L'événement n'a pas de PreparationCommunication : la copie part quand même.
        / The event has no PreparationCommunication: the copy goes anyway.
        """
        evenement = self.creer_un_evenement_programme()
        publication = self.creer_une_publication_mobilizon(evenement)
        assert not PreparationCommunication.objects.filter(event=evenement).exists()

        with (
            patch(
                "reseaux_sociaux.copie_mobilizon.chercher_la_copie", return_value=None
            ),
            patch(
                "reseaux_sociaux.copie_mobilizon.creer_l_evenement",
                return_value=REPONSE_SIMULEE_DE_MOBILIZON,
            ),
        ):
            publier_une_annonce(publication.uuid)

        publication.refresh_from_db()
        assert publication.etat == Publication.ETAT_PUBLIEE
        assert publication.image_envoyee == ""

    def test_mobilizon_non_connecte_est_un_echec_lisible_sans_appel(self):
        """
        Le lieu n'a plus de groupe choisi : échec lisible, aucun appel à Mobilizon.
        / No chosen group anymore: readable failure, no Mobilizon call.
        """
        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
        configuration_reseaux.mobilizon_groupe_choisi = None
        configuration_reseaux.save()
        evenement = self.creer_un_evenement_programme()
        publication = self.creer_une_publication_mobilizon(evenement)

        with patch("reseaux_sociaux.copie_mobilizon.chercher_la_copie") as faux_chercher:
            publier_une_annonce(publication.uuid)

        faux_chercher.assert_not_called()
        publication.refresh_from_db()
        assert publication.etat == Publication.ETAT_ECHEC
        assert "Mobilizon n'est pas connecté" in publication.message_d_erreur

    def test_un_evenement_depublie_passe_la_copie_en_echec_sans_toucher_le_statut(
        self,
    ):
        """
        L'événement a été dépublié avant le passage de la tâche : la Publication
        Mobilizon passe en échec, rien ne part, le statut de com' ne change pas.
        / The event was unpublished: the copy fails, nothing is sent, status unchanged.
        """
        evenement = self.creer_un_evenement_programme()
        publication = self.creer_une_publication_mobilizon(evenement)
        Event.objects.filter(pk=evenement.pk).update(published=False)

        with patch("reseaux_sociaux.copie_mobilizon.chercher_la_copie") as faux_chercher:
            publier_une_annonce(publication.uuid)

        faux_chercher.assert_not_called()
        publication.refresh_from_db()
        assert publication.etat == Publication.ETAT_ECHEC
        assert publication.message_d_erreur == (
            "L'événement n'est plus copiable (dépublié, archivé, privé ou commencé)."
        )
        assert self.lire_le_statut_en_base(evenement) == Event.COMMUNICATION_PROGRAMMEE
        self.faux_envoi_d_email.assert_not_called()

    def test_un_evenement_devenu_prive_passe_la_copie_en_echec_sans_appel(self):
        """
        L'événement est devenu privé (« non fédérable ») avant le passage de la
        tâche : la copie passe en échec et rien ne part sur le fédiverse.
        / The event became private: the copy fails, nothing goes to the fediverse.
        """
        evenement = self.creer_un_evenement_programme()
        publication = self.creer_une_publication_mobilizon(evenement)
        # update() et pas save() : aucun signal ne supprime la copie prévue.
        # / update(), not save(): no signal removes the planned copy.
        Event.objects.filter(pk=evenement.pk).update(private=True)

        with (
            patch(
                "reseaux_sociaux.copie_mobilizon.chercher_la_copie", return_value=None
            ),
            patch("reseaux_sociaux.copie_mobilizon.creer_l_evenement") as faux_creer,
            patch("reseaux_sociaux.copie_mobilizon.envoyer_une_image") as faux_image,
        ):
            publier_une_annonce(publication.uuid)

        faux_creer.assert_not_called()
        faux_image.assert_not_called()
        publication.refresh_from_db()
        assert publication.etat == Publication.ETAT_ECHEC
        assert publication.message_d_erreur == (
            "L'événement n'est plus copiable (dépublié, archivé, privé ou commencé)."
        )
        assert self.lire_le_statut_en_base(evenement) == Event.COMMUNICATION_PROGRAMMEE

    def test_trop_tard_la_copie_echoue_sans_toucher_le_statut(self):
        """
        L'événement a commencé : il n'est plus copiable. Échec, sans appel à
        Mobilizon ni e-mail. Le statut de com' « Programmée » ne passe pas à « Faite ».
        / The event has started: no longer copiable. Failure, no call, no email,
        status not set to "done".
        """
        evenement = self.creer_un_evenement_programme()
        publication = self.creer_une_publication_mobilizon(evenement)
        Event.objects.filter(pk=evenement.pk).update(
            datetime=timezone.now() - timedelta(hours=1)
        )

        with patch("reseaux_sociaux.copie_mobilizon.chercher_la_copie") as faux_chercher:
            publier_une_annonce(publication.uuid)

        faux_chercher.assert_not_called()
        publication.refresh_from_db()
        assert publication.etat == Publication.ETAT_ECHEC
        assert publication.message_d_erreur == (
            "L'événement n'est plus copiable (dépublié, archivé, privé ou commencé)."
        )
        assert self.lire_le_statut_en_base(evenement) == Event.COMMUNICATION_PROGRAMMEE
        self.faux_envoi_d_email.assert_not_called()

    def test_une_copie_prevue_n_empeche_pas_la_com_de_passer_a_faite(self):
        """
        La dernière annonce Mastodon part, une copie Mobilizon est encore prévue : la
        com' passe quand même à « Faite ». Seules les annonces comptent.
        / The last Mastodon post succeeds while a Mobilizon copy is still planned:
        the communication is still "done".
        """
        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
        configuration_reseaux.mastodon_url_instance = "https://pouet.example"
        configuration_reseaux.set_jeton_mastodon("jeton-mastodon-de-test")
        configuration_reseaux.save()
        evenement = self.creer_un_evenement_programme()
        PreparationCommunication.objects.create(
            event=evenement, texte_mastodon="Concert samedi"
        )
        annonce_mastodon = Publication.objects.create(
            event=evenement,
            reseau=Publication.RESEAU_MASTODON,
            format=Publication.FORMAT_POST,
            moment=Publication.MOMENT_AVANT,
            date_prevue=timezone.now() - timedelta(minutes=1),
            etat=Publication.ETAT_PREVUE,
        )
        copie_mobilizon = self.creer_une_publication_mobilizon(evenement)

        with patch(
            "reseaux_sociaux.publication.publier_sur_mastodon",
            return_value={"identifiant": "1", "url": "https://pouet.example/@lieu/1"},
        ):
            publier_une_annonce(annonce_mastodon.uuid)

        assert self.lire_le_statut_en_base(evenement) == Event.COMMUNICATION_FAITE
        copie_mobilizon.refresh_from_db()
        assert copie_mobilizon.etat == Publication.ETAT_PREVUE

    def test_une_annonce_d_un_evenement_depublie_ne_supprime_pas_la_copie_prevue(
        self,
    ):
        """
        L'événement est dépublié et son annonce Mastodon passe : l'annonce prévue est
        supprimée (comportement des annonces), la copie Mobilizon prévue reste.
        / Unpublished event, Mastodon post runs: the post is deleted, the copy stays.
        """
        evenement = self.creer_un_evenement_programme()
        annonce_mastodon = Publication.objects.create(
            event=evenement,
            reseau=Publication.RESEAU_MASTODON,
            format=Publication.FORMAT_POST,
            moment=Publication.MOMENT_AVANT,
            date_prevue=timezone.now() - timedelta(minutes=1),
            etat=Publication.ETAT_PREVUE,
        )
        copie_mobilizon = self.creer_une_publication_mobilizon(evenement)
        Event.objects.filter(pk=evenement.pk).update(published=False)

        publier_une_annonce(annonce_mastodon.uuid)

        assert not Publication.objects.filter(uuid=annonce_mastodon.uuid).exists()
        copie_mobilizon.refresh_from_db()
        assert copie_mobilizon.etat == Publication.ETAT_PREVUE
        assert self.lire_le_statut_en_base(evenement) == Event.COMMUNICATION_A_FAIRE
