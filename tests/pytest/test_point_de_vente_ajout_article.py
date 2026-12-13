"""
Mode édition : ajouter un article au point de vente (vue « Tous »).
/ Edit mode: add an article to the point of sale ("All" view).

LOCALISATION : tests/pytest/test_point_de_vente_ajout_article.py
SPEC : TECH_DOC/SESSIONS/MODE_EDITION_CAISSE/CHANTIER-03-articles-de-la-categorie.md

Ce qui est vérifié :
- sans mode gérant : 403 ;
- un point de vente que le responsable ne peut pas ouvrir : 404 ;
- l'article entre dans ce point de vente ; sa catégorie, sa TVA et son poids ne
  changent pas ;
- une recharge, une adhésion, un retour de consigne (POST forgé) et un article déjà
  dans ce PV sont refusés : seuls les articles de vente s'ajoutent ;
- la recherche filtre par nom et n'affiche ni les articles déjà dans ce PV, ni
  les recharges ; chaque ligne montre la mini-tuile, la catégorie et la TVA ;
- un article sans tarif vendable est ajouté, avec un avertissement ;
- la réponse à l'ajout ne remplace que le message (hors bande), et la liste
  seulement quand elle est devenue vide.

Lancement / Run:
    docker exec lespass_django poetry run pytest tests/pytest/test_point_de_vente_ajout_article.py -v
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

pytestmark = pytest.mark.django_db

EVENEMENT_DE_RECHARGEMENT = "articleModifieDepuisLePanneau"
URL_D_AJOUT = "/laboutik/mode-edition/articles/"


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


def creer_un_point_de_vente(nom):
    return PointDeVente.objects.create(
        name=f"TEST_ajout_pv {nom} {uuid.uuid4().hex[:6]}",
        comportement=PointDeVente.DIRECT,
        service_direct=True,
        hidden=False,
    )


def creer_un_article(
    nom, methode_caisse=Product.VENTE, avec_tarif=True, categorie=None
):
    article = Product.objects.create(
        name=f"TEST_ajout_pv {nom} {uuid.uuid4().hex[:6]}",
        methode_caisse=methode_caisse,
        categorie_pos=categorie,
        publish=True,
    )
    if avec_tarif:
        Price.objects.create(product=article, name="Unité", prix=Decimal("2.00"))
    return article


def ajouter(client, article, point_de_vente, recherche=""):
    return client.post(
        URL_D_AJOUT,
        {
            "produit_uuid": str(article.uuid),
            "uuid_pv": str(point_de_vente.uuid),
            "q": recherche,
        },
    )


# --------------------------------------------------------------------------
# Droits / Rights
# --------------------------------------------------------------------------


def test_sans_mode_gerant_l_ajout_est_refuse(lieu):
    """Hors mode gérant : GET et POST → 403, rien ne change.
    / Outside manager mode: 403, nothing changes."""
    point_de_vente = creer_un_point_de_vente("droits")
    article = creer_un_article("droits")
    client = client_de_caisse(lieu, mode_gerant=False, points_de_vente=[point_de_vente])

    reponse_get = client.get(URL_D_AJOUT, {"uuid_pv": str(point_de_vente.uuid)})
    reponse_post = ajouter(client, article, point_de_vente)

    assert reponse_get.status_code == 403
    assert reponse_post.status_code == 403
    assert not point_de_vente.products.filter(uuid=article.uuid).exists()


def test_un_point_de_vente_que_le_responsable_ne_peut_pas_ouvrir_donne_404(lieu):
    """Le PV est validé par la liste du responsable : un autre PV → 404.
    / A POS the manager cannot open → 404."""
    point_de_vente_du_responsable = creer_un_point_de_vente("autorise")
    point_de_vente_interdit = creer_un_point_de_vente("interdit")
    article = creer_un_article("pv interdit")
    client = client_de_caisse(
        lieu, mode_gerant=True, points_de_vente=[point_de_vente_du_responsable]
    )

    reponse = ajouter(client, article, point_de_vente_interdit)

    assert reponse.status_code == 404
    assert not point_de_vente_interdit.products.filter(uuid=article.uuid).exists()


# --------------------------------------------------------------------------
# Ajouter / Add
# --------------------------------------------------------------------------


def test_l_article_entre_dans_le_pv_et_garde_categorie_tva_et_poids(lieu):
    """
    L'article entre dans ce PV. Sa catégorie, sa TVA et son poids ne changent pas :
    on ajoute au point de vente, jamais à une catégorie. La caisse doit recharger.
    / The article joins this POS; category, VAT and weight are unchanged.
    """
    alcools = CategorieProduct.objects.create(
        name=f"TEST_ajout_pv alcools {uuid.uuid4().hex[:6]}"
    )
    tva_20, _created = Tva.objects.get_or_create(tva_rate=Decimal("20.00"))
    point_de_vente = creer_un_point_de_vente("caisse")
    article = creer_un_article("biere", categorie=alcools)
    Product.objects.filter(pk=article.pk).update(tva=tva_20)
    poids_avant = Product.objects.get(pk=article.pk).poids
    client = client_de_caisse(lieu, mode_gerant=True, points_de_vente=[point_de_vente])

    reponse = ajouter(client, article, point_de_vente)

    assert reponse.status_code == 200
    assert reponse["HX-Trigger"] == EVENEMENT_DE_RECHARGEMENT
    assert point_de_vente.products.filter(uuid=article.uuid).exists()
    # Historique de l'admin : « ajouté au point de vente ».
    # / Admin history: "added to the point of sale".
    from django.contrib.admin.models import LogEntry

    assert LogEntry.objects.filter(
        object_id=str(article.pk), change_message__contains="ajouté au point de vente"
    ).exists()
    article.refresh_from_db()
    assert article.categorie_pos == alcools
    assert article.tva == tva_20
    assert article.poids == poids_avant


@pytest.mark.parametrize(
    "cas", ["recharge", "adhesion", "retour_consigne", "deja_dans_le_pv"]
)
def test_un_article_hors_vente_ou_deja_present_est_refuse(lieu, cas):
    """Une recharge, une adhésion, un retour de consigne (POST forgé) ou un
    article déjà dans ce PV : message d'erreur, pas de rechargement, rien ne
    change. Seuls les articles de vente s'ajoutent depuis la caisse.
    / Refused, nothing changes: only sale articles are added from the POS."""
    point_de_vente = creer_un_point_de_vente("caisse")
    if cas == "recharge":
        article = creer_un_article("recharge", methode_caisse=Product.RECHARGE_EUROS)
    elif cas == "adhesion":
        article = creer_un_article("adhesion", methode_caisse=Product.ADHESION_POS)
        Product.objects.filter(pk=article.pk).update(categorie_article=Product.ADHESION)
    elif cas == "retour_consigne":
        article = creer_un_article("retour", methode_caisse=Product.RETOUR_CONSIGNE)
    else:
        article = creer_un_article("deja la")
        point_de_vente.products.add(article)
    client = client_de_caisse(lieu, mode_gerant=True, points_de_vente=[point_de_vente])

    reponse = ajouter(client, article, point_de_vente)

    assert "Cet article ne peut pas être ajouté ici." in reponse.content.decode()
    assert "HX-Trigger" not in reponse
    nombre_attendu = 1 if cas == "deja_dans_le_pv" else 0
    assert point_de_vente.products.filter(uuid=article.uuid).count() == nombre_attendu


def test_un_article_sans_tarif_vendable_est_ajoute_avec_un_avertissement(lieu):
    """Sans tarif vendable : ajouté quand même, l'écran l'annonce (pas de tuile).
    / No sellable price: added anyway, with a warning."""
    point_de_vente = creer_un_point_de_vente("caisse")
    article = creer_un_article("sans tarif", avec_tarif=False)
    client = client_de_caisse(lieu, mode_gerant=True, points_de_vente=[point_de_vente])

    reponse = ajouter(client, article, point_de_vente)

    # Django échappe l'apostrophe (n&#x27;aura) : on cherche la fin de la phrase.
    # / Django escapes the apostrophe: match the end of the sentence.
    assert "aura pas de tuile" in reponse.content.decode()
    assert point_de_vente.products.filter(uuid=article.uuid).exists()


def test_la_reponse_ne_remplace_que_le_message_tant_que_la_liste_n_est_pas_vide(lieu):
    """
    La ligne ajoutée se retire seule dans le navigateur (hx-swap="delete") : la
    réponse ne porte que le message, hors bande. Ni l'écran entier, ni la liste :
    les autres lignes ne sont pas redessinées.
    / The response only holds the out-of-band message, not the screen nor the list.
    """
    marqueur = uuid.uuid4().hex[:6]
    point_de_vente = creer_un_point_de_vente("caisse")
    article_ajoute = creer_un_article(f"pomme-{marqueur}")
    creer_un_article(f"pomme-{marqueur} verte")
    client = client_de_caisse(lieu, mode_gerant=True, points_de_vente=[point_de_vente])

    contenu = ajouter(
        client, article_ajoute, point_de_vente, recherche=f"pomme-{marqueur}"
    ).content.decode()

    assert 'id="point-de-vente-ajout-message" class="ajout-message" hx-swap-oob="true"' in contenu
    assert 'data-testid="panel-feedback-success"' in contenu
    assert 'data-testid="panel-close"' not in contenu
    assert 'id="point-de-vente-ajout-liste"' not in contenu


def test_la_reponse_affiche_la_liste_vide_quand_il_ne_reste_plus_rien(lieu):
    """
    Le dernier article de la recherche est ajouté : la réponse remplace aussi la
    liste (hors bande), pour afficher « Aucun article ne correspond ».
    / Last article of the search added: the list is replaced by the empty state.
    """
    marqueur = uuid.uuid4().hex[:6]
    point_de_vente = creer_un_point_de_vente("caisse")
    article_ajoute = creer_un_article(f"poire-{marqueur}")
    client = client_de_caisse(lieu, mode_gerant=True, points_de_vente=[point_de_vente])

    contenu = ajouter(
        client, article_ajoute, point_de_vente, recherche=f"poire-{marqueur}"
    ).content.decode()

    assert 'id="point-de-vente-ajout-liste"' in contenu
    assert 'data-testid="point-de-vente-ajout-aucun-article"' in contenu
    assert "Aucun article ne correspond" in contenu


# --------------------------------------------------------------------------
# Liste et recherche / List and search
# --------------------------------------------------------------------------


def test_la_recherche_filtre_par_nom_et_montre_categorie_tva_et_mini_tuile(lieu):
    """
    La recherche ne garde que les noms qui contiennent le texte ; un article déjà
    dans ce PV et une recharge ne sont jamais proposés. Chaque ligne montre la
    mini-tuile (couleur de la catégorie), la catégorie et la TVA.
    / Search filters by name; rows show mini tile, category and VAT.
    """
    marqueur = uuid.uuid4().hex[:6]
    texte_cherche = f"zorglub-{marqueur}"
    snacks = CategorieProduct.objects.create(
        name=f"TEST_ajout_pv snacks {marqueur}", couleur_fond="#F59E0B", icon="cookie"
    )
    tva_10, _created = Tva.objects.get_or_create(tva_rate=Decimal("10.00"))
    point_de_vente = creer_un_point_de_vente("caisse")
    article_propose = creer_un_article(texte_cherche, categorie=snacks)
    Product.objects.filter(pk=article_propose.pk).update(tva=tva_10)
    article_deja_dans_le_pv = creer_un_article(f"{texte_cherche} present")
    point_de_vente.products.add(article_deja_dans_le_pv)
    recharge = creer_un_article(
        f"{texte_cherche} recharge", methode_caisse=Product.RECHARGE_EUROS
    )
    article_hors_recherche = creer_un_article(f"autre-{marqueur}")
    client = client_de_caisse(lieu, mode_gerant=True, points_de_vente=[point_de_vente])

    reponse = client.get(
        URL_D_AJOUT,
        {
            "uuid_pv": str(point_de_vente.uuid),
            "q": texte_cherche,
            "liste_seulement": "1",
        },
    )

    contenu = reponse.content.decode()
    assert (
        f'data-testid="point-de-vente-ajout-article-{article_propose.uuid}"' in contenu
    )
    assert str(article_deja_dans_le_pv.uuid) not in contenu
    assert str(recharge.uuid) not in contenu
    assert str(article_hors_recherche.uuid) not in contenu
    assert "--mini-tuile-fond: #F59E0B" in contenu
    assert ">cookie<" in contenu
    assert snacks.name in contenu
    assert "TVA 10 %" in contenu
    # liste_seulement : pas d'en-tête de panneau / list only: no panel header
    assert 'data-testid="panel-close"' not in contenu
