"""
Mode édition : couleur, icône et TVA d'une catégorie (crayon du menu de gauche).
/ Edit mode: category color, icon and VAT (left menu pencil).

LOCALISATION : tests/pytest/test_panneau_categorie.py
SPEC : TECH_DOC/SESSIONS/MODE_EDITION_CAISSE/CHANTIER-02-panneau-categorie.md

Ce qui est vérifié :
- sans mode gérant : 403, et pas de crayon dans le menu ; en mode gérant, le crayon ;
- la catégorie du financement participatif n'est pas modifiable (404) ;
- couleur pastel (texte foncé calculé), icône, TVA enregistrées, la caisse recharge ;
- une couleur hors palette actuelle est proposée cochée et gardée ; une autre est refusée ;
- TVA sans « appliquer » : les articles gardent la leur ; avec : ils prennent le
  taux ; « appliquer » sans taux est refusé.

Lancement / Run:
    docker exec lespass_django poetry run pytest tests/pytest/test_panneau_categorie.py -v
"""

import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django_tenants.utils import tenant_context

from AuthBillet.models import TibilletUser
from BaseBillet.models import CategorieProduct, Price, Product, Tva
from fabriques_panier import client_connecte, configuration_modifiee
from fabriques_responsable_caisse import (
    creer_un_responsable_de_caisse,
    ouvrir_la_caisse_en_session,
)
from laboutik.models import PointDeVente
from laboutik.plan_comptable_par_defaut import NOM_CATEGORIE_FINANCEMENT_PARTICIPATIF

pytestmark = pytest.mark.django_db

EVENEMENT_DE_RECHARGEMENT = "articleModifieDepuisLePanneau"
COULEUR_DE_LA_PALETTE = "#a1d9fe"


@pytest.fixture
def lieu(tenant):
    """
    Le lieu `lespass`, module caisse allumé EN MÉMOIRE (jamais sauvé).
    / The `lespass` venue, register module on in memory only.
    """
    with tenant_context(tenant):
        with configuration_modifiee(module_caisse=True):
            yield SimpleNamespace(tenant=tenant)


def client_de_caisse(lieu, mode_gerant, points_de_vente=()):
    """
    Un terminal appairé, connecté, avec un responsable ouvert en session.
    / A paired terminal, logged in, with a manager opened in session.
    """
    identifiant = uuid.uuid4().hex[:8]
    terminal = TibilletUser.objects.create(
        email=f"terminal-{identifiant}@terminals.local",
        username=f"terminal-{identifiant}@terminals.local",
        espece=TibilletUser.TYPE_TERM,
        terminal_role=TibilletUser.ROLE_LABOUTIK,
        client_source=lieu.tenant,
        is_active=True,
    )
    client = client_connecte(terminal, langue="fr")
    responsable = creer_un_responsable_de_caisse(
        points_de_vente=points_de_vente, edit_mode=mode_gerant
    )
    ouvrir_la_caisse_en_session(client, responsable)
    return client


def creer_une_categorie(nom, couleur_fond=None):
    return CategorieProduct.objects.create(
        name=f"TEST_categorie {nom} {uuid.uuid4().hex[:6]}", couleur_fond=couleur_fond
    )


def creer_un_article_de_la_categorie(categorie, tva=None):
    """Un article de caisse de la catégorie, avec un tarif.
    / A POS article of the category, with a price."""
    article = Product.objects.create(
        name=f"TEST_categorie article {uuid.uuid4().hex[:6]}",
        methode_caisse=Product.VENTE,
        categorie_pos=categorie,
        tva=tva,
        publish=True,
    )
    Price.objects.create(product=article, name="Unité", prix=Decimal("2.00"))
    return article


def url_de_la_categorie(categorie):
    return f"/laboutik/mode-edition/categories/{categorie.uuid}/"


def taux(valeur):
    tva, _created = Tva.objects.get_or_create(tva_rate=Decimal(valeur))
    return tva


# --------------------------------------------------------------------------
# Droits et crayon / Rights and pencil
# --------------------------------------------------------------------------


def test_sans_mode_gerant_l_ecran_categorie_est_refuse(lieu):
    """Hors mode gérant : GET et POST → 403, rien ne change.
    / Outside manager mode: 403, nothing changes."""
    categorie = creer_une_categorie("refus")
    client = client_de_caisse(lieu, mode_gerant=False)

    assert client.get(url_de_la_categorie(categorie)).status_code == 403
    reponse = client.post(
        url_de_la_categorie(categorie), {"couleur_fond": COULEUR_DE_LA_PALETTE}
    )

    assert reponse.status_code == 403
    categorie.refresh_from_db()
    assert categorie.couleur_fond is None


def test_le_crayon_n_est_dans_le_menu_qu_en_mode_gerant(lieu):
    """Le menu de la caisse porte le crayon de chaque catégorie en mode gérant,
    jamais hors mode gérant. / Pencil in the menu only in manager mode."""
    categorie = creer_une_categorie("menu")
    point_de_vente = PointDeVente.objects.create(
        name=f"TEST_categorie pv {uuid.uuid4().hex[:6]}",
        comportement=PointDeVente.DIRECT,
        service_direct=True,
        hidden=False,
    )
    point_de_vente.products.add(creer_un_article_de_la_categorie(categorie))
    testid_du_crayon = f'data-testid="categorie-bouton-crayon-{categorie.uuid}"'
    url_de_la_caisse = f"/laboutik/caisse/point_de_vente/?uuid_pv={point_de_vente.uuid}"

    client_gerant = client_de_caisse(
        lieu, mode_gerant=True, points_de_vente=[point_de_vente]
    )
    client_vendeur = client_de_caisse(
        lieu, mode_gerant=False, points_de_vente=[point_de_vente]
    )

    assert testid_du_crayon in client_gerant.get(url_de_la_caisse).content.decode()
    assert testid_du_crayon not in client_vendeur.get(url_de_la_caisse).content.decode()


def test_la_categorie_du_financement_participatif_n_est_pas_modifiable(lieu):
    """La catégorie technique des contributions en ligne : 404.
    / The crowdfunding category: 404."""
    categorie, _created = CategorieProduct.objects.get_or_create(
        name=NOM_CATEGORIE_FINANCEMENT_PARTICIPATIF
    )
    client = client_de_caisse(lieu, mode_gerant=True)

    assert client.get(url_de_la_categorie(categorie)).status_code == 404


# --------------------------------------------------------------------------
# Couleur et icône / Color and icon
# --------------------------------------------------------------------------


def test_modifier_couleur_icone_et_tva(lieu):
    """Pastille pastel (texte foncé calculé), icône et TVA enregistrées ; la
    caisse recharge. / Pastel color, icon and VAT saved; the POS reloads."""
    categorie = creer_une_categorie("modifier")
    tva_dix = taux("10.00")
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.post(
        url_de_la_categorie(categorie),
        {
            "couleur_fond": COULEUR_DE_LA_PALETTE,
            "icon": "icecream",
            "tva_uuid": str(tva_dix.uuid),
        },
    )

    assert reponse["HX-Trigger"] == EVENEMENT_DE_RECHARGEMENT
    categorie.refresh_from_db()
    assert categorie.couleur_fond == COULEUR_DE_LA_PALETTE
    assert categorie.couleur_texte == "#1a1a1a"
    assert categorie.icon == "icecream"
    assert categorie.tva == tva_dix


def test_la_couleur_actuelle_hors_palette_est_proposee_et_gardee(lieu):
    """Une couleur hors palette (fixtures, admin) est proposée cochée
    (« Actuelle ») et reste après « Enregistrer ».
    / An out-of-palette color is offered checked and kept on save."""
    categorie = creer_une_categorie("hors palette", couleur_fond="#0891B2")
    client = client_de_caisse(lieu, mode_gerant=True)

    formulaire = client.get(url_de_la_categorie(categorie)).content.decode()
    client.post(url_de_la_categorie(categorie), {"couleur_fond": "#0891B2"})

    assert 'id="panel-couleur-actuelle" checked' in formulaire
    categorie.refresh_from_db()
    assert categorie.couleur_fond == "#0891B2"


def test_une_autre_couleur_hors_palette_est_refusee(lieu):
    """Une couleur ni de la palette, ni actuelle : refusée, rien ne change.
    / Neither palette nor current: refused."""
    categorie = creer_une_categorie("refus couleur", couleur_fond="#0891B2")
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.post(url_de_la_categorie(categorie), {"couleur_fond": "#123456"})

    assert "Couleur inconnue." in reponse.content.decode()
    assert "HX-Trigger" not in reponse
    categorie.refresh_from_db()
    assert categorie.couleur_fond == "#0891B2"


# --------------------------------------------------------------------------
# TVA / VAT
# --------------------------------------------------------------------------


def test_changer_la_tva_de_la_categorie_sans_toucher_aux_articles(lieu):
    """Sans la case « appliquer » : seule la catégorie change, ses articles
    gardent leur TVA. / Without "apply": the articles keep their VAT."""
    tva_dix = taux("10.00")
    tva_vingt = taux("20.00")
    categorie = creer_une_categorie("tva seule")
    article = creer_un_article_de_la_categorie(categorie, tva=tva_dix)
    client = client_de_caisse(lieu, mode_gerant=True)

    client.post(url_de_la_categorie(categorie), {"tva_uuid": str(tva_vingt.uuid)})

    categorie.refresh_from_db()
    article.refresh_from_db()
    assert categorie.tva == tva_vingt
    assert article.tva == tva_dix


def test_appliquer_la_tva_a_tous_les_articles_de_la_categorie(lieu):
    """Avec la case « appliquer » : tous les articles de la catégorie prennent le
    taux, et le message le dit. / With "apply": every article gets the rate."""
    tva_dix = taux("10.00")
    tva_vingt = taux("20.00")
    categorie = creer_une_categorie("appliquer")
    article_a = creer_un_article_de_la_categorie(categorie, tva=tva_dix)
    article_b = creer_un_article_de_la_categorie(categorie, tva=None)
    client = client_de_caisse(lieu, mode_gerant=True)

    formulaire = client.get(url_de_la_categorie(categorie)).content.decode()
    reponse = client.post(
        url_de_la_categorie(categorie),
        {"tva_uuid": str(tva_vingt.uuid), "appliquer_la_tva_aux_articles": "true"},
    )

    assert "Appliquer ce taux aux 2 articles de la catégorie" in formulaire
    assert "TVA de 20 % appliquée à 2 articles." in reponse.content.decode()
    article_a.refresh_from_db()
    article_b.refresh_from_db()
    assert article_a.tva == tva_vingt
    assert article_b.tva == tva_vingt


def test_appliquer_la_tva_ne_touche_pas_une_adhesion_de_la_categorie(lieu):
    """« Appliquer » ne change que les articles de vente : une adhésion de la
    catégorie garde sa TVA (elle se règle dans l'administration).
    / "Apply" only changes sale articles; a membership keeps its VAT."""
    tva_dix = taux("10.00")
    tva_vingt = taux("20.00")
    categorie = creer_une_categorie("mixte")
    article_de_vente = creer_un_article_de_la_categorie(categorie, tva=tva_dix)
    adhesion = Product.objects.create(
        name=f"TEST_categorie adhesion {uuid.uuid4().hex[:6]}",
        categorie_article=Product.ADHESION,
        methode_caisse=Product.ADHESION_POS,
        categorie_pos=categorie,
        tva=tva_dix,
        publish=True,
    )
    client = client_de_caisse(lieu, mode_gerant=True)

    formulaire = client.get(url_de_la_categorie(categorie)).content.decode()
    client.post(
        url_de_la_categorie(categorie),
        {"tva_uuid": str(tva_vingt.uuid), "appliquer_la_tva_aux_articles": "true"},
    )

    assert "Appliquer ce taux à l'article de la catégorie" in formulaire
    article_de_vente.refresh_from_db()
    adhesion.refresh_from_db()
    assert article_de_vente.tva == tva_vingt
    assert adhesion.tva == tva_dix


def test_appliquer_la_tva_s_ecrit_dans_l_historique(lieu):
    """La catégorie et chaque article dont la TVA change ont leur ligne
    d'historique admin, avec « avant → après ».
    / The category and each changed article get an admin history line."""
    from django.contrib.admin.models import LogEntry
    from django.contrib.contenttypes.models import ContentType

    from BaseBillet.models import POSProduct

    tva_dix = taux("10.00")
    tva_vingt = taux("20.00")
    categorie = creer_une_categorie("historique")
    categorie.tva = tva_dix
    categorie.save(update_fields=["tva"])
    article = creer_un_article_de_la_categorie(categorie, tva=tva_dix)
    client = client_de_caisse(lieu, mode_gerant=True)

    client.post(
        url_de_la_categorie(categorie),
        {"tva_uuid": str(tva_vingt.uuid), "appliquer_la_tva_aux_articles": "true"},
    )

    type_categorie = ContentType.objects.get_for_model(CategorieProduct)
    type_article = ContentType.objects.get_for_model(
        POSProduct, for_concrete_model=False
    )
    ligne_categorie = LogEntry.objects.get(
        content_type_id=type_categorie.pk, object_id=str(categorie.pk)
    )
    ligne_article = LogEntry.objects.get(
        content_type_id=type_article.pk, object_id=str(article.pk)
    )
    assert "TVA : 10 → 20 %" in ligne_categorie.change_message
    assert "TVA : 10 → 20 %" in ligne_article.change_message
    assert categorie.name in ligne_article.change_message


def test_appliquer_sans_taux_est_refuse(lieu):
    """« Appliquer » sans taux choisi : refusé, rien ne change.
    / "Apply" without a rate: refused, nothing changes."""
    tva_dix = taux("10.00")
    categorie = creer_une_categorie("sans taux")
    article = creer_un_article_de_la_categorie(categorie, tva=tva_dix)
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.post(
        url_de_la_categorie(categorie),
        {"tva_uuid": "", "appliquer_la_tva_aux_articles": "true"},
    )

    assert (
        "Choisissez un taux de TVA à appliquer aux articles."
        in reponse.content.decode()
    )
    article.refresh_from_db()
    assert article.tva == tva_dix
