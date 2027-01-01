"""
Panneau article de la caisse (mode édition) : écrans du mode gérant.
/ POS article panel (edit mode): manager mode screens.

LOCALISATION : tests/pytest/test_panneau_article_mode_gerant.py

Ce qui est vérifié :
- sans mode gérant, la caisse ne propose pas le mode édition, et le serveur refuse le
  panneau et tous ses écrans (Stock compris) ;
- Catégorie : changer, ou retirer la catégorie ; la TVA de chaque catégorie est affichée ;
  une TVA différente demande de prendre ou garder la TVA (rien n'est changé avant) ;
- Menu : la fiche de l'article (mini-tuile, catégorie, TVA, compte) ; le bouton Stock montre ce qui
  reste, Catégorie son nom et sa TVA, Points de vente leurs noms ; pastille de stock des tuiles ;
- Points de vente : ajouter puis retirer l'article ;
- Tarifs : changer un montant (virgule acceptée), refuser un montant illisible,
  refuser le tarif d'un autre article ; créer un tarif en euros (fixe ou prix libre), au litre ou
  au kilo pour un article vendu au poids ou au volume (fût compris), prix libre alors refusé ;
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
from BaseBillet.models import CategorieProduct, Price, Product, Tva
from fabriques_panier import client_connecte, configuration_modifiee
from fabriques_responsable_caisse import (
    creer_un_responsable_de_caisse,
    ouvrir_la_caisse_en_session,
)
from inventaire.models import MouvementStock, Stock, UniteStock
from laboutik.models import CompteComptable, PointDeVente, ResponsableCaisse
from laboutik.plan_comptable_par_defaut import NOM_CATEGORIE_FINANCEMENT_PARTICIPATIF
from laboutik.session_caisse import CLE_SESSION_RESPONSABLE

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


def responsable_du_client(client):
    """Le responsable ouvert dans la session du client.
    / The manager opened in the client's session."""
    return ResponsableCaisse.objects.get(uuid=client.session[CLE_SESSION_RESPONSABLE])


def url_du_panneau(article, suite):
    return f"/laboutik/article-panel/{article.uuid}/{suite}"


# --------------------------------------------------------------------------
# Mode gérant / Manager mode
# --------------------------------------------------------------------------


def test_sans_mode_gerant_la_caisse_ne_propose_pas_le_mode_edition(lieu):
    """Hors mode gérant, la page de caisse n'a ni bouton « Modifier », ni
    SortableJS, ni mode_edition.js : un toucher reste un ajout au panier.
    / Outside manager mode: no "Modifier" button, no SortableJS, no edit mode."""
    point_de_vente = creer_un_point_de_vente("comptoir")
    client = client_de_caisse(lieu, mode_gerant=False, points_de_vente=[point_de_vente])

    reponse = client.get(
        f"/laboutik/caisse/point_de_vente/?uuid_pv={point_de_vente.uuid}"
    )

    contenu = reponse.content.decode()
    assert reponse.status_code == 200
    assert 'data-testid="caisse-bouton-modifier"' not in contenu
    assert "Sortable.min.js" not in contenu
    assert "mode_edition.js" not in contenu
    # longpress.js sert seulement au bouton « moins » du ticket (addition.js).
    # Les tuiles n'ont pas d'appui long : aucun initLongPress( dans la page.
    # / longpress.js only serves the ticket "-" button; tiles have no long press.
    assert "initLongPress(" not in contenu


def test_l_ecran_restaurant_n_a_pas_d_appui_long_sur_les_tuiles(lieu):
    """Un point de vente avec tables affiche l'écran restaurant. Ses tuiles n'ont
    pas d'appui long non plus : aucun initLongPress( dans la page.
    Sinon longpress.js avalerait le clic, et un appui long n'ajouterait rien.
    / The restaurant screen (tables) has no long press on tiles either."""
    point_de_vente = creer_un_point_de_vente("restaurant")
    point_de_vente.comportement = PointDeVente.RESTAURANT
    point_de_vente.save(update_fields=["comportement"])
    client = client_de_caisse(lieu, mode_gerant=True, points_de_vente=[point_de_vente])

    reponse = client.get(
        f"/laboutik/caisse/point_de_vente/?uuid_pv={point_de_vente.uuid}"
    )

    contenu = reponse.content.decode()
    assert reponse.status_code == 200
    # La grille des tables prouve que c'est bien l'écran restaurant.
    # / The table grid proves this is the restaurant screen.
    assert 'data-testid="resto-tables-screen"' in contenu
    assert "js/longpress.js" in contenu
    assert "initLongPress(" not in contenu


def creer_un_point_de_vente_restaurant():
    """Un point de vente avec tables (type Restaurant).
    / A point of sale with tables (Restaurant type)."""
    point_de_vente = creer_un_point_de_vente("restaurant")
    point_de_vente.comportement = PointDeVente.RESTAURANT
    point_de_vente.save(update_fields=["comportement"])
    return point_de_vente


def test_en_mode_gerant_l_ecran_restaurant_propose_le_mode_edition(lieu):
    """L'écran restaurant est le même gabarit que le service direct. En mode
    gérant, il charge donc tout le mode édition : bouton « Modifier », bandeau,
    SortableJS, mode_edition.js et la tuile « + ». Sans mode_edition.js, la
    tuile « + » lèverait « ouvrirLAjoutDArticle is not defined ».
    / The restaurant screen loads the whole edit mode in manager mode."""
    point_de_vente = creer_un_point_de_vente_restaurant()
    client = client_de_caisse(lieu, mode_gerant=True, points_de_vente=[point_de_vente])

    reponse = client.get(
        f"/laboutik/caisse/point_de_vente/?uuid_pv={point_de_vente.uuid}"
    )

    contenu = reponse.content.decode()
    assert reponse.status_code == 200
    assert 'data-testid="resto-tables-screen"' in contenu
    assert 'data-testid="caisse-bouton-modifier"' in contenu
    assert 'data-testid="caisse-bandeau-mode-edition"' in contenu
    assert 'data-testid="categorie-tuile-ajouter"' in contenu
    assert "js/ext/Sortable.min.js" in contenu
    assert "js/mode_edition.js" in contenu
    assert "css/mode_edition.css" in contenu
    # Le marqueur qui recharge la grille quand un article change.
    # / The marker that reloads the grid when an article changes.
    assert 'data-testid="caisse-articles-modifies"' in contenu


def test_sans_mode_gerant_l_ecran_restaurant_n_a_pas_le_mode_edition(lieu):
    """Hors mode gérant, l'écran restaurant n'a rien du mode édition. Le marqueur
    « articles modifiés » et la zone des alertes d'impression restent présents.
    / Outside manager mode: no edit mode, but the shared markers stay."""
    point_de_vente = creer_un_point_de_vente_restaurant()
    client = client_de_caisse(lieu, mode_gerant=False, points_de_vente=[point_de_vente])

    reponse = client.get(
        f"/laboutik/caisse/point_de_vente/?uuid_pv={point_de_vente.uuid}"
    )

    contenu = reponse.content.decode()
    assert reponse.status_code == 200
    assert 'data-testid="resto-tables-screen"' in contenu
    assert 'data-testid="caisse-bouton-modifier"' not in contenu
    assert 'data-testid="categorie-tuile-ajouter"' not in contenu
    assert "mode_edition.js" not in contenu
    assert 'data-testid="caisse-articles-modifies"' in contenu
    assert 'data-testid="resto-alerte-impression"' in contenu
    assert "css/alerte_impression.css" in contenu


def test_le_service_direct_n_a_ni_grille_des_tables_ni_css_restaurant(lieu):
    """En service direct, pas de grille des tables ni de restaurant_interface.css :
    sa mise en page ne change pas. La zone des alertes d'impression est là :
    toutes les caisses du lieu reçoivent l'alerte.
    / Direct service: no table grid, no restaurant CSS, but the printing alert area."""
    point_de_vente = creer_un_point_de_vente("comptoir")
    client = client_de_caisse(lieu, mode_gerant=False, points_de_vente=[point_de_vente])

    reponse = client.get(
        f"/laboutik/caisse/point_de_vente/?uuid_pv={point_de_vente.uuid}"
    )

    contenu = reponse.content.decode()
    assert reponse.status_code == 200
    assert 'data-testid="resto-tables-screen"' not in contenu
    assert "css/restaurant_interface.css" not in contenu
    assert 'data-testid="resto-alerte-impression"' in contenu
    assert "css/alerte_impression.css" in contenu


def test_en_mode_gerant_la_caisse_propose_le_mode_edition(lieu):
    """En mode gérant, la page de caisse a le bouton « Modifier » (grand et petit
    écran), le bandeau, SortableJS et mode_edition.js. Le clic long n'existe plus.
    / In manager mode: "Modifier" buttons, banner, SortableJS, edit mode script."""
    point_de_vente = creer_un_point_de_vente("comptoir")
    client = client_de_caisse(lieu, mode_gerant=True, points_de_vente=[point_de_vente])

    reponse = client.get(
        f"/laboutik/caisse/point_de_vente/?uuid_pv={point_de_vente.uuid}"
    )

    contenu = reponse.content.decode()
    assert 'data-testid="caisse-bouton-modifier"' in contenu
    assert 'data-testid="caisse-bouton-modifier-petit-ecran"' in contenu
    assert 'data-testid="caisse-bandeau-mode-edition"' in contenu
    assert "js/ext/Sortable.min.js" in contenu
    assert "js/mode_edition.js" in contenu
    # Appui long seulement sur le bouton « moins » (addition.js), pas sur les tuiles.
    # / Long press only on the ticket "-" button, not on tiles.
    assert "initLongPress(" not in contenu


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
        ("get", "categorie/nouvelle/"),
        ("post", "categorie/nouvelle/"),
        ("get", "points-de-vente/nouveau/"),
        ("post", "points-de-vente/nouveau/"),
        ("get", "stock/"),
        ("post", "stock/reception/"),
        ("post", "stock/toggle-bloquant/"),
        ("get", "stock/suivi/arreter/"),
        ("get", "stock/suivi/activer/"),
        ("post", "stock/suivi/arreter/"),
        ("post", "stock/suivi/reprendre/"),
        ("post", "stock/suivi/commencer/"),
        ("get", "categorie/"),
        ("get", "points-de-vente/"),
        ("get", "tarifs/"),
        ("post", "tarifs/"),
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
# Interrupteur « Suivre le stock » / Stock tracking switch
# --------------------------------------------------------------------------


def creer_un_stock(article, quantite=5, unite=UniteStock.UN, actif=True):
    """Un stock pour l'article, vente hors stock autorisée.
    / A stock for the article, out-of-stock sale allowed."""
    return Stock.objects.create(
        product=article,
        quantite=quantite,
        unite=unite,
        autoriser_vente_hors_stock=True,
        actif=actif,
    )


def test_le_bouton_stock_montre_ce_qui_reste(lieu):
    """Stock suivi : le bouton Stock du menu montre « Reste 5 ». Sous le seuil
    d'alerte, il prend la couleur d'alerte des tuiles. Non suivi : « non suivi ».
    / Tracked stock: the Stock button shows what is left; alert color when low."""
    article, _tarif = creer_un_article_avec_un_tarif()
    stock = creer_un_stock(article, quantite=5)
    article_sans_stock, _tarif = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=True)

    menu = client.get(url_du_panneau(article, "panel/")).content.decode()
    stock.seuil_alerte = 10
    stock.save(update_fields=["seuil_alerte"])
    menu_en_alerte = client.get(url_du_panneau(article, "panel/")).content.decode()
    menu_sans_stock = client.get(
        url_du_panneau(article_sans_stock, "panel/")
    ).content.decode()

    debut = menu.index('data-testid="panel-btn-stock-restant"')
    assert "Reste 5" in menu[debut : menu.index("</span>", debut)]
    assert "article-stock-badge-alerte" not in menu
    assert "article-stock-badge-alerte" in menu_en_alerte
    assert 'data-testid="panel-btn-stock-non-suivi"' in menu_sans_stock


def test_les_boutons_categorie_et_points_de_vente_montrent_leurs_infos(lieu):
    """Catégorie : son nom et sa TVA. Points de vente : leurs noms, ou « Aucun
    point de vente ». / Category: name and VAT. Points of sale: names or none."""
    tva_dix, _created = Tva.objects.get_or_create(tva_rate=Decimal("10.00"))
    categorie = CategorieProduct.objects.create(
        name=f"TEST_panneau Softs {uuid.uuid4().hex[:6]}", tva=tva_dix
    )
    article, _tarif = creer_un_article_avec_un_tarif()
    article.categorie_pos = categorie
    article.save(update_fields=["categorie_pos"])
    point_de_vente = creer_un_point_de_vente("menu")
    point_de_vente.products.add(article)
    article_sans_point_de_vente, _tarif = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=True)

    menu = client.get(url_du_panneau(article, "panel/")).content.decode()
    menu_sans_point_de_vente = client.get(
        url_du_panneau(article_sans_point_de_vente, "panel/")
    ).content.decode()

    debut = menu.index('data-testid="panel-btn-categorie-detail"')
    detail_categorie = menu[debut : menu.index("</span>\n        </span>", debut)]
    assert categorie.name in detail_categorie
    assert "TVA 10 %" in detail_categorie
    debut = menu.index('data-testid="panel-btn-pdv-detail"')
    assert point_de_vente.name in menu[debut : menu.index("</span>", debut)]
    assert "Aucun point de vente" in menu_sans_point_de_vente


def test_en_mode_gerant_la_tuile_porte_la_pastille_de_stock(lieu):
    """Stock suivi au-dessus du seuil : en mode gérant, la tuile porte la pastille
    de stock du mode édition (« 5 »). Hors mode gérant, non.
    / Manager mode: the tile carries the edit-mode stock badge."""
    article, _tarif = creer_un_article_avec_un_tarif()
    creer_un_stock(article, quantite=5)
    point_de_vente = creer_un_point_de_vente("stock")
    point_de_vente.products.add(article)
    url_de_la_caisse = f"/laboutik/caisse/point_de_vente/?uuid_pv={point_de_vente.uuid}"
    testid = f'data-testid="article-stock-edition-{article.uuid}"'

    client_gerant = client_de_caisse(lieu, mode_gerant=True, points_de_vente=[point_de_vente])
    client_vendeur = client_de_caisse(lieu, mode_gerant=False, points_de_vente=[point_de_vente])
    page_du_gerant = client_gerant.get(url_de_la_caisse).content.decode()
    page_du_vendeur = client_vendeur.get(url_de_la_caisse).content.decode()

    debut = page_du_gerant.index(testid)
    assert ">5</span>" in page_du_gerant[debut : page_du_gerant.index("</span>", debut) + 7]
    assert testid not in page_du_vendeur


def test_un_stock_suivi_montre_l_interrupteur_sur_on(lieu):
    """Stock suivi : l'écran Stock montre l'interrupteur sur ON, qui ouvre la
    confirmation.
    / Tracked stock: the switch is ON and opens the confirmation."""
    article, _tarif = creer_un_article_avec_un_tarif()
    creer_un_stock(article)
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.get(url_du_panneau(article, "stock/"))

    contenu = reponse.content.decode()
    assert 'role="switch"' in contenu
    assert 'aria-checked="true"' in contenu
    assert "stock/suivi/arreter/" in contenu


def test_la_confirmation_explique_les_consequences_du_off(lieu):
    """L'écran de confirmation cite la quantité qui sera figée, sans rien changer.
    / The confirmation screen shows the quantity that will be frozen, changes nothing."""
    article, _tarif = creer_un_article_avec_un_tarif()
    stock = creer_un_stock(article, quantite=12)
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.get(url_du_panneau(article, "stock/suivi/arreter/"))

    stock.refresh_from_db()
    contenu = reponse.content.decode()
    assert 'data-testid="stock-arreter-consequences"' in contenu
    assert "12" in contenu
    assert "les ventes ne décomptent plus le stock" in contenu
    assert stock.actif is True


def test_arreter_le_suivi_fige_la_quantite_sans_mouvement(lieu):
    """« Arrêter le suivi » : stock inactif, quantité figée, aucun mouvement, la
    grille se recharge et l'écran passe sur OFF.
    / Stop: inactive, quantity frozen, no movement, grid reloads, screen OFF."""
    article, _tarif = creer_un_article_avec_un_tarif()
    stock = creer_un_stock(article, quantite=12)
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.post(url_du_panneau(article, "stock/suivi/arreter/"))

    stock.refresh_from_db()
    assert stock.actif is False
    assert stock.quantite == 12
    assert MouvementStock.objects.filter(stock=stock).count() == 0
    assert reponse.headers["HX-Trigger"] == EVENEMENT_DE_RECHARGEMENT
    assert 'aria-checked="false"' in reponse.content.decode()


def test_un_stock_non_suivi_montre_le_off_et_refuse_les_operations(lieu):
    """
    Stock désactivé : le menu affiche « non suivi », l'écran Stock montre
    l'interrupteur sur OFF et la reprise. Les opérations et la bascule « vente hors
    stock » répondent 404 sans rien modifier (SPEC INVENTAIRE, D7).
    / Deactivated stock: OFF screen; operations answer 404, nothing changed.
    """
    article, _tarif = creer_un_article_avec_un_tarif()
    stock = creer_un_stock(article, actif=False)
    client = client_de_caisse(lieu, mode_gerant=True)

    menu_du_panneau = client.get(url_du_panneau(article, "panel/"))
    ecran_stock = client.get(url_du_panneau(article, "stock/"))
    reponse_de_la_reception = client.post(
        url_du_panneau(article, "stock/reception/"), {"quantite": "3", "motif": ""}
    )
    reponse_de_la_bascule = client.post(
        url_du_panneau(article, "stock/toggle-bloquant/")
    )

    stock.refresh_from_db()
    assert 'data-testid="panel-btn-stock-non-suivi"' in menu_du_panneau.content.decode()
    assert 'aria-checked="false"' in ecran_stock.content.decode()
    assert "stock/suivi/activer/" in ecran_stock.content.decode()
    assert reponse_de_la_reception.status_code == 404
    assert reponse_de_la_bascule.status_code == 404
    assert stock.quantite == 5
    assert stock.autoriser_vente_hors_stock is True
    assert MouvementStock.objects.filter(stock=stock).count() == 0


def test_l_ecran_off_n_a_qu_une_action_l_interrupteur(lieu):
    """Sur OFF, l'écran Stock montre l'interrupteur et l'explication, sans champ
    de quantité : la quantité se saisit sur l'écran de confirmation.
    / OFF screen: switch and explanation only, no quantity field."""
    article, _tarif = creer_un_article_avec_un_tarif()
    creer_un_stock(article, actif=False)
    client = client_de_caisse(lieu, mode_gerant=True)

    ecran_stock = client.get(url_du_panneau(article, "stock/"))

    contenu = ecran_stock.content.decode()
    assert 'name="quantite"' not in contenu
    assert 'data-testid="stock-btn-activer-suivi"' not in contenu


def test_le_retour_de_l_ecran_off_mene_au_menu_du_panneau(lieu):
    """« ← Retour » de l'écran OFF ramène au menu du panneau, pas à l'écran Stock.
    / The OFF screen's Back button goes to the panel menu."""
    article, _tarif = creer_un_article_avec_un_tarif()
    creer_un_stock(article, actif=False)
    client = client_de_caisse(lieu, mode_gerant=True)

    ecran_stock = client.get(url_du_panneau(article, "stock/"))

    contenu = ecran_stock.content.decode()
    position_du_retour = contenu.index('data-testid="panel-back"')
    debut_du_bouton = contenu.rindex("<button", 0, position_du_retour)
    bouton_retour = contenu[debut_du_bouton:position_du_retour]
    assert f"/laboutik/article-panel/{article.uuid}/panel/" in bouton_retour


def test_la_confirmation_du_on_demande_la_quantite_comptee(lieu):
    """L'interrupteur sur OFF ouvre la confirmation : quantité comptée, unités du
    stock, envoi vers la reprise, et « Annuler ».
    / The ON confirmation asks the counted quantity, posts to resume, can cancel."""
    article, _tarif = creer_un_article_avec_un_tarif()
    creer_un_stock(article, unite=UniteStock.GR, actif=False)
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.get(url_du_panneau(article, "stock/suivi/activer/"))

    contenu = reponse.content.decode()
    assert 'name="quantite"' in contenu
    assert 'data-testid="stock-unite-kg"' in contenu
    assert "stock/suivi/reprendre/" in contenu
    assert 'data-testid="stock-activer-annuler"' in contenu


def test_la_confirmation_du_on_d_un_stock_deja_suivi_repond_404(lieu):
    """Un stock déjà suivi n'a rien à allumer : la confirmation répond 404.
    / An already tracked stock has nothing to switch on: 404."""
    article, _tarif = creer_un_article_avec_un_tarif()
    creer_un_stock(article)
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.get(url_du_panneau(article, "stock/suivi/activer/"))

    assert reponse.status_code == 404


def test_reprendre_le_suivi_sans_quantite_est_refuse(lieu):
    """Reprendre sans quantité comptée : refusé, le stock reste inactif.
    / Resuming without a counted quantity is refused."""
    article, _tarif = creer_un_article_avec_un_tarif()
    stock = creer_un_stock(article, actif=False)
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.post(
        url_du_panneau(article, "stock/suivi/reprendre/"), {"quantite": ""}
    )

    stock.refresh_from_db()
    assert stock.actif is False
    assert "Saisissez la quantité comptée." in reponse.content.decode()


def test_reprendre_le_suivi_en_kilos_enregistre_un_ajustement(lieu):
    """Reprendre avec 1,5 kg sur un stock en grammes : suivi actif, 1500 g, un
    ajustement « Reprise du suivi » dans le journal.
    / Resuming with 1.5 kg: active, 1500 g, one "Reprise du suivi" adjustment."""
    article, _tarif = creer_un_article_avec_un_tarif()
    stock = creer_un_stock(article, quantite=200, unite=UniteStock.GR, actif=False)
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.post(
        url_du_panneau(article, "stock/suivi/reprendre/"),
        {"quantite": "1,5", "unite_choisie": "kg"},
    )

    stock.refresh_from_db()
    mouvements = MouvementStock.objects.filter(stock=stock)
    assert stock.actif is True
    assert stock.quantite == 1500
    assert mouvements.count() == 1
    assert mouvements.get().motif == "Reprise du suivi"
    assert reponse.headers["HX-Trigger"] == EVENEMENT_DE_RECHARGEMENT


def test_commencer_le_suivi_cree_le_stock_du_type_choisi(lieu):
    """Article sans stock, type Poids, 2 kg : un stock en grammes est créé, suivi,
    à 2000 g.
    / Article without stock, Weight type, 2 kg: a tracked gram stock at 2000 g."""
    article, _tarif = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=True)

    ecran_de_confirmation = client.get(url_du_panneau(article, "stock/suivi/activer/"))
    reponse = client.post(
        url_du_panneau(article, "stock/suivi/commencer/"),
        {"quantite": "2", "unite_du_stock": "GR", "unite_choisie": "kg"},
    )

    stock = Stock.objects.get(product=article)
    assert "stock/suivi/commencer/" in ecran_de_confirmation.content.decode()
    assert stock.actif is True
    assert stock.unite == UniteStock.GR
    assert stock.quantite == 2000
    assert reponse.headers["HX-Trigger"] == EVENEMENT_DE_RECHARGEMENT


def test_commencer_le_suivi_sans_type_est_refuse(lieu):
    """Commencer sans type de stock : refusé, aucun stock créé.
    / Starting without a stock type is refused, no stock created."""
    article, _tarif = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.post(
        url_du_panneau(article, "stock/suivi/commencer/"), {"quantite": "3"}
    )

    assert not Stock.objects.filter(product=article).exists()
    assert "Choisissez le type de stock : unité, poids ou volume." in (
        reponse.content.decode()
    )


def test_commencer_un_stock_au_volume_saisi_en_kilos_est_refuse(lieu):
    """Type Volume avec une quantité en kg : l'unité ne va pas avec le type,
    refusée, aucun stock créé.
    / Volume type with a quantity in kg is refused."""
    article, _tarif = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.post(
        url_du_panneau(article, "stock/suivi/commencer/"),
        {"quantite": "3", "unite_du_stock": "CL", "unite_choisie": "kg"},
    )

    assert not Stock.objects.filter(product=article).exists()
    assert "Unité inconnue." in reponse.content.decode()


def test_l_ecran_commencer_propose_unite_poids_volume(lieu):
    """Article sans stock : la confirmation propose les types Unité, Poids et
    Volume. Par défaut (Unité), le champ quantité n'a pas de choix g/kg. Le type
    Poids recharge l'écran avec g/kg, et garde la quantité tapée.
    / Start screen offers Unit, Weight, Volume; Weight shows g/kg, input kept."""
    article, _tarif = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=True)

    ecran_par_defaut = client.get(url_du_panneau(article, "stock/suivi/activer/"))
    ecran_au_poids = client.get(
        url_du_panneau(article, "stock/suivi/activer/"),
        {"unite_du_stock": "GR", "quantite": "7"},
    )

    contenu_par_defaut = ecran_par_defaut.content.decode()
    contenu_au_poids = ecran_au_poids.content.decode()
    assert ">Unité</label>" in contenu_par_defaut
    assert ">Poids</label>" in contenu_par_defaut
    assert ">Volume</label>" in contenu_par_defaut
    assert 'data-testid="stock-unite-kg"' not in contenu_par_defaut
    assert 'data-testid="stock-unite-kg"' in contenu_au_poids
    assert 'value="7"' in contenu_au_poids


def test_commencer_le_suivi_d_un_article_qui_a_deja_un_stock_est_refuse(lieu):
    """Un article qui a déjà un stock (même désactivé) passe par la reprise :
    commencer répond 404 et ne touche pas au stock.
    / An article with a stock uses the resume route: start answers 404."""
    article, _tarif = creer_un_article_avec_un_tarif()
    stock = creer_un_stock(article, quantite=5, actif=False)
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.post(
        url_du_panneau(article, "stock/suivi/commencer/"),
        {"quantite": "40", "unite_du_stock": "UN"},
    )

    stock.refresh_from_db()
    assert reponse.status_code == 404
    assert stock.actif is False
    assert stock.quantite == 5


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


def creer_un_article_et_une_categorie_de_tva_differente():
    """Un article à 10 % et une catégorie à 20 %.
    / A 10 % article and a 20 % category."""
    tva_dix, _created = Tva.objects.get_or_create(tva_rate=Decimal("10.00"))
    tva_vingt, _created = Tva.objects.get_or_create(tva_rate=Decimal("20.00"))
    article, _tarif = creer_un_article_avec_un_tarif()
    article.tva = tva_dix
    article.save(update_fields=["tva"])
    categorie = CategorieProduct.objects.create(
        name=f"TEST_panneau Alcools {uuid.uuid4().hex[:6]}", tva=tva_vingt
    )
    return article, categorie, tva_dix, tva_vingt


def test_une_tva_differente_demande_confirmation_sans_rien_changer(lieu):
    """La catégorie a une autre TVA : l'écran demande « prendre » ou « garder ».
    Rien n'est enregistré, la grille ne se recharge pas.
    / Different VAT: a confirmation screen; nothing saved yet."""
    article, categorie, tva_dix, _tva_vingt = (
        creer_un_article_et_une_categorie_de_tva_differente()
    )
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.post(
        url_du_panneau(article, "categorie/"), {"categorie_uuid": str(categorie.uuid)}
    )

    contenu = reponse.content.decode()
    assert 'data-testid="panel-categorie-tva-prendre"' in contenu
    assert 'data-testid="panel-categorie-tva-garder"' in contenu
    assert "HX-Trigger" not in reponse
    article.refresh_from_db()
    assert article.categorie_pos is None
    assert article.tva == tva_dix


@pytest.mark.parametrize("choix", ["prendre", "garder"])
def test_la_reponse_change_la_categorie_avec_ou_sans_la_tva(lieu, choix):
    """« prendre » : catégorie et TVA de la catégorie. « garder » : catégorie
    seulement. Dans les deux cas, la grille se recharge.
    / "take": category and its VAT; "keep": category only."""
    article, categorie, tva_dix, tva_vingt = (
        creer_un_article_et_une_categorie_de_tva_differente()
    )
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.post(
        url_du_panneau(article, "categorie/"),
        {"categorie_uuid": str(categorie.uuid), "tva_de_la_categorie": choix},
    )

    assert reponse.headers["HX-Trigger"] == EVENEMENT_DE_RECHARGEMENT
    article.refresh_from_db()
    assert article.categorie_pos_id == categorie.uuid
    tva_attendue = tva_vingt if choix == "prendre" else tva_dix
    assert article.tva == tva_attendue


def test_une_categorie_de_meme_tva_ne_pose_pas_la_question(lieu):
    """Même TVA que l'article : la catégorie change tout de suite.
    / Same VAT: the category changes at once."""
    article, categorie, _tva_dix, tva_vingt = (
        creer_un_article_et_une_categorie_de_tva_differente()
    )
    article.tva = tva_vingt
    article.save(update_fields=["tva"])
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.post(
        url_du_panneau(article, "categorie/"), {"categorie_uuid": str(categorie.uuid)}
    )

    assert reponse.headers["HX-Trigger"] == EVENEMENT_DE_RECHARGEMENT
    article.refresh_from_db()
    assert article.categorie_pos_id == categorie.uuid


def test_l_ecran_categorie_montre_la_tva_de_chaque_categorie(lieu):
    """Chaque catégorie proposée affiche sa TVA par défaut, ou « TVA non définie ».
    / Each offered category shows its default VAT, or "TVA non définie"."""
    tva_dix, _created = Tva.objects.get_or_create(tva_rate=Decimal("10.00"))
    categorie_avec_tva = CategorieProduct.objects.create(
        name="TEST_panneau Softs TVA", tva=tva_dix
    )
    categorie_sans_tva = CategorieProduct.objects.create(name="TEST_panneau Consigne")
    article, _tarif = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=True)

    contenu = client.get(url_du_panneau(article, "categorie/")).content.decode()

    debut = contenu.index(f'data-testid="panel-categorie-tva-{categorie_avec_tva.uuid}"')
    assert "TVA 10 %" in contenu[debut : contenu.index("</span>", debut)]
    debut = contenu.index(f'data-testid="panel-categorie-tva-{categorie_sans_tva.uuid}"')
    assert "TVA non définie" in contenu[debut : contenu.index("</span>", debut)]


def creer_un_article_avec_tva_et_compte():
    """Un article à 20 %, dans une catégorie reliée à un compte 7 de test.
    / A 20 % article in a category linked to a test class-7 account."""
    tva_vingt, _created = Tva.objects.get_or_create(tva_rate=Decimal("20.00"))
    numero = f"7079{uuid.uuid4().int % 100:02d}"
    compte = CompteComptable.objects.create(
        numero_de_compte=numero,
        libelle_du_compte="Ventes de test",
        nature_du_compte=CompteComptable.VENTE,
    )
    categorie = CategorieProduct.objects.create(
        name=f"TEST_panneau Compta {uuid.uuid4().hex[:6]}", compte_comptable=compte
    )
    article, _tarif = creer_un_article_avec_un_tarif()
    article.categorie_pos = categorie
    article.tva = tva_vingt
    article.save(update_fields=["categorie_pos", "tva"])
    return article, numero


def test_en_mode_gerant_chaque_tuile_porte_sa_tva_et_son_compte(lieu):
    """En mode gérant, la tuile porte la pastille « TVA 20 % · 7079xx » (affichée
    en mode édition par le CSS). Hors mode gérant, pas de pastille.
    / Manager mode: the tile carries the VAT and account chip; not otherwise."""
    article, numero = creer_un_article_avec_tva_et_compte()
    point_de_vente = creer_un_point_de_vente("compta")
    point_de_vente.products.add(article)
    url_de_la_caisse = f"/laboutik/caisse/point_de_vente/?uuid_pv={point_de_vente.uuid}"
    testid_de_la_pastille = f'data-testid="article-compta-{article.uuid}"'

    client_gerant = client_de_caisse(lieu, mode_gerant=True, points_de_vente=[point_de_vente])
    client_vendeur = client_de_caisse(lieu, mode_gerant=False, points_de_vente=[point_de_vente])
    page_du_gerant = client_gerant.get(url_de_la_caisse).content.decode()
    page_du_vendeur = client_vendeur.get(url_de_la_caisse).content.decode()

    debut = page_du_gerant.index(testid_de_la_pastille)
    # La pastille s'arrête où commence la pastille de stock de la même tuile.
    # / The chip ends where the tile's stock badge starts.
    pastille = page_du_gerant[debut : page_du_gerant.index('id="stock-badge-', debut)]
    assert "TVA 20 %" in pastille
    assert numero in pastille
    assert testid_de_la_pastille not in page_du_vendeur


def test_une_tuile_billet_n_empeche_pas_la_pastille_compta(lieu):
    """Une tuile billet (PV Billetterie) a pour id « <évènement>__<tarif> », pas
    l'uuid d'un produit : elle est écartée, sans erreur, et la tuile d'article
    reçoit sa pastille. / A ticket tile is skipped without error.
    """
    from laboutik.views import _ajouter_la_tva_et_le_compte_aux_tuiles

    article, numero = creer_un_article_avec_tva_et_compte()
    tuile_billet = {"id": f"{uuid.uuid4()}__{uuid.uuid4()}", "event": {}}
    tuile_article = {"id": str(article.uuid)}

    _ajouter_la_tva_et_le_compte_aux_tuiles([tuile_billet, tuile_article])

    assert "compta" not in tuile_billet
    assert tuile_article["compta"]["numero_de_compte"] == numero


def test_la_fiche_montre_le_compte_comptable(lieu):
    """La fiche du panneau article montre le compte que la vente prendra.
    / The panel card shows the account the sale will use."""
    article, numero = creer_un_article_avec_tva_et_compte()
    client = client_de_caisse(lieu, mode_gerant=True)

    contenu = client.get(url_du_panneau(article, "panel/")).content.decode()

    assert f"Compte {numero} · Ventes de test" in contenu


def test_un_article_sans_tva_montre_le_taux_du_lieu(lieu):
    """Sans TVA propre, la fiche affiche le taux par défaut du lieu, marqué « taux
    du lieu ». / No own VAT: the card shows the venue rate, marked as such."""
    article, _tarif = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=True)

    contenu = client.get(url_du_panneau(article, "panel/")).content.decode()

    assert "(taux du lieu)" in contenu


def test_le_menu_du_panneau_montre_la_fiche_de_l_article_avec_sa_tva(lieu):
    """Le menu du panneau article montre la mini-tuile (couleur de la catégorie),
    la catégorie et la TVA de l'article.
    / The panel menu shows the mini tile, the category and the article VAT."""
    tva_vingt, _created = Tva.objects.get_or_create(tva_rate=Decimal("20.00"))
    categorie = CategorieProduct.objects.create(
        name="TEST_panneau Fiche", couleur_fond="#7C3AED"
    )
    article, _tarif = creer_un_article_avec_un_tarif()
    article.categorie_pos = categorie
    article.tva = tva_vingt
    article.save(update_fields=["categorie_pos", "tva"])
    client = client_de_caisse(lieu, mode_gerant=True)

    contenu = client.get(url_du_panneau(article, "panel/")).content.decode()

    assert 'data-testid="panel-fiche-article"' in contenu
    assert "--mini-tuile-fond: #7C3AED" in contenu
    assert categorie.name in contenu
    assert "TVA 20 %" in contenu


# --------------------------------------------------------------------------
# Points de vente / Points of sale
# --------------------------------------------------------------------------


def test_un_appui_ajoute_puis_un_second_retire_l_article_du_point_de_vente(lieu):
    """L'interrupteur bascule : ajout, puis retrait.
    / The switch toggles: add, then remove."""
    article, _tarif = creer_un_article_avec_un_tarif()
    point_de_vente = creer_un_point_de_vente("bar")
    client = client_de_caisse(lieu, mode_gerant=True, points_de_vente=[point_de_vente])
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


def test_creer_un_tarif_fixe_le_rend_vendable_en_caisse(lieu):
    """« 3,50 », prix libre décoché : un tarif « 3,50 € » en euros, publié, placé
    après les autres, vendable par la caisse (même filtre que la tuile). La
    grille se recharge.
    / A fixed euro price, published, placed last, sellable by the POS."""
    from laboutik.views import _tarifs_vendables_a_la_caisse

    article, tarif_existant = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.post(url_du_panneau(article, "tarifs/"), {"prix": "3,50"})

    assert reponse.headers["HX-Trigger"] == EVENEMENT_DE_RECHARGEMENT
    nouveau_tarif = article.prices.exclude(uuid=tarif_existant.uuid).get()
    assert nouveau_tarif.name == "3,50 €"
    assert nouveau_tarif.prix == Decimal("3.50")
    assert nouveau_tarif.free_price is False
    assert nouveau_tarif.order > tarif_existant.order
    assert _tarifs_vendables_a_la_caisse().filter(uuid=nouveau_tarif.uuid).exists()


def test_creer_un_tarif_prix_libre(lieu):
    """Case « prix libre » cochée : tarif « Prix libre », montant minimum.
    / "Open price" checked: an open price, the amount is the minimum."""
    article, tarif_existant = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.post(
        url_du_panneau(article, "tarifs/"), {"prix": "1", "free_price": "true"}
    )

    nouveau_tarif = article.prices.exclude(uuid=tarif_existant.uuid).get()
    assert nouveau_tarif.name == "Prix libre"
    assert nouveau_tarif.free_price is True
    assert nouveau_tarif.prix == Decimal("1.00")
    assert "1,00 € minimum" in reponse.content.decode()


def test_un_nouveau_tarif_illisible_est_refuse(lieu):
    """Montant illisible : message d'erreur, aucun tarif créé, pas de
    rechargement. / Unreadable amount: refused, nothing created."""
    article, _tarif = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.post(url_du_panneau(article, "tarifs/"), {"prix": "deux euros"})

    assert "Montant invalide" in reponse.content.decode()
    assert "panel-tarif-ligne-erreur" in reponse.content.decode()
    assert "HX-Trigger" not in reponse
    assert article.prices.count() == 1


def creer_un_article_au_volume():
    """Un article vendu au litre : un tarif au volume et un stock en centilitres.
    / An article sold per litre: a volume price and a centilitre stock."""
    article = Product.objects.create(
        name=f"TEST_panneau vrac {uuid.uuid4().hex[:6]}",
        methode_caisse=Product.VENTE,
        publish=True,
    )
    tarif_au_litre = Price.objects.create(
        product=article, name="Litre", prix=Decimal("8.00"), poids_mesure=True
    )
    creer_un_stock(article, quantite=3000, unite=UniteStock.CL)
    return article, tarif_au_litre


def test_l_ecran_d_un_article_au_volume_propose_un_tarif_au_litre(lieu):
    """Article vendu au litre : « Nouveau tarif €/L », sans case « prix libre ».
    / Per-litre article: "€/L" new price, no open price box."""
    article, _tarif = creer_un_article_au_volume()
    client = client_de_caisse(lieu, mode_gerant=True)

    contenu = client.get(url_du_panneau(article, "tarifs/")).content.decode()

    assert "Nouveau tarif €/L" in contenu
    assert 'data-testid="panel-tarif-nouveau-prix-libre"' not in contenu


def test_creer_un_tarif_au_litre_le_rend_vendable_au_volume(lieu):
    """Article vendu au litre : le tarif créé est au volume, nommé « 15,00 €/L »,
    vendable en caisse, et la vente de 25 cl coûte 3,75 € (calcul de la caisse).
    / The created price is per litre; 25 cl cost 3.75 € with the POS formula."""
    from laboutik.views import (
        _montant_poids_mesure_en_centimes,
        _tarifs_vendables_a_la_caisse,
    )

    article, tarif_au_litre = creer_un_article_au_volume()
    client = client_de_caisse(lieu, mode_gerant=True)

    client.post(url_du_panneau(article, "tarifs/"), {"prix": "15"})

    nouveau_tarif = article.prices.exclude(uuid=tarif_au_litre.uuid).get()
    assert nouveau_tarif.poids_mesure is True
    assert nouveau_tarif.free_price is False
    assert nouveau_tarif.name == "15,00 €/L"
    assert _tarifs_vendables_a_la_caisse().filter(uuid=nouveau_tarif.uuid).exists()
    assert _montant_poids_mesure_en_centimes(article, nouveau_tarif, 25) == 375


def test_un_tarif_au_volume_en_prix_libre_est_refuse(lieu):
    """Un POST forgé « prix libre » sur un article au litre : refusé, rien créé
    (même règle que l'admin). / Forged open price on a per-litre article: refused."""
    article, _tarif = creer_un_article_au_volume()
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.post(
        url_du_panneau(article, "tarifs/"), {"prix": "15", "free_price": "true"}
    )

    assert "ne peut pas être en prix libre" in reponse.content.decode()
    assert article.prices.count() == 1


def test_un_fut_sans_tarif_recoit_un_tarif_au_volume(lieu):
    """Un fût se vend toujours au volume, même sans tarif encore.
    / A keg is always sold by volume, even without any price yet."""
    fut = Product.objects.create(
        name=f"TEST_panneau fut {uuid.uuid4().hex[:6]}",
        methode_caisse=Product.VENTE,
        categorie_article=Product.FUT,
        publish=True,
    )
    client = client_de_caisse(lieu, mode_gerant=True)

    client.post(url_du_panneau(fut, "tarifs/"), {"prix": "6"})

    assert fut.prices.get().poids_mesure is True


def test_l_ecran_tarifs_renvoie_a_l_admin_pour_aller_plus_loin(lieu):
    """L'écran propose « Nouveau tarif » et dit que le reste se fait dans
    l'administration. / The screen offers a new price and points to the admin."""
    article, _tarif = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=True)

    contenu = client.get(url_du_panneau(article, "tarifs/")).content.decode()

    assert 'data-testid="panel-tarif-nouveau"' in contenu
    assert 'data-testid="panel-tarifs-aide-admin"' in contenu


# --------------------------------------------------------------------------
# Historique de l'admin / Admin history
# --------------------------------------------------------------------------


def lignes_d_historique_de_l_article(article):
    """Les lignes de l'historique admin de la fiche « article de caisse ».
    / The admin history lines of the POS article page."""
    from django.contrib.admin.models import LogEntry
    from django.contrib.contenttypes.models import ContentType

    from BaseBillet.models import POSProduct

    type_de_la_fiche = ContentType.objects.get_for_model(
        POSProduct, for_concrete_model=False
    )
    return LogEntry.objects.filter(
        content_type_id=type_de_la_fiche.pk, object_id=str(article.pk)
    )


def test_changer_un_tarif_s_ecrit_dans_l_historique_de_l_admin(lieu, admin_client):
    """Un tarif changé depuis la caisse : une ligne dans l'historique de la fiche
    « article de caisse », au nom du responsable, avec « avant → après ». La
    page « Historique » de l'admin l'affiche.
    / A price change from the POS is written into the admin history."""
    article, tarif = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=True)
    responsable = responsable_du_client(client)

    client.post(url_du_panneau(article, f"tarifs/{tarif.uuid}/"), {"prix": "3,50"})

    ligne = lignes_d_historique_de_l_article(article).get()
    assert ligne.user_id == responsable.user_id
    assert "Depuis la caisse" in ligne.change_message
    assert "2,00 → 3,50" in ligne.change_message
    page_historique = admin_client.get(
        f"/admin/BaseBillet/posproduct/{article.pk}/history/"
    ).content.decode()
    assert "2,00 → 3,50" in page_historique


def test_changer_la_categorie_s_ecrit_dans_l_historique(lieu):
    """Changer de catégorie : « catégorie : aucune → Softs », et la TVA si elle
    est prise. / Category change written with before → after."""
    article, categorie, _tva_dix, _tva_vingt = (
        creer_un_article_et_une_categorie_de_tva_differente()
    )
    client = client_de_caisse(lieu, mode_gerant=True)

    client.post(
        url_du_panneau(article, "categorie/"),
        {"categorie_uuid": str(categorie.uuid), "tva_de_la_categorie": "prendre"},
    )

    message = lignes_d_historique_de_l_article(article).get().change_message
    assert f"→ {categorie.name}" in message
    assert "TVA : 10 → 20 %" in message


def test_une_action_refusee_n_ecrit_rien_dans_l_historique(lieu):
    """Montant illisible : refusé, aucune ligne d'historique.
    / Refused action: no history line."""
    article, tarif = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=True)

    client.post(url_du_panneau(article, f"tarifs/{tarif.uuid}/"), {"prix": "abc"})

    assert not lignes_d_historique_de_l_article(article).exists()


# --------------------------------------------------------------------------
# Articles gérés dans l'administration / Admin-only articles
# --------------------------------------------------------------------------


def creer_un_article_hors_vente(nature):
    """Une adhésion, un retour de consigne ou une recharge, avec un tarif.
    / A membership, a deposit return or a top-up, with a price."""
    if nature == "adhesion":
        article = Product.objects.create(
            name=f"TEST_panneau adhesion {uuid.uuid4().hex[:6]}",
            categorie_article=Product.ADHESION,
            methode_caisse=Product.ADHESION_POS,
            publish=True,
        )
    elif nature == "retour_consigne":
        article = Product.objects.create(
            name=f"TEST_panneau retour {uuid.uuid4().hex[:6]}",
            methode_caisse=Product.RETOUR_CONSIGNE,
            publish=True,
        )
    else:
        article = Product.objects.create(
            name=f"TEST_panneau recharge {uuid.uuid4().hex[:6]}",
            methode_caisse=Product.RECHARGE_EUROS,
            publish=True,
        )
    tarif = Price.objects.create(product=article, name="Tarif", prix=Decimal("10.00"))
    return article, tarif


@pytest.mark.parametrize("nature", ["adhesion", "retour_consigne", "recharge"])
def test_un_article_hors_vente_renvoie_a_l_administration(lieu, nature):
    """Le menu du panneau renvoie à l'administration ; tous les écrans et toutes
    les actions sont refusés (403), même forgés ; rien ne change.
    / Menu points to the admin; every screen and action gets 403."""
    article, tarif = creer_un_article_hors_vente(nature)
    client = client_de_caisse(lieu, mode_gerant=True)

    menu = client.get(url_du_panneau(article, "panel/")).content.decode()
    reponses = [
        client.get(url_du_panneau(article, "tarifs/")),
        client.post(url_du_panneau(article, "tarifs/"), {"prix": "5"}),
        client.post(url_du_panneau(article, f"tarifs/{tarif.uuid}/"), {"prix": "1"}),
        client.post(url_du_panneau(article, "categorie/"), {"categorie_uuid": ""}),
        client.get(url_du_panneau(article, "stock/")),
        client.post(
            url_du_panneau(article, "apparence/couleur/"), {"couleur_fond_pos": "#a1d9fe"}
        ),
    ]

    assert 'data-testid="panel-admin-seulement"' in menu
    assert 'data-testid="panel-btn-prix"' not in menu
    for reponse in reponses:
        assert reponse.status_code == 403
    tarif.refresh_from_db()
    assert tarif.prix == Decimal("10.00")
    assert article.prices.count() == 1


def test_un_article_hors_vente_ne_se_range_pas_depuis_la_caisse(lieu):
    """L'ordre d'une adhésion range aussi le site : le glisser-déposer la refuse.
    / A membership's order also sorts the website: refused."""
    article_de_vente, _tarif = creer_un_article_avec_un_tarif()
    adhesion, _tarif = creer_un_article_hors_vente("adhesion")
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.post(
        "/laboutik/mode-edition/ordre-des-articles/",
        {"produits": [str(adhesion.uuid), str(article_de_vente.uuid)]},
    )

    assert reponse.status_code == 400
    assert "Seuls les articles de vente se rangent" in reponse.content.decode()


def test_en_mode_gerant_une_tuile_hors_vente_n_est_pas_deplacable(lieu):
    """La tuile d'une adhésion porte article-admin-seulement, pas
    article-deplacable. / Membership tile: admin-only class, not draggable."""
    adhesion, _tarif = creer_un_article_hors_vente("adhesion")
    point_de_vente = creer_un_point_de_vente("adhesion")
    point_de_vente.products.add(adhesion)
    client = client_de_caisse(lieu, mode_gerant=True, points_de_vente=[point_de_vente])

    page = client.get(
        f"/laboutik/caisse/point_de_vente/?uuid_pv={point_de_vente.uuid}"
    ).content.decode()

    debut = page.index(f'data-testid="article-{adhesion.uuid}"')
    balise = page[page.rindex("<div", 0, debut) : debut]
    assert "article-admin-seulement" in balise
    assert "article-deplacable" not in balise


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


def test_la_categorie_du_financement_participatif_n_est_jamais_proposee(lieu):
    """La catégorie « Financement participatif » range le produit des contributions
    en ligne : l'écran Catégorie ne la liste pas, et un POST forgé avec son UUID est
    refusé comme une catégorie inconnue.
    / The crowdfunding category is not listed, and a forged POST with it is refused."""
    article, _tarif = creer_un_article_avec_un_tarif()
    categorie_du_financement_participatif = CategorieProduct.objects.create(
        name=NOM_CATEGORIE_FINANCEMENT_PARTICIPATIF
    )
    client = client_de_caisse(lieu, mode_gerant=True)

    ecran_categorie = client.get(url_du_panneau(article, "categorie/"))
    reponse_du_choix = client.post(
        url_du_panneau(article, "categorie/"),
        {"categorie_uuid": str(categorie_du_financement_participatif.uuid)},
    )

    article.refresh_from_db()
    assert str(categorie_du_financement_participatif.uuid) not in (
        ecran_categorie.content.decode()
    )
    assert article.categorie_pos is None
    assert "Catégorie introuvable." in reponse_du_choix.content.decode()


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


# --------------------------------------------------------------------------
# Points de vente du responsable / Manager's points of sale
# --------------------------------------------------------------------------


def test_l_ecran_points_de_vente_ne_liste_que_ceux_du_responsable(lieu):
    """Un point de vente que le responsable ne peut pas ouvrir n'est pas listé.
    / A point of sale the manager cannot open is not listed."""
    article, _tarif = creer_un_article_avec_un_tarif()
    point_de_vente_du_responsable = creer_un_point_de_vente("bar")
    point_de_vente_d_un_autre = creer_un_point_de_vente("billetterie")
    client = client_de_caisse(
        lieu, mode_gerant=True, points_de_vente=[point_de_vente_du_responsable]
    )

    contenu = client.get(url_du_panneau(article, "points-de-vente/")).content.decode()

    assert f'data-testid="panel-pdv-{point_de_vente_du_responsable.uuid}"' in contenu
    assert f'data-testid="panel-pdv-{point_de_vente_d_un_autre.uuid}"' not in contenu


def test_un_point_de_vente_d_un_autre_ne_peut_pas_etre_bascule(lieu):
    """POST forgé sur un point de vente que le responsable ne peut pas ouvrir : 404.
    / Forged POST on another manager's point of sale: 404."""
    article, _tarif = creer_un_article_avec_un_tarif()
    point_de_vente_d_un_autre = creer_un_point_de_vente("billetterie")
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.post(
        url_du_panneau(article, f"points-de-vente/{point_de_vente_d_un_autre.uuid}/")
    )

    assert reponse.status_code == 404
    assert not point_de_vente_d_un_autre.products.filter(uuid=article.uuid).exists()


# --------------------------------------------------------------------------
# Création de catégorie / Category creation
# --------------------------------------------------------------------------


def test_creer_une_categorie_la_donne_a_l_article(lieu):
    """La catégorie est créée en dernier, texte foncé sur pastel, et donnée à l'article.
    / Category created last, dark text on pastel, given to the article."""
    article, _tarif = creer_un_article_avec_un_tarif()
    plus_grand_ordre_avant = max(
        [0] + list(CategorieProduct.objects.values_list("poid_liste", flat=True))
    )
    client = client_de_caisse(lieu, mode_gerant=True)
    nom = f"TEST_panneau Glaces {uuid.uuid4().hex[:6]}"

    reponse = client.post(
        url_du_panneau(article, "categorie/nouvelle/"),
        {"name": nom, "couleur_fond": "#a1d9fe", "icon": "icecream"},
    )

    categorie = CategorieProduct.objects.get(name=nom)
    article.refresh_from_db()
    assert article.categorie_pos_id == categorie.uuid
    assert categorie.couleur_fond == "#a1d9fe"
    assert categorie.couleur_texte == "#1a1a1a"
    assert categorie.icon == "icecream"
    assert categorie.poid_liste == plus_grand_ordre_avant + 1
    assert reponse.headers["HX-Trigger"] == EVENEMENT_DE_RECHARGEMENT


def test_une_categorie_au_nom_deja_pris_est_refusee(lieu):
    """Même nom à la casse près : refus, le formulaire revient avec le nom saisi.
    / Same name ignoring case: refused, the form comes back with the typed name."""
    article, _tarif = creer_un_article_avec_un_tarif()
    CategorieProduct.objects.create(name="TEST_panneau Softs")
    client = client_de_caisse(lieu, mode_gerant=True)

    reponse = client.post(
        url_du_panneau(article, "categorie/nouvelle/"), {"name": "test_panneau softs"}
    )

    contenu = reponse.content.decode()
    assert (
        CategorieProduct.objects.filter(name__iexact="TEST_panneau Softs").count() == 1
    )
    assert "Une catégorie porte déjà ce nom." in contenu
    assert 'value="test_panneau softs"' in contenu


def test_une_couleur_hors_palette_est_refusee_a_la_creation(lieu):
    """Le formulaire de création n'accepte que la palette pastel de l'admin.
    / The creation form only accepts the admin pastel palette."""
    article, _tarif = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=True)
    nom = f"TEST_panneau Noire {uuid.uuid4().hex[:6]}"

    client.post(
        url_du_panneau(article, "categorie/nouvelle/"),
        {"name": nom, "couleur_fond": "#000000"},
    )

    assert not CategorieProduct.objects.filter(name=nom).exists()


# --------------------------------------------------------------------------
# Création de point de vente / Point of sale creation
# --------------------------------------------------------------------------


def test_creer_un_point_de_vente_y_ajoute_l_article_et_le_donne_au_responsable(lieu):
    """Le point de vente est créé visible, avec l'article, et ouvrable par le gérant.
    Une case décochée (chèque) n'est pas envoyée : elle vaut non.
    / Created visible, with the article, openable by the manager. Unchecked = False."""
    article, _tarif = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=True)
    nom = f"TEST_panneau Buvette {uuid.uuid4().hex[:6]}"

    client.post(
        url_du_panneau(article, "points-de-vente/nouveau/"),
        {
            "name": nom,
            "comportement": PointDeVente.DIRECT,
            "accepte_especes": "true",
            "accepte_carte_bancaire": "true",
            "icon": "local_bar",
        },
    )

    point_de_vente = PointDeVente.objects.get(name=nom)
    assert point_de_vente.hidden is False
    assert point_de_vente.comportement == PointDeVente.DIRECT
    assert point_de_vente.accepte_especes is True
    assert point_de_vente.accepte_cheque is False
    assert point_de_vente.icon == "local_bar"
    assert point_de_vente.products.filter(uuid=article.uuid).exists()
    assert (
        responsable_du_client(client)
        .points_de_vente.filter(uuid=point_de_vente.uuid)
        .exists()
    )


def test_un_restaurant_cree_depuis_la_caisse_s_ouvre_sur_les_tables(lieu):
    """Le type Restaurant se choisit dans le formulaire de la caisse. Le point de vente
    créé s'ouvre sur la grille des tables.
    / A Restaurant created from the POS opens on the table grid."""
    article, _tarif = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=True)
    nom = f"TEST_panneau Salle {uuid.uuid4().hex[:6]}"
    url_de_creation = url_du_panneau(article, "points-de-vente/nouveau/")

    formulaire = client.get(url_de_creation).content.decode()
    client.post(
        url_de_creation,
        {
            "name": nom,
            "comportement": PointDeVente.RESTAURANT,
            "accepte_especes": "true",
        },
    )

    assert 'data-testid="panel-nouveau-pdv-type-restaurant"' in formulaire
    point_de_vente = PointDeVente.objects.get(name=nom)
    assert point_de_vente.comportement == PointDeVente.RESTAURANT
    page_de_caisse = client.get(
        f"/laboutik/caisse/point_de_vente/?uuid_pv={point_de_vente.uuid}"
    ).content.decode()
    assert 'data-testid="resto-tables-screen"' in page_de_caisse
    assert 'data-testid="header-tables"' in page_de_caisse


def test_un_point_de_vente_cashless_ne_se_cree_pas_depuis_la_caisse(lieu):
    """Le type Cashless n'est plus utilisé : refusé depuis la caisse.
    / The Cashless type is no longer used: refused from the POS."""
    article, _tarif = creer_un_article_avec_un_tarif()
    client = client_de_caisse(lieu, mode_gerant=True)
    nom = f"TEST_panneau Cashless {uuid.uuid4().hex[:6]}"

    reponse = client.post(
        url_du_panneau(article, "points-de-vente/nouveau/"),
        {"name": nom, "comportement": PointDeVente.CASHLESS},
    )

    assert not PointDeVente.objects.filter(name=nom).exists()
    assert "Type de caisse inconnu." in reponse.content.decode()
