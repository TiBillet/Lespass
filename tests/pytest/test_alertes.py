"""
tests/pytest/test_alertes.py
Le journal des alertes pour les admins du lieu, son envoi dans le récap du matin,
et le premier module branché : Brevo.
/ The admin alert log, its sending in the morning recap, and Brevo.

LOCALISATION : tests/pytest/test_alertes.py

Spécification : TECH_DOC/SESSIONS/ALERTES_ADMIN/SPEC.md (§9, tests T1 à T15).

Dates de référence : le mardi 13 octobre 2026, heure de Paris (CEST, UTC+2).
Les tests du récap figent django.utils.timezone.now : les alertes y sont créées avec
des dates écrites à la main.
/ Reference date: Tuesday 13 October 2026, Paris time.

Lancer / Run : make test ARGS="tests/pytest/test_alertes.py"
"""

import sys

# Le code Django vit dans /DjangoFiles a l'interieur du conteneur.
# / Django code lives in /DjangoFiles inside the container.
sys.path.insert(0, "/DjangoFiles")

import django  # noqa: E402

django.setup()

from datetime import datetime, time  # noqa: E402
from types import SimpleNamespace  # noqa: E402
from unittest.mock import patch  # noqa: E402
from zoneinfo import ZoneInfo  # noqa: E402

import pytest  # noqa: E402
from django.contrib.messages.storage.fallback import FallbackStorage  # noqa: E402
from django.contrib.sessions.backends.cache import SessionStore  # noqa: E402
from django.db import connection  # noqa: E402
from django.test import RequestFactory  # noqa: E402
from django.urls import reverse  # noqa: E402
from django.utils import translation  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402
from django_tenants.test.client import TenantClient  # noqa: E402
from sib_api_v3_sdk.rest import ApiException  # noqa: E402

from Administration.admin.site import staff_admin_site  # noqa: E402
from Administration.admin_tenant import BrevoConfigAdmin  # noqa: E402
from Administration.recap_quotidien import (  # noqa: E402
    _rubrique_alertes,
    envoyer_le_recap_du_lieu_si_c_est_l_heure,
)
from alertes.models import Alerte, CodeAlerte  # noqa: E402
from alertes.services import signaler_aux_admins  # noqa: E402
from AuthBillet.models import TibilletUser  # noqa: E402
from BaseBillet.models import BrevoConfig, Configuration, Membership  # noqa: E402
from BaseBillet.tasks import send_to_brevo  # noqa: E402
from comptabilite.models import ConfigurationDesRapports  # noqa: E402
from fabriques_panier import creer_adhesion, creer_utilisateur  # noqa: E402
from fabriques_vente import abonner_aux_envois_des_rapports  # noqa: E402
from laboutik.models import LaboutikConfiguration  # noqa: E402

FUSEAU_DE_PARIS = ZoneInfo("Europe/Paris")
DOMAINE = "test-alertes.tibillet.localhost"
CHEMIN_DES_REGLAGES_BREVO = "/admin/BaseBillet/brevoconfig/"


def heure_de_paris(annee, mois, jour, heure, minute=0):
    """Un moment en heure de Paris. / A moment in Paris time."""
    return datetime(annee, mois, jour, heure, minute, tzinfo=FUSEAU_DE_PARIS)


def erreur_brevo(statut, corps):
    """
    Une ApiException comme celle que lève le SDK Brevo.
    / An ApiException like the Brevo SDK raises.
    """
    erreur = ApiException(status=statut, reason="Raison simulée")
    erreur.body = corps
    return erreur


class AlertesTestCase(FastTenantTestCase):
    """
    Base commune : le lieu de test, en heure de Paris, en français.
    / Common base: the test venue, Paris time, French.
    """

    @classmethod
    def get_test_schema_name(cls):
        return "test_alertes"

    @classmethod
    def get_test_tenant_domain(cls):
        return DOMAINE

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test alertes"

    def setUp(self):
        """
        Le rollback du test précédent a rendu le `search_path` au public. Le cache de
        django-solo survit au rollback : on réécrit les valeurs lues par le récap.
        / Previous rollback reset search_path; the solo cache survives it.
        """
        connection.set_tenant(self.tenant)
        LaboutikConfiguration.get_solo().save()

        configuration = Configuration.get_solo()
        configuration.fuseau_horaire = "Europe/Paris"
        configuration.heure_de_fermeture = time(2, 0)
        configuration.language = "fr"
        configuration.email = "lieu@example.org"
        configuration.module_reseaux_sociaux = False
        configuration.module_openbadge = False
        configuration.recap_quotidien_traite_le = None
        configuration.save()

        abonner_aux_envois_des_rapports()

    def tearDown(self):
        # La clé Brevo écrite par un test reste dans le cache de django-solo après
        # le rollback : on la vide.
        # / The Brevo key written by a test survives the rollback in the solo cache.
        BrevoConfig.clear_cache()
        super().tearDown()


# ---------------------------------------------------------------------------
# T1 à T6 : la fonction signaler_aux_admins et le modèle
# / T1 to T6: the reporting function and the model
# ---------------------------------------------------------------------------


class TestSignalerAuxAdmins(AlertesTestCase):
    def test_un_premier_signalement_cree_une_alerte_vue_une_fois(self):
        signaler_aux_admins(CodeAlerte.BREVO_CLE_REFUSEE, detail="401", lien="/admin/")

        alerte = Alerte.objects.get()
        assert alerte.code == CodeAlerte.BREVO_CLE_REFUSEE
        assert alerte.nombre == 1
        assert alerte.detail == "401"
        assert alerte.lien == "/admin/"
        assert alerte.envoyee_dans_le_recap is False

    def test_deux_signalements_du_meme_code_font_une_seule_ligne_vue_deux_fois(self):
        with patch(
            "django.utils.timezone.now", return_value=heure_de_paris(2026, 10, 12, 9)
        ):
            signaler_aux_admins(CodeAlerte.BREVO_CLE_REFUSEE, detail="premier")
        with patch(
            "django.utils.timezone.now", return_value=heure_de_paris(2026, 10, 12, 18)
        ):
            signaler_aux_admins(CodeAlerte.BREVO_CLE_REFUSEE, detail="second")

        alerte = Alerte.objects.get()
        assert alerte.nombre == 2
        assert alerte.premiere_le == heure_de_paris(2026, 10, 12, 9)
        assert alerte.derniere_le == heure_de_paris(2026, 10, 12, 18)
        assert alerte.detail == "second"

    def test_apres_l_envoi_un_signalement_ouvre_une_nouvelle_ligne(self):
        signaler_aux_admins(CodeAlerte.BREVO_CLE_REFUSEE)
        Alerte.objects.update(envoyee_dans_le_recap=True)

        signaler_aux_admins(CodeAlerte.BREVO_CLE_REFUSEE)

        assert Alerte.objects.count() == 2
        alerte_ouverte = Alerte.objects.get(envoyee_dans_le_recap=False)
        assert alerte_ouverte.nombre == 1

    def test_deux_codes_differents_font_deux_lignes(self):
        signaler_aux_admins(CodeAlerte.BREVO_CLE_REFUSEE)
        signaler_aux_admins("UN_AUTRE_CODE")

        assert Alerte.objects.count() == 2

    def test_un_detail_trop_long_est_coupe_a_1000_caracteres(self):
        signaler_aux_admins(CodeAlerte.BREVO_CLE_REFUSEE, detail="x" * 1500)

        assert len(Alerte.objects.get().detail) == 1000

    def test_le_libelle_d_un_code_inconnu_est_le_code_lui_meme(self):
        # Un code retiré de CodeAlerte ne doit pas faire planter le récap.
        # / A code removed from CodeAlerte must not crash the recap.
        alerte = Alerte(code="CODE_RETIRE")

        assert alerte.libelle() == "CODE_RETIRE"


# ---------------------------------------------------------------------------
# T7 à T9 : Brevo signale un 401
# / T7 to T9: Brevo reports a 401
# ---------------------------------------------------------------------------


class TestSendToBrevo(AlertesTestCase):
    """
    send_to_brevo est appelée directement (sans Celery). La configuration Brevo et
    l'API Brevo sont simulées : aucun appel réseau.
    / send_to_brevo is called directly. Brevo config and API are faked: no network.
    """

    def setUp(self):
        super().setUp()
        self.adherent = creer_utilisateur()
        self.adhesion = Membership.objects.create(
            price=creer_adhesion().tarif,
            user=self.adherent,
            status=Membership.ADMIN_VALID,
        )

    def _lancer_send_to_brevo_avec_l_erreur(self, erreur):
        """
        Lance send_to_brevo : la lecture du contact chez Brevo lève `erreur`.
        Rend l'exception relevée par la tâche.
        / Runs send_to_brevo; reading the Brevo contact raises `erreur`.
        """
        configuration_brevo_simulee = SimpleNamespace(
            api_key="cle-chiffree-simulee",
            get_api_key=lambda: "xkeysib-cle-simulee",
        )
        with patch(
            "BaseBillet.tasks.BrevoConfig.get_solo",
            return_value=configuration_brevo_simulee,
        ):
            with patch("sib_api_v3_sdk.ContactsApi") as api_des_contacts_simulee:
                api_des_contacts_simulee.return_value.get_contact_info.side_effect = (
                    erreur
                )
                with pytest.raises(ApiException) as exception_relevee:
                    send_to_brevo(self.adhesion.pk)
        return exception_relevee.value

    def test_un_401_signale_la_cle_refusee_et_releve_l_exception(self):
        erreur = erreur_brevo(401, '{"message":"Key not found","code":"unauthorized"}')

        exception_relevee = self._lancer_send_to_brevo_avec_l_erreur(erreur)

        assert exception_relevee is erreur
        alerte = Alerte.objects.get()
        assert alerte.code == CodeAlerte.BREVO_CLE_REFUSEE
        assert alerte.lien == CHEMIN_DES_REGLAGES_BREVO
        assert "Key not found" in alerte.detail

    def test_un_500_ne_signale_rien_mais_releve_l_exception(self):
        # Une panne de Brevo ne se règle pas par l'admin du lieu : Sentry la voit.
        # / A Brevo outage is not for the venue admin: Sentry sees it.
        erreur = erreur_brevo(500, '{"message":"Internal error"}')

        exception_relevee = self._lancer_send_to_brevo_avec_l_erreur(erreur)

        assert exception_relevee is erreur
        assert Alerte.objects.count() == 0

    def test_le_detail_de_l_alerte_ne_contient_pas_l_email_de_l_adherent(self):
        erreur = erreur_brevo(401, '{"message":"Key not found"}')

        self._lancer_send_to_brevo_avec_l_erreur(erreur)

        assert self.adherent.email not in Alerte.objects.get().detail


# ---------------------------------------------------------------------------
# T10 et T11 : la rubrique du récap
# / T10 and T11: the recap section
# ---------------------------------------------------------------------------


class TestLaRubriqueDesAlertes(AlertesTestCase):
    """
    La veille = lundi 12 octobre 2026. La rubrique ignore cette fenêtre : elle montre
    toutes les alertes pas encore envoyées.
    / The section ignores the window: it shows every unsent alert.
    """

    debut = heure_de_paris(2026, 10, 12, 4)
    fin = heure_de_paris(2026, 10, 13, 4)

    def _la_rubrique(self):
        with translation.override("fr"):
            return _rubrique_alertes(self.debut, self.fin, DOMAINE)

    def test_sans_alerte_il_n_y_a_pas_de_rubrique(self):
        assert self._la_rubrique() is None

    def test_une_alerte_non_envoyee_vieille_de_trois_jours_apparait(self):
        Alerte.objects.create(
            code=CodeAlerte.BREVO_CLE_REFUSEE,
            derniere_le=heure_de_paris(2026, 10, 9, 10),
        )

        rubrique = self._la_rubrique()

        assert rubrique is not None
        assert rubrique["cle"] == "alertes"
        assert rubrique["nombre"] == 1

    def test_une_alerte_deja_envoyee_n_apparait_pas(self):
        Alerte.objects.create(
            code=CodeAlerte.BREVO_CLE_REFUSEE,
            envoyee_dans_le_recap=True,
        )

        assert self._la_rubrique() is None

    def test_la_ligne_dit_le_probleme_le_nombre_la_date_et_mene_aux_reglages(self):
        # 18 h 30 UTC = 20 h 30 à Paris.
        # / 6:30 pm UTC = 8:30 pm in Paris.
        Alerte.objects.create(
            code=CodeAlerte.BREVO_CLE_REFUSEE,
            nombre=4,
            derniere_le=datetime(2026, 10, 12, 18, 30, tzinfo=ZoneInfo("UTC")),
            lien=CHEMIN_DES_REGLAGES_BREVO,
        )

        ligne = self._la_rubrique()["lignes"][0]

        assert "Brevo refuse la connexion" in ligne["texte"]
        assert "4 fois" in ligne["texte"]
        assert "12/10/2026 20:30" in ligne["texte"]
        assert ligne["lien"] == f"https://{DOMAINE}{CHEMIN_DES_REGLAGES_BREVO}"

    def test_une_alerte_sans_lien_mene_a_la_liste_des_alertes(self):
        Alerte.objects.create(code=CodeAlerte.BREVO_CLE_REFUSEE, lien="")

        ligne = self._la_rubrique()["lignes"][0]

        assert ligne["lien"] == f"https://{DOMAINE}/admin/alertes/alerte/"


# ---------------------------------------------------------------------------
# T12 et T13 : le marquage après l'envoi du récap
# / T12 and T13: marking after the recap is sent
# ---------------------------------------------------------------------------


class TestLeMarquageApresLEnvoi(AlertesTestCase):
    """
    Le récap du mardi 13 octobre à 7 h 10, heure de Paris. Le mailer et les PDF sont
    remplacés : aucun mail ne part.
    / The recap of Tuesday 13 October at 7:10 am. Mailer and PDFs are mocked.
    """

    seuil_de_la_veille = heure_de_paris(2026, 10, 12, 4)
    seuil_d_aujourd_hui = heure_de_paris(2026, 10, 13, 4)

    def _envoyer_le_recap_a_7h10(self):
        """Rend (résultat, mailer remplacé). / Returns (result, mocked mailer)."""
        with patch(
            "django.utils.timezone.now",
            return_value=heure_de_paris(2026, 10, 13, 7, 10),
        ):
            with patch("Administration.recap_quotidien.generer_pdf_cloture"):
                with patch(
                    "Administration.recap_quotidien.CeleryMailerClass"
                ) as mailer_remplace:
                    mailer_remplace.return_value.send.return_value = True
                    resultat = envoyer_le_recap_du_lieu_si_c_est_l_heure(
                        self.seuil_de_la_veille, self.seuil_d_aujourd_hui
                    )
        return resultat, mailer_remplace

    def _creer_une_alerte_d_hier(self):
        return Alerte.objects.create(
            code=CodeAlerte.BREVO_CLE_REFUSEE,
            premiere_le=heure_de_paris(2026, 10, 12, 10),
            derniere_le=heure_de_paris(2026, 10, 12, 10),
        )

    def test_mail_parti_les_alertes_du_recap_sont_marquees_envoyees(self):
        abonner_aux_envois_des_rapports("destinataire@example.org")
        alerte = self._creer_une_alerte_d_hier()

        resultat, mailer = self._envoyer_le_recap_a_7h10()

        assert resultat is True
        cles_des_rubriques_envoyees = [
            rubrique["cle"]
            for rubrique in mailer.call_args.kwargs["context"]["rubriques"]
        ]
        assert "alertes" in cles_des_rubriques_envoyees
        alerte.refresh_from_db()
        assert alerte.envoyee_dans_le_recap is True

    def test_sans_destinataire_rien_n_est_marque(self):
        ConfigurationDesRapports.get_solo().destinataires.clear()
        alerte = self._creer_une_alerte_d_hier()

        with self.assertLogs("Administration.recap_quotidien", level="WARNING"):
            resultat, mailer = self._envoyer_le_recap_a_7h10()

        assert resultat is False
        assert mailer.call_count == 0
        alerte.refresh_from_db()
        assert alerte.envoyee_dans_le_recap is False


# ---------------------------------------------------------------------------
# T14 et T15 : l'admin
# / T14 and T15: the admin
# ---------------------------------------------------------------------------


class TestLAdmin(AlertesTestCase):
    def setUp(self):
        super().setUp()
        # `TibilletUser` vit dans le schéma public ; il est annulé avec le test.
        # / TibilletUser lives in the public schema; rolled back with the test.
        self.administrateur = TibilletUser.objects.create(
            email="admin-alertes@example.org",
            username="admin-alertes@example.org",
            is_staff=True,
            is_active=True,
        )
        self.administrateur.client_admin.add(self.tenant)
        self.client_de_l_admin = TenantClient(self.tenant, HTTP_ACCEPT_LANGUAGE="fr")
        self.client_de_l_admin.force_login(self.administrateur)

    def test_la_liste_des_alertes_s_ouvre_pour_un_admin_du_lieu(self):
        Alerte.objects.create(code=CodeAlerte.BREVO_CLE_REFUSEE)

        reponse = self.client_de_l_admin.get(
            reverse("staff_admin:alertes_alerte_changelist")
        )

        assert reponse.status_code == 200
        assert "Brevo refuse la connexion" in reponse.content.decode()

    def test_l_ajout_d_une_alerte_a_la_main_est_refuse(self):
        reponse = self.client_de_l_admin.get(reverse("staff_admin:alertes_alerte_add"))

        assert reponse.status_code == 403

    def test_le_menu_des_reglages_des_envois_s_appelle_rapports_et_alertes(self):
        reponse = self.client_de_l_admin.get(reverse("staff_admin:index"))

        assert reponse.status_code == 200
        assert "Rapports et alertes" in reponse.content.decode()

    def test_la_page_des_reglages_des_envois_porte_l_onglet_alertes(self):
        # Le menu ne mène qu'aux réglages : la liste des alertes n'est atteinte que
        # par l'onglet.
        # / The menu only leads to the settings: the alert list is reached by the tab.
        reponse = self.client_de_l_admin.get(
            reverse("staff_admin:comptabilite_configurationdesrapports_changelist")
        )

        assert reponse.status_code == 200
        assert reverse("staff_admin:alertes_alerte_changelist") in (
            reponse.content.decode()
        )

    def test_la_liste_des_alertes_porte_l_onglet_envoi_des_rapports(self):
        reponse = self.client_de_l_admin.get(
            reverse("staff_admin:alertes_alerte_changelist")
        )

        assert reponse.status_code == 200
        assert "Envoi des rapports" in reponse.content.decode()

    def _enregistrer_les_reglages_brevo(self, configuration_brevo, champs_modifies):
        """
        Appelle BrevoConfigAdmin.save_model comme le fait le bouton « Enregistrer ».
        `champs_modifies` : les champs du formulaire envoyé qui ont changé.
        / Calls save_model like the "Save" button does.
        """
        requete = RequestFactory().post("/")
        requete.user = self.administrateur
        requete.session = SessionStore()
        requete._messages = FallbackStorage(requete)
        formulaire_factice = SimpleNamespace(changed_data=champs_modifies)
        BrevoConfigAdmin(BrevoConfig, staff_admin_site).save_model(
            requete, configuration_brevo, formulaire_factice, change=True
        )

    def test_enregistrer_deux_fois_les_reglages_brevo_garde_la_cle_lisible(self):
        # 1er enregistrement : le formulaire d'ajout, avec la clé en clair.
        # / 1st save: the add form, with the plain key.
        configuration_brevo = BrevoConfig.get_solo()
        configuration_brevo.api_key = "xkeysib-cle-de-test"
        self._enregistrer_les_reglages_brevo(configuration_brevo, ["api_key"])

        # 2e enregistrement : le formulaire de modification, sans champ de clé.
        # / 2nd save: the change form, with no key field.
        configuration_brevo = BrevoConfig.objects.get()
        self._enregistrer_les_reglages_brevo(configuration_brevo, [])

        assert BrevoConfig.objects.get().get_api_key() == "xkeysib-cle-de-test"
