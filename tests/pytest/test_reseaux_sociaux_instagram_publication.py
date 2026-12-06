"""
tests/pytest/test_reseaux_sociaux_instagram_publication.py
La publication sur Instagram : JPEG recadrés, post, carrousel, story.
/ Publishing on Instagram: cropped JPEGs, post, carousel, story.

LOCALISATION : tests/pytest/test_reseaux_sociaux_instagram_publication.py

Code testé :
- reseaux_sociaux/images.py : fabriquer_un_jpeg() (JPEG, taille, fond blanc, recadrage ou fond flouté) ;
- reseaux_sociaux/instagram.py : publier_sur_instagram() (requêtes HTTP simulées) ;
- reseaux_sociaux/publication.py : publier_une_annonce(), branche Instagram.

Les requêtes HTTP sont simulées avec unittest.mock.patch sur
reseaux_sociaux.instagram.requests. `time.sleep` est simulé dans tous les tests qui
attendent un conteneur : aucun test n'attend 10 secondes.
/ HTTP is mocked; time.sleep is mocked in every test that polls a container.

Les images sont écrites dans un MEDIA_ROOT temporaire, supprimé après chaque test.
/ Images are written into a temporary MEDIA_ROOT, removed after each test.

Spécification : TECH_DOC/SESSIONS/RESEAUX_SOCIAUX/SPEC.md (§5 et §7.7)

Lancer / Run :
docker exec lespass_django bash -c "ulimit -v 8000000; timeout 600 poetry run pytest tests/pytest/test_reseaux_sociaux_instagram_publication.py -q"
"""

import sys

# Le code Django vit dans /DjangoFiles à l'intérieur du conteneur.
# / Django code lives in /DjangoFiles inside the container.
sys.path.insert(0, "/DjangoFiles")

import django  # noqa: E402

django.setup()

import os  # noqa: E402
import shutil  # noqa: E402
import tempfile  # noqa: E402
from datetime import timedelta  # noqa: E402
from types import SimpleNamespace  # noqa: E402
from unittest.mock import MagicMock, patch  # noqa: E402

import pytest  # noqa: E402
from django.db import connection  # noqa: E402
from django.test import override_settings  # noqa: E402
from django.utils import timezone  # noqa: E402
from django_tenants.test.cases import FastTenantTestCase  # noqa: E402
from PIL import Image  # noqa: E402

from BaseBillet.models import Carrousel, Configuration, Event  # noqa: E402
from reseaux_sociaux.images import (  # noqa: E402
    TAILLE_POST,
    TAILLE_STORY,
    MODE_FLOU,
    MODE_RECADRER,
    fabriquer_un_jpeg,
)
from reseaux_sociaux.instagram import ErreurInstagram, publier_sur_instagram  # noqa: E402
from reseaux_sociaux.models import (  # noqa: E402
    ConfigurationReseauxSociaux,
    PreparationCommunication,
    Publication,
)
from reseaux_sociaux.publication import publier_une_annonce  # noqa: E402

IDENTIFIANT_DU_COMPTE_DE_TEST = "17841400000000000"
JETON_DE_TEST = "jeton-instagram-de-test"
PERMALINK_DE_TEST = "https://www.instagram.com/p/ABCDEF/"
IDENTIFIANT_DU_MEDIA_PUBLIE = "18000000000000001"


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


def fabriquer_un_faux_instagram(
    statut_des_conteneurs="FINISHED", permalink=PERMALINK_DE_TEST
):
    """
    Deux fausses fonctions `requests.post` et `requests.get` qui imitent Instagram.
    / Two fake `requests.post` and `requests.get` functions imitating Instagram.

    - POST /{id}/media : renvoie un nouvel identifiant de conteneur à chaque appel ;
    - POST /{id}/media_publish : renvoie l'identifiant du média publié ;
    - GET ?fields=status_code : renvoie `statut_des_conteneurs` ;
    - GET ?fields=permalink : renvoie `permalink` (ou rien si `permalink` est None).

    :return: (faux_post, faux_get), deux MagicMock dont on lit les appels
    """
    compteur_de_conteneurs = {"nombre": 0}

    def repondre_au_post(adresse, data, timeout):
        if adresse.endswith("/media_publish"):
            return fausse_reponse(200, {"id": IDENTIFIANT_DU_MEDIA_PUBLIE})
        compteur_de_conteneurs["nombre"] += 1
        return fausse_reponse(
            200, {"id": f"conteneur-{compteur_de_conteneurs['nombre']}"}
        )

    def repondre_au_get(adresse, params, timeout):
        if params["fields"] == "status_code":
            return fausse_reponse(200, {"status_code": statut_des_conteneurs})
        if permalink is None:
            return fausse_reponse(200, {"id": IDENTIFIANT_DU_MEDIA_PUBLIE})
        return fausse_reponse(200, {"permalink": permalink})

    faux_post = MagicMock(side_effect=repondre_au_post)
    faux_get = MagicMock(side_effect=repondre_au_get)
    return faux_post, faux_get


def donnees_envoyees_vers_media(faux_post):
    """
    Les corps des POST envoyés à /{id}/media, dans l'ordre (pas media_publish).
    / The bodies of the POSTs sent to /{id}/media, in order.
    """
    liste_des_donnees = []
    for appel in faux_post.call_args_list:
        adresse = appel.args[0]
        if adresse.endswith("/media"):
            liste_des_donnees.append(appel.kwargs["data"])
    return liste_des_donnees


def un_appel_vise_media_publish(faux_post):
    """Vrai si un POST vise /media_publish. / True if a POST hits /media_publish."""
    for appel in faux_post.call_args_list:
        if appel.args[0].endswith("/media_publish"):
            return True
    return False


# --- Les JPEG recadrés / The cropped JPEGs ---


@pytest.fixture
def dossier_media_temporaire():
    """
    Un MEDIA_ROOT temporaire, supprimé après le test.
    / A temporary MEDIA_ROOT, removed after the test.
    """
    dossier = tempfile.mkdtemp()
    with override_settings(MEDIA_ROOT=dossier):
        yield dossier
    shutil.rmtree(dossier, ignore_errors=True)


def ecrire_une_image(dossier, nom_du_fichier, mode, taille, couleur):
    """
    Écrit une image source sur le disque et renvoie son chemin.
    / Writes a source image on disk and returns its path.
    """
    chemin = os.path.join(dossier, nom_du_fichier)
    Image.new(mode, taille, couleur).save(chemin)
    return chemin


def chemin_du_jpeg_fabrique(dossier, nom_du_fichier):
    """Où fabriquer_un_jpeg écrit le JPEG. / Where the JPEG is written."""
    return os.path.join(dossier, "reseaux_sociaux", "jpeg", f"{nom_du_fichier}.jpg")


def test_un_png_transparent_devient_un_jpeg(dossier_media_temporaire):
    """
    Un PNG transparent de 300×300 devient un JPEG de 1080×1350, en RGB, sur fond
    blanc (et non noir), et l'adresse renvoyée est absolue, en HTTPS.
    / A transparent 300×300 PNG becomes a 1080×1350 RGB JPEG on a white background.
    """
    chemin_source = ecrire_une_image(
        dossier_media_temporaire, "transparent.png", "RGBA", (300, 300), (255, 0, 0, 0)
    )

    faux_tenant = MagicMock()
    faux_tenant.get_primary_domain.return_value.domain = "lieu.example"
    with patch.object(connection, "tenant", faux_tenant):
        adresse = fabriquer_un_jpeg(chemin_source, TAILLE_POST, "essai-1")

    assert adresse == "https://lieu.example/media/reseaux_sociaux/jpeg/essai-1.jpg"
    image_fabriquee = Image.open(
        chemin_du_jpeg_fabrique(dossier_media_temporaire, "essai-1")
    )
    assert image_fabriquee.format == "JPEG"
    assert image_fabriquee.size == (1080, 1350)
    assert image_fabriquee.mode == "RGB"
    rouge, vert, bleu = image_fabriquee.getpixel((540, 675))
    assert rouge > 240 and vert > 240 and bleu > 240


def test_une_affiche_paysage_est_recadree_au_centre_en_story(dossier_media_temporaire):
    """
    Une image de 2000×1000 devient une story de 1080×1920, coupée au centre : la
    moitié gauche est bleue, la moitié droite rouge, le centre garde les deux.
    / A 2000×1000 image becomes a 1080×1920 story cropped at the center.
    """
    chemin_source = os.path.join(dossier_media_temporaire, "paysage.png")
    image_paysage = Image.new("RGB", (2000, 1000), (0, 0, 255))
    image_paysage.paste((255, 0, 0), (1000, 0, 2000, 1000))
    image_paysage.save(chemin_source)

    faux_tenant = MagicMock()
    faux_tenant.get_primary_domain.return_value.domain = "lieu.example"
    with patch.object(connection, "tenant", faux_tenant):
        fabriquer_un_jpeg(chemin_source, TAILLE_STORY, "essai-story")

    image_fabriquee = Image.open(
        chemin_du_jpeg_fabrique(dossier_media_temporaire, "essai-story")
    )
    assert image_fabriquee.size == (1080, 1920)
    # Le recadrage garde le milieu : bleu à gauche, rouge à droite.
    # / The crop keeps the middle: blue on the left, red on the right.
    rouge_a_gauche, _vert_a_gauche, bleu_a_gauche = image_fabriquee.getpixel((100, 960))
    rouge_a_droite, _vert_a_droite, bleu_a_droite = image_fabriquee.getpixel((980, 960))
    assert bleu_a_gauche > 200 and rouge_a_gauche < 50
    assert rouge_a_droite > 200 and bleu_a_droite < 50


def _fabriquer_depuis_une_affiche_paysage(dossier, nom_du_fichier, mode):
    """
    Fabrique un post 4:5 depuis une image paysage de 3000×1000 : un tiers rouge à
    gauche, un tiers vert au milieu, un tiers bleu à droite. Renvoie le JPEG ouvert.
    / Builds a 4:5 post from a red / green / blue landscape image.
    """
    chemin_source = os.path.join(dossier, f"{nom_du_fichier}-source.png")
    image_paysage = Image.new("RGB", (3000, 1000), (0, 255, 0))
    image_paysage.paste((255, 0, 0), (0, 0, 1000, 1000))
    image_paysage.paste((0, 0, 255), (2000, 0, 3000, 1000))
    image_paysage.save(chemin_source)

    faux_tenant = MagicMock()
    faux_tenant.get_primary_domain.return_value.domain = "lieu.example"
    with patch.object(connection, "tenant", faux_tenant):
        fabriquer_un_jpeg(chemin_source, TAILLE_POST, nom_du_fichier, mode=mode)
    return Image.open(chemin_du_jpeg_fabrique(dossier, nom_du_fichier))


def test_en_mode_recadrer_les_bords_d_une_image_paysage_sont_coupes(
    dossier_media_temporaire,
):
    """
    Mode « recadrer » : le post 4:5 ne garde que le milieu de l'image paysage. Le bord
    gauche du post est vert : le rouge a été coupé.
    / Crop mode: only the middle is kept; the red left third is cut.
    """
    image_fabriquee = _fabriquer_depuis_une_affiche_paysage(
        dossier_media_temporaire, "essai-recadrer", MODE_RECADRER
    )

    assert image_fabriquee.size == (1080, 1350)
    rouge, vert, bleu = image_fabriquee.getpixel((20, 675))
    assert vert > 200 and rouge < 50


def test_en_mode_flou_l_image_paysage_reste_entiere_sur_un_fond_floute(
    dossier_media_temporaire,
):
    """
    Mode « flou » : l'image paysage tient entière dans le post 4:5, centrée. Le bord
    gauche de sa bande est rouge, le bord droit bleu. Le haut du post est le fond
    flouté et assombri : ni blanc, ni noir.
    / Blur mode: the whole landscape image is kept, centred on a blurred background.
    """
    image_fabriquee = _fabriquer_depuis_une_affiche_paysage(
        dossier_media_temporaire, "essai-flou", MODE_FLOU
    )

    assert image_fabriquee.size == (1080, 1350)
    # L'image entière fait 1080×360, centrée : sa bande va de y=495 à y=855.
    # / The whole image is 1080×360, centred: its band spans y=495 to y=855.
    rouge_a_gauche, vert_a_gauche, _bleu_a_gauche = image_fabriquee.getpixel((20, 675))
    _rouge_a_droite, vert_a_droite, bleu_a_droite = image_fabriquee.getpixel((1060, 675))
    assert rouge_a_gauche > 200 and vert_a_gauche < 50
    assert bleu_a_droite > 200 and vert_a_droite < 50

    couleur_du_fond = image_fabriquee.getpixel((540, 100))
    assert max(couleur_du_fond) < 240, "Le fond ne doit pas être blanc."
    assert max(couleur_du_fond) > 40, "Le fond ne doit pas être noir."


def test_une_image_illisible_leve_une_erreur_instagram(dossier_media_temporaire):
    """
    Un fichier qui n'est pas une image (Pillow lève UnidentifiedImageError, une
    OSError) devient une ErreurInstagram « Image illisible ». L'annonce passe
    ainsi en échec, au lieu de rester bloquée.
    / A file that is not an image becomes an ErreurInstagram "Image illisible".
    """
    chemin_source = os.path.join(dossier_media_temporaire, "pas-une-image.png")
    with open(chemin_source, "wb") as fichier_casse:
        fichier_casse.write(b"ceci n'est pas une image")

    with pytest.raises(ErreurInstagram) as erreur_levee:
        fabriquer_un_jpeg(chemin_source, TAILLE_POST, "essai-illisible")

    assert "Image illisible" in str(erreur_levee.value)


# --- Le client Instagram / The Instagram client ---


def test_un_post_d_une_image_ne_cree_pas_de_carrousel():
    """
    Un post d'une seule image : un seul conteneur, avec l'image et la légende, et
    aucun appel avec `media_type=CAROUSEL`.
    / A one-image post: one container, no CAROUSEL.
    """
    faux_post, faux_get = fabriquer_un_faux_instagram()
    with (
        patch("reseaux_sociaux.instagram.requests.post", faux_post),
        patch("reseaux_sociaux.instagram.requests.get", faux_get),
        patch("reseaux_sociaux.instagram.time.sleep"),
    ):
        resultat = publier_sur_instagram(
            identifiant_utilisateur=IDENTIFIANT_DU_COMPTE_DE_TEST,
            jeton=JETON_DE_TEST,
            format="post",
            texte="Concert samedi !",
            urls_des_images=["https://lieu.example/media/reseaux_sociaux/jpeg/a-1.jpg"],
        )

    donnees_des_conteneurs = donnees_envoyees_vers_media(faux_post)
    assert len(donnees_des_conteneurs) == 1
    assert donnees_des_conteneurs[0]["image_url"] == (
        "https://lieu.example/media/reseaux_sociaux/jpeg/a-1.jpg"
    )
    assert donnees_des_conteneurs[0]["caption"] == "Concert samedi !"
    for donnees in donnees_des_conteneurs:
        assert donnees.get("media_type") != "CAROUSEL"
    assert resultat == {
        "identifiant": IDENTIFIANT_DU_MEDIA_PUBLIE,
        "url": PERMALINK_DE_TEST,
    }


def test_un_post_de_trois_images_cree_un_carrousel():
    """
    Un post de trois images : trois conteneurs enfants avec `is_carousel_item`,
    puis un conteneur CAROUSEL dont `children` liste les trois identifiants, avec
    la légende. C'est le conteneur CAROUSEL qui est publié.
    / A three-image post: three child containers, then one CAROUSEL listing them.
    """
    faux_post, faux_get = fabriquer_un_faux_instagram()
    with (
        patch("reseaux_sociaux.instagram.requests.post", faux_post),
        patch("reseaux_sociaux.instagram.requests.get", faux_get),
        patch("reseaux_sociaux.instagram.time.sleep"),
    ):
        publier_sur_instagram(
            identifiant_utilisateur=IDENTIFIANT_DU_COMPTE_DE_TEST,
            jeton=JETON_DE_TEST,
            format="post",
            texte="Trois images",
            urls_des_images=[
                "https://lieu.example/media/1.jpg",
                "https://lieu.example/media/2.jpg",
                "https://lieu.example/media/3.jpg",
            ],
        )

    donnees_des_conteneurs = donnees_envoyees_vers_media(faux_post)
    assert len(donnees_des_conteneurs) == 4
    for donnees_de_l_enfant in donnees_des_conteneurs[:3]:
        assert donnees_de_l_enfant["is_carousel_item"] == "true"
        assert "caption" not in donnees_de_l_enfant
    donnees_du_carrousel = donnees_des_conteneurs[3]
    assert donnees_du_carrousel["media_type"] == "CAROUSEL"
    assert donnees_du_carrousel["children"] == "conteneur-1,conteneur-2,conteneur-3"
    assert donnees_du_carrousel["caption"] == "Trois images"

    for appel in faux_post.call_args_list:
        if appel.args[0].endswith("/media_publish"):
            assert appel.kwargs["data"]["creation_id"] == "conteneur-4"


def test_une_story_n_envoie_pas_de_legende():
    """
    Une story : le conteneur a `media_type=STORIES` et pas de `caption`.
    / A story: the container has media_type=STORIES and no caption.
    """
    faux_post, faux_get = fabriquer_un_faux_instagram()
    with (
        patch("reseaux_sociaux.instagram.requests.post", faux_post),
        patch("reseaux_sociaux.instagram.requests.get", faux_get),
        patch("reseaux_sociaux.instagram.time.sleep"),
    ):
        publier_sur_instagram(
            identifiant_utilisateur=IDENTIFIANT_DU_COMPTE_DE_TEST,
            jeton=JETON_DE_TEST,
            format="story",
            texte="",
            urls_des_images=["https://lieu.example/media/story.jpg"],
        )

    donnees_des_conteneurs = donnees_envoyees_vers_media(faux_post)
    assert len(donnees_des_conteneurs) == 1
    assert donnees_des_conteneurs[0]["media_type"] == "STORIES"
    assert (
        donnees_des_conteneurs[0]["image_url"] == "https://lieu.example/media/story.jpg"
    )
    assert "caption" not in donnees_des_conteneurs[0]


def test_un_conteneur_en_erreur_leve_une_erreur_instagram():
    """
    Instagram répond `status_code=ERROR` : ErreurInstagram, et rien n'est publié.
    / Instagram answers ERROR: ErreurInstagram, nothing is published.
    """
    faux_post, faux_get = fabriquer_un_faux_instagram(statut_des_conteneurs="ERROR")
    with (
        patch("reseaux_sociaux.instagram.requests.post", faux_post),
        patch("reseaux_sociaux.instagram.requests.get", faux_get),
        patch("reseaux_sociaux.instagram.time.sleep"),
    ):
        with pytest.raises(ErreurInstagram) as erreur_levee:
            publier_sur_instagram(
                identifiant_utilisateur=IDENTIFIANT_DU_COMPTE_DE_TEST,
                jeton=JETON_DE_TEST,
                format="post",
                texte="Concert",
                urls_des_images=["https://lieu.example/media/a.jpg"],
            )

    assert not un_appel_vise_media_publish(faux_post)
    # ERROR est définitif : une seule lecture, pas d'autre essai.
    # / ERROR is final: one read, no other try.
    assert faux_get.call_count == 1
    assert JETON_DE_TEST not in str(erreur_levee.value)


def test_un_conteneur_jamais_pret_leve_une_erreur_instagram():
    """
    Le conteneur reste `IN_PROGRESS` aux 5 essais : ErreurInstagram, et rien n'est
    publié. On attend entre deux essais, pas après le dernier.
    / The container stays IN_PROGRESS for 5 tries: ErreurInstagram, nothing published.
    """
    faux_post, faux_get = fabriquer_un_faux_instagram(
        statut_des_conteneurs="IN_PROGRESS"
    )
    with (
        patch("reseaux_sociaux.instagram.requests.post", faux_post),
        patch("reseaux_sociaux.instagram.requests.get", faux_get),
        patch("reseaux_sociaux.instagram.time.sleep") as faux_sleep,
    ):
        with pytest.raises(ErreurInstagram):
            publier_sur_instagram(
                identifiant_utilisateur=IDENTIFIANT_DU_COMPTE_DE_TEST,
                jeton=JETON_DE_TEST,
                format="post",
                texte="Concert",
                urls_des_images=["https://lieu.example/media/a.jpg"],
            )

    assert not un_appel_vise_media_publish(faux_post)
    assert faux_get.call_count == 5
    assert faux_sleep.call_count == 4
    faux_sleep.assert_called_with(10)


# --- La branche Instagram de publier_une_annonce / The Instagram branch ---


class PublicationInstagramTestCase(FastTenantTestCase):
    """
    Le lieu de test, avec Instagram connecté, et un MEDIA_ROOT temporaire.
    / The test venue, with Instagram connected, and a temporary MEDIA_ROOT.
    """

    @classmethod
    def get_test_schema_name(cls):
        return "test_reseaux_sociaux_instagram_publication"

    @classmethod
    def get_test_tenant_domain(cls):
        return "test-reseaux-sociaux-instagram-publication.tibillet.localhost"

    @classmethod
    def setup_tenant(cls, tenant):
        """`Client.name` est unique et obligatoire. / Client.name is unique."""
        tenant.name = "Test reseaux sociaux instagram publication"

    def setUp(self):
        """
        Le rollback du test précédent a rendu le `search_path` au public. Le cache
        de django-solo survit au rollback : on réécrit ici les valeurs lues par la
        publication, puis on sauvegarde.
        / Previous rollback reset search_path; the solo cache survives it, so the
        values read by the publishing are written here, then saved.
        """
        connection.set_tenant(self.tenant)

        configuration_du_lieu = Configuration.get_solo()
        configuration_du_lieu.fuseau_horaire = "Europe/Paris"
        configuration_du_lieu.save()

        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
        configuration_reseaux.mastodon_url_instance = None
        configuration_reseaux.mastodon_jeton = None
        configuration_reseaux.instagram_identifiant_utilisateur = (
            IDENTIFIANT_DU_COMPTE_DE_TEST
        )
        configuration_reseaux.instagram_nom_du_compte = "lieu_de_test"
        configuration_reseaux.set_jeton_instagram(JETON_DE_TEST)
        configuration_reseaux.mode_des_images = ConfigurationReseauxSociaux.MODE_RECADRER
        configuration_reseaux.save()

        self.dossier_media = tempfile.mkdtemp()
        reglage_du_media = override_settings(MEDIA_ROOT=self.dossier_media)
        reglage_du_media.enable()
        self.addCleanup(reglage_du_media.disable)
        self.addCleanup(shutil.rmtree, self.dossier_media, True)

        # L'image principale est un vrai fichier du MEDIA_ROOT temporaire. get_img()
        # lit un cache qui survit au rollback : on le remplace.
        # / The main image is a real file; get_img() is replaced (its cache survives rollback).
        chemin_de_l_image_principale = os.path.join(self.dossier_media, "affiche.png")
        Image.new("RGB", (800, 600), (0, 128, 0)).save(chemin_de_l_image_principale)
        image_principale_simulee = SimpleNamespace(path=chemin_de_l_image_principale)
        remplacement_de_l_image = patch.object(
            Event, "get_img", return_value=image_principale_simulee
        )
        remplacement_de_l_image.start()
        self.addCleanup(remplacement_de_l_image.stop)

    def creer_une_publication_instagram(self, format_de_la_publication, moment):
        """
        Un événement publié et « Programmée », sa préparation, et une Publication
        Instagram « prévue » dont la date est passée.
        / A scheduled event, its preparation, and a due planned Instagram Publication.
        """
        evenement = Event.objects.create(
            name="TEST_instagram concert",
            datetime=timezone.now() + timedelta(days=10),
            published=True,
            statut_communication=Event.COMMUNICATION_PROGRAMMEE,
        )
        PreparationCommunication.objects.create(
            event=evenement,
            texte_instagram="Concert samedi ! {mentions}",
            texte_mastodon="Concert samedi",
            texte_relance_mastodon="C'est ce soir !",
        )
        return Publication.objects.create(
            event=evenement,
            reseau=Publication.RESEAU_INSTAGRAM,
            format=format_de_la_publication,
            moment=moment,
            date_prevue=timezone.now() - timedelta(minutes=1),
            etat=Publication.ETAT_PREVUE,
        )

    def lire_le_statut_en_base(self, evenement):
        """Le statut relu en base. / The status read back from the database."""
        return Event.objects.get(pk=evenement.pk).statut_communication


class TestPublierUneAnnonceInstagram(PublicationInstagramTestCase):
    """
    publier_une_annonce() sur Instagram : succès, story sans lien, compte déconnecté.
    / publier_une_annonce() on Instagram: success, story without link, disconnected.
    """

    def test_une_annonce_instagram_publiee_garde_son_permalink(self):
        """
        Instagram publie le post : la Publication passe à « publiée », avec le
        permalink et l'identifiant. L'image envoyée est le JPEG fabriqué, à une
        adresse HTTPS publique du lieu, nommé d'après l'uuid de la Publication.
        / Instagram publishes the post: published, with permalink and id; the image
        sent is the generated JPEG at a public HTTPS URL of the venue.
        """
        publication = self.creer_une_publication_instagram(
            Publication.FORMAT_POST, Publication.MOMENT_AVANT
        )

        with patch(
            "reseaux_sociaux.publication.publier_sur_instagram",
            return_value={
                "identifiant": IDENTIFIANT_DU_MEDIA_PUBLIE,
                "url": PERMALINK_DE_TEST,
            },
        ) as faux_publier_sur_instagram:
            publier_une_annonce(publication.uuid)

        publication.refresh_from_db()
        assert publication.etat == Publication.ETAT_PUBLIEE
        assert publication.url == PERMALINK_DE_TEST
        assert publication.identifiant_sur_le_reseau == IDENTIFIANT_DU_MEDIA_PUBLIE
        assert (
            self.lire_le_statut_en_base(publication.event) == Event.COMMUNICATION_FAITE
        )

        arguments_envoyes = faux_publier_sur_instagram.call_args.kwargs
        assert (
            arguments_envoyes["identifiant_utilisateur"]
            == IDENTIFIANT_DU_COMPTE_DE_TEST
        )
        assert arguments_envoyes["jeton"] == JETON_DE_TEST
        assert arguments_envoyes["format"] == Publication.FORMAT_POST
        assert arguments_envoyes["texte"].startswith("Concert samedi !")
        domaine_du_lieu = self.tenant.get_primary_domain().domain
        assert arguments_envoyes["urls_des_images"] == [
            f"https://{domaine_du_lieu}/media/reseaux_sociaux/jpeg/{publication.uuid}-1.jpg"
        ]
        assert os.path.exists(
            chemin_du_jpeg_fabrique(self.dossier_media, f"{publication.uuid}-1")
        )

    def test_l_image_de_remplacement_passe_avant_l_affiche_et_le_post_garde_10_images_au_plus(
        self,
    ):
        """
        Le post a une image de remplacement (rouge), une affiche (verte) et 12 images
        de carrousel (bleues, chacune d'une teinte différente : des images identiques
        seraient écartées comme doublons) : 10 adresses partent, et la première est le
        JPEG de l'image de remplacement, pas celui de l'affiche.
        / Replacement image (red), poster (green), 12 carousel images (blue): 10 URLs
        are sent, the first one built from the replacement image.
        """
        publication = self.creer_une_publication_instagram(
            Publication.FORMAT_POST, Publication.MOMENT_AVANT
        )

        # Les fichiers sont écrits dans le MEDIA_ROOT temporaire : les champs image
        # ne gardent que le chemin relatif.
        # / Files are written into the temporary MEDIA_ROOT; fields keep the relative path.
        dossier_des_images = os.path.join(self.dossier_media, "images")
        os.makedirs(dossier_des_images, exist_ok=True)
        Image.new("RGB", (800, 1000), (255, 0, 0)).save(
            os.path.join(dossier_des_images, "remplacement.png")
        )
        preparation = publication.event.preparation_communication
        preparation.image_post = "images/remplacement.png"
        preparation.save()

        for ordre_de_la_diapositive in range(1, 13):
            nom_de_la_diapositive = f"diapo-{ordre_de_la_diapositive}.png"
            Image.new("RGB", (800, 1000), (0, 0, 255 - ordre_de_la_diapositive)).save(
                os.path.join(dossier_des_images, nom_de_la_diapositive)
            )
            diapositive = Carrousel.objects.create(
                img=f"images/{nom_de_la_diapositive}",
                order=ordre_de_la_diapositive,
            )
            publication.event.carrousel.add(diapositive)

        with patch(
            "reseaux_sociaux.publication.publier_sur_instagram",
            return_value={
                "identifiant": IDENTIFIANT_DU_MEDIA_PUBLIE,
                "url": PERMALINK_DE_TEST,
            },
        ) as faux_publier_sur_instagram:
            publier_une_annonce(publication.uuid)

        urls_envoyees = faux_publier_sur_instagram.call_args.kwargs["urls_des_images"]
        assert len(urls_envoyees) == 10

        premier_jpeg = Image.open(
            chemin_du_jpeg_fabrique(self.dossier_media, f"{publication.uuid}-1")
        )
        rouge, vert, bleu = premier_jpeg.getpixel((540, 675))
        assert rouge > 200 and vert < 50 and bleu < 50

    def test_une_image_du_carrousel_identique_a_l_affiche_n_est_pas_envoyee_deux_fois(
        self,
    ):
        """
        La galerie contient une copie de l'affiche (même contenu, autre nom de fichier)
        et une autre image : seules l'affiche et l'autre image partent. La copie ne
        prend pas de place dans le carrousel.
        / The gallery holds a copy of the poster (same bytes, other name) and another
        image: only the poster and the other image are sent.
        """
        publication = self.creer_une_publication_instagram(
            Publication.FORMAT_POST, Publication.MOMENT_AVANT
        )
        dossier_des_images = os.path.join(self.dossier_media, "images")
        os.makedirs(dossier_des_images, exist_ok=True)
        # Une copie octet pour octet de l'affiche, sous un autre nom.
        # / A byte-for-byte copy of the poster, under another name.
        shutil.copyfile(
            os.path.join(self.dossier_media, "affiche.png"),
            os.path.join(dossier_des_images, "affiche_Ab12Cd.png"),
        )
        Image.new("RGB", (800, 1000), (0, 0, 255)).save(
            os.path.join(dossier_des_images, "autre.png")
        )
        for ordre_de_la_diapositive, nom_du_fichier in [
            (1, "affiche_Ab12Cd.png"),
            (2, "autre.png"),
        ]:
            diapositive = Carrousel.objects.create(
                img=f"images/{nom_du_fichier}", order=ordre_de_la_diapositive
            )
            publication.event.carrousel.add(diapositive)

        with (
            patch(
                "reseaux_sociaux.publication.fabriquer_un_jpeg", wraps=fabriquer_un_jpeg
            ) as faux_fabriquer_un_jpeg,
            patch(
                "reseaux_sociaux.publication.publier_sur_instagram",
                return_value={
                    "identifiant": IDENTIFIANT_DU_MEDIA_PUBLIE,
                    "url": PERMALINK_DE_TEST,
                },
            ) as faux_publier_sur_instagram,
        ):
            publier_une_annonce(publication.uuid)

        urls_envoyees = faux_publier_sur_instagram.call_args.kwargs["urls_des_images"]
        assert len(urls_envoyees) == 2
        noms_des_sources = []
        for appel in faux_fabriquer_un_jpeg.call_args_list:
            noms_des_sources.append(os.path.basename(appel.args[0]))
        assert noms_des_sources == ["affiche.png", "autre.png"]

    def test_chaque_image_part_avec_la_mise_en_forme_choisie_pour_l_evenement(self):
        """
        L'événement a choisi « fond flouté » pour le post et « recadrer » pour la
        story : chaque JPEG envoyé à Instagram est fabriqué avec son choix.
        / Each JPEG is built with the layout chosen for the event and the format.
        """
        publication_du_post = self.creer_une_publication_instagram(
            Publication.FORMAT_POST, Publication.MOMENT_AVANT
        )
        PreparationCommunication.objects.filter(event=publication_du_post.event).update(
            mode_image_post=MODE_FLOU, mode_image_story=MODE_RECADRER
        )
        publication_de_la_story = Publication.objects.create(
            event=publication_du_post.event,
            reseau=Publication.RESEAU_INSTAGRAM,
            format=Publication.FORMAT_STORY,
            moment=Publication.MOMENT_VEILLE,
            date_prevue=timezone.now() - timedelta(minutes=1),
        )

        modes_utilises = {}
        for publication in [publication_du_post, publication_de_la_story]:
            with (
                patch(
                    "reseaux_sociaux.publication.fabriquer_un_jpeg", wraps=fabriquer_un_jpeg
                ) as faux_fabriquer_un_jpeg,
                patch(
                    "reseaux_sociaux.publication.publier_sur_instagram",
                    return_value={
                        "identifiant": IDENTIFIANT_DU_MEDIA_PUBLIE,
                        "url": PERMALINK_DE_TEST,
                    },
                ),
            ):
                publier_une_annonce(publication.uuid)
            modes_utilises[publication.format] = faux_fabriquer_un_jpeg.call_args.kwargs["mode"]

        assert modes_utilises == {
            Publication.FORMAT_POST: MODE_FLOU,
            Publication.FORMAT_STORY: MODE_RECADRER,
        }

    def test_les_apercus_sont_les_deux_vrais_jpeg_et_le_save_garde_le_choisi(self):
        """
        L'onglet montre, pour le post, les deux vrais JPEG (recadré et flouté).
        À l'enregistrement de l'onglet, le JPEG de la mise en forme non choisie est
        supprimé ; le JPEG choisi et l'image d'origine restent.
        / The tab shows both real JPEGs; saving deletes the one not chosen.
        """
        from Administration.admin.reseaux_sociaux import (
            PreparationCommunicationInline,
            nom_de_l_apercu,
        )
        from Administration.admin.site import staff_admin_site

        publication = self.creer_une_publication_instagram(
            Publication.FORMAT_POST, Publication.MOMENT_AVANT
        )
        preparation = publication.event.preparation_communication
        onglet = PreparationCommunicationInline(PreparationCommunication, staff_admin_site)

        apercus_du_post = str(onglet.apercu_de_l_image_du_post(preparation))

        assert 'data-testid="reseaux-sociaux-apercu-post-recadrer"' in apercus_du_post
        assert 'data-testid="reseaux-sociaux-apercu-post-flou"' in apercus_du_post
        chemin_recadre = chemin_du_jpeg_fabrique(
            self.dossier_media, nom_de_l_apercu(preparation, "post", MODE_RECADRER)
        )
        chemin_floute = chemin_du_jpeg_fabrique(
            self.dossier_media, nom_de_l_apercu(preparation, "post", MODE_FLOU)
        )
        assert os.path.exists(chemin_recadre)
        assert os.path.exists(chemin_floute)

        donnees_postees = {
            "texte_instagram": preparation.texte_instagram,
            "texte_mastodon": preparation.texte_mastodon,
            "texte_relance_mastodon": preparation.texte_relance_mastodon,
            "mode_image_post": MODE_RECADRER,
            "mode_image_story": MODE_FLOU,
        }
        formulaire_de_l_onglet = PreparationCommunicationInline.form(
            data=donnees_postees, instance=preparation
        )
        assert formulaire_de_l_onglet.is_valid(), formulaire_de_l_onglet.errors
        formulaire_de_l_onglet.save()

        assert os.path.exists(chemin_recadre)
        assert not os.path.exists(chemin_floute)
        image_d_origine = Event.get_img(publication.event)
        assert os.path.exists(image_d_origine.path)

    def test_une_story_sans_permalink_prend_le_lien_des_stories_du_compte(self):
        """
        Instagram ne donne pas de permalink pour la story : le lien enregistré est
        celui des stories du compte.
        / No permalink for the story: the stored link is the account's stories page.
        """
        publication = self.creer_une_publication_instagram(
            Publication.FORMAT_STORY, Publication.MOMENT_VEILLE
        )

        with patch(
            "reseaux_sociaux.publication.publier_sur_instagram",
            return_value={"identifiant": IDENTIFIANT_DU_MEDIA_PUBLIE, "url": ""},
        ) as faux_publier_sur_instagram:
            publier_une_annonce(publication.uuid)

        publication.refresh_from_db()
        assert publication.etat == Publication.ETAT_PUBLIEE
        assert publication.url == "https://www.instagram.com/stories/lieu_de_test/"
        assert faux_publier_sur_instagram.call_args.kwargs["texte"] == ""

    def test_instagram_deconnecte_met_l_annonce_en_echec(self):
        """
        Le compte Instagram a été déconnecté après la programmation : rien ne part,
        la Publication passe à « échec » avec un message lisible, et l'événement
        revient à « Com' à faire ».
        / Instagram disconnected after scheduling: nothing goes, the Publication
        fails with a readable message, the event goes back to pending.
        """
        configuration_reseaux = ConfigurationReseauxSociaux.get_solo()
        configuration_reseaux.instagram_jeton = None
        configuration_reseaux.save()

        publication = self.creer_une_publication_instagram(
            Publication.FORMAT_POST, Publication.MOMENT_AVANT
        )

        with patch(
            "reseaux_sociaux.publication.publier_sur_instagram",
            return_value={
                "identifiant": IDENTIFIANT_DU_MEDIA_PUBLIE,
                "url": PERMALINK_DE_TEST,
            },
        ) as faux_publier_sur_instagram:
            publier_une_annonce(publication.uuid)

        faux_publier_sur_instagram.assert_not_called()
        publication.refresh_from_db()
        assert publication.etat == Publication.ETAT_ECHEC
        assert "Instagram n'est pas connecté" in publication.message_d_erreur
        assert (
            self.lire_le_statut_en_base(publication.event)
            == Event.COMMUNICATION_A_FAIRE
        )
