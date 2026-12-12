"""
Panneau article de la caisse (clic long) : écrans du mode gérant.
/ POS article panel (long press): manager mode screens.

LOCALISATION : tests/pytest/test_panneau_article_mode_gerant.py

Ce qui est vérifié :
- sans mode gérant, la caisse ne branche pas le clic long, et le serveur refuse le
  panneau et tous ses écrans (Stock compris) ;
- Catégorie : changer, ou retirer la catégorie ;
- Points de vente : ajouter puis retirer l'article ;
- Tarifs : changer un montant (virgule acceptée), refuser un montant illisible,
  refuser le tarif d'un autre article ;
- Apparence : pastille (texte foncé calculé), couleur libre, couleur invalide, icône ;
- chaque modification demande à la caisse de recharger sa grille (HX-Trigger).

Lancement / Run:
    docker exec lespass_django poetry run pytest tests/pytest/test_panneau_article_mode_gerant.py -v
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

EVENEMENT_DE_RECHARGEMENT = "articleModifieDepuisLePanneau"


@pytest.fixture
def lieu(tenant):
    """
    Le lieu `lespass`, module caisse allumé EN MÉMOIRE (jamais sauvé).
    / The `lespass` venue, register module on in memory only.
    """
    with tenant_context(tenant):
        with configuration_modifiee(module_caisse=True):
            yield SimpleNamespace(tenant=tenant)


def creer_un_point_de_vente(nom):
    """Un point de vente visible, effacé au rollback.
    / A visible point of sale, rolled back."""
    return PointDeVente.objects.create(
        name=f"TEST_panneau {nom} {uuid.uuid4().hex[:6]}",
        comportement=PointDeVente.DIRECT,
        service_direct=True,
        hidden=False,
    )


def creer_un_article_avec_un_tarif():
    """Un article de caisse et un tarif à 2,00 €.
    / A POS article with a 2.00 € price."""
    article = Product.objects.create(
        name=f"TEST_panneau article {uuid.uuid4().hex[:6]}",
        methode_caisse=Product.VENTE,
        publish=True,
    )
    tarif = Price.objects.create(product=article, name="Pinte", prix=Decimal("2.00"))
    return article, tarif


def client_de_caisse(lieu, mode_gerant, points_de_vente=()):
    """
    Un terminal appairé, connecté, avec un responsable ouvert en session.
    / A paired terminal, logged in, with a manager opened in session.

    :param points_de_vente: points de vente que le responsable peut ouvrir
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


def url_du_panneau(article, suite):
    return f"/laboutik/article-panel/{article.uuid}/{suite}"


# --------------------------------------------------------------------------
# Mode gérant / Manager mode
# --------------------------------------------------------------------------


def test_sans_mode_gerant_la_caisse_ne_branche_pas_le_clic_long(lieu):
    """Hors mode gérant, la page de caisse ne charge pas longpress.js :
    un appui long reste un appui normal.
    / Outside manager mode, the POS page does not load longpress.js."""
    point_de_vente = creer_un_point_de_vente("comptoir")
    client = client_de_caisse(lieu, mode_gerant=False, points_de_vente=[point_de_vente])

    reponse = client.get(
        f"/laboutik/caisse/point_de_vente/?uuid_pv={point_de_vente.uuid}"
    )

    contenu = reponse.content.decode()
    assert reponse.status_code == 200
    assert "longpress.js" not in contenu
    assert "initLongPress(" not in contenu


def test_en_mode_gerant_la_caisse_branche_le_clic_long(lieu):
    """En mode gérant, la page de caisse charge longpress.js et l'initialise.
    / In manager mode, the POS page loads and starts longpress.js."""
    point_de_vente = creer_un_point_de_vente("comptoir")
    client = client_de_caisse(lieu, mode_gerant=True, points_de_vente=[point_de_vente])

    reponse = client.get(
        f"/laboutik/caisse/point_de_vente/?uuid_pv={point_de_vente.uuid}"
    )

    contenu = reponse.content.decode()
    assert "longpress.js" in contenu
    assert "initLongPress(" in contenu


def test_en_mode_gerant_les_boutons_du_menu_ouvrent_les_ecrans(lieu):
    """En mode gérant, le bouton Tarifs charge l'écran des tarifs.
    / In manager mode, the Prices button loads the prices screen."""
    article, _tarif = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.get(url_du_panneau(article, "panel/"))

    assert f'hx-get="/laboutik/article-panel/{article.uuid}/tarifs/"' in (
        reponse.content.decode()
    )


@pytest.mark.parametrize(
    "methode, suite",
    [
        ("get", "panel/"),
        ("get", "stock/"),
        ("post", "stock/reception/"),
        ("post", "stock/toggle-bloquant/"),
        ("get", "categorie/"),
        ("get", "points-de-vente/"),
        ("get", "tarifs/"),
        ("get", "apparence/"),
        ("post", "categorie/"),
        ("post", "apparence/couleur/"),
        ("post", "apparence/icone/"),
    ],
)
def test_sans_mode_gerant_le_serveur_refuse_les_ecrans(lieu, methode, suite):
    """Une requête forgée hors mode gérant reçoit 403.
    / A forged request outside manager mode gets 403."""
    article, _tarif = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=False)

    reponse = getattr(client, methode)(url_du_panneau(article, suite))

    assert reponse.status_code == 403


# --------------------------------------------------------------------------
# Catégorie / Category
# --------------------------------------------------------------------------


def test_changer_la_categorie_enregistre_et_recharge_la_grille(lieu):
    """Un appui sur une catégorie la donne à l'article.
    / Tapping a category assigns it to the article."""
    article, _tarif = creer_un_article_avec_un_tarif()
    categorie = CategorieProduct.objects.create(name="TEST_panneau Softs")
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.post(
        url_du_panneau(article, "categorie/"), {"categorie_uuid": str(categorie.uuid)}
    )

    article.refresh_from_db()
    assert article.categorie_pos_id == categorie.uuid
    assert reponse.headers["HX-Trigger"] == EVENEMENT_DE_RECHARGEMENT


def test_sans_categorie_retire_la_categorie(lieu):
    """« Sans catégorie » (valeur vide) retire la catégorie.
    / "No category" (empty value) removes the category."""
    article, _tarif = creer_un_article_avec_un_tarif()
    article.categorie_pos = CategorieProduct.objects.create(name="TEST_panneau Bières")
    article.save()
    client = client_de_caisse(lieu, mode_gerant=True)

    client.post(url_du_panneau(article, "categorie/"), {"categorie_uuid": ""})

    article.refresh_from_db()
    assert article.categorie_pos is None


# --------------------------------------------------------------------------
# Points de vente / Points of sale
# --------------------------------------------------------------------------


def test_un_appui_ajoute_puis_un_second_retire_l_article_du_point_de_vente(lieu):
    """L'interrupteur bascule : ajout, puis retrait.
    / The switch toggles: add, then remove."""
    article, _tarif = creer_un_article_avec_un_tarif()
    point_de_vente = creer_un_point_de_vente("bar")
    client = client_de_caisse(lieu, mode_gerant=True)
    url_de_l_interrupteur = url_du_panneau(
        article, f"points-de-vente/{point_de_vente.uuid}/"
    )

    client.post(url_de_l_interrupteur)
    assert point_de_vente.products.filter(uuid=article.uuid).exists()

    client.post(url_de_l_interrupteur)
    assert not point_de_vente.products.filter(uuid=article.uuid).exists()


# --------------------------------------------------------------------------
# Tarifs / Prices
# --------------------------------------------------------------------------


def test_changer_un_tarif_accepte_la_virgule(lieu):
    """« 3,50 » devient 3.50 en base, et la grille se recharge.
    / "3,50" becomes 3.50 in the database; the grid reloads."""
    article, tarif = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.post(
        url_du_panneau(article, f"tarifs/{tarif.uuid}/"), {"prix": "3,50"}
    )

    tarif.refresh_from_db()
    assert tarif.prix == Decimal("3.50")
    assert reponse.headers["HX-Trigger"] == EVENEMENT_DE_RECHARGEMENT


def test_un_montant_illisible_ne_change_pas_le_tarif(lieu):
    """« abc » est refusé : le tarif reste à 2,00, pas de rechargement.
    / "abc" is refused: the price stays at 2.00, no reload."""
    article, tarif = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.post(
        url_du_panneau(article, f"tarifs/{tarif.uuid}/"), {"prix": "abc"}
    )

    tarif.refresh_from_db()
    assert tarif.prix == Decimal("2.00")
    assert "HX-Trigger" not in reponse.headers
    assert 'data-testid="panel-feedback-error"' in reponse.content.decode()


def test_le_tarif_d_un_autre_article_est_refuse(lieu):
    """L'URL d'un article ne peut pas modifier le tarif d'un autre article.
    / One article's URL cannot change another article's price."""
    article, _tarif = creer_un_article_avec_un_tarif()
    _autre_article, tarif_de_l_autre_article = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.post(
        url_du_panneau(article, f"tarifs/{tarif_de_l_autre_article.uuid}/"),
        {"prix": "9"},
    )

    tarif_de_l_autre_article.refresh_from_db()
    assert reponse.status_code == 404
    assert tarif_de_l_autre_article.prix == Decimal("2.00")


# --------------------------------------------------------------------------
# Apparence / Appearance
# --------------------------------------------------------------------------


def test_une_pastille_pastel_met_le_texte_en_fonce(lieu):
    """Pastille de la palette de l'admin : fond enregistré, texte foncé calculé.
    / Admin palette swatch: background saved, dark text computed."""
    article, _tarif = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=True)

    client.post(
        url_du_panneau(article, "apparence/couleur/"), {"couleur_fond_pos": "#a1d9fe"}
    )

    article.refresh_from_db()
    assert article.couleur_fond_pos == "#a1d9fe"
    assert article.couleur_texte_pos == "#1a1a1a"


def test_la_couleur_libre_enregistre_le_fond_et_le_texte(lieu):
    """Sélecteur libre : le fond et le texte envoyés sont gardés tels quels.
    / Free picker: posted background and text are kept."""
    article, _tarif = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=True)

    client.post(
        url_du_panneau(article, "apparence/couleur/"),
        {"couleur_fond_pos": "#1F2937", "couleur_texte_pos": "#FFFFFF"},
    )

    article.refresh_from_db()
    assert article.couleur_fond_pos == "#1f2937"
    assert article.couleur_texte_pos == "#ffffff"


def test_une_couleur_invalide_est_refusee(lieu):
    """Une couleur hors format #rrggbb n'est jamais écrite dans le CSS de la caisse.
    / A non-#rrggbb color is never written into the POS CSS."""
    article, _tarif = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.post(
        url_du_panneau(article, "apparence/couleur/"),
        {"couleur_fond_pos": "red;}body{display:none"},
    )

    article.refresh_from_db()
    assert article.couleur_fond_pos is None
    assert "HX-Trigger" not in reponse.headers


def test_une_icone_de_la_liste_est_enregistree(lieu):
    """Une icône de la liste ICON_POS de l'admin est gardée.
    / An icon from the admin's ICON_POS list is saved."""
    article, _tarif = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=True)

    client.post(url_du_panneau(article, "apparence/icone/"), {"icon_pos": "sports_bar"})

    article.refresh_from_db()
    assert article.icon_pos == "sports_bar"


def test_une_icone_inconnue_est_refusee(lieu):
    """Un nom hors de la liste ICON_POS n'est pas enregistré.
    / A name outside ICON_POS is not saved."""
    article, _tarif = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=True)

    client.post(
        url_du_panneau(article, "apparence/icone/"), {"icon_pos": "pas_une_icone"}
    )

    article.refresh_from_db()
    assert not article.icon_pos


def test_l_ecran_apparence_propose_la_palette_et_les_icones_de_l_admin(lieu):
    """L'écran Apparence affiche les pastilles et les icônes de l'admin.
    / The Appearance screen shows the admin swatches and icons."""
    article, _tarif = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.get(url_du_panneau(article, "apparence/"))

    contenu = reponse.content.decode()
    assert 'data-testid="panel-pastille-a1d9fe"' in contenu
    assert 'data-testid="panel-icone-sports_bar"' in contenu
    assert 'data-testid="panel-couleur-libre-fond"' in contenu


def test_sans_mode_gerant_un_tarif_ne_peut_pas_etre_modifie(lieu):
    """POST forgé sur un tarif hors mode gérant : 403, prix inchangé.
    / Forged POST on a price outside manager mode: 403, price unchanged."""
    article, tarif = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=False)

    reponse = client.post(
        url_du_panneau(article, f"tarifs/{tarif.uuid}/"), {"prix": "9"}
    )

    tarif.refresh_from_db()
    assert reponse.status_code == 403
    assert tarif.prix == Decimal("2.00")


def test_sans_mode_gerant_un_point_de_vente_ne_peut_pas_etre_bascule(lieu):
    """POST forgé sur un point de vente hors mode gérant : 403, rien n'est ajouté.
    / Forged POST on a point of sale outside manager mode: 403, nothing added."""
    article, _tarif = creer_un_article_avec_un_tarif()
    point_de_vente = creer_un_point_de_vente("terrasse")
    client = client_de_caisse(lieu, mode_gerant=False)

    reponse = client.post(
        url_du_panneau(article, f"points-de-vente/{point_de_vente.uuid}/")
    )

    assert reponse.status_code == 403
    assert not point_de_vente.products.filter(uuid=article.uuid).exists()


def test_un_tarif_reserve_a_la_vente_en_ligne_ne_se_modifie_pas(lieu):
    """Un tarif à validation manuelle n'est pas vendu en caisse : 404, prix inchangé.
    / A manual-validation price is not sold at the POS: 404, price unchanged."""
    article, tarif = creer_un_article_avec_un_tarif()
    tarif.manual_validation = True
    tarif.save()
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.post(
        url_du_panneau(article, f"tarifs/{tarif.uuid}/"), {"prix": "9"}
    )

    tarif.refresh_from_db()
    assert reponse.status_code == 404
    assert tarif.prix == Decimal("2.00")


def test_une_categorie_introuvable_affiche_le_message_du_serializer(lieu):
    """Un UUID de catégorie inconnu : message d'erreur, catégorie inchangée.
    / Unknown category UUID: error message, category unchanged."""
    article, _tarif = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.post(
        url_du_panneau(article, "categorie/"), {"categorie_uuid": str(uuid.uuid4())}
    )

    article.refresh_from_db()
    assert article.categorie_pos is None
    assert "Catégorie introuvable." in reponse.content.decode()


def test_une_categorie_sans_couleur_donne_la_couleur_par_defaut(lieu):
    """Catégorie sans couleur : l'aperçu et le sélecteur libre prennent la couleur
    par défaut de la caisse, jamais « None ».
    / Category without color: preview and picker use the POS default, never "None"."""
    article, _tarif = creer_un_article_avec_un_tarif()
    article.categorie_pos = CategorieProduct.objects.create(
        name="TEST_panneau sans couleur"
    )
    article.save()
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.get(url_du_panneau(article, "apparence/"))

    contenu = reponse.content.decode()
    assert "None" not in contenu
    assert 'value="#17a2b8"' in contenu
