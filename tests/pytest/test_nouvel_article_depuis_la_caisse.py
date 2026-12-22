"""
Mode édition : créer un article depuis la caisse (« Ajouter à <point de vente> »).
/ Edit mode: create an article from the POS.

LOCALISATION : tests/pytest/test_nouvel_article_depuis_la_caisse.py
SPEC : TECH_DOC/SESSIONS/MODE_EDITION_CAISSE/CHANTIER-07-nouvel-article.md

Ce qui est vérifié :
- sans mode gérant : 403 ; point de vente interdit au responsable : 404 ;
- l'article créé est un article de vente, avec la TVA de sa catégorie, un tarif
  vendable en caisse, la dernière place, et il est dans le point de vente ;
- prix d'achat : euros saisis, centimes enregistrés ; vide = 0 ;
- une saisie fausse ne crée rien et garde les valeurs déjà saisies ;
- un nom déjà pris est refusé, sauf si l'article qui le porte est archivé.

Lancement / Run:
    docker exec lespass_django poetry run pytest tests/pytest/test_nouvel_article_depuis_la_caisse.py -v
"""

import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.contrib.admin.models import ADDITION, LogEntry
from django.db.models import Max
from django_tenants.utils import tenant_context

from AuthBillet.models import TibilletUser
from BaseBillet.models import CategorieProduct, Product, Tva
from fabriques_panier import client_connecte, configuration_modifiee
from fabriques_responsable_caisse import (
    creer_un_responsable_de_caisse,
    ouvrir_la_caisse_en_session,
)
from laboutik.models import PointDeVente
from laboutik.views import _tarifs_vendables_a_la_caisse

pytestmark = pytest.mark.django_db

EVENEMENT_DE_RECHARGEMENT = "articleModifieDepuisLePanneau"
URL_NOUVEL_ARTICLE = "/laboutik/mode-edition/articles/nouveau/"
COULEUR_PASTEL_INCONNUE = "#123456"


@pytest.fixture
def lieu(tenant):
    """
    Le lieu `lespass`, module caisse allumé EN MÉMOIRE (jamais sauvé), avec un
    point de vente et une catégorie à 10 % de TVA.
    / The `lespass` venue, with a point of sale and a 10 % VAT category.
    """
    with tenant_context(tenant):
        with configuration_modifiee(module_caisse=True):
            identifiant = uuid.uuid4().hex[:6]
            tva_10, _created = Tva.objects.get_or_create(tva_rate=Decimal("10.00"))
            categorie = CategorieProduct.objects.create(
                name=f"TEST_nouvel_article softs {identifiant}", tva=tva_10
            )
            point_de_vente = PointDeVente.objects.create(
                name=f"TEST_nouvel_article pv {identifiant}",
                comportement=PointDeVente.DIRECT,
                service_direct=True,
                hidden=False,
            )
            yield SimpleNamespace(
                tenant=tenant,
                tva_10=tva_10,
                categorie=categorie,
                point_de_vente=point_de_vente,
                nom_libre=f"TEST_nouvel_article limonade {identifiant}",
            )


def client_de_caisse(lieu, mode_gerant=True):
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
        points_de_vente=[lieu.point_de_vente], edit_mode=mode_gerant
    )
    ouvrir_la_caisse_en_session(client, responsable)
    return client


def saisie_correcte(lieu, **champs_changes):
    """Les champs que le formulaire envoie. / The fields the form posts."""
    champs = {
        "uuid_pv": str(lieu.point_de_vente.uuid),
        "name": lieu.nom_libre,
        "prix": "3,50",
        "prix_achat": "",
        "categorie_uuid": str(lieu.categorie.uuid),
        "couleur_fond_pos": "",
        "icon_pos": "",
    }
    champs.update(champs_changes)
    return champs


# --------------------------------------------------------------------------
# Droits / Rights
# --------------------------------------------------------------------------


def test_sans_mode_gerant_la_creation_est_refusee(lieu):
    """Hors mode gérant : GET et POST → 403, aucun article.
    / Outside manager mode: 403, no article."""
    client = client_de_caisse(lieu, mode_gerant=False)

    reponse_get = client.get(
        URL_NOUVEL_ARTICLE, {"uuid_pv": str(lieu.point_de_vente.uuid)}
    )
    reponse_post = client.post(URL_NOUVEL_ARTICLE, saisie_correcte(lieu))

    assert reponse_get.status_code == 403
    assert reponse_post.status_code == 403
    assert not Product.objects.filter(name=lieu.nom_libre).exists()


def test_un_point_de_vente_interdit_donne_404(lieu):
    """Un PV que le responsable ne peut pas ouvrir → 404, aucun article.
    / A POS the manager cannot open → 404, no article."""
    point_de_vente_interdit = PointDeVente.objects.create(
        name=f"TEST_nouvel_article interdit {uuid.uuid4().hex[:6]}",
        comportement=PointDeVente.DIRECT,
    )
    client = client_de_caisse(lieu)

    reponse = client.post(
        URL_NOUVEL_ARTICLE,
        saisie_correcte(lieu, uuid_pv=str(point_de_vente_interdit.uuid)),
    )

    assert reponse.status_code == 404
    assert not Product.objects.filter(name=lieu.nom_libre).exists()


# --------------------------------------------------------------------------
# Formulaire / Form
# --------------------------------------------------------------------------


def test_l_ecran_d_ajout_propose_de_creer_un_article(lieu):
    """L'écran « Ajouter à… » a le bouton « Créer un nouvel article ».
    / The "Add to..." screen has the "Create a new article" button."""
    client = client_de_caisse(lieu)

    reponse = client.get(
        "/laboutik/mode-edition/articles/", {"uuid_pv": str(lieu.point_de_vente.uuid)}
    )

    assert 'data-testid="nouvel-article-ouvrir"' in reponse.content.decode()


def test_le_formulaire_reprend_la_recherche_et_montre_la_tva_des_categories(lieu):
    """Le texte recherché devient le nom proposé ; chaque catégorie montre sa TVA.
    / The searched text becomes the name; categories show their VAT."""
    client = client_de_caisse(lieu)

    reponse = client.get(
        URL_NOUVEL_ARTICLE,
        {"uuid_pv": str(lieu.point_de_vente.uuid), "q": "Limonade"},
    )

    contenu = reponse.content.decode()
    assert reponse.status_code == 200
    assert 'value="Limonade"' in contenu
    assert lieu.categorie.name in contenu
    assert "TVA 10 %" in contenu


# --------------------------------------------------------------------------
# Créer / Create
# --------------------------------------------------------------------------


def test_l_article_cree_est_complet_et_vendable(lieu):
    """
    Un seul envoi crée l'article de vente, son tarif et sa présence au point de
    vente. Il prend la TVA de sa catégorie et la dernière place.
    / One post creates the sale article, its price and its POS membership.
    """
    from Administration.admin.products import codes_de_la_palette_pastel_caisse

    couleur_pastel = codes_de_la_palette_pastel_caisse()[0]
    # Un article est placé loin derrière les autres : « dernière place » veut dire
    # après lui, pas « nombre d'articles + 1 » (valeur du signal post_save_Product).
    # / One item sits far behind: "last" means after it, not "item count + 1".
    poids_du_dernier = Product.objects.aggregate(plus_grand=Max("poids"))["plus_grand"]
    plus_grand_poids_avant = poids_du_dernier + 50
    Product.objects.create(
        name=f"{lieu.nom_libre} dernier",
        methode_caisse=Product.VENTE,
        poids=plus_grand_poids_avant,
    )
    client = client_de_caisse(lieu)

    reponse = client.post(
        URL_NOUVEL_ARTICLE,
        saisie_correcte(
            lieu,
            prix_achat="1,25",
            couleur_fond_pos=couleur_pastel,
            icon_pos="local_bar",
        ),
    )

    assert reponse.status_code == 200
    assert reponse["HX-Trigger"] == EVENEMENT_DE_RECHARGEMENT
    # Retour à l'écran d'ajout, avec le message. / Back to the add screen.
    contenu = reponse.content.decode()
    assert 'data-testid="point-de-vente-ajout-article"' in contenu
    assert 'data-testid="panel-feedback-success"' in contenu

    article = Product.objects.get(name=lieu.nom_libre)
    assert article.methode_caisse == Product.VENTE
    assert article.categorie_article == Product.NONE
    assert article.categorie_pos == lieu.categorie
    assert article.tva == lieu.tva_10
    assert article.prix_achat == 125
    assert article.couleur_fond_pos == couleur_pastel
    assert article.couleur_texte_pos == "#1a1a1a"
    assert article.icon_pos == "local_bar"
    assert article.poids == plus_grand_poids_avant + 1
    assert lieu.point_de_vente.products.filter(uuid=article.uuid).exists()

    tarifs_vendables = list(_tarifs_vendables_a_la_caisse().filter(product=article))
    assert len(tarifs_vendables) == 1
    assert tarifs_vendables[0].prix == Decimal("3.50")
    assert tarifs_vendables[0].name == "3,50 €"

    assert LogEntry.objects.filter(
        object_id=str(article.pk), action_flag=ADDITION
    ).exists()


def test_sans_prix_d_achat_ni_apparence_l_article_suit_sa_categorie(lieu):
    """Prix d'achat vide = 0 (inconnu) ; couleur et icône vides = la catégorie.
    / Empty purchase price = 0; empty color and icon = the category's."""
    client = client_de_caisse(lieu)

    client.post(URL_NOUVEL_ARTICLE, saisie_correcte(lieu))

    article = Product.objects.get(name=lieu.nom_libre)
    assert article.prix_achat == 0
    assert article.couleur_fond_pos is None
    assert article.couleur_texte_pos is None
    assert article.icon_pos is None


def test_une_categorie_sans_tva_donne_un_article_sans_tva(lieu):
    """Catégorie sans TVA : l'article n'en a pas, la vente prendra celle du lieu.
    / Category without VAT: none on the article, the venue rate applies."""
    CategorieProduct.objects.filter(pk=lieu.categorie.pk).update(tva=None)
    client = client_de_caisse(lieu)

    client.post(URL_NOUVEL_ARTICLE, saisie_correcte(lieu))

    assert Product.objects.get(name=lieu.nom_libre).tva is None


# --------------------------------------------------------------------------
# Refuser / Refuse
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "champ, valeur, message_attendu",
    [
        ("name", "   ", "Donnez un nom"),
        ("prix", "abc", "Montant invalide"),
        ("prix", "", "Saisissez un montant"),
        ("prix_achat", "abc", "achat : Montant invalide"),
        ("prix_achat", "-1", "achat : Le montant ne peut pas être négatif"),
        ("categorie_uuid", "", "Choisissez une catégorie."),
        ("categorie_uuid", "pas-un-uuid", "Choisissez une catégorie."),
        ("categorie_uuid", str(uuid.uuid4()), "Catégorie introuvable."),
        ("couleur_fond_pos", COULEUR_PASTEL_INCONNUE, "Couleur inconnue."),
        ("icon_pos", "icone_inconnue", "Icône inconnue."),
    ],
)
def test_une_saisie_fausse_ne_cree_rien(lieu, champ, valeur, message_attendu):
    """Le formulaire revient avec le message et les autres valeurs saisies.
    / The form comes back with the message and the other typed values."""
    nombre_d_articles_avant = Product.objects.count()
    client = client_de_caisse(lieu)

    reponse = client.post(URL_NOUVEL_ARTICLE, saisie_correcte(lieu, **{champ: valeur}))

    contenu = reponse.content.decode()
    assert reponse.status_code == 200
    assert "HX-Trigger" not in reponse
    assert message_attendu in contenu
    assert 'data-testid="nouvel-article-formulaire"' in contenu
    if champ != "name":
        assert f'value="{lieu.nom_libre}"' in contenu
    if champ != "prix":
        assert 'value="3,50"' in contenu
    assert Product.objects.count() == nombre_d_articles_avant


def test_sans_categorie_envoyee_la_creation_est_refusee(lieu):
    """Aucune catégorie touchée : le navigateur n'envoie pas le champ.
    / No category picked: the browser does not send the field."""
    champs = saisie_correcte(lieu)
    del champs["categorie_uuid"]
    client = client_de_caisse(lieu)

    reponse = client.post(URL_NOUVEL_ARTICLE, champs)

    assert "Choisissez une catégorie." in reponse.content.decode()
    assert not Product.objects.filter(name=lieu.nom_libre).exists()


@pytest.mark.parametrize("ancien_article_archive", [False, True])
def test_un_nom_deja_pris_est_refuse_sauf_si_l_article_est_archive(
    lieu, ancien_article_archive
):
    """Même nom, majuscules ignorées : refusé. Un article archivé libère son nom.
    / Same name, case-insensitive: refused. An archived article frees its name."""
    Product.objects.create(
        name=lieu.nom_libre.upper(),
        methode_caisse=Product.VENTE,
        archive=ancien_article_archive,
    )
    client = client_de_caisse(lieu)

    reponse = client.post(URL_NOUVEL_ARTICLE, saisie_correcte(lieu))

    article_cree = Product.objects.filter(name=lieu.nom_libre).exists()
    assert article_cree is ancien_article_archive
    message_de_refus = "Un article porte déjà ce nom."
    assert (message_de_refus in reponse.content.decode()) is not ancien_article_archive
