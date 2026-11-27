"""
tests/pytest/test_reseaux_sociaux_textes.py
Les textes des annonces et l'onglet « Réseaux sociaux » de la fiche événement.
/ Announcement texts and the "Réseaux sociaux" tab of the event change form.

LOCALISATION : tests/pytest/test_reseaux_sociaux_textes.py

Code testé :
- reseaux_sociaux/textes.py : remplacer_les_variables(), remplacer_les_mentions(),
  erreurs_de_longueur() ;
- Administration/admin/reseaux_sociaux.py : PreparationCommunicationInline et son formulaire ;
- Administration/admin_tenant.py : EventAdmin.get_inlines(), changeform_view(),
  save_related().

Spécification : TECH_DOC/SESSIONS/RESEAUX_SOCIAUX/SPEC.md (§7.5)

Le lieu de test est à l'heure de Paris.
/ The test venue is on Paris time.

Lancer / Run :
docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest tests/pytest/test_reseaux_sociaux_textes.py -q"
"""

import sys

# Le code Django vit dans /DjangoFiles à l'intérieur du conteneur.
# / Django code lives in /DjangoFiles inside the container.
sys.path.insert(0, "/DjangoFiles")

import django  # noqa: E402

django.setup()

from datetime import datetime, timedelta  # noqa: E402
from zoneinfo import ZoneInfo  # noqa: E402

from django.db import connection  # noqa: E402
from django.test import RequestFactory  # noqa: E402
from django.urls import reverse  # noqa: E402
from django.utils import timezone  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402
from django_tenants.test.client import TenantClient  # noqa: E402

from Administration.admin.reseaux_sociaux import (  # noqa: E402
    PreparationCommunicationInline,
)
from Administration.admin_tenant import EventAdmin, staff_admin_site  # noqa: E402
from AuthBillet.models import TibilletUser  # noqa: E402
from BaseBillet.models import Configuration, Event  # noqa: E402
from reseaux_sociaux.models import (  # noqa: E402
    ConfigurationReseauxSociaux,
    FicheReseauxSociaux,
    PreparationCommunication,
    Publication,
)
from reseaux_sociaux.textes import (  # noqa: E402
    erreurs_de_longueur,
    remplacer_les_mentions,
    remplacer_les_variables,
)

FUSEAU_UTC = ZoneInfo("UTC")


class TextesDesReseauxSociauxTestCase(FastTenantTestCase):
    """
    Le lieu de test, à l'heure de Paris, avec le module « Réseaux sociaux » allumé.
    / The test venue, on Paris time, with the social networks module on.
    """

    @classmethod
    def get_test_schema_name(cls):
        return "test_reseaux_sociaux_textes"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-reseaux-sociaux-textes.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test reseaux sociaux textes"

    def setUp(self):
        """
        Le rollback du test précédent a rendu le `search_path` au public. Le cache
        de django-solo survit au rollback : on réécrit ici toutes les valeurs lues
        par les tests, puis on sauvegarde.
        / Previous rollback reset search_path; the solo cache survives it, so every
        value read by the tests is written here, then saved.
        """
        connection.set_tenant(self.tenant)

        configuration_du_lieu = Configuration.get_solo()
        configuration_du_lieu.fuseau_horaire = "Europe/Paris"
        configuration_du_lieu.module_reseaux_sociaux = True
        configuration_du_lieu.save()

        # Les modèles de texte reprennent les valeurs par défaut des champs : le test
        # de la fiche vérifie ainsi que ces défauts donnent des textes non vides.
        # Aucun réseau n'est connecté : le test d'enregistrement connecte Mastodon.
        # / Text templates take the fields' default values. No network is connected.
        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
        for nom_du_modele in (
            "modele_texte_instagram",
            "modele_texte_mastodon",
            "modele_texte_relance_mastodon",
        ):
            valeur_par_defaut = ConfigurationReseauxSociaux._meta.get_field(
                nom_du_modele
            ).default
            setattr(configuration_reseaux, nom_du_modele, str(valeur_par_defaut))
        configuration_reseaux.mastodon_url_instance = None
        configuration_reseaux.mastodon_jeton = None
        configuration_reseaux.instagram_identifiant_utilisateur = None
        configuration_reseaux.instagram_jeton = None
        configuration_reseaux.mastodon_limite_de_caracteres = 500
        configuration_reseaux.save()

        adresse_de_l_admin = "admin-textes-reseaux@example.org"
        self.administrateur = TibilletUser.objects.create(
            email=adresse_de_l_admin,
            username=adresse_de_l_admin,
            is_superuser=True,
            is_staff=True,
            is_active=True,
        )

    def creer_un_evenement(self, nom, date_de_l_evenement=None):
        """
        Crée un événement publié. Event.save() remplit `full_url`.
        `img=""` et `sticker_img=""` : laissés à NULL, la suppression plante
        (tests/PIEGES.md, delete_orphans de django-stdimage).
        / Creates a published event. Event.save() fills full_url.
        """
        if date_de_l_evenement is None:
            date_de_l_evenement = timezone.now() + timedelta(days=30)
        evenement_cree = Event.objects.create(
            name=nom,
            datetime=date_de_l_evenement,
            published=True,
            img="",
            sticker_img="",
        )
        return Event.objects.get(pk=evenement_cree.pk)

    # --- Les variables et les mentions ---

    def test_les_variables_sont_remplacees_et_les_mentions_gardees(self):
        """
        {nom} et {lien} sont remplacés. {mentions} reste tel quel : il est
        remplacé au moment de l'envoi, réseau par réseau.
        / {nom} and {lien} are replaced; {mentions} is kept for sending time.
        """
        evenement = self.creer_un_evenement("TEST_textes Concert du jeudi")
        assert evenement.full_url

        texte = remplacer_les_variables("{nom} {lien} {mentions}", evenement)

        assert "TEST_textes Concert du jeudi" in texte
        assert evenement.full_url in texte
        assert "{mentions}" in texte

    def test_la_date_est_en_heure_locale_du_lieu(self):
        """
        Un événement à 19 h UTC en hiver a lieu à 20 h à Paris.
        / An event at 19:00 UTC in winter takes place at 20:00 in Paris.
        """
        evenement = self.creer_un_evenement(
            "TEST_textes heure locale",
            datetime(2027, 1, 15, 19, 0, tzinfo=FUSEAU_UTC),
        )

        assert remplacer_les_variables("{heure}", evenement) == "20:00"

    def test_les_mentions_dependent_du_reseau(self):
        """
        La même fiche donne « @nom » sur Instagram, « @nom@instance » sur Mastodon.
        / The same card gives "@name" on Instagram, "@name@instance" on Mastodon.
        """
        fiche = FicheReseauxSociaux(
            nom="Artiste X",
            instagram="artiste_x",
            mastodon="artiste@pouet.example",
        )

        assert (
            remplacer_les_mentions("{mentions}", "instagram", [fiche]) == "@artiste_x"
        )
        assert (
            remplacer_les_mentions("{mentions}", "mastodon", [fiche])
            == "@artiste@pouet.example"
        )

    def test_une_fiche_sans_compte_mastodon_n_est_pas_mentionnee_sur_mastodon(self):
        """
        Une fiche sans compte Mastodon ne donne aucune mention sur Mastodon.
        / A card without a Mastodon account gives no mention on Mastodon.
        """
        fiche_instagram_seulement = FicheReseauxSociaux(
            nom="Artiste Y", instagram="artiste_y", mastodon=""
        )

        texte = remplacer_les_mentions(
            "{mentions}", "mastodon", [fiche_instagram_seulement]
        )

        assert texte == ""

    def test_les_mentions_comptent_dans_la_limite_de_caracteres(self):
        """
        Un texte Mastodon de 490 caractères avec {mentions}, et une mention de
        25 caractères : 505 caractères une fois remplacé. Limite 500 : une erreur.
        / A 490-char Mastodon text plus a 25-char mention exceeds 500: one error.
        """
        # « @ » + 24 caractères = une mention de 25 caractères.
        # / "@" + 24 characters = a 25-character mention.
        fiche = FicheReseauxSociaux(
            nom="Artiste long", mastodon="artiste_un@pouet.example"
        )
        texte_mastodon = "{mentions}" + "a" * 480
        assert len(texte_mastodon) == 490
        textes = {
            "texte_instagram": "",
            "texte_mastodon": texte_mastodon,
            "texte_relance_mastodon": "",
        }

        erreurs = erreurs_de_longueur(textes, [fiche], 500)

        assert len(erreurs) == 1

    # --- L'onglet de la fiche événement ---

    def test_le_formulaire_de_l_onglet_refuse_une_mention_qui_fait_depasser(self):
        """
        Le formulaire de l'onglet refuse un texte Mastodon qui dépasse la limite
        une fois la mention cochée remplacée.
        / The tab form refuses a Mastodon text that exceeds the limit with the mention.
        """
        evenement = self.creer_un_evenement("TEST_textes formulaire de l'onglet")
        preparation = PreparationCommunication.objects.create(event=evenement)
        fiche = FicheReseauxSociaux.objects.create(
            nom="Artiste long", mastodon="artiste_un@pouet.example"
        )
        donnees_postees = {
            "texte_instagram": "",
            "texte_mastodon": "{mentions}" + "a" * 480,
            "texte_relance_mastodon": "",
            "comptes_a_mentionner": [str(fiche.pk)],
        }

        formulaire_de_l_onglet = PreparationCommunicationInline.form(
            data=donnees_postees, instance=preparation
        )

        assert formulaire_de_l_onglet.is_valid() is False

    def test_regenerer_reecrit_les_textes_depuis_le_modele(self):
        """
        L'événement change de nom. La case « Régénérer » cochée réécrit les trois
        textes depuis les modèles : ils reprennent le nouveau nom.
        / The event is renamed; the ticked "regenerate" box rewrites the three texts.
        """
        evenement = self.creer_un_evenement("TEST_textes ancien nom")
        preparation = PreparationCommunication.objects.create(
            event=evenement,
            texte_instagram="Texte Instagram saisi à la main",
            texte_mastodon="Texte Mastodon saisi à la main",
            texte_relance_mastodon="Relance saisie à la main",
        )
        evenement.name = "TEST_textes nouveau nom"
        evenement.save()
        preparation = PreparationCommunication.objects.get(pk=preparation.pk)
        donnees_postees = {
            "texte_instagram": preparation.texte_instagram,
            "texte_mastodon": preparation.texte_mastodon,
            "texte_relance_mastodon": preparation.texte_relance_mastodon,
            "regenerer_depuis_le_modele": "on",
        }

        formulaire_de_l_onglet = PreparationCommunicationInline.form(
            data=donnees_postees, instance=preparation
        )
        assert formulaire_de_l_onglet.is_valid(), formulaire_de_l_onglet.errors
        formulaire_de_l_onglet.save()

        preparation.refresh_from_db()
        assert "TEST_textes nouveau nom" in preparation.texte_instagram
        assert "TEST_textes nouveau nom" in preparation.texte_mastodon
        assert "TEST_textes nouveau nom" in preparation.texte_relance_mastodon

    def test_la_fiche_de_l_evenement_cree_la_preparation_avec_les_textes(self):
        """
        Ouvrir la fiche de l'événement crée la préparation, avec les textes
        remplis depuis les modèles.
        / Opening the event page creates the preparation, texts filled from templates.
        """
        evenement = self.creer_un_evenement("TEST_textes ouverture de la fiche")
        client_de_l_admin = TenantClient(self.tenant)
        client_de_l_admin.force_login(self.administrateur)

        reponse = client_de_l_admin.get(
            reverse("staff_admin:BaseBillet_event_change", args=[evenement.pk])
        )

        assert reponse.status_code == 200
        preparation = PreparationCommunication.objects.get(event=evenement)
        assert preparation.texte_mastodon != ""
        assert "TEST_textes ouverture de la fiche" in preparation.texte_mastodon

    def test_l_onglet_affiche_le_message_d_une_publication_en_echec(self):
        """
        Une publication en échec : l'onglet « Réseaux sociaux » de la fiche affiche
        son message d'erreur, pour que l'admin sache quoi corriger.
        / A failed publication: the event tab shows its error message.
        """
        evenement = self.creer_un_evenement("TEST_textes publication en echec")
        Publication.objects.create(
            event=evenement,
            reseau=Publication.RESEAU_INSTAGRAM,
            format=Publication.FORMAT_POST,
            moment=Publication.MOMENT_AVANT,
            date_prevue=timezone.now() - timedelta(hours=1),
            etat=Publication.ETAT_ECHEC,
            message_d_erreur="Instagram a refusé la requête (HTTP 400) : image trop petite",
        )
        client_de_l_admin = TenantClient(self.tenant)
        client_de_l_admin.force_login(self.administrateur)

        reponse = client_de_l_admin.get(
            reverse("staff_admin:BaseBillet_event_change", args=[evenement.pk])
        )

        assert reponse.status_code == 200
        assert "(HTTP 400) : image trop petite" in reponse.content.decode()

    def test_l_onglet_affiche_une_publication_en_cours(self):
        """
        Une publication « En cours » (bloquée pendant l'appel au réseau) est visible
        dans l'onglet, avec son état.
        / An "in progress" publication is visible in the tab, with its state.
        """
        evenement = self.creer_un_evenement("TEST_textes publication en cours")
        Publication.objects.create(
            event=evenement,
            reseau=Publication.RESEAU_MASTODON,
            format=Publication.FORMAT_POST,
            moment=Publication.MOMENT_AVANT,
            date_prevue=timezone.now() - timedelta(hours=1),
            etat=Publication.ETAT_EN_COURS,
        )
        client_de_l_admin = TenantClient(self.tenant, HTTP_ACCEPT_LANGUAGE="fr")
        client_de_l_admin.force_login(self.administrateur)

        reponse = client_de_l_admin.get(
            reverse("staff_admin:BaseBillet_event_change", args=[evenement.pk])
        )

        assert reponse.status_code == 200
        assert "Mastodon Post · En cours" in reponse.content.decode()

    def test_sans_le_module_l_onglet_n_apparait_pas(self):
        """
        Module « Réseaux sociaux » éteint : l'onglet n'est pas dans la fiche.
        / Social networks module off: the tab is not on the page.
        """
        configuration_du_lieu = Configuration.get_solo()
        configuration_du_lieu.module_reseaux_sociaux = False
        configuration_du_lieu.save()
        evenement = self.creer_un_evenement("TEST_textes sans le module")
        requete = RequestFactory().get("/admin/BaseBillet/event/")
        requete.user = self.administrateur

        admin_des_evenements = EventAdmin(Event, staff_admin_site)
        inlines_de_la_fiche = admin_des_evenements.get_inlines(requete, evenement)

        assert PreparationCommunicationInline not in inlines_de_la_fiche

    def test_enregistrer_en_attente_depuis_la_fiche_programme_les_annonces(self):
        """
        Mastodon connecté, textes prêts : enregistrer la fiche en « En attente »
        programme les annonces. Le statut passe à « Programmée ».
        Le formulaire complet est posté, comme le fait le navigateur.
        / Mastodon connected, texts ready: saving the page as "pending" schedules
        the announcements; the status becomes "scheduled". The whole form is posted.
        """
        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
        configuration_reseaux.mastodon_url_instance = "https://pouet.example"
        configuration_reseaux.set_jeton_mastodon("jeton-mastodon-de-test")
        configuration_reseaux.save()

        evenement = self.creer_un_evenement("TEST_textes enregistrer en attente")
        client_de_l_admin = TenantClient(self.tenant)
        client_de_l_admin.force_login(self.administrateur)
        adresse_de_la_fiche = reverse(
            "staff_admin:BaseBillet_event_change", args=[evenement.pk]
        )

        # L'ouverture de la fiche crée la préparation et ses textes.
        # / Opening the page creates the preparation and its texts.
        client_de_l_admin.get(adresse_de_la_fiche)
        preparation = PreparationCommunication.objects.get(event=evenement)

        debut_local = timezone.localtime(evenement.datetime)
        donnees_postees = {
            "name": evenement.name,
            "datetime_0": debut_local.strftime("%Y-%m-%d"),
            "datetime_1": debut_local.strftime("%H:%M:%S"),
            "jauge_max": 50,
            "refund_deadline": 7,
            "published": "on",
            "statut_communication": Event.COMMUNICATION_EN_ATTENTE,
            # Le formulaire de l'onglet (un formset de Django).
            # / The tab's form (a Django formset).
            "preparation_communication-TOTAL_FORMS": "1",
            "preparation_communication-INITIAL_FORMS": "1",
            "preparation_communication-MIN_NUM_FORMS": "0",
            "preparation_communication-MAX_NUM_FORMS": "1",
            "preparation_communication-0-id": str(preparation.pk),
            "preparation_communication-0-event": str(evenement.pk),
            "preparation_communication-0-texte_instagram": preparation.texte_instagram,
            "preparation_communication-0-texte_mastodon": preparation.texte_mastodon,
            "preparation_communication-0-texte_relance_mastodon": (
                preparation.texte_relance_mastodon
            ),
        }

        reponse = client_de_l_admin.post(adresse_de_la_fiche, donnees_postees)

        # Une redirection : le formulaire est valide et enregistré.
        # / A redirect: the form is valid and saved.
        assert reponse.status_code == 302, reponse.content.decode()[:3000]
        evenement.refresh_from_db()
        assert evenement.statut_communication == Event.COMMUNICATION_PROGRAMMEE
        assert Publication.objects.filter(
            event=evenement, reseau=Publication.RESEAU_MASTODON
        ).exists()
