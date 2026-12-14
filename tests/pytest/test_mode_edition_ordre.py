"""
Mode édition de la caisse : ordre des tuiles et des catégories.
/ POS edit mode: order of tiles and categories.

LOCALISATION : tests/pytest/test_mode_edition_ordre.py
SPEC : TECH_DOC/SESSIONS/MODE_EDITION_CAISSE/SPEC.md

Ce qui est vérifié :
- sans mode gérant, le serveur refuse d'enregistrer un ordre (403) ;
- vue d'une catégorie : ses produits échangent leurs places, un produit d'une
  autre catégorie placé entre eux ne bouge pas ;
- vue « Tous » : deux produits d'une même catégorie peuvent finir au début ET à
  la fin ;
- un doublon de poids dans le lieu est d'abord renuméroté, sans changer l'ordre ;
- une liste invalide (uuid inconnu, en double, identifiant de billet) est refusée
  en 400 et rien ne change ;
- même règle pour les catégories du menu ;
- la page de caisse marque les tuiles et catégories déplaçables.

Les tests comparent des RANGS, jamais des poids absolus : la base de dev peut
contenir des doublons de poids, et la renumérotation change alors les valeurs.
/ Tests compare ranks, never absolute weights.

Lancement / Run:
    docker exec lespass_django poetry run pytest tests/pytest/test_mode_edition_ordre.py -v
"""

import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django_tenants.utils import tenant_context

from AuthBillet.models import TibilletUser
from BaseBillet.models import CategorieProduct, Price, Product
from fabriques_panier import client_connecte, configuration_modifiee
from fabriques_responsable_caisse import (
    creer_un_responsable_de_caisse,
    ouvrir_la_caisse_en_session,
)
from laboutik.models import PointDeVente

pytestmark = pytest.mark.django_db

URL_ORDRE_DES_ARTICLES = "/laboutik/mode-edition/ordre-des-articles/"
URL_ORDRE_DES_CATEGORIES = "/laboutik/mode-edition/ordre-des-categories/"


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


def creer_un_produit(nom, poids, categorie=None):
    """
    Un produit de caisse avec un tarif, au poids demandé.
    Le signal post_save donne un poids à la création : on le force ensuite.
    / A POS product with a price, at the requested weight.
    """
    produit = Product.objects.create(
        name=f"TEST_ordre {nom} {uuid.uuid4().hex[:6]}",
        methode_caisse=Product.VENTE,
        categorie_pos=categorie,
        publish=True,
    )
    Price.objects.create(product=produit, name="Unité", prix=Decimal("2.00"))
    Product.objects.filter(pk=produit.pk).update(poids=poids)
    return produit


def creer_une_categorie(nom, poid_liste):
    """Une catégorie de caisse au rang demandé. / A POS category at the given rank."""
    return CategorieProduct.objects.create(
        name=f"TEST_ordre {nom} {uuid.uuid4().hex[:6]}", poid_liste=poid_liste
    )


def ordre_des_produits(produits):
    """
    Les produits donnés, triés comme la caisse les affiche (poids, puis nom).
    / The given products, sorted like the POS shows them.
    """
    uuids = [produit.uuid for produit in produits]
    return list(
        Product.objects.filter(uuid__in=uuids)
        .order_by("poids", "name")
        .values_list("uuid", flat=True)
    )


def ordre_des_categories(categories):
    """Les catégories données, triées comme le menu. / Sorted like the menu."""
    uuids = [categorie.uuid for categorie in categories]
    return list(
        CategorieProduct.objects.filter(uuid__in=uuids)
        .order_by("poid_liste", "name")
        .values_list("uuid", flat=True)
    )


def envoyer_l_ordre_des_produits(client, produits):
    return client.post(
        URL_ORDRE_DES_ARTICLES,
        {"produits": [str(produit.uuid) for produit in produits]},
    )


# --------------------------------------------------------------------------
# Droits / Rights
# --------------------------------------------------------------------------


def test_sans_mode_gerant_l_ordre_des_articles_est_refuse(lieu):
    """Hors mode gérant : 403, aucun poids ne change.
    / Outside manager mode: 403, no weight changes."""
    premier = creer_un_produit("premier", 4)
    second = creer_un_produit("second", 9)
    client = client_de_caisse(lieu, mode_gerant=False)

    reponse = envoyer_l_ordre_des_produits(client, [second, premier])

    assert reponse.status_code == 403
    assert ordre_des_produits([premier, second]) == [premier.uuid, second.uuid]


def test_sans_mode_gerant_l_ordre_des_categories_est_refuse(lieu):
    """Hors mode gérant : 403 aussi pour le menu.
    / Outside manager mode: 403 for the menu too."""
    premiere = creer_une_categorie("premiere", 4)
    seconde = creer_une_categorie("seconde", 9)
    client = client_de_caisse(lieu, mode_gerant=False)

    reponse = client.post(
        URL_ORDRE_DES_CATEGORIES,
        {"categories": [str(seconde.uuid), str(premiere.uuid)]},
    )

    assert reponse.status_code == 403
    assert ordre_des_categories([premiere, seconde]) == [premiere.uuid, seconde.uuid]


# --------------------------------------------------------------------------
# Redistribution des places / Place redistribution
# --------------------------------------------------------------------------


def test_vue_categorie_les_produits_echangent_leurs_places_sans_deranger_les_autres(
    lieu,
):
    """
    Trois produits d'une catégorie (poids 4, 9, 12) renvoyés à l'envers.
    Un produit d'une autre catégorie au poids 7 était entre eux : il reste entre
    le 1er et le 2e rang de la catégorie.
    / Three products sent reversed; a product of another category stays put.
    """
    snacks = creer_une_categorie("snacks", 1)
    softs = creer_une_categorie("softs", 2)
    chips = creer_un_produit("chips", 4, snacks)
    cookies = creer_un_produit("cookies", 9, snacks)
    cacahuetes = creer_un_produit("cacahuetes", 12, snacks)
    coca = creer_un_produit("coca", 7, softs)
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = envoyer_l_ordre_des_produits(client, [cacahuetes, cookies, chips])

    assert reponse.status_code == 204
    assert ordre_des_produits([chips, cookies, cacahuetes, coca]) == [
        cacahuetes.uuid,
        coca.uuid,
        cookies.uuid,
        chips.uuid,
    ]


def test_vue_tous_une_categorie_peut_etre_au_debut_et_a_la_fin(lieu):
    """
    Vue « Tous » : deux bières, l'une en tête, l'autre en queue, les softs au
    milieu. / "All" view: one beer first, another last.
    """
    alcools = creer_une_categorie("alcools", 1)
    softs = creer_une_categorie("softs", 2)
    biere = creer_un_produit("biere", 1, alcools)
    coca = creer_un_produit("coca", 2, softs)
    pression = creer_un_produit("pression", 3, alcools)
    eau = creer_un_produit("eau", 4, softs)
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = envoyer_l_ordre_des_produits(client, [biere, coca, eau, pression])

    assert reponse.status_code == 204
    assert ordre_des_produits([biere, coca, pression, eau]) == [
        biere.uuid,
        coca.uuid,
        eau.uuid,
        pression.uuid,
    ]


def test_un_doublon_de_poids_est_renumerote_sans_changer_l_ordre(lieu):
    """
    Deux produits au même poids : échanger leurs places ne changerait rien.
    Le lieu est donc renuméroté 1..N avant. Après l'envoi : plus aucun doublon,
    l'ordre demandé est appliqué, et un produit non envoyé garde son rang.
    / Duplicated weights are renumbered first; requested order applied.
    """
    avant = creer_un_produit("avant", 2)
    jumeau_a = creer_un_produit("jumeau a", 5)
    jumeau_b = creer_un_produit("jumeau b", 5)
    apres = creer_un_produit("apres", 8)
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = envoyer_l_ordre_des_produits(client, [jumeau_b, jumeau_a])

    assert reponse.status_code == 204
    assert ordre_des_produits([avant, jumeau_a, jumeau_b, apres]) == [
        avant.uuid,
        jumeau_b.uuid,
        jumeau_a.uuid,
        apres.uuid,
    ]
    nombre_de_produits = Product.objects.count()
    nombre_de_poids_differents = Product.objects.values("poids").distinct().count()
    assert nombre_de_poids_differents == nombre_de_produits


@pytest.mark.parametrize(
    "liste_envoyee",
    [
        pytest.param("inconnu", id="uuid-inconnu"),
        pytest.param("doublon", id="uuid-en-double"),
        pytest.param("billet", id="identifiant-de-billet"),
    ],
)
def test_une_liste_invalide_est_refusee_et_rien_ne_change(lieu, liste_envoyee):
    """
    uuid inconnu, uuid en double, identifiant composite d'une tuile billet
    (« <event>__<tarif> ») : 400 avec le message dans #messages, aucun poids
    modifié. / Invalid list: 400, nothing changes.
    """
    premier = creer_un_produit("premier", 4)
    second = creer_un_produit("second", 9)
    client = client_de_caisse(lieu, mode_gerant=True)

    if liste_envoyee == "inconnu":
        valeurs = [str(second.uuid), str(uuid.uuid4())]
    elif liste_envoyee == "doublon":
        valeurs = [str(second.uuid), str(second.uuid), str(premier.uuid)]
    else:
        valeurs = [str(second.uuid), f"{uuid.uuid4()}__{uuid.uuid4()}"]

    reponse = client.post(URL_ORDRE_DES_ARTICLES, {"produits": valeurs})

    assert reponse.status_code == 400
    assert 'data-testid="alerte-messages"' in reponse.content.decode()
    assert ordre_des_produits([premier, second]) == [premier.uuid, second.uuid]


def test_les_categories_echangent_leurs_places_doublons_compris(lieu):
    """
    Menu : trois catégories, dont deux au même rang (0, défaut du champ).
    Renvoyées dans un autre ordre : le menu suit cet ordre.
    / Menu: three categories, two at the same rank; the menu follows the order.
    """
    softs = creer_une_categorie("softs", 0)
    alcools = creer_une_categorie("alcools", 0)
    snacks = creer_une_categorie("snacks", 3)
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.post(
        URL_ORDRE_DES_CATEGORIES,
        {"categories": [str(snacks.uuid), str(alcools.uuid), str(softs.uuid)]},
    )

    assert reponse.status_code == 204
    assert ordre_des_categories([softs, alcools, snacks]) == [
        snacks.uuid,
        alcools.uuid,
        softs.uuid,
    ]


# --------------------------------------------------------------------------
# Page de caisse / POS page
# --------------------------------------------------------------------------


def test_la_page_marque_les_tuiles_et_categories_deplacables(lieu):
    """
    En mode gérant, une tuile produit porte article-deplacable, et sa catégorie
    porte category-item-deplacable. / Product tile and its category are draggable.
    """
    categorie = creer_une_categorie("deplacable", 1)
    produit = creer_un_produit("tuile", 1, categorie)
    point_de_vente = PointDeVente.objects.create(
        name=f"TEST_ordre pv {uuid.uuid4().hex[:6]}",
        comportement=PointDeVente.DIRECT,
        service_direct=True,
        hidden=False,
    )
    point_de_vente.products.add(produit)
    client = client_de_caisse(lieu, mode_gerant=True, points_de_vente=[point_de_vente])

    reponse = client.get(
        f"/laboutik/caisse/point_de_vente/?uuid_pv={point_de_vente.uuid}"
    )

    contenu = reponse.content.decode()
    assert reponse.status_code == 200
    assert "article-container article-deplacable" in contenu
    assert f'data-testid="article-{produit.uuid}"' in contenu
    assert "category-item-deplacable" in contenu
    assert f'data-sel="cat-{categorie.uuid}"' in contenu
