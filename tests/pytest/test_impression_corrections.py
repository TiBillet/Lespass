"""
tests/pytest/test_impression_corrections.py
Identifiants Sunmi Cloud chiffrés, réponse de l'API lue, ticket de commande complet.
/ Encrypted Sunmi Cloud credentials, API answer read, complete order ticket.

LOCALISATION : tests/pytest/test_impression_corrections.py

Lancement / Run:
    poetry run pytest tests/pytest/test_impression_corrections.py -v
"""

import importlib
import sys
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, "/DjangoFiles")

import django  # noqa: E402

django.setup()

import requests  # noqa: E402
import pytest  # noqa: E402
from django.apps import apps  # noqa: E402
from django.db import connection  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402
from django_tenants.test.client import TenantClient  # noqa: E402

from AuthBillet.models import TibilletUser  # noqa: E402
from BaseBillet.models import Configuration  # noqa: E402
from laboutik.models import LaboutikConfiguration, Printer  # noqa: E402
from laboutik.printing import imprimer  # noqa: E402

pytestmark = pytest.mark.impression

URL_DES_REGLAGES = "/admin/laboutik/laboutikconfiguration/"
TICKET_MINIMAL = {"header": {"title": "Essai"}, "articles": [], "footer": []}


class TestIdentifiantsSunmi(FastTenantTestCase):
    """Les identifiants saisis dans l'admin. / Credentials typed in the admin."""

    @classmethod
    def get_test_schema_name(cls):
        return "test_impression_corrections"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-impression-corrections.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test impression corrections"

    def setUp(self):
        connection.set_tenant(self.tenant)
        Configuration.get_solo().save()
        LaboutikConfiguration.get_solo().save()
        self.admin_du_lieu, _cree = TibilletUser.objects.get_or_create(
            email="admin-impression-corrections@tibillet.localhost",
            defaults={
                "username": "admin-impression-corrections@tibillet.localhost",
                "is_active": True,
            },
        )
        self.admin_du_lieu.client_admin.add(self.tenant)
        # L'admin Django exige is_staff pour ouvrir ses pages.
        # / Django admin requires is_staff to open its pages.
        self.admin_du_lieu.is_staff = True
        self.admin_du_lieu.save()
        self.navigateur = TenantClient(self.tenant)
        self.navigateur.force_login(self.admin_du_lieu)

    def _enregistrer(self, app_id, app_key):
        """Poste la page de réglages avec ces identifiants. / Posts the settings page."""
        page = self.navigateur.get(URL_DES_REGLAGES)
        formulaire = page.context["adminform"].form
        donnees = {}
        for nom_du_champ in formulaire.fields:
            valeur = formulaire.get_initial_for_field(
                formulaire.fields[nom_du_champ], nom_du_champ
            )
            if valeur is True:
                donnees[nom_du_champ] = "on"
            elif valeur not in (None, False):
                donnees[nom_du_champ] = valeur
        donnees["nouvel_app_id_sunmi"] = app_id
        donnees["nouvelle_app_key_sunmi"] = app_key
        reponse = self.navigateur.post(URL_DES_REGLAGES, donnees)
        self.assertEqual(reponse.status_code, 302)
        return LaboutikConfiguration.objects.get()

    def test_les_identifiants_sont_chiffres_en_base(self):
        """Chiffrés en base, lisibles par le code. / Encrypted at rest, readable."""
        reglages = self._enregistrer("APP-ID-CLAIR", "APP-KEY-CLAIRE")

        self.assertNotIn("APP-ID-CLAIR", reglages.sunmi_app_id)
        self.assertNotIn("APP-KEY-CLAIRE", reglages.sunmi_app_key)
        self.assertEqual(reglages.get_sunmi_app_id(), "APP-ID-CLAIR")
        self.assertEqual(reglages.get_sunmi_app_key(), "APP-KEY-CLAIRE")

    def test_un_champ_vide_garde_l_identifiant_et_la_page_ne_le_montre_pas(self):
        """Champ vide : rien ne change, et la valeur n'est jamais affichée.
        / Empty field: unchanged, and the value is never displayed."""
        self._enregistrer("APP-ID-CLAIR", "APP-KEY-CLAIRE")
        reglages = self._enregistrer("", "")

        self.assertEqual(reglages.get_sunmi_app_id(), "APP-ID-CLAIR")
        self.assertEqual(reglages.get_sunmi_app_key(), "APP-KEY-CLAIRE")
        page = self.navigateur.get(URL_DES_REGLAGES).content.decode()
        self.assertNotIn("APP-KEY-CLAIRE", page)
        self.assertNotIn(reglages.sunmi_app_key, page)

    def test_la_migration_chiffre_les_identifiants_enregistres_en_clair(self):
        """Une valeur en clair est chiffrée, une valeur chiffrée ne bouge pas.
        / Plain values get encrypted, encrypted ones stay."""
        migration = importlib.import_module(
            "laboutik.migrations.0013_impression_reseau_et_envois_en_preparation"
        )
        LaboutikConfiguration.objects.update(
            sunmi_app_id="APP-ID-CLAIR", sunmi_app_key="APP-KEY-CLAIRE"
        )

        migration.chiffrer_les_identifiants_sunmi(apps, None)
        apres_un_passage = LaboutikConfiguration.objects.get()
        migration.chiffrer_les_identifiants_sunmi(apps, None)
        apres_deux_passages = LaboutikConfiguration.objects.get()

        self.assertEqual(apres_un_passage.get_sunmi_app_id(), "APP-ID-CLAIR")
        self.assertEqual(apres_un_passage.get_sunmi_app_key(), "APP-KEY-CLAIRE")
        self.assertEqual(
            apres_deux_passages.sunmi_app_key, apres_un_passage.sunmi_app_key
        )

    # ------------------------------------------------------------------ #
    #  Réponse de l'API Sunmi / Sunmi API answer
    # ------------------------------------------------------------------ #

    def _imprimer_avec_la_reponse(self, statut, texte):
        """Imprime sur une Sunmi Cloud, avec cette réponse simulée de l'API.
        / Prints on a Sunmi Cloud printer with this fake API answer."""
        reglages = LaboutikConfiguration.get_solo()
        reglages.set_sunmi_app_id("APP-ID-CLAIR")
        reglages.set_sunmi_app_key("APP-KEY-CLAIRE")
        reglages.save()
        imprimante = Printer.objects.create(
            name="Nuage", printer_type=Printer.SUNMI_CLOUD, sunmi_serial_number="N1"
        )
        reponse = requests.Response()
        reponse.status_code = statut
        reponse._content = texte.encode("utf-8")
        with mock.patch("requests.post", return_value=reponse) as envoi:
            resultat = imprimer(imprimante, TICKET_MINIMAL)
        return resultat, envoi

    def test_un_succes_de_sunmi_est_un_succes(self):
        resultat, envoi = self._imprimer_avec_la_reponse(
            200, '{"code": 1, "msg": "success"}'
        )
        self.assertTrue(resultat["ok"], resultat)
        self.assertIsNotNone(envoi.call_args.kwargs.get("timeout"))

    def test_un_refus_de_sunmi_est_un_echec(self):
        """HTTP 200, mais code d'erreur dans la réponse. / HTTP 200 with an error code."""
        resultat, _envoi = self._imprimer_avec_la_reponse(
            200, '{"code": 99, "msg": "refus simule"}'
        )
        self.assertFalse(resultat["ok"])
        self.assertIn("refus simule", resultat["error"])

    def test_une_erreur_http_ou_une_page_html_est_un_echec(self):
        for statut, texte in ((401, '{"code": 1}'), (200, "<html>panne</html>")):
            with self.subTest(statut=statut):
                resultat, _envoi = self._imprimer_avec_la_reponse(statut, texte)
                self.assertFalse(resultat["ok"])


def test_le_ticket_de_commande_porte_son_numero_et_le_nom_de_qui_l_a_pris():
    """Les deux traductions (ESC/POS et Sunmi interne) impriment ces lignes.
    / Both translations print these lines."""
    from laboutik.printing.escpos_builder import build_escpos_from_ticket_data
    from laboutik.printing.formatters import formatter_ticket_commande
    from laboutik.printing.sunmi_inner import ticket_data_to_json_commands

    configuration = SimpleNamespace(get_tzinfo=lambda: None)
    with mock.patch(
        "BaseBillet.models.Configuration.get_solo", return_value=configuration
    ):
        ticket = formatter_ticket_commande(
            "Table 4",
            "abcdef12-0000",
            [],
            SimpleNamespace(name="CUISINE"),
            numero_du_jour=12,
            nom_de_qui_a_pris_la_commande="Camille",
            numero_de_vente=1873,
            commentaire="bipper 7",
        )

    texte_escpos = build_escpos_from_ticket_data(576, ticket).decode("utf-8", "replace")
    textes_de_la_sunmi = [
        commande.get("value") for commande in ticket_data_to_json_commands(ticket)
    ]
    lignes_attendues = (
        "Commande n° 12",
        "Commentaire : bipper 7",
        "Vente n° 1873",
        "Pris par Camille",
    )
    for ligne_attendue in lignes_attendues:
        assert ligne_attendue in texte_escpos
        assert ligne_attendue in textes_de_la_sunmi
