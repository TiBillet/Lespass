"""
Un événement sans image principale prend la première image de sa galerie.
/ An event without a main image uses the first image of its gallery.

LOCALISATION : tests/pytest/test_evenement_image_de_la_galerie.py

Code testé :
- BaseBillet/models.py : Event.image_de_l_evenement_ou_de_sa_galerie, Event.get_img,
  Event.get_social_card, Carrousel.img (variations social_card, crop…),
  signal vider_le_cache_quand_la_galerie_d_un_evenement_change
- seo/services.py : get_events_for_tenants (image de la carte du réseau)

Ces tests tournent sur la base de DEV : chaque test supprime ce qu'il crée.
/ These tests run on the DEV database: each test deletes what it creates.
"""

import datetime
import io
import os

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from django_tenants.utils import tenant_context
from PIL import Image


def _fichier_image(nom_du_fichier):
    """
    Fabrique une petite image PNG en mémoire.
    / Builds a small in-memory PNG.
    """
    tampon = io.BytesIO()
    Image.new("RGB", (300, 200), color=(30, 120, 200)).save(tampon, format="PNG")
    return SimpleUploadedFile(
        nom_du_fichier, tampon.getvalue(), content_type="image/png"
    )


def _creer_evenement_sans_image(nom):
    """
    Crée un évènement futur et publié, sans image principale.
    `img=""` et `sticker_img=""` sont indispensables : laissés à NULL, la suppression
    de l'évènement plante (tests/PIEGES.md, delete_orphans de django-stdimage).
    / Creates a future published event without a main image.
    """
    from BaseBillet.models import Event

    return Event.objects.create(
        name=nom,
        datetime=timezone.now() + datetime.timedelta(days=30),
        published=True,
        img="",
        sticker_img="",
    )


@pytest.mark.django_db
def test_sans_image_principale_get_img_renvoie_la_premiere_image_de_la_galerie(tenant):
    """
    Deux images dans la galerie : get_img() renvoie celle de plus petit poids (`order`),
    même si elle a été ajoutée en second.
    / Two gallery images: get_img() returns the one with the lowest `order`.
    """
    from BaseBillet.models import Carrousel

    with tenant_context(tenant):
        evenement = _creer_evenement_sans_image("Image de galerie — ordre")
        image_lourde = Carrousel.objects.create(
            img=_fichier_image("lourde.png"), order=50
        )
        image_legere = Carrousel.objects.create(
            img=_fichier_image("legere.png"), order=10
        )
        try:
            evenement.carrousel.add(image_lourde)
            evenement.carrousel.add(image_legere)

            image_choisie = evenement.get_img()
            assert image_choisie.name == image_legere.img.name
        finally:
            evenement.delete()
            image_lourde.delete()
            image_legere.delete()


@pytest.mark.django_db
def test_l_image_principale_passe_avant_la_galerie(tenant):
    """
    Un évènement qui a son image principale la garde : la galerie ne la remplace pas.
    / An event with a main image keeps it: the gallery does not replace it.
    """
    from BaseBillet.models import Carrousel

    with tenant_context(tenant):
        evenement = _creer_evenement_sans_image("Image de galerie — principale")
        evenement.img = _fichier_image("principale.png")
        evenement.save()
        image_de_galerie = Carrousel.objects.create(img=_fichier_image("galerie.png"))
        try:
            evenement.carrousel.add(image_de_galerie)

            assert evenement.get_img().name == evenement.img.name
            assert evenement.get_social_card() == evenement.img.social_card.url
        finally:
            evenement.delete()
            image_de_galerie.delete()


@pytest.mark.django_db
def test_la_social_card_vient_de_la_galerie_et_son_fichier_existe(tenant):
    """
    Sans image principale, la carte de partage (og:image) est la variation social_card
    de la 1re image de la galerie. Le fichier 1200×630 existe bien sur le disque.
    / Without a main image, the social card is the gallery image's social_card variation.
    """
    from BaseBillet.models import Carrousel

    with tenant_context(tenant):
        evenement = _creer_evenement_sans_image("Image de galerie — social card")
        image_de_galerie = Carrousel.objects.create(img=_fichier_image("partage.png"))
        try:
            evenement.carrousel.add(image_de_galerie)

            assert evenement.get_social_card() == image_de_galerie.img.social_card.url
            assert os.path.exists(image_de_galerie.img.social_card.path)
        finally:
            evenement.delete()
            image_de_galerie.delete()


@pytest.mark.django_db
def test_ajouter_une_image_a_la_galerie_vide_le_cache_de_get_img(tenant):
    """
    get_img() est mis en cache 1 h. Une image ajoutée à la galerie APRÈS un premier
    appel doit quand même être renvoyée : le signal m2m_changed vide le cache.
    / get_img() is cached; adding a gallery image afterwards must clear that cache.
    """
    from BaseBillet.models import Carrousel

    with tenant_context(tenant):
        evenement = _creer_evenement_sans_image("Image de galerie — cache")
        image_de_galerie = Carrousel.objects.create(img=_fichier_image("cache.png"))
        try:
            # Premier appel : pas de galerie, repli sur le lieu ou la configuration.
            # / First call: no gallery, fallback to the venue or the configuration.
            evenement.get_img()

            evenement.carrousel.add(image_de_galerie)

            assert evenement.get_img().name == image_de_galerie.img.name
        finally:
            evenement.delete()
            image_de_galerie.delete()


@pytest.mark.django_db
def test_la_carte_du_reseau_prend_l_image_de_la_galerie(tenant):
    """
    La requête SQL de la carte du réseau (seo/services.py) renvoie le chemin de la
    1re image de la galerie quand l'évènement n'a pas d'image principale.
    / The network map SQL returns the first gallery image path when no main image.
    """
    from BaseBillet.models import Carrousel
    from seo.services import get_events_for_tenants

    with tenant_context(tenant):
        evenement = _creer_evenement_sans_image("Image de galerie — carte réseau")
        image_de_galerie = Carrousel.objects.create(img=_fichier_image("carte.png"))
        try:
            evenement.carrousel.add(image_de_galerie)

            evenements_de_la_carte = get_events_for_tenants(
                [(tenant.uuid, tenant.schema_name)]
            )
            lignes_de_cet_evenement = []
            for ligne in evenements_de_la_carte:
                if ligne["uuid"] == str(evenement.uuid):
                    lignes_de_cet_evenement.append(ligne)

            assert len(lignes_de_cet_evenement) == 1
            assert lignes_de_cet_evenement[0]["img"] == image_de_galerie.img.name
        finally:
            evenement.delete()
            image_de_galerie.delete()
