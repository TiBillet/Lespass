"""
Tests de la commande qui charge le contenu du site de TiBillet dans la landing.
/ Tests of the command that loads the TiBillet website content into the landing.

LOCALISATION : tests/pytest/test_landing_contenu.py
Code testé : pages/management/commands/charger_site_tibillet.py
Contenu : pages/fixtures/site_tibillet/

Le lieu `lespass` joue la landing. Chaque test tourne dans une transaction annulée à la
fin (`django_db`), et les images partent dans un dossier temporaire : la base et le média
de dev ne changent pas.
/ `lespass` plays the landing. Rolled-back transactions, temporary media folder.
"""

import html
import os
import re
from io import StringIO

import pytest
from django.core.management import CommandError, call_command
from django.test import Client as ClientDeTest
from django.utils.html import strip_tags
from django_tenants.utils import tenant_context

from BaseBillet.models import Configuration
from Customers.models import Client, Domain
from pages.fixtures.site_tibillet.fiches import FICHES
from pages.management.commands.charger_site_tibillet import (
    DOSSIER_DES_CAPTURES,
    SLUGS_DES_PAGES_LEGALES,
    lire_un_texte_legal,
)
from pages.models import Bloc, Page
from pages.templatetags.pages_tags import rendre_markdown
from seo.features import FEATURE_DETAILS

pytestmark = pytest.mark.django_db

DOMAINE_DU_LIEU = f"lespass.{os.environ['DOMAIN']}"
# Les anciennes pages sont servies par le schéma public. / Former pages: public schema.
DOMAINE_DE_PUBLIC = f"auth.{os.environ['DOMAIN']}"


@pytest.fixture
def lieu(settings, tmp_path):
    """
    Un lieu sans aucune page aux adresses de la commande.
    Les pages de la base de dev changent d'adresse au lieu d'être supprimées : leurs
    images restent sur le disque.
    / A venue with none of the command's pages. Dev pages are renamed, never deleted.
    """
    settings.MEDIA_ROOT = str(tmp_path)
    le_lieu = Client.objects.get(schema_name="lespass")
    with tenant_context(le_lieu):
        for page in Page.objects.all():
            Page.objects.filter(pk=page.pk).update(
                slug=f"ancienne-page-{page.pk}", est_accueil=False
            )
    return le_lieu


def charger(**options):
    sortie = StringIO()
    call_command("charger_site_tibillet", schema="lespass", stdout=sortie, **options)
    return sortie.getvalue()


def mots(texte_html):
    """
    Les mots d'un texte, sans balise ni ponctuation. / The words of a text.
    """
    texte = html.unescape(strip_tags(texte_html.replace("<", " <")))
    return re.findall(r"\w+", texte)


def test_toutes_les_anciennes_adresses_repondent(lieu):
    charger()
    navigateur = ClientDeTest(HTTP_HOST=DOMAINE_DU_LIEU)

    adresses = ["/", "/features/"]
    for slug_de_la_fiche in FEATURE_DETAILS:
        adresses.append(f"/features/{slug_de_la_fiche}/")
    for slug in SLUGS_DES_PAGES_LEGALES:
        adresses.append(f"/{slug}/")

    for adresse in adresses:
        reponse = navigateur.get(adresse, follow=True)
        assert reponse.status_code == 200, adresse
        titres_principaux = re.findall(r"<h1[ >]", reponse.content.decode())
        assert len(titres_principaux) == 1, adresse


def test_chaque_fiche_est_une_sous_page_de_features(lieu):
    charger()
    with tenant_context(lieu):
        slugs_en_base = list(
            Page.objects.filter(parent__slug="features")
            .order_by("position")
            .values_list("slug", flat=True)
        )
    assert slugs_en_base == [fiche["slug"] for fiche in FICHES]


@pytest.fixture
def poser_l_image_de_fond(lieu):
    """
    Change l'image de fond du lieu, et vide le cache de sa Configuration avant et après :
    ce cache est partagé avec le serveur de dev.
    / Sets the venue's background image and clears its shared Configuration cache.
    """

    def poser(nom_du_fichier):
        with tenant_context(lieu):
            Configuration.objects.update(img=nom_du_fichier)
            Configuration.clear_cache()

    yield poser
    with tenant_context(lieu):
        Configuration.clear_cache()


def image_de_fond(lieu):
    with tenant_context(lieu):
        return Configuration.objects.get().img.name


def test_l_image_des_bannieres_est_posee_sur_un_lieu_sans_image(
    lieu, poser_l_image_de_fond
):
    poser_l_image_de_fond("")

    charger()

    assert "banniere" in image_de_fond(lieu)
    page = ClientDeTest(HTTP_HOST=DOMAINE_DU_LIEU).get("/caisse/").content.decode()
    assert "tb-bloc--hero-image" in page


def test_l_image_choisie_par_le_lieu_est_gardee_sauf_avec_ecraser(
    lieu, poser_l_image_de_fond
):
    poser_l_image_de_fond("images/choisie-par-le-lieu.jpg")

    charger()
    assert image_de_fond(lieu) == "images/choisie-par-le-lieu.jpg"

    charger(ecraser=True)
    assert "banniere" in image_de_fond(lieu)


def test_toutes_les_captures_sont_utilisees_et_presentes():
    captures_demandees = set()
    for fiche in FICHES:
        for _titre, _texte, capture in fiche["sections"]:
            if capture:
                captures_demandees.add(capture)
    captures_du_dossier = {fichier.name for fichier in DOSSIER_DES_CAPTURES.iterdir()}
    assert captures_demandees == captures_du_dossier


def test_relancer_garde_le_travail_de_l_admin(lieu):
    charger()
    with tenant_context(lieu):
        Page.objects.filter(slug="caisse").update(titre="Titre changé dans l'admin")
        nombre_de_blocs = Bloc.objects.count()

    charger()

    with tenant_context(lieu):
        assert Page.objects.get(slug="caisse").titre == "Titre changé dans l'admin"
        assert Bloc.objects.count() == nombre_de_blocs


def test_ecraser_reecrit_la_page(lieu):
    charger()
    with tenant_context(lieu):
        Page.objects.filter(slug="caisse").update(titre="Titre changé dans l'admin")

    charger(ecraser=True)

    with tenant_context(lieu):
        assert Page.objects.get(slug="caisse").titre == "Caisse enregistreuse"


def test_relancer_reecrit_les_pages_legales(lieu):
    charger()
    with tenant_context(lieu):
        Bloc.objects.filter(page__slug="cgu", type_bloc=Bloc.TEXTE).update(
            texte="Texte changé dans l'admin"
        )

    charger()

    with tenant_context(lieu):
        texte = Bloc.objects.get(page__slug="cgu", type_bloc=Bloc.TEXTE).texte
    assert texte == lire_un_texte_legal("cgu")[1]


def test_noindex_suit_le_domaine_racine_puis_ne_bouge_plus(lieu):
    """
    Avant la bascule, les pages neuves sont cachées des moteurs. Après, elles sont visibles.
    Une page légale réécrite garde son réglage.
    / New pages are hidden before the switch, visible after; a rewrite keeps the setting.
    """
    charger()
    with tenant_context(lieu):
        assert Page.objects.get(slug="cgu").noindex is True
        assert Page.objects.get(slug="caisse").noindex is True
        Page.objects.filter(slug="cgu").update(noindex=False)
        Page.objects.filter(slug="caisse").update(slug="caisse-avant")

    charger()
    with tenant_context(lieu):
        assert Page.objects.get(slug="cgu").noindex is False

        Domain.objects.filter(domain=os.environ["DOMAIN"]).update(tenant=lieu)
        Page.objects.filter(slug="caisse").update(slug="caisse-cachee")

    charger()
    with tenant_context(lieu):
        assert Page.objects.get(slug="caisse").noindex is False


@pytest.mark.parametrize("schema", ["public", "ce-lieu-n-existe-pas"])
def test_refuse_public_et_un_lieu_inconnu(schema):
    with pytest.raises(CommandError):
        call_command("charger_site_tibillet", schema=schema, stdout=StringIO())


@pytest.mark.parametrize("slug", SLUGS_DES_PAGES_LEGALES)
def test_le_texte_legal_est_le_meme_que_l_ancienne_page(slug):
    """
    Chaque titre et chaque paragraphe de l'ancien gabarit est dans le nouveau texte.
    / Every heading and paragraph of the former template is in the new text.

    TODO : supprimer ce test avec les gabarits `seo/legal/` (étape 4 de la spec).
    / Remove together with the `seo/legal/` templates.
    """
    ancienne_page = (
        ClientDeTest(HTTP_HOST=DOMAINE_DE_PUBLIC, HTTP_ACCEPT_LANGUAGE="fr")
        .get(f"/{slug}/")
        .content.decode()
    )
    ancien_texte = re.search(r"<main\b.*?</main>", ancienne_page, flags=re.S).group()
    texte_nouveau = " ".join(mots(str(rendre_markdown(lire_un_texte_legal(slug)[1]))))

    # Le sommaire et la fin de page (« Autres documents ») sont refaits par le CMS.
    # / The table of contents and the page end are rebuilt by the CMS.
    morceaux = re.findall(
        r"<(h2|h3|p|dt|dd|li|td|th|caption)\b[^>]*>(.*?)</\1>",
        re.sub(r"<(nav|header|footer|aside)\b.*?</\1>", "", ancien_texte, flags=re.S),
        flags=re.S,
    )
    absents = []
    for _balise, morceau in morceaux:
        phrase = " ".join(mots(morceau))
        if phrase and phrase not in texte_nouveau:
            absents.append(phrase[:90])
    assert len(morceaux) > 10

    # La date est dans la bannière de la nouvelle page. / The date sits in the new banner.
    date_de_mise_a_jour = lire_un_texte_legal(slug)[0]["mise_a_jour"]
    assert absents == [f"Dernière mise à jour {date_de_mise_a_jour}"]
