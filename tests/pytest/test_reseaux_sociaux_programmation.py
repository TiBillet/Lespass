"""
tests/pytest/test_reseaux_sociaux_programmation.py
Le calcul des dates des annonces et la programmation des publications d'un événement.
/ Computing the announcement dates and scheduling an event's publications.

LOCALISATION : tests/pytest/test_reseaux_sociaux_programmation.py

Code testé : reseaux_sociaux/programmation.py
- calculer_les_annonces() : la table des annonces, les dates passées, l'heure locale ;
- verifier_avant_de_programmer() : les messages d'erreur avant de programmer ;
- synchroniser_les_publications() : la machine d'états du statut de communication.

Spécification : TECH_DOC/SESSIONS/RESEAUX_SOCIAUX/SPEC.md (§7.6 et §7.8)

Le lieu de test est à l'heure de Paris. Le moment présent (`maintenant`) est fixé
dans chaque test de calcul, pour que les dates attendues ne bougent jamais.
/ The test venue is on Paris time. `maintenant` is fixed in every computing test.

Lancer / Run :
docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest tests/pytest/test_reseaux_sociaux_programmation.py -q"
"""

import sys

# Le code Django vit dans /DjangoFiles à l'intérieur du conteneur.
# / Django code lives in /DjangoFiles inside the container.
sys.path.insert(0, "/DjangoFiles")

import django  # noqa: E402

django.setup()

from datetime import datetime, time, timedelta  # noqa: E402
from unittest.mock import patch  # noqa: E402
from zoneinfo import ZoneInfo  # noqa: E402

from django.db import connection  # noqa: E402
from django.utils import timezone  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402

from BaseBillet.models import Configuration, Event  # noqa: E402
from reseaux_sociaux.models import (  # noqa: E402
    ConfigurationReseauxSociaux,
    PreparationCommunication,
    Publication,
)
from reseaux_sociaux.programmation import (  # noqa: E402
    calculer_les_annonces,
    synchroniser_les_publications,
)

FUSEAU_DE_PARIS = ZoneInfo("Europe/Paris")
FUSEAU_UTC = ZoneInfo("UTC")


def heure_de_paris(annee, mois, jour, heure, minute=0):
    """Un moment en heure de Paris. / A moment in Paris time."""
    return datetime(annee, mois, jour, heure, minute, tzinfo=FUSEAU_DE_PARIS)


class ProgrammationTestCase(FastTenantTestCase):
    """
    Le lieu de test, à l'heure de Paris, avec Instagram et Mastodon connectés.
    / The test venue, on Paris time, with Instagram and Mastodon connected.
    """

    @classmethod
    def get_test_schema_name(cls):
        return "test_reseaux_sociaux_programmation"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-reseaux-sociaux-programmation.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test reseaux sociaux programmation"

    def setUp(self):
        """
        Le rollback du test précédent a rendu le `search_path` au public. Le cache
        de django-solo survit au rollback : on réécrit ici toutes les valeurs lues
        par la programmation, puis on sauvegarde.
        / Previous rollback reset search_path; the solo cache survives it, so every
        value read by the scheduling is written here, then saved.
        """
        connection.set_tenant(self.tenant)

        configuration_du_lieu = Configuration.get_solo()
        configuration_du_lieu.fuseau_horaire = "Europe/Paris"
        configuration_du_lieu.save()

        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
        configuration_reseaux.mastodon_url_instance = "https://pouet.example"
        configuration_reseaux.set_jeton_mastodon("jeton-mastodon-de-test")
        configuration_reseaux.instagram_identifiant_utilisateur = "17841400000000000"
        configuration_reseaux.set_jeton_instagram("jeton-instagram-de-test")
        configuration_reseaux.jours_avant_le_post = 7
        configuration_reseaux.heure_du_post = time(12, 0)
        configuration_reseaux.heure_story_veille = time(16, 0)
        configuration_reseaux.heure_story_jour_j = time(10, 0)
        configuration_reseaux.heure_relance_mastodon = time(10, 0)
        # Les modèles de texte reprennent leur valeur par défaut : certains tests les
        # changent, et le cache de django-solo garderait leur version.
        # / The text templates go back to their default: some tests change them.
        for nom_du_modele in (
            "modele_texte_instagram",
            "modele_texte_mastodon",
            "modele_texte_relance_mastodon",
        ):
            valeur_par_defaut = ConfigurationReseauxSociaux._meta.get_field(
                nom_du_modele
            ).default
            setattr(configuration_reseaux, nom_du_modele, valeur_par_defaut)
        configuration_reseaux.save()
        self.configuration_reseaux = configuration_reseaux

        # Le lieu de test n'a pas d'image : sans ce remplacement, get_img() renvoie
        # None et Instagram refuse de programmer. Les tests qui vérifient ce refus
        # remplacent à leur tour la valeur par None.
        # / The test venue has no image: get_img() is replaced by a fake image.
        remplacement_de_l_image = patch.object(
            Event, "get_img", return_value="fausse-image.jpg"
        )
        remplacement_de_l_image.start()
        self.addCleanup(remplacement_de_l_image.stop)

    def creer_un_evenement(self, date_de_l_evenement, statut_communication=None):
        """
        Crée un événement publié, au statut de communication demandé.
        Il a une description courte : les modèles de texte par défaut l'utilisent, et
        la programmation refuse un modèle qui l'utilise quand elle est vide.
        / Creates a published event, with the requested communication status and a
        short description (the default templates use it).
        """
        if statut_communication is None:
            statut_communication = Event.COMMUNICATION_PAS_BESOIN
        evenement_cree = Event.objects.create(
            name=f"TEST_programmation {date_de_l_evenement.isoformat()}",
            datetime=date_de_l_evenement,
            statut_communication=statut_communication,
            short_description="Un concert de test.",
        )
        # On relit l'événement en base : sa date revient en UTC, comme dans l'admin.
        # L'objet créé garderait la date en heure de Paris, et cacherait une
        # programmation qui lirait le jour en UTC.
        # / Reload from the database: the date comes back in UTC, as in the admin.
        return Event.objects.get(pk=evenement_cree.pk)

    def creer_une_preparation_complete(self, evenement):
        """
        Les trois textes remplis : rien ne manque pour programmer.
        / All three texts filled: nothing is missing to schedule.
        """
        return PreparationCommunication.objects.create(
            event=evenement,
            texte_instagram="Concert samedi ! {mentions}",
            texte_mastodon="Concert samedi au lieu de test.",
            texte_relance_mastodon="C'est ce soir !",
        )

    def lire_le_statut_en_base(self, evenement):
        """Le statut relu en base. / The status read back from the database."""
        return Event.objects.get(pk=evenement.pk).statut_communication


class TestLeCalculDesAnnonces(ProgrammationTestCase):
    """
    calculer_les_annonces() : quelles annonces, à quelle date.
    / calculer_les_annonces(): which announcements, at which date.
    """

    def test_les_cinq_annonces_sont_calculees_pour_un_evenement_lointain(self):
        """
        Les deux réseaux connectés, un événement lointain : les cinq annonces de la
        table, aux heures du rythme, en heure de Paris.
        / Both networks, a distant event: the five announcements, in Paris time.
        """
        evenement = self.creer_un_evenement(heure_de_paris(2026, 12, 20, 20))
        maintenant = heure_de_paris(2026, 11, 27, 10)

        annonces = calculer_les_annonces(
            evenement, self.configuration_reseaux, maintenant
        )

        assert len(annonces) == 5
        annonces_par_couple = {}
        for annonce in annonces:
            couple = (annonce["reseau"], annonce["format"], annonce["moment"])
            annonces_par_couple[couple] = annonce

        post_instagram = annonces_par_couple[("instagram", "post", "avant")]
        assert post_instagram["date_prevue"] == heure_de_paris(2026, 12, 13, 12)

        story_de_la_veille = annonces_par_couple[("instagram", "story", "veille")]
        assert story_de_la_veille["date_prevue"] == heure_de_paris(2026, 12, 19, 16)

        story_du_jour_j = annonces_par_couple[("instagram", "story", "jour_j")]
        assert story_du_jour_j["date_prevue"] == heure_de_paris(2026, 12, 20, 10)

        post_mastodon = annonces_par_couple[("mastodon", "post", "avant")]
        assert post_mastodon["date_prevue"] == heure_de_paris(2026, 12, 13, 12)

        relance_mastodon = annonces_par_couple[("mastodon", "post", "jour_j")]
        assert relance_mastodon["date_prevue"] == heure_de_paris(2026, 12, 20, 10)

    def test_le_jour_j_est_la_date_locale_de_l_evenement(self):
        """
        Un événement le 20 décembre à 0 h 30, heure de Paris, est encore le 19 en
        UTC. « J » reste le 20 : le post Mastodon J-7 part le 13 à 12 h.
        / An event on 20 Dec at 00:30 Paris time is still the 19th in UTC.
        "J" stays the 20th: the D-7 Mastodon post goes on the 13th at noon.
        """
        evenement = self.creer_un_evenement(heure_de_paris(2026, 12, 20, 0, 30))
        maintenant = heure_de_paris(2026, 11, 27, 10)

        annonces = calculer_les_annonces(
            evenement, self.configuration_reseaux, maintenant
        )

        post_mastodon = None
        for annonce in annonces:
            if annonce["reseau"] == "mastodon" and annonce["moment"] == "avant":
                post_mastodon = annonce
        assert post_mastodon["date_prevue"] == heure_de_paris(2026, 12, 13, 12)

    def test_seuls_les_reseaux_connectes_sont_programmes(self):
        """
        Mastodon seul : le post et la relance Mastodon, rien pour Instagram.
        / Mastodon only: the Mastodon post and reminder, nothing for Instagram.
        """
        self.configuration_reseaux.instagram_identifiant_utilisateur = None
        self.configuration_reseaux.instagram_jeton = None
        evenement = self.creer_un_evenement(heure_de_paris(2026, 12, 20, 20))
        maintenant = heure_de_paris(2026, 11, 27, 10)

        annonces = calculer_les_annonces(
            evenement, self.configuration_reseaux, maintenant
        )

        assert len(annonces) == 2
        for annonce in annonces:
            assert annonce["reseau"] == "mastodon"

    def test_un_post_en_retard_part_tout_de_suite(self):
        """
        Événement dans 3 jours : le post J-7 est en retard, il part maintenant.
        / Event in 3 days: the D-7 post is late, it goes now.
        """
        maintenant = heure_de_paris(2026, 12, 10, 9)
        evenement = self.creer_un_evenement(heure_de_paris(2026, 12, 13, 20))

        annonces = calculer_les_annonces(
            evenement, self.configuration_reseaux, maintenant
        )

        annonces_avant = []
        for annonce in annonces:
            if annonce["moment"] == "avant":
                annonces_avant.append(annonce)
        assert len(annonces_avant) == 2
        for annonce_avant in annonces_avant:
            assert annonce_avant["date_prevue"] == maintenant

    def test_une_story_en_retard_n_est_pas_creee(self):
        """
        Jour J à 18 h, événement à 20 h : la story de la veille, la story du jour J
        (10 h) et la relance (10 h) sont passées. Elles ne sont pas créées.
        / D-day at 6 pm, event at 8 pm: past stories and reminder are not created.
        """
        maintenant = heure_de_paris(2026, 12, 20, 18)
        evenement = self.creer_un_evenement(heure_de_paris(2026, 12, 20, 20))

        annonces = calculer_les_annonces(
            evenement, self.configuration_reseaux, maintenant
        )

        for annonce in annonces:
            assert annonce["moment"] != "veille"
            assert annonce["moment"] != "jour_j"
        # Seuls les deux posts « avant » restent, et partent tout de suite.
        # / Only the two "before" posts remain, and go now.
        assert len(annonces) == 2

    def test_rien_n_est_cree_pour_un_evenement_deja_commence(self):
        """
        L'événement a commencé : aucune annonce.
        / The event has started: no announcement.
        """
        maintenant = heure_de_paris(2026, 12, 20, 21)
        evenement = self.creer_un_evenement(heure_de_paris(2026, 12, 20, 20))

        annonces = calculer_les_annonces(
            evenement, self.configuration_reseaux, maintenant
        )

        assert annonces == []

    def test_aucune_annonce_ne_part_apres_le_debut_de_l_evenement(self):
        """
        Événement à 9 h : la story du jour J et la relance (10 h) tomberaient après
        le début. Elles ne sont pas créées. Le post « avant » et la story de la
        veille restent.
        / Event at 9 am: the D-day story and reminder (10 am) are not created.
        """
        evenement = self.creer_un_evenement(heure_de_paris(2026, 12, 20, 9))
        maintenant = heure_de_paris(2026, 11, 27, 10)

        annonces = calculer_les_annonces(
            evenement, self.configuration_reseaux, maintenant
        )

        couples_calcules = []
        for annonce in annonces:
            couples_calcules.append((annonce["reseau"], annonce["moment"]))
        assert sorted(couples_calcules) == [
            ("instagram", "avant"),
            ("instagram", "veille"),
            ("mastodon", "avant"),
        ]

    def test_les_heures_sont_en_heure_locale_du_lieu_meme_au_changement_d_heure(self):
        """
        Le 25 octobre 2026, Paris passe à l'heure d'hiver (UTC+1). Le post J-7 d'un
        événement du 1er novembre part le 25 octobre à 12 h, heure de Paris :
        11 h UTC. `maintenant` est encore à l'heure d'été (UTC+2).
        / On 25 Oct 2026 Paris goes to winter time. The D-7 post is at noon Paris
        time, i.e. 11:00 UTC, while `maintenant` is still in summer time.
        """
        maintenant = heure_de_paris(2026, 10, 1, 10)
        evenement = self.creer_un_evenement(heure_de_paris(2026, 11, 1, 20))

        annonces = calculer_les_annonces(
            evenement, self.configuration_reseaux, maintenant
        )

        post_instagram = None
        for annonce in annonces:
            if annonce["reseau"] == "instagram" and annonce["moment"] == "avant":
                post_instagram = annonce
        date_en_utc = post_instagram["date_prevue"].astimezone(FUSEAU_UTC)
        assert date_en_utc == datetime(2026, 10, 25, 11, 0, tzinfo=FUSEAU_UTC)


class TestLaProgrammation(ProgrammationTestCase):
    """
    synchroniser_les_publications() : le statut de communication et les Publication.
    / synchroniser_les_publications(): the communication status and the Publications.
    """

    def date_lointaine(self):
        """
        Dans 30 jours à 20 h, heure de Paris : toutes les annonces sont encore à venir.
        L'heure est fixe : les annonces du jour J partent à 10 h, et un évènement qui
        commence avant 10 h n'en a pas.
        / In 30 days at 8 pm: day-of posts go out at 10 am, before the event starts.
        """
        jour = timezone.now().astimezone(FUSEAU_DE_PARIS) + timedelta(days=30)
        return heure_de_paris(jour.year, jour.month, jour.day, 20)

    def test_programmer_passe_le_statut_a_programmee(self):
        """
        Statut « à programmer », textes remplis : cinq annonces prévues, statut « programmée ».
        / Pending status, texts filled: five planned announcements, status scheduled.
        """
        evenement = self.creer_un_evenement(
            self.date_lointaine(), Event.COMMUNICATION_A_PROGRAMMER
        )
        self.creer_une_preparation_complete(evenement)

        erreurs = synchroniser_les_publications(evenement, la_date_a_change=False)

        assert erreurs == []
        publications_prevues = Publication.objects.filter(
            event=evenement, etat=Publication.ETAT_PREVUE
        )
        assert publications_prevues.count() == 5
        assert self.lire_le_statut_en_base(evenement) == Event.COMMUNICATION_PROGRAMMEE
        assert evenement.statut_communication == Event.COMMUNICATION_PROGRAMMEE

    def test_programmer_sans_texte_renvoie_une_erreur_et_ne_cree_rien(self):
        """
        Texte Mastodon vide : une erreur, aucune Publication, statut toujours « à programmer ».
        / Empty Mastodon text: one error, no Publication, status still "to schedule".
        """
        evenement = self.creer_un_evenement(
            self.date_lointaine(), Event.COMMUNICATION_A_PROGRAMMER
        )
        preparation = self.creer_une_preparation_complete(evenement)
        preparation.texte_mastodon = ""
        preparation.save()

        erreurs = synchroniser_les_publications(evenement, la_date_a_change=False)

        assert len(erreurs) == 1
        assert Publication.objects.filter(event=evenement).count() == 0
        assert self.lire_le_statut_en_base(evenement) == Event.COMMUNICATION_A_PROGRAMMER

    def test_programmer_un_texte_trop_long_renvoie_une_erreur_et_ne_cree_rien(self):
        """
        Passé « à programmer » depuis la liste, avec un texte Mastodon trop long une
        fois les mentions ajoutées : une erreur, aucune Publication.
        / Set to "to schedule" from the list with a too long Mastodon text (mentions
        included): one error, no Publication.
        """
        self.configuration_reseaux.mastodon_limite_de_caracteres = 500
        self.configuration_reseaux.save()
        evenement = self.creer_un_evenement(
            self.date_lointaine(), Event.COMMUNICATION_A_PROGRAMMER
        )
        preparation = self.creer_une_preparation_complete(evenement)
        preparation.texte_mastodon = "{mentions}" + "a" * 480
        preparation.mentions_mastodon = "artiste_un@pouet.example"
        preparation.save()

        erreurs = synchroniser_les_publications(evenement, la_date_a_change=False)

        assert len(erreurs) == 1
        assert "Le texte Mastodon fait 505 caractères" in erreurs[0]
        assert Publication.objects.filter(event=evenement).count() == 0
        assert self.lire_le_statut_en_base(evenement) == Event.COMMUNICATION_A_PROGRAMMER

    def test_programmer_sans_preparation_renvoie_une_erreur(self):
        """
        Passé « à programmer » depuis la liste, sans jamais ouvrir la fiche : une
        erreur, aucune Publication, et aucune préparation créée à la place de l'admin.
        / Set to "to schedule" from the list, never opened: one error, nothing created.
        """
        evenement = self.creer_un_evenement(
            self.date_lointaine(), Event.COMMUNICATION_A_PROGRAMMER
        )

        erreurs = synchroniser_les_publications(evenement, la_date_a_change=False)

        assert len(erreurs) == 1
        assert "n'ont jamais été préparés : ouvrez la fiche de l'événement" in erreurs[0]
        assert Publication.objects.filter(event=evenement).count() == 0
        assert PreparationCommunication.objects.filter(event=evenement).count() == 0
        assert self.lire_le_statut_en_base(evenement) == Event.COMMUNICATION_A_PROGRAMMER

    def test_une_description_courte_vide_utilisee_par_un_modele_bloque_la_programmation(
        self,
    ):
        """
        Le modèle de texte Mastodon utilise {description_courte}, et l'événement n'en a
        pas : une erreur qui nomme la description courte, aucune Publication.
        / A template uses {description_courte} and the event has none: one error.
        """
        self.configuration_reseaux.modele_texte_mastodon = "{nom}\n{description_courte}"
        self.configuration_reseaux.save()
        evenement = self.creer_un_evenement(
            self.date_lointaine(), Event.COMMUNICATION_A_PROGRAMMER
        )
        Event.objects.filter(pk=evenement.pk).update(short_description="")
        evenement.refresh_from_db()
        self.creer_une_preparation_complete(evenement)

        erreurs = synchroniser_les_publications(evenement, la_date_a_change=False)

        assert len(erreurs) == 1
        assert "La description courte de l'événement est vide" in erreurs[0]
        assert Publication.objects.filter(event=evenement).count() == 0

    def test_une_description_vide_que_personne_n_utilise_ne_bloque_rien(self):
        """
        Aucun modèle n'utilise les descriptions : un événement sans description se
        programme.
        / No template uses the descriptions: an event without any is scheduled.
        """
        self.configuration_reseaux.modele_texte_instagram = "{nom} {mentions}"
        self.configuration_reseaux.modele_texte_mastodon = "{nom}"
        self.configuration_reseaux.modele_texte_relance_mastodon = "{nom} ce soir"
        self.configuration_reseaux.save()
        evenement = self.creer_un_evenement(
            self.date_lointaine(), Event.COMMUNICATION_A_PROGRAMMER
        )
        Event.objects.filter(pk=evenement.pk).update(
            short_description="", long_description=""
        )
        evenement.refresh_from_db()
        self.creer_une_preparation_complete(evenement)

        erreurs = synchroniser_les_publications(evenement, la_date_a_change=False)

        assert erreurs == []
        assert self.lire_le_statut_en_base(evenement) == Event.COMMUNICATION_PROGRAMMEE

    def test_une_description_longue_vide_ne_bloque_pas_la_programmation(self):
        """
        Le modèle utilise {description_longue}, l'événement n'en a pas (une balise
        vide) : la programmation passe, la ligne disparaît simplement du texte.
        / An empty long description does not block: its line just disappears.
        """
        self.configuration_reseaux.modele_texte_relance_mastodon = (
            "{nom}\n\n{description_longue}\n\nCe soir"
        )
        self.configuration_reseaux.save()
        evenement = self.creer_un_evenement(
            self.date_lointaine(), Event.COMMUNICATION_A_PROGRAMMER
        )
        Event.objects.filter(pk=evenement.pk).update(long_description="<p> </p>")
        evenement.refresh_from_db()
        self.creer_une_preparation_complete(evenement)

        erreurs = synchroniser_les_publications(evenement, la_date_a_change=False)

        assert erreurs == []
        assert self.lire_le_statut_en_base(evenement) == Event.COMMUNICATION_PROGRAMMEE

    def test_programmer_un_evenement_non_publie_renvoie_une_erreur(self):
        """
        Événement non publié : une erreur, aucune Publication.
        / Unpublished event: one error, no Publication.
        """
        evenement = self.creer_un_evenement(
            self.date_lointaine(), Event.COMMUNICATION_A_PROGRAMMER
        )
        self.creer_une_preparation_complete(evenement)
        Event.objects.filter(pk=evenement.pk).update(published=False)
        evenement.published = False

        erreurs = synchroniser_les_publications(evenement, la_date_a_change=False)

        assert len(erreurs) == 1
        assert Publication.objects.filter(event=evenement).count() == 0

    def test_programmer_sans_aucun_reseau_connecte_renvoie_une_erreur(self):
        """
        Aucun réseau connecté : une erreur, aucune Publication.
        / No network connected: one error, no Publication.
        """
        self.configuration_reseaux.mastodon_url_instance = None
        self.configuration_reseaux.mastodon_jeton = None
        self.configuration_reseaux.instagram_identifiant_utilisateur = None
        self.configuration_reseaux.instagram_jeton = None
        self.configuration_reseaux.save()
        evenement = self.creer_un_evenement(
            self.date_lointaine(), Event.COMMUNICATION_A_PROGRAMMER
        )
        self.creer_une_preparation_complete(evenement)

        erreurs = synchroniser_les_publications(evenement, la_date_a_change=False)

        assert len(erreurs) == 1
        assert Publication.objects.filter(event=evenement).count() == 0

    def test_programmer_instagram_sans_image_renvoie_une_erreur(self):
        """
        Instagram connecté, aucune image : une erreur, aucune Publication.
        / Instagram connected, no image: one error, no Publication.
        """
        evenement = self.creer_un_evenement(
            self.date_lointaine(), Event.COMMUNICATION_A_PROGRAMMER
        )
        self.creer_une_preparation_complete(evenement)

        with patch.object(Event, "get_img", return_value=None):
            erreurs = synchroniser_les_publications(evenement, la_date_a_change=False)

        assert len(erreurs) == 1
        assert Publication.objects.filter(event=evenement).count() == 0

    def test_programmer_instagram_avec_les_images_de_remplacement_sans_affiche(self):
        """
        Aucune image d'événement ni de lieu, mais une image du post et une image de
        la story : aucune erreur d'image, les annonces sont programmées.
        / No event or venue image, but a post image and a story image: no image
        error, the announcements are scheduled.
        """
        evenement = self.creer_un_evenement(
            self.date_lointaine(), Event.COMMUNICATION_A_PROGRAMMER
        )
        preparation = self.creer_une_preparation_complete(evenement)
        preparation.image_post = "reseaux_sociaux/remplacements/image-du-post.jpg"
        preparation.image_story = "reseaux_sociaux/remplacements/image-de-la-story.jpg"
        preparation.save()

        with patch.object(Event, "get_img", return_value=None):
            erreurs = synchroniser_les_publications(evenement, la_date_a_change=False)

        assert erreurs == []
        assert self.lire_le_statut_en_base(evenement) == Event.COMMUNICATION_PROGRAMMEE

    def test_programmer_instagram_sans_image_de_story_renvoie_une_erreur(self):
        """
        Aucune image d'événement ni de lieu, une image du post seulement : la story
        n'aurait aucune image. Une erreur, qui parle de la story.
        / No event or venue image, a post image only: one error about the story.
        """
        evenement = self.creer_un_evenement(
            self.date_lointaine(), Event.COMMUNICATION_A_PROGRAMMER
        )
        preparation = self.creer_une_preparation_complete(evenement)
        preparation.image_post = "reseaux_sociaux/remplacements/image-du-post.jpg"
        preparation.save()

        with patch.object(Event, "get_img", return_value=None):
            erreurs = synchroniser_les_publications(evenement, la_date_a_change=False)

        assert len(erreurs) == 1
        assert "story" in str(erreurs[0])
        assert Publication.objects.filter(event=evenement).count() == 0

    def test_la_reprogrammation_ne_recree_pas_une_annonce_en_cours(self):
        """
        Le post Mastodon « avant » est « En cours » (il a peut-être été publié) :
        la reprogrammation ne le supprime pas et ne le recrée pas.
        / The Mastodon "before" post is "in progress": rescheduling neither deletes
        nor recreates it.
        """
        evenement = self.creer_un_evenement(
            self.date_lointaine(), Event.COMMUNICATION_A_PROGRAMMER
        )
        self.creer_une_preparation_complete(evenement)
        annonce_en_cours = Publication.objects.create(
            event=evenement,
            reseau=Publication.RESEAU_MASTODON,
            format=Publication.FORMAT_POST,
            moment=Publication.MOMENT_AVANT,
            date_prevue=timezone.now() - timedelta(days=1),
            etat=Publication.ETAT_EN_COURS,
        )

        erreurs = synchroniser_les_publications(evenement, la_date_a_change=False)

        assert erreurs == []
        posts_mastodon_avant = Publication.objects.filter(
            event=evenement,
            reseau=Publication.RESEAU_MASTODON,
            moment=Publication.MOMENT_AVANT,
        )
        assert list(posts_mastodon_avant) == [annonce_en_cours]
        annonce_en_cours.refresh_from_db()
        assert annonce_en_cours.etat == Publication.ETAT_EN_COURS
        publications_prevues = Publication.objects.filter(
            event=evenement, etat=Publication.ETAT_PREVUE
        )
        assert publications_prevues.count() == 4

    def test_reprogrammer_ne_recree_pas_une_annonce_deja_publiee(self):
        """
        Le post Mastodon « avant » est déjà publié : la reprogrammation ne le recrée pas.
        / The Mastodon "before" post is already published: it is not created again.
        """
        evenement = self.creer_un_evenement(
            self.date_lointaine(), Event.COMMUNICATION_A_PROGRAMMER
        )
        self.creer_une_preparation_complete(evenement)
        Publication.objects.create(
            event=evenement,
            reseau=Publication.RESEAU_MASTODON,
            format=Publication.FORMAT_POST,
            moment=Publication.MOMENT_AVANT,
            date_prevue=timezone.now() - timedelta(days=1),
            etat=Publication.ETAT_PUBLIEE,
        )

        erreurs = synchroniser_les_publications(evenement, la_date_a_change=False)

        assert erreurs == []
        posts_mastodon_avant = Publication.objects.filter(
            event=evenement,
            reseau=Publication.RESEAU_MASTODON,
            moment=Publication.MOMENT_AVANT,
        )
        assert posts_mastodon_avant.count() == 1
        assert posts_mastodon_avant.first().etat == Publication.ETAT_PUBLIEE
        publications_prevues = Publication.objects.filter(
            event=evenement, etat=Publication.ETAT_PREVUE
        )
        assert publications_prevues.count() == 4

    def test_revenir_a_pas_besoin_supprime_les_annonces_prevues(self):
        """
        « Programmée » puis « Pas besoin » : les annonces prévues disparaissent,
        l'annonce déjà publiée reste.
        / Scheduled then "no need": planned announcements go, the published one stays.
        """
        evenement = self.creer_un_evenement(
            self.date_lointaine(), Event.COMMUNICATION_A_PROGRAMMER
        )
        self.creer_une_preparation_complete(evenement)
        synchroniser_les_publications(evenement, la_date_a_change=False)
        Publication.objects.filter(
            event=evenement,
            reseau=Publication.RESEAU_MASTODON,
            moment=Publication.MOMENT_AVANT,
        ).update(etat=Publication.ETAT_PUBLIEE)

        Event.objects.filter(pk=evenement.pk).update(
            statut_communication=Event.COMMUNICATION_PAS_BESOIN
        )
        evenement.statut_communication = Event.COMMUNICATION_PAS_BESOIN
        erreurs = synchroniser_les_publications(evenement, la_date_a_change=False)

        assert erreurs == []
        assert (
            Publication.objects.filter(
                event=evenement, etat=Publication.ETAT_PREVUE
            ).count()
            == 0
        )
        assert (
            Publication.objects.filter(
                event=evenement, etat=Publication.ETAT_PUBLIEE
            ).count()
            == 1
        )

    def test_depublier_un_evenement_programme_le_remet_en_com_a_faire(self):
        """
        Un événement « programmée » dépublié : plus d'annonce prévue, statut « com' à faire ».
        / A scheduled event unpublished: no planned announcement, status "to do".
        """
        evenement = self.creer_un_evenement(
            self.date_lointaine(), Event.COMMUNICATION_A_PROGRAMMER
        )
        self.creer_une_preparation_complete(evenement)
        synchroniser_les_publications(evenement, la_date_a_change=False)

        Event.objects.filter(pk=evenement.pk).update(published=False)
        evenement.published = False
        erreurs = synchroniser_les_publications(evenement, la_date_a_change=False)

        assert erreurs == []
        assert (
            Publication.objects.filter(
                event=evenement, etat=Publication.ETAT_PREVUE
            ).count()
            == 0
        )
        assert self.lire_le_statut_en_base(evenement) == Event.COMMUNICATION_A_FAIRE
        assert evenement.statut_communication == Event.COMMUNICATION_A_FAIRE

    def test_changer_la_date_d_un_evenement_programme_recalcule_les_annonces(self):
        """
        Un événement « programmée » repoussé de 10 jours : les annonces prévues
        suivent la nouvelle date.
        / A scheduled event postponed by 10 days: planned announcements follow.
        """
        evenement = self.creer_un_evenement(
            self.date_lointaine(), Event.COMMUNICATION_A_PROGRAMMER
        )
        self.creer_une_preparation_complete(evenement)
        synchroniser_les_publications(evenement, la_date_a_change=False)
        relance_avant_le_changement = Publication.objects.get(
            event=evenement,
            reseau=Publication.RESEAU_MASTODON,
            moment=Publication.MOMENT_JOUR_J,
        )

        nouvelle_date = evenement.datetime + timedelta(days=10)
        Event.objects.filter(pk=evenement.pk).update(datetime=nouvelle_date)
        evenement.datetime = nouvelle_date
        erreurs = synchroniser_les_publications(evenement, la_date_a_change=True)

        assert erreurs == []
        relance_apres_le_changement = Publication.objects.get(
            event=evenement,
            reseau=Publication.RESEAU_MASTODON,
            moment=Publication.MOMENT_JOUR_J,
        )
        # On compare les dates LOCALES : un changement d'heure entre les deux dates
        # décalerait l'écart en UTC d'une heure.
        # / Compare LOCAL dates: a DST change would shift the UTC gap by one hour.
        relance_avant_en_heure_de_paris = (
            relance_avant_le_changement.date_prevue.astimezone(FUSEAU_DE_PARIS)
        )
        relance_apres_en_heure_de_paris = (
            relance_apres_le_changement.date_prevue.astimezone(FUSEAU_DE_PARIS)
        )
        ecart_en_jours = (
            relance_apres_en_heure_de_paris.date()
            - relance_avant_en_heure_de_paris.date()
        )
        assert ecart_en_jours == timedelta(days=10)
        assert relance_apres_en_heure_de_paris.time() == time(10, 0)
        assert (
            Publication.objects.filter(
                event=evenement, etat=Publication.ETAT_PREVUE
            ).count()
            == 5
        )
        assert self.lire_le_statut_en_base(evenement) == Event.COMMUNICATION_PROGRAMMEE

    def test_programmer_sans_aucune_annonce_restante_passe_le_statut_a_faite(self):
        """
        Les cinq annonces sont déjà publiées : rien n'est créé, et le statut passe
        à « Faite » (une « Programmée » sans annonce prévue ne bougerait plus jamais).
        / All five announcements already published: nothing created, status done.
        """
        evenement = self.creer_un_evenement(
            self.date_lointaine(), Event.COMMUNICATION_A_PROGRAMMER
        )
        self.creer_une_preparation_complete(evenement)
        couples_deja_publies = [
            (
                Publication.RESEAU_INSTAGRAM,
                Publication.FORMAT_POST,
                Publication.MOMENT_AVANT,
            ),
            (
                Publication.RESEAU_INSTAGRAM,
                Publication.FORMAT_STORY,
                Publication.MOMENT_VEILLE,
            ),
            (
                Publication.RESEAU_INSTAGRAM,
                Publication.FORMAT_STORY,
                Publication.MOMENT_JOUR_J,
            ),
            (
                Publication.RESEAU_MASTODON,
                Publication.FORMAT_POST,
                Publication.MOMENT_AVANT,
            ),
            (
                Publication.RESEAU_MASTODON,
                Publication.FORMAT_POST,
                Publication.MOMENT_JOUR_J,
            ),
        ]
        for reseau, format_de_l_annonce, moment in couples_deja_publies:
            Publication.objects.create(
                event=evenement,
                reseau=reseau,
                format=format_de_l_annonce,
                moment=moment,
                date_prevue=timezone.now() - timedelta(days=1),
                etat=Publication.ETAT_PUBLIEE,
            )

        erreurs = synchroniser_les_publications(evenement, la_date_a_change=False)

        assert erreurs == []
        assert (
            Publication.objects.filter(
                event=evenement, etat=Publication.ETAT_PREVUE
            ).count()
            == 0
        )
        assert self.lire_le_statut_en_base(evenement) == Event.COMMUNICATION_FAITE
        assert evenement.statut_communication == Event.COMMUNICATION_FAITE

    def test_une_reprogrammation_refusee_supprime_les_annonces_de_l_ancienne_date(self):
        """
        Un événement « programmée » change de date, mais un texte est vide : la
        reprogrammation est refusée. Les annonces calculées pour l'ancienne date
        sont supprimées, et le statut passe à « en erreur ».
        / A scheduled event's date changes but a text is empty: old announcements
        are removed and the status becomes "in error".
        """
        evenement = self.creer_un_evenement(
            self.date_lointaine(), Event.COMMUNICATION_A_PROGRAMMER
        )
        preparation = self.creer_une_preparation_complete(evenement)
        synchroniser_les_publications(evenement, la_date_a_change=False)

        preparation.texte_mastodon = ""
        preparation.save()
        nouvelle_date = evenement.datetime + timedelta(days=10)
        Event.objects.filter(pk=evenement.pk).update(datetime=nouvelle_date)
        evenement.datetime = nouvelle_date
        erreurs = synchroniser_les_publications(evenement, la_date_a_change=True)

        assert len(erreurs) == 1
        assert (
            Publication.objects.filter(
                event=evenement, etat=Publication.ETAT_PREVUE
            ).count()
            == 0
        )
        assert self.lire_le_statut_en_base(evenement) == Event.COMMUNICATION_EN_ERREUR
        assert evenement.statut_communication == Event.COMMUNICATION_EN_ERREUR

    def test_archiver_un_evenement_programme_le_remet_en_com_a_faire(self):
        """
        Un événement « programmée » archivé : plus d'annonce prévue, statut « com' à faire ».
        / A scheduled event archived: no planned announcement, status "to do".
        """
        evenement = self.creer_un_evenement(
            self.date_lointaine(), Event.COMMUNICATION_A_PROGRAMMER
        )
        self.creer_une_preparation_complete(evenement)
        synchroniser_les_publications(evenement, la_date_a_change=False)

        Event.objects.filter(pk=evenement.pk).update(archived=True)
        evenement.archived = True
        erreurs = synchroniser_les_publications(evenement, la_date_a_change=False)

        assert erreurs == []
        assert (
            Publication.objects.filter(
                event=evenement, etat=Publication.ETAT_PREVUE
            ).count()
            == 0
        )
        assert self.lire_le_statut_en_base(evenement) == Event.COMMUNICATION_A_FAIRE
        assert evenement.statut_communication == Event.COMMUNICATION_A_FAIRE

    def test_com_a_faire_ne_programme_rien(self):
        """
        « Com' à faire » : on attend les images et les textes. Même avec des textes
        remplis, rien n'est programmé, aucune erreur n'est affichée, et le statut
        ne bouge pas.
        / "To do": waiting for assets. Nothing is scheduled, no error, status unchanged.
        """
        evenement = self.creer_un_evenement(
            self.date_lointaine(), Event.COMMUNICATION_A_FAIRE
        )
        self.creer_une_preparation_complete(evenement)

        erreurs = synchroniser_les_publications(evenement, la_date_a_change=False)

        assert erreurs == []
        assert Publication.objects.filter(event=evenement).count() == 0
        assert self.lire_le_statut_en_base(evenement) == Event.COMMUNICATION_A_FAIRE

    def test_en_erreur_ne_reprogramme_pas_et_garde_les_annonces_prevues(self):
        """
        « En erreur » : enregistrer l'événement ne reprogramme rien. Les annonces
        prévues restantes sont gardées : elles partiront à leur heure.
        / In error: saving does not reschedule; remaining planned announcements stay.
        """
        evenement = self.creer_un_evenement(
            self.date_lointaine(), Event.COMMUNICATION_A_PROGRAMMER
        )
        self.creer_une_preparation_complete(evenement)
        synchroniser_les_publications(evenement, la_date_a_change=False)
        nombre_d_annonces_prevues_avant = Publication.objects.filter(
            event=evenement, etat=Publication.ETAT_PREVUE
        ).count()

        Event.objects.filter(pk=evenement.pk).update(
            statut_communication=Event.COMMUNICATION_EN_ERREUR
        )
        evenement.statut_communication = Event.COMMUNICATION_EN_ERREUR
        erreurs = synchroniser_les_publications(evenement, la_date_a_change=False)

        assert erreurs == []
        assert nombre_d_annonces_prevues_avant > 0
        assert (
            Publication.objects.filter(
                event=evenement, etat=Publication.ETAT_PREVUE
            ).count()
            == nombre_d_annonces_prevues_avant
        )
        assert self.lire_le_statut_en_base(evenement) == Event.COMMUNICATION_EN_ERREUR

    def test_en_erreur_avec_une_nouvelle_date_supprime_les_annonces_prevues(self):
        """
        « En erreur » et la date change : les annonces prévues visaient l'ancienne
        date, elles sont supprimées. Le statut reste « en erreur ».
        / In error and the date changes: old-date announcements are removed.
        """
        evenement = self.creer_un_evenement(
            self.date_lointaine(), Event.COMMUNICATION_A_PROGRAMMER
        )
        self.creer_une_preparation_complete(evenement)
        synchroniser_les_publications(evenement, la_date_a_change=False)

        nouvelle_date = evenement.datetime + timedelta(days=10)
        Event.objects.filter(pk=evenement.pk).update(
            datetime=nouvelle_date,
            statut_communication=Event.COMMUNICATION_EN_ERREUR,
        )
        evenement.datetime = nouvelle_date
        evenement.statut_communication = Event.COMMUNICATION_EN_ERREUR
        erreurs = synchroniser_les_publications(evenement, la_date_a_change=True)

        assert erreurs == []
        assert (
            Publication.objects.filter(
                event=evenement, etat=Publication.ETAT_PREVUE
            ).count()
            == 0
        )
        assert self.lire_le_statut_en_base(evenement) == Event.COMMUNICATION_EN_ERREUR
