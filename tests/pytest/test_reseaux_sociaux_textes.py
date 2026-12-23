"""
tests/pytest/test_reseaux_sociaux_textes.py
Les textes des annonces et l'onglet « Réseaux sociaux » de la fiche événement.
/ Announcement texts and the "Réseaux sociaux" tab of the event change form.

LOCALISATION : tests/pytest/test_reseaux_sociaux_textes.py

Code testé :
- reseaux_sociaux/textes.py : remplacer_les_variables(), remplacer_les_mentions(),
  longueur_pour_le_reseau(), erreurs_de_longueur() ;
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

from django.contrib.messages import get_messages  # noqa: E402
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
from BaseBillet.models import Configuration, Event, Price, Product  # noqa: E402
from reseaux_sociaux.models import (  # noqa: E402
    ConfigurationReseauxSociaux,
    PreparationCommunication,
    Publication,
)
from reseaux_sociaux.textes import (  # noqa: E402
    LIMITE_INSTAGRAM,
    couper_au_dernier_mot_entier,
    description_longue_en_texte,
    erreurs_de_longueur,
    longueur_pour_le_reseau,
    remplacer_les_mentions,
    remplacer_les_variables,
    texte_depuis_un_modele,
    textes_depuis_les_modeles,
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
        Il a une description courte : les modèles de texte par défaut l'utilisent, et
        la programmation refuse un modèle qui l'utilise quand elle est vide.
        / Creates a published event, with a short description (used by the default
        templates). Event.save() fills full_url.
        """
        if date_de_l_evenement is None:
            date_de_l_evenement = timezone.now() + timedelta(days=30)
        evenement_cree = Event.objects.create(
            name=nom,
            datetime=date_de_l_evenement,
            published=True,
            img="",
            sticker_img="",
            short_description="Un concert de test.",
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

    def test_les_mentions_prennent_un_seul_arobase(self):
        """
        Les comptes tapés avec ou sans « @ », séparés par des espaces ou des virgules,
        ressortent avec un seul « @ », séparés par une espace.
        / Accounts typed with or without "@" come out with exactly one "@".
        """
        texte = remplacer_les_mentions(
            "{mentions}", "artiste_x, @@partenaire  @artiste@pouet.example"
        )

        assert texte == "@artiste_x @partenaire @artiste@pouet.example"

    def test_sans_mention_la_variable_disparait(self):
        """
        Sans compte tapé, {mentions} est remplacé par rien.
        / With no account typed, {mentions} is replaced by nothing.
        """
        assert remplacer_les_mentions("Concert {mentions}", "") == "Concert "

    # --- Description longue et prix libre / Long description and open price ---

    def test_la_description_longue_garde_ses_paragraphes(self):
        """
        Les blocs HTML deviennent des paragraphes : « <div>A</div><div>B</div> » ne
        donne pas « AB ». Les entités sont décodées (« &amp; » devient « & »).
        / HTML blocks become paragraphs; entities are decoded.
        """
        evenement = self.creer_un_evenement("TEST_textes paragraphes")
        evenement.long_description = (
            "<div>Premier paragraphe.</div><div>Rock &amp; folk.<br>Ligne deux.</div>"
        )

        assert description_longue_en_texte(evenement) == (
            "Premier paragraphe.\nRock & folk.\nLigne deux."
        )

    def test_prix_libre_apparait_seulement_avec_un_tarif_a_prix_libre(self):
        """
        {prix_libre} donne « Prix libre et conscient. » si un tarif proposé de
        l'événement est à prix libre ; rien sinon, ni pour un tarif archivé.
        / {prix_libre} only with an offered open-price rate; never an archived one.
        """
        evenement = self.creer_un_evenement("TEST_textes prix libre")
        produit = Product.objects.create(
            name="TEST_textes billet", categorie_article=Product.BILLET
        )
        evenement.products.add(produit)
        tarif_a_prix_libre = Price.objects.create(
            product=produit, name="Prix libre", prix=0, free_price=True
        )

        assert remplacer_les_variables("{prix_libre}", evenement) == (
            "Prix libre et conscient."
        )

        tarif_a_prix_libre.archived = True
        tarif_a_prix_libre.save()
        assert remplacer_les_variables("{prix_libre}", evenement) == ""

    def test_une_description_longue_vide_disparait_avec_sa_ligne(self):
        """
        Sans description longue, sa place disparaît : pas de ligne vide en trop.
        / Without a long description, its place disappears: no extra blank line.
        """
        evenement = self.creer_un_evenement("TEST_textes sans description longue")
        evenement.long_description = ""

        texte = texte_depuis_un_modele(
            "{nom}\n\n{description_longue}\n\n{prix_libre}\n\nInfos.",
            evenement,
            LIMITE_INSTAGRAM,
            "",
            Publication.RESEAU_INSTAGRAM,
        )

        assert texte == "TEST_textes sans description longue\n\nInfos."

    def test_une_description_trop_longue_est_coupee_et_la_fin_du_modele_gardee(self):
        """
        Une description longue de 3 000 caractères dans un modèle Instagram : le
        texte fait au plus 2 200 caractères, mentions comprises, la description
        finit par « … » sur un mot entier, et l'invitation finale est toujours là.
        / A 3,000-character description: the text fits 2,200 with the mentions, the
        description ends on a whole word with "…", the final invitation is kept.
        """
        evenement = self.creer_un_evenement("TEST_textes description trop longue")
        evenement.long_description = "<p>" + "musique " * 375 + "</p>"
        modele = (
            "{nom}\n\n{description_longue}\n\n{mentions}"
            "\n\nInfos et billets : lien dans la bio."
        )
        mentions = "artiste_un artiste_deux"

        texte = texte_depuis_un_modele(
            modele, evenement, LIMITE_INSTAGRAM, mentions, Publication.RESEAU_INSTAGRAM
        )

        texte_envoye = remplacer_les_mentions(texte, mentions)
        assert len(texte_envoye) <= LIMITE_INSTAGRAM
        assert texte_envoye.endswith(
            "@artiste_un @artiste_deux\n\nInfos et billets : lien dans la bio."
        )
        assert "musique…" in texte_envoye
        # La coupe laisse peu de place perdue : moins de 10 caractères.
        # / The cut wastes little room: under 10 characters.
        assert len(texte_envoye) > LIMITE_INSTAGRAM - 10

    def test_une_description_finissant_par_une_adresse_est_coupee_pour_tenir_sur_mastodon(self):
        """
        Description Mastodon qui finit par une longue adresse web : l'adresse ne
        compte que pour 23, mais la coupe recule jusqu'avant elle. Le texte coupé
        doit quand même tenir dans la limite.
        / A description ending with a long address: the cut text still fits.
        """
        evenement = self.creer_un_evenement("TEST_textes description avec adresse")
        adresse_longue = "https://lieu.example/event/" + "a" * 200
        evenement.long_description = (
            "<p>" + "musique " * 50 + "Billets : " + adresse_longue + "</p>"
        )
        modele = "{nom}\n\n{description_longue}\n\nInfos et billets : lien dans la bio."

        texte = texte_depuis_un_modele(
            modele, evenement, 300, "", Publication.RESEAU_MASTODON
        )

        assert longueur_pour_le_reseau(texte, Publication.RESEAU_MASTODON) <= 300
        assert texte.endswith("Infos et billets : lien dans la bio.")

    def test_la_coupe_ne_coupe_jamais_un_mot(self):
        """
        La coupe recule au dernier mot entier et retire la ponctuation de fin.
        / The cut steps back to the last whole word and drops trailing punctuation.
        """
        assert couper_au_dernier_mot_entier("Un concert, magnifique", 14) == (
            "Un concert…"
        )
        assert couper_au_dernier_mot_entier("Anticonstitutionnellement", 5) == ""
        assert couper_au_dernier_mot_entier("Court", 50) == "Court…"

    def test_les_textes_mastodon_tiennent_dans_la_limite_de_l_instance(self):
        """
        Les textes Mastodon tiennent dans la limite de l'instance (500), mentions
        connues comprises, avec les modèles par défaut et une longue description.
        / Mastodon texts fit the instance limit with the default templates.
        """
        evenement = self.creer_un_evenement("TEST_textes limite mastodon")
        evenement.long_description = "<p>" + "concert " * 200 + "</p>"
        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()

        textes = textes_depuis_les_modeles(
            evenement,
            configuration_reseaux,
            mentions_mastodon="@artiste@pouet.example",
        )

        texte_mastodon_envoye = remplacer_les_mentions(
            textes["texte_mastodon"], "@artiste@pouet.example"
        )
        assert (
            longueur_pour_le_reseau(texte_mastodon_envoye, Publication.RESEAU_MASTODON)
            <= 500
        )
        assert texte_mastodon_envoye.endswith(evenement.full_url)
        assert "concert…" in texte_mastodon_envoye

    def test_les_mentions_comptent_dans_la_limite_de_caracteres(self):
        """
        Un texte Mastodon de 490 caractères avec {mentions}, et une mention de
        25 caractères : 505 caractères une fois remplacé. Limite 500 : une erreur.
        / A 490-char Mastodon text plus a 25-char mention exceeds 500: one error.
        """
        # « @ » + 24 caractères = une mention de 25 caractères.
        # / "@" + 24 characters = a 25-character mention.
        texte_mastodon = "{mentions}" + "a" * 480
        assert len(texte_mastodon) == 490
        textes = {
            "texte_instagram": "",
            "texte_mastodon": texte_mastodon,
            "texte_relance_mastodon": "",
        }

        self.connecter_mastodon()
        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()

        erreurs = erreurs_de_longueur(
            textes, "", "artiste_un@pouet.example", configuration_reseaux
        )

        assert len(erreurs) == 1

    def test_mastodon_compte_une_adresse_web_pour_23_caracteres(self):
        """
        Mastodon compte toute adresse web pour 23 caractères. Instagram compte
        chaque caractère.
        / Mastodon counts a web address as 23 characters; Instagram counts them all.
        """
        adresse_longue = "https://lieu.example/event/" + "a" * 200
        texte = "Concert\n" + adresse_longue

        assert longueur_pour_le_reseau(texte, Publication.RESEAU_MASTODON) == 8 + 23
        assert longueur_pour_le_reseau(texte, Publication.RESEAU_INSTAGRAM) == len(
            texte
        )

    def test_une_longue_adresse_ne_fait_pas_refuser_un_texte_mastodon(self):
        """
        Un texte Mastodon de 300 caractères suivi d'une adresse de 227 caractères :
        527 caractères en tout, mais 324 pour Mastodon. Limite 500 : accepté.
        / 527 raw characters but 324 for Mastodon: accepted under 500.
        """
        adresse_longue = "https://lieu.example/event/" + "a" * 200
        textes = {
            "texte_instagram": "",
            "texte_mastodon": "a" * 300 + "\n" + adresse_longue,
            "texte_relance_mastodon": "",
        }
        assert len(textes["texte_mastodon"]) > 500

        self.connecter_mastodon()
        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()

        erreurs = erreurs_de_longueur(textes, "", "", configuration_reseaux)

        assert erreurs == {}

    # --- L'onglet de la fiche événement ---

    def test_le_formulaire_de_l_onglet_refuse_une_mention_qui_fait_depasser(self):
        """
        Le formulaire de l'onglet refuse un texte Mastodon qui dépasse la limite
        une fois la mention tapée remplacée.
        / The tab form refuses a Mastodon text that exceeds the limit with the mention.
        """
        self.connecter_mastodon()
        evenement = self.creer_un_evenement("TEST_textes formulaire de l'onglet")
        evenement.statut_communication = Event.COMMUNICATION_A_PROGRAMMER
        evenement.save()
        preparation = PreparationCommunication.objects.create(event=evenement)
        donnees_postees = {
            "texte_instagram": "",
            "texte_mastodon": "{mentions}" + "a" * 480,
            "texte_relance_mastodon": "",
            "mentions_instagram": "",
            "mentions_mastodon": "artiste_un@pouet.example",
        }

        formulaire_de_l_onglet = PreparationCommunicationInline.form(
            data=donnees_postees, instance=preparation
        )

        assert formulaire_de_l_onglet.is_valid() is False

    def test_l_erreur_de_longueur_s_affiche_sous_son_champ(self):
        """
        L'erreur de longueur est attachée au champ du texte, pas au formulaire
        entier : le gabarit d'onglet d'Unfold n'affiche pas les erreurs générales.
        / The length error is attached to the text field, never as a general error.
        """
        self.connecter_mastodon()
        evenement = self.creer_un_evenement("TEST_textes erreur sous son champ")
        evenement.statut_communication = Event.COMMUNICATION_A_PROGRAMMER
        evenement.save()
        preparation = PreparationCommunication.objects.create(event=evenement)
        donnees_postees = {
            "texte_instagram": "",
            "texte_mastodon": "a" * 501,
            "texte_relance_mastodon": "",
            "mentions_instagram": "",
            "mentions_mastodon": "",
            "mode_image_post": preparation.mode_image_post,
            "mode_image_story": preparation.mode_image_story,
        }

        formulaire_de_l_onglet = PreparationCommunicationInline.form(
            data=donnees_postees, instance=preparation
        )

        assert formulaire_de_l_onglet.is_valid() is False
        assert "texte_mastodon" in formulaire_de_l_onglet.errors
        assert list(formulaire_de_l_onglet.non_field_errors()) == []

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
            "mode_image_post": preparation.mode_image_post,
            "mode_image_story": preparation.mode_image_story,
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

    def donnees_postees_de_la_fiche(self, evenement, statut_communication, publie=True):
        """
        Le formulaire complet de la fiche, comme le poste le navigateur. La fiche doit
        avoir été ouverte avant : c'est l'ouverture qui crée la préparation.
        `publie=False` laisse la case « Publié » décochée.
        / The page's whole form, as the browser posts it. Open the page first.
        """
        preparation = PreparationCommunication.objects.get(event=evenement)
        debut_local = timezone.localtime(evenement.datetime)
        donnees_postees = {
            "name": evenement.name,
            "datetime_0": debut_local.strftime("%Y-%m-%d"),
            "datetime_1": debut_local.strftime("%H:%M:%S"),
            "jauge_max": 50,
            "refund_deadline": 7,
            "short_description": evenement.short_description,
            "statut_communication": statut_communication,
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
            "preparation_communication-0-mode_image_post": preparation.mode_image_post,
            "preparation_communication-0-mode_image_story": preparation.mode_image_story,
        }
        if publie:
            donnees_postees["published"] = "on"
        return donnees_postees

    def connecter_mastodon(self):
        """Mastodon connecté pour le lieu de test. / Mastodon connected for the venue."""
        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
        configuration_reseaux.mastodon_url_instance = "https://pouet.example"
        configuration_reseaux.set_jeton_mastodon("jeton-mastodon-de-test")
        configuration_reseaux.save()

    def test_enregistrer_en_attente_depuis_la_fiche_programme_les_annonces(self):
        """
        Mastodon connecté, textes prêts : enregistrer la fiche en « À programmer »
        programme les annonces. Le statut passe à « Programmée ». Un message de succès
        nomme l'événement et mène à la liste des publications, cherchée sur son nom.
        Le formulaire complet est posté, comme le fait le navigateur.
        / Mastodon connected, texts ready: saving the page as "pending" schedules
        the announcements; the status becomes "scheduled"; a success message links to
        the publications list. The whole form is posted.
        """
        self.connecter_mastodon()
        evenement = self.creer_un_evenement("TEST_textes enregistrer en attente")
        client_de_l_admin = TenantClient(self.tenant)
        client_de_l_admin.force_login(self.administrateur)
        adresse_de_la_fiche = reverse(
            "staff_admin:BaseBillet_event_change", args=[evenement.pk]
        )

        # L'ouverture de la fiche crée la préparation et ses textes.
        # / Opening the page creates the preparation and its texts.
        client_de_l_admin.get(adresse_de_la_fiche)
        donnees_postees = self.donnees_postees_de_la_fiche(
            evenement, Event.COMMUNICATION_A_PROGRAMMER
        )

        reponse = client_de_l_admin.post(adresse_de_la_fiche, donnees_postees)

        # Une redirection : le formulaire est valide et enregistré.
        # / A redirect: the form is valid and saved.
        assert reponse.status_code == 302, reponse.content.decode()[:3000]
        evenement.refresh_from_db()
        assert evenement.statut_communication == Event.COMMUNICATION_PROGRAMMEE
        assert Publication.objects.filter(
            event=evenement, reseau=Publication.RESEAU_MASTODON
        ).exists()
        messages_affiches = list(get_messages(reponse.wsgi_request))
        messages_de_succes = [
            str(message) for message in messages_affiches if message.level_tag == "success"
        ]
        message_de_programmation = [
            message for message in messages_de_succes if "Programmation de" in message
        ]
        assert len(message_de_programmation) == 1
        adresse_de_la_liste = reverse("staff_admin:reseaux_sociaux_publication_changelist")
        assert f'href="{adresse_de_la_liste}?q=TEST_textes+enregistrer+en+attente"' in (
            message_de_programmation[0]
        )

    def test_un_refus_de_programmation_nomme_l_evenement_avec_un_lien(self):
        """
        Événement enregistré non publié en « À programmer » : un seul message d'erreur,
        qui nomme l'événement en lien vers son onglet « Réseaux sociaux » et liste ce
        qui manque. Rien n'est programmé.
        / Saved unpublished as "to schedule": one error message, naming the event with a
        link to its tab and listing what is missing.
        """
        self.connecter_mastodon()
        evenement = self.creer_un_evenement("TEST_textes refus de programmation")
        client_de_l_admin = TenantClient(self.tenant)
        client_de_l_admin.force_login(self.administrateur)
        adresse_de_la_fiche = reverse(
            "staff_admin:BaseBillet_event_change", args=[evenement.pk]
        )
        client_de_l_admin.get(adresse_de_la_fiche)
        donnees_postees = self.donnees_postees_de_la_fiche(
            evenement, Event.COMMUNICATION_A_PROGRAMMER, publie=False
        )

        reponse = client_de_l_admin.post(adresse_de_la_fiche, donnees_postees)

        assert reponse.status_code == 302, reponse.content.decode()[:3000]
        assert not Publication.objects.filter(event=evenement).exists()
        messages_d_erreur = [
            str(message)
            for message in get_messages(reponse.wsgi_request)
            if message.level_tag == "error"
        ]
        assert len(messages_d_erreur) == 1
        assert "Annonces non programmées pour" in messages_d_erreur[0]
        assert f'href="{adresse_de_la_fiche}#preparation_communication"' in (
            messages_d_erreur[0]
        )
        assert "TEST_textes refus de programmation" in messages_d_erreur[0]
        assert "<li>" in messages_d_erreur[0]

    def poster_la_fiche_avec_un_texte_mastodon_trop_long(
        self, statut_en_base, statut_choisi
    ):
        """
        Ouvre la fiche d'un événement, puis la poste avec un texte Mastodon de 501
        caractères et le statut choisi. Renvoie l'événement et la réponse.
        / Opens the event page, then posts it with a 501-char Mastodon text.
        """
        evenement = self.creer_un_evenement(
            f"TEST_textes trop long {statut_en_base} vers {statut_choisi}"
        )
        client_de_l_admin = TenantClient(self.tenant)
        client_de_l_admin.force_login(self.administrateur)
        adresse_de_la_fiche = reverse(
            "staff_admin:BaseBillet_event_change", args=[evenement.pk]
        )
        client_de_l_admin.get(adresse_de_la_fiche)
        Event.objects.filter(pk=evenement.pk).update(statut_communication=statut_en_base)
        donnees_postees = self.donnees_postees_de_la_fiche(evenement, statut_choisi)
        donnees_postees["preparation_communication-0-texte_mastodon"] = "a" * 501

        reponse = client_de_l_admin.post(adresse_de_la_fiche, donnees_postees)
        return evenement, reponse

    def test_un_texte_trop_long_s_enregistre_quand_rien_ne_part(self):
        """
        « Pas besoin », « Com' à faire » et « Publiée » : la fiche s'enregistre avec
        un texte trop long. L'ancien statut est « En erreur », un statut vérifié :
        c'est donc bien le statut choisi à l'écran qui compte.
        / Nothing will be sent: the page saves. The stored status is a checked one, so
        this proves the status chosen on screen is used.
        """
        self.connecter_mastodon()
        for statut_choisi in (
            Event.COMMUNICATION_PAS_BESOIN,
            Event.COMMUNICATION_A_FAIRE,
            Event.COMMUNICATION_FAITE,
        ):
            with self.subTest(statut_choisi=statut_choisi):
                evenement, reponse = (
                    self.poster_la_fiche_avec_un_texte_mastodon_trop_long(
                        Event.COMMUNICATION_EN_ERREUR, statut_choisi
                    )
                )

                assert reponse.status_code == 302
                preparation = PreparationCommunication.objects.get(event=evenement)
                assert len(preparation.texte_mastodon) == 501

    def test_un_texte_trop_long_est_refuse_quand_des_annonces_peuvent_partir(self):
        """
        « À programmer », « Programmée » et « En erreur » : la fiche est refusée, même
        si l'ancien statut est « Pas besoin ». Le message est sous le champ.
        / Announcements may be sent: the page is refused, with the error shown.
        """
        self.connecter_mastodon()
        for statut_choisi in (
            Event.COMMUNICATION_A_PROGRAMMER,
            Event.COMMUNICATION_PROGRAMMEE,
            Event.COMMUNICATION_EN_ERREUR,
        ):
            with self.subTest(statut_choisi=statut_choisi):
                evenement, reponse = (
                    self.poster_la_fiche_avec_un_texte_mastodon_trop_long(
                        Event.COMMUNICATION_PAS_BESOIN, statut_choisi
                    )
                )

                assert reponse.status_code == 200
                assert "fait 501 caractères" in reponse.content.decode()
                evenement.refresh_from_db()
                assert evenement.statut_communication == Event.COMMUNICATION_PAS_BESOIN

    def test_le_texte_d_un_reseau_non_connecte_n_est_pas_verifie(self):
        """
        Seul Mastodon est connecté : un texte Instagram trop long ne donne pas d'erreur,
        un texte Mastodon trop long en donne une.
        / Only Mastodon is connected: a too long Instagram text is ignored.
        """
        self.connecter_mastodon()
        textes = {
            "texte_instagram": "a" * (LIMITE_INSTAGRAM + 1),
            "texte_mastodon": "a" * 501,
            "texte_relance_mastodon": "",
        }

        erreurs = erreurs_de_longueur(
            textes, "", "", ConfigurationReseauxSociaux.get_solo()
        )

        assert list(erreurs) == ["texte_mastodon"]
