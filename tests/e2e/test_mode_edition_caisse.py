"""
Mode édition de la caisse : toucher, glisser à la souris et au doigt.
/ POS edit mode: tap, mouse drag and finger drag.

LOCALISATION : tests/e2e/test_mode_edition_caisse.py
SPEC : TECH_DOC/SESSIONS/MODE_EDITION_CAISSE/SPEC.md (§7)

Deux familles de tests :
- SOURIS : Chromium de bureau (fixture `page`).
- DOIGT : Chromium en émulation de téléphone Android (Pixel 7 : écran tactile,
  isMobile). Les gestes passent par `Input.dispatchTouchEvent` du protocole
  DevTools : ce sont de vrais évènements tactiles, avec le défilement natif du
  navigateur. C'est le moteur de Chrome Android et de la WebView Sunmi.

ATTENTION : ces tests changent l'ordre GLOBAL des produits et des catégories du
lieu `lespass`. La fixture `ordre_du_lieu_restaure` le photographie avant et le
remet après chaque test.
/ These tests change the venue-wide order; a fixture restores it after each test.

Lancement / Run:
    docker exec lespass_django poetry run pytest tests/e2e/test_mode_edition_caisse.py -v
"""

import pytest

from tests.e2e.conftest import BASE_URL

pytestmark = [pytest.mark.caisse]

SELECTEUR_DES_TUILES_VISIBLES = "#products .article-deplacable:visible"


# --------------------------------------------------------------------------
# Fixtures
# --------------------------------------------------------------------------


@pytest.fixture
def ordre_du_lieu_restaure(django_shell):
    """
    Photographie les poids des produits et des catégories, puis les remet.
    / Snapshots product and category weights, then restores them.
    """
    photo = django_shell(
        "import json\n"
        "from BaseBillet.models import Product, CategorieProduct\n"
        "print(json.dumps({\n"
        "  'produits': {str(u): p for u, p in Product.objects.values_list('uuid', 'poids')},\n"
        "  'categories': {str(u): p for u, p in CategorieProduct.objects.values_list('uuid', 'poid_liste')},\n"
        "}))"
    )
    yield
    django_shell(
        "import json\n"
        "from BaseBillet.models import Product, CategorieProduct\n"
        f"photo = json.loads({photo!r})\n"
        "for uuid_du_produit, poids in photo['produits'].items():\n"
        "    Product.objects.filter(uuid=uuid_du_produit).update(poids=poids)\n"
        "for uuid_de_la_categorie, poid_liste in photo['categories'].items():\n"
        "    CategorieProduct.objects.filter(uuid=uuid_de_la_categorie).update(poid_liste=poid_liste)\n"
    )


@pytest.fixture
def page_telephone(browser, playwright_instance, request):
    """
    Un onglet en émulation de téléphone Android (Pixel 7), et sa session
    DevTools pour envoyer de vrais gestes tactiles.
    / An Android phone emulated tab, with its DevTools session for touch input.
    """
    reglages_du_telephone = dict(playwright_instance.devices["Pixel 7"])
    context = browser.new_context(
        **reglages_du_telephone,
        base_url=BASE_URL,
        ignore_https_errors=True,
    )
    page = context.new_page()
    session_devtools = context.new_cdp_session(page)
    yield page, session_devtools
    context.close()


# --------------------------------------------------------------------------
# Outils / Helpers
# --------------------------------------------------------------------------


def entrer_en_mode_edition(page):
    """Touche le bouton « Modifier » visible (grand ou petit écran).
    / Taps the visible "Modifier" button."""
    page.locator(".bouton-mode-edition:visible").first.click()
    page.locator("#bandeau-mode-edition").wait_for(state="visible")


def attendre_que_le_panneau_soit_branche(page):
    """
    htmx affiche le panneau, puis branche ses attributs hx-* 20 ms plus tard, en
    retirant la classe htmx-added. Un texte tapé entre les deux ne lance pas la
    recherche : on attend le branchement.
    / htmx wires hx-* 20 ms after showing the panel, removing htmx-added.
    """
    page.locator('[data-testid="point-de-vente-ajout-recherche"]').wait_for(
        state="visible"
    )
    page.wait_for_function("!document.querySelector('#article-panel .htmx-added')")


def noms_des_tuiles_visibles(page):
    return page.locator(SELECTEUR_DES_TUILES_VISIBLES).evaluate_all(
        "tuiles => tuiles.map(tuile => tuile.dataset.name)"
    )


def noms_des_categories(page):
    return page.locator(
        "#categories .category-item-deplacable .category-nom"
    ).all_inner_texts()


def centre(locator):
    boite = locator.bounding_box()
    return boite["x"] + boite["width"] / 2, boite["y"] + boite["height"] / 2


def attendre_la_fin_du_rechargement(page):
    """
    Après un glissé, mode_edition.js envoie l'ordre, recharge grille et menu, puis
    retire la classe glisse-en-cours. / Waits for the post-drag reload.
    """
    page.wait_for_function("!document.body.classList.contains('glisse-en-cours')")
    page.wait_for_load_state("networkidle")


def le_panneau_article_est_ferme(page):
    """Le clic qui suit un lâcher ne doit pas ouvrir le panneau article.
    / The click after a drop must not open the article panel."""
    page.wait_for_timeout(500)
    return page.locator("#article-panel").inner_html().strip() == ""


def glisser_a_la_souris(page, depart, arrivee, clic_parasite_au_lacher=False):
    """
    Glissé souris en plusieurs étapes (SortableJS suit mousemove).
    clic_parasite_au_lacher : envoie tout de suite un clic au point d'arrivée.
    Selon le navigateur et le geste, un « click » peut suivre le lâcher ; il ne
    doit pas ouvrir le panneau ni sélectionner une catégorie.
    / Multi-step mouse drag. Optionally sends a stray click right at the drop.
    """
    page.mouse.move(*depart)
    page.mouse.down()
    page.mouse.move(depart[0] + 10, depart[1] + 10, steps=5)
    page.mouse.move(*arrivee, steps=15)
    page.mouse.up()
    if clic_parasite_au_lacher:
        page.mouse.click(*arrivee)


def geste_au_doigt(
    page, session_devtools, depart, arrivee, attente_avant_de_bouger_ms, etapes=12
):
    """
    Un geste tactile réel : poser le doigt, attendre, bouger, lever.
    / A real touch gesture: down, wait, move, up.
    """
    session_devtools.send(
        "Input.dispatchTouchEvent",
        {"type": "touchStart", "touchPoints": [{"x": depart[0], "y": depart[1]}]},
    )
    page.wait_for_timeout(attente_avant_de_bouger_ms)
    for numero_d_etape in range(1, etapes + 1):
        x = depart[0] + (arrivee[0] - depart[0]) * numero_d_etape / etapes
        y = depart[1] + (arrivee[1] - depart[1]) * numero_d_etape / etapes
        session_devtools.send(
            "Input.dispatchTouchEvent",
            {"type": "touchMove", "touchPoints": [{"x": x, "y": y}]},
        )
        page.wait_for_timeout(20)
    session_devtools.send(
        "Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []}
    )


def toucher_au_doigt(page, session_devtools, point):
    """Un toucher bref, sans mouvement. / A short tap, no movement."""
    session_devtools.send(
        "Input.dispatchTouchEvent",
        {"type": "touchStart", "touchPoints": [{"x": point[0], "y": point[1]}]},
    )
    page.wait_for_timeout(60)
    session_devtools.send(
        "Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []}
    )


# --------------------------------------------------------------------------
# Souris / Mouse
# --------------------------------------------------------------------------


def test_un_toucher_en_mode_edition_ouvre_le_panneau_sans_remplir_le_panier(
    page, pos_page, ordre_du_lieu_restaure
):
    """« Modifier », puis un clic sur une tuile : le panneau s'ouvre, le panier
    reste vide. « Terminer » : un clic ajoute de nouveau au panier.
    / Edit mode click opens the panel; after "Terminer" a click adds to cart."""
    pos_page(page, "Bar")
    # Les tuiles tremblent en mode édition : Playwright attend qu'un élément soit
    # immobile avant de cliquer. reduced_motion coupe le tremblement (mode_edition.css).
    # / Tiles wiggle in edit mode; reduced motion stops it so Playwright can click.
    page.emulate_media(reduced_motion="reduce")
    entrer_en_mode_edition(page)

    # Coca : un seul tarif, un clic en vente l'ajoute tout de suite au panier.
    # / Coca: single price, a sales click adds it straight to the cart.
    premiere_tuile = page.locator('#products .article-deplacable[data-name="Coca"]')
    premiere_tuile.click()

    page.locator('[data-testid="panel-btn-stock"]').wait_for(state="visible")
    assert page.locator("#addition-form input[name^='repid-']").count() == 0

    page.locator("#article-panel").evaluate("element => element.innerHTML = ''")
    page.locator('[data-testid="caisse-bouton-terminer"]').click()
    assert not page.evaluate("document.body.classList.contains('mode-edition')")

    premiere_tuile.click()
    page.locator("#addition-form input[name^='repid-']").first.wait_for(
        state="attached"
    )


def test_glisser_une_tuile_a_la_souris_change_l_ordre_durablement(
    page, pos_page, ordre_du_lieu_restaure
):
    """La 3e tuile glissée en 1re place : l'ordre tient après rechargement.
    / 3rd tile dragged first: the order survives a reload."""
    pos_page(page, "Bar")
    entrer_en_mode_edition(page)
    noms_avant = noms_des_tuiles_visibles(page)
    tuiles = page.locator(SELECTEUR_DES_TUILES_VISIBLES)

    glisser_a_la_souris(
        page, centre(tuiles.nth(2)), centre(tuiles.nth(0)), clic_parasite_au_lacher=True
    )
    attendre_la_fin_du_rechargement(page)
    assert le_panneau_article_est_ferme(page)

    page.reload()
    page.locator("#products").wait_for(state="visible")
    noms_apres = noms_des_tuiles_visibles(page)
    assert noms_apres[0] == noms_avant[2]
    assert noms_apres[1] == noms_avant[0]


def test_glisser_dans_une_categorie_garde_la_categorie_affichee(
    page, pos_page, ordre_du_lieu_restaure
):
    """Glissé dans « Snacks » : après le rechargement, la grille montre toujours
    Snacks seulement, et le nouvel ordre. / The grid stays filtered on Snacks."""
    pos_page(page, "Bar")
    entrer_en_mode_edition(page)
    page.locator("#categories .category-item", has_text="Snacks").click()
    noms_avant = noms_des_tuiles_visibles(page)
    tuiles = page.locator(SELECTEUR_DES_TUILES_VISIBLES)

    glisser_a_la_souris(
        page, centre(tuiles.nth(len(noms_avant) - 1)), centre(tuiles.nth(0))
    )
    attendre_la_fin_du_rechargement(page)

    noms_apres = noms_des_tuiles_visibles(page)
    assert sorted(noms_apres) == sorted(noms_avant)
    assert noms_apres[0] == noms_avant[-1]
    categorie_active = page.locator("#categories .category-item-active .category-nom")
    assert categorie_active.inner_text() == "Snacks"


def test_glisser_une_categorie_change_l_ordre_du_menu(
    page, pos_page, ordre_du_lieu_restaure
):
    """La 3e catégorie glissée en tête : l'ordre tient après rechargement.
    / 3rd category dragged first: the order survives a reload."""
    pos_page(page, "Bar")
    entrer_en_mode_edition(page)
    categories_avant = noms_des_categories(page)
    categories = page.locator("#categories .category-item-deplacable")

    # La 3e catégorie, pas la dernière : en mode édition, le menu montre aussi les
    # catégories vides ici, et la dernière peut être hors de l'écran.
    # / The 3rd category, not the last: the edit-mode menu may overflow the screen.
    glisser_a_la_souris(
        page,
        centre(categories.nth(2)),
        centre(categories.nth(0)),
        clic_parasite_au_lacher=True,
    )
    attendre_la_fin_du_rechargement(page)
    # Le clic qui suit le lâcher ne sélectionne pas la catégorie : « Tous » reste actif.
    # / The click after the drop does not select the category: "All" stays active.
    page.wait_for_timeout(500)
    assert "category-item-active" in page.locator("#category-all").get_attribute(
        "class"
    )

    page.reload()
    page.locator("#categories").wait_for(state="visible")
    assert noms_des_categories(page)[0] == categories_avant[2]


# --------------------------------------------------------------------------
# Doigt, téléphone Android émulé / Finger, emulated Android phone
# --------------------------------------------------------------------------


def test_telephone_un_toucher_bref_ouvre_le_panneau(
    page_telephone, pos_page, ordre_du_lieu_restaure
):
    """Au doigt, un toucher bref ouvre le panneau, sans déplacer la tuile.
    / A short tap opens the panel, no drag."""
    page, session_devtools = page_telephone
    pos_page(page, "Bar")
    entrer_en_mode_edition(page)
    noms_avant = noms_des_tuiles_visibles(page)

    toucher_au_doigt(
        page,
        session_devtools,
        centre(page.locator(SELECTEUR_DES_TUILES_VISIBLES).first),
    )

    page.locator('[data-testid="panel-btn-stock"]').wait_for(state="visible")
    assert noms_des_tuiles_visibles(page) == noms_avant


def test_telephone_appui_puis_glisse_deplace_la_tuile(
    page_telephone, pos_page, ordre_du_lieu_restaure
):
    """Au doigt : appui de 400 ms puis glissé = la tuile change de place, et la
    grille ne défile pas pendant le geste. / Hold then drag moves the tile."""
    page, session_devtools = page_telephone
    pos_page(page, "Bar")
    entrer_en_mode_edition(page)
    noms_avant = noms_des_tuiles_visibles(page)
    tuiles = page.locator(SELECTEUR_DES_TUILES_VISIBLES)
    defilement_avant = page.locator("#products").evaluate("grille => grille.scrollTop")

    geste_au_doigt(
        page, session_devtools, centre(tuiles.nth(2)), centre(tuiles.nth(0)), 400
    )
    attendre_la_fin_du_rechargement(page)
    assert le_panneau_article_est_ferme(page)

    noms_apres = noms_des_tuiles_visibles(page)
    assert noms_apres[0] == noms_avant[2]
    defilement_apres = page.locator("#products").evaluate("grille => grille.scrollTop")
    assert defilement_apres == defilement_avant


def test_telephone_glisse_direct_fait_defiler_sans_deplacer(
    page_telephone, pos_page, ordre_du_lieu_restaure
):
    """Au doigt, un glissé direct vers le haut (sans appui) fait défiler la grille
    et ne déplace aucune tuile. / A direct swipe scrolls, nothing moves."""
    page, session_devtools = page_telephone
    pos_page(page, "Bar")
    entrer_en_mode_edition(page)
    noms_avant = noms_des_tuiles_visibles(page)
    grille = page.locator("#products")
    boite = grille.bounding_box()
    depart = (boite["x"] + boite["width"] / 2, boite["y"] + boite["height"] * 0.8)
    arrivee = (depart[0], boite["y"] + boite["height"] * 0.2)

    geste_au_doigt(page, session_devtools, depart, arrivee, 0)
    page.wait_for_timeout(600)

    assert grille.evaluate("grille => grille.scrollTop") > 0
    assert noms_des_tuiles_visibles(page) == noms_avant
    assert not page.evaluate("document.body.classList.contains('glisse-en-cours')")


# --------------------------------------------------------------------------
# Crayon d'une catégorie : couleur, icône, TVA (chantier 02)
# Category pencil: color, icon, VAT
# --------------------------------------------------------------------------


@pytest.fixture
def snacks_restauree(django_shell):
    """
    Photographie couleurs, icône et TVA de « Snacks », puis les remet.
    / Snapshots Snacks' colors, icon and VAT, then restores them.
    """
    photo = django_shell(
        "import json\n"
        "from BaseBillet.models import CategorieProduct\n"
        "c = CategorieProduct.objects.get(name='Snacks')\n"
        "print(json.dumps([c.couleur_fond, c.couleur_texte, c.icon,\n"
        "  str(c.tva_id) if c.tva_id else None]))"
    )
    yield
    django_shell(
        "import json\n"
        "from BaseBillet.models import CategorieProduct\n"
        f"fond, texte, icone, tva = json.loads({photo!r})\n"
        "CategorieProduct.objects.filter(name='Snacks').update(\n"
        "    couleur_fond=fond, couleur_texte=texte, icon=icone, tva_id=tva)\n"
    )


def test_changer_la_couleur_d_une_categorie_depuis_le_crayon(
    page, pos_page, ordre_du_lieu_restaure, snacks_restauree
):
    """
    Mode édition, « Snacks », crayon, pastille bleu clair, « Enregistrer » : le
    menu se recharge, Snacks reste active, son liseré prend la nouvelle couleur.
    Le crayon n'existe qu'en mode édition.
    / Pencil, pastel swatch, save: the menu stripe takes the new color.
    """
    pos_page(page, "Bar")
    page.emulate_media(reduced_motion="reduce")
    categorie_snacks = page.locator("#categories .category-item", has_text="Snacks")
    categorie_snacks.click()
    assert not categorie_snacks.locator(".category-crayon").is_visible()

    entrer_en_mode_edition(page)
    categorie_snacks.locator(".category-crayon").click()
    page.locator('[data-testid="categorie-panel"]').wait_for(state="visible")
    page.locator('label[for="panel-couleur-a1d9fe"]').click()
    page.locator('[data-testid="categorie-panel-enregistrer"]').click()
    page.locator('[data-testid="panel-feedback-success"]').wait_for(state="visible")

    page.wait_for_function(
        "[...document.querySelectorAll('#categories .category-item')]"
        ".some(c => c.textContent.includes('Snacks')"
        " && c.classList.contains('category-item-active')"
        " && c.style.getPropertyValue('--couleur-categorie').trim() === '#a1d9fe')"
    )


# --------------------------------------------------------------------------
# Ajouter un article au point de vente (chantier 03) / Add an article to the POS
# --------------------------------------------------------------------------


@pytest.fixture
def pizza_restauree(django_shell):
    """
    Photographie la catégorie de « Pizza » et sa présence au PV Bar, puis les
    remet. / Snapshots Pizza's category and Bar membership, then restores them.
    """
    photo = django_shell(
        "import json\n"
        "from BaseBillet.models import Product\n"
        "from laboutik.models import PointDeVente\n"
        "pizza = Product.objects.get(name='Pizza')\n"
        "bar = PointDeVente.objects.get(name='Bar')\n"
        "print(json.dumps({'categorie': str(pizza.categorie_pos_id) if pizza.categorie_pos_id else None,\n"
        "  'au_bar': bar.products.filter(pk=pizza.pk).exists()}))"
    )
    yield
    django_shell(
        "import json\n"
        "from BaseBillet.models import Product\n"
        "from laboutik.models import PointDeVente\n"
        f"photo = json.loads({photo!r})\n"
        "pizza = Product.objects.get(name='Pizza')\n"
        "Product.objects.filter(pk=pizza.pk).update(categorie_pos_id=photo['categorie'])\n"
        "bar = PointDeVente.objects.get(name='Bar')\n"
        "if not photo['au_bar']:\n"
        "    bar.products.remove(pizza)\n"
    )


def test_ajouter_pizza_au_point_de_vente_depuis_la_vue_tous(
    page, pos_page, ordre_du_lieu_restaure, pizza_restauree
):
    """
    Mode édition, vue « Tous », tuile « + », recherche « a », toucher Pizza : Pizza
    (absente du PV Bar) apparaît au PV Bar, et garde sa catégorie : le bouton
    « Restauration » apparaît dans le menu. Dans le panneau, seule la ligne Pizza
    disparaît : l'écran n'est pas redessiné (la recherche reste saisie). La tuile
    « + » n'existe pas dans une catégorie.
    / Pizza joins the Bar POS from "All", keeps its category; only its row goes.
    """
    pos_page(page, "Bar")
    page.emulate_media(reduced_motion="reduce")
    assert page.locator('#products .article-deplacable[data-name="Pizza"]').count() == 0
    menu_restauration = page.locator("#categories .category-item", has_text="Restauration")
    assert menu_restauration.count() == 0
    entrer_en_mode_edition(page)
    tuile_ajouter = page.locator('[data-testid="categorie-tuile-ajouter"]')
    tuile_ajouter.wait_for(state="visible")

    # Dans une catégorie, pas de tuile « + ». / No "+" tile inside a category.
    page.locator("#categories .category-item", has_text="Snacks").click()
    assert not tuile_ajouter.is_visible()
    page.locator("#category-all").click()

    tuile_ajouter.click()
    attendre_que_le_panneau_soit_branche(page)
    # « a » : Pizza, et d'autres articles (Salade, Cafe...) qui doivent rester.
    # / "a": Pizza and other articles that must stay.
    # On attend la réponse de la recherche (différée de 300 ms) : sinon elle peut
    # remplacer la liste après le toucher, et fausser le compte des lignes.
    # / Wait for the delayed search, or it may replace the list after the tap.
    champ_de_recherche = page.locator('[data-testid="point-de-vente-ajout-recherche"]')
    with page.expect_response(lambda reponse: "liste_seulement" in reponse.url):
        champ_de_recherche.fill("a")
    page.wait_for_function(
        "[...document.querySelectorAll('.ajout-ligne-nom')]"
        ".every(nom => nom.textContent.toLowerCase().includes('a'))"
    )
    bouton_pizza = page.locator(
        '[data-testid^="point-de-vente-ajout-article-"]', has_text="Pizza"
    ).first
    bouton_pizza.wait_for(state="visible")
    assert "Restauration" in bouton_pizza.inner_text()
    lignes = page.locator('[data-testid^="point-de-vente-ajout-article-"]')
    nombre_de_lignes_avant = lignes.count()
    assert nombre_de_lignes_avant >= 2
    bouton_pizza.click()
    page.locator('[data-testid="panel-feedback-success"]').wait_for(state="visible")
    # Seule la ligne Pizza se retire ; les autres restent, la recherche aussi :
    # l'écran n'a pas été redessiné.
    # / Only Pizza's row goes away; the others and the search stay.
    bouton_pizza.wait_for(state="detached")
    assert lignes.count() == nombre_de_lignes_avant - 1
    assert champ_de_recherche.input_value() == "a"

    page.locator('#products .article-deplacable[data-name="Pizza"]').wait_for(
        state="visible"
    )
    # La catégorie arrive avec l'article. / The category comes with the article.
    menu_restauration.wait_for(state="visible")
    # La tuile « + » revient à la fin du rechargement (évènement grilleRechargee).
    # / The "+" tile comes back at the end of the reload.
    tuile_ajouter.wait_for(state="visible")


# --------------------------------------------------------------------------
# Créer un article (chantier 07) / Create an article
# --------------------------------------------------------------------------

NOM_DE_L_ARTICLE_CREE = "E2E Limonade maison"


@pytest.fixture
def article_cree_supprime(django_shell):
    """
    Supprime l'article du test, avant (reste d'un passage coupé) et après.
    / Deletes the test article, before (interrupted run) and after.
    """
    suppression = (
        "from BaseBillet.models import Price, Product\n"
        f"Price.objects.filter(product__name={NOM_DE_L_ARTICLE_CREE!r}).delete()\n"
        f"Product.objects.filter(name={NOM_DE_L_ARTICLE_CREE!r}).delete()\n"
    )
    django_shell(suppression)
    yield
    django_shell(suppression)


def test_creer_un_article_depuis_la_vue_tous(
    page, pos_page, ordre_du_lieu_restaure, article_cree_supprime
):
    """
    Tuile « + », recherche sans résultat, « Créer un nouvel article » : le nom est
    déjà rempli. Prix et catégorie, « Créer l'article » : le message s'affiche et la
    tuile apparaît dans la caisse, sans recharger la page.
    / "+" tile, search, create: the name is prefilled and the tile appears.
    """
    pos_page(page, "Bar")
    page.emulate_media(reduced_motion="reduce")
    entrer_en_mode_edition(page)
    page.locator('[data-testid="categorie-tuile-ajouter"]').click()
    attendre_que_le_panneau_soit_branche(page)

    with page.expect_response(lambda reponse: "liste_seulement" in reponse.url):
        page.locator('[data-testid="point-de-vente-ajout-recherche"]').fill(
            NOM_DE_L_ARTICLE_CREE
        )
    page.locator('[data-testid="nouvel-article-ouvrir"]').click()

    champ_nom = page.locator('[data-testid="nouvel-article-nom"]')
    champ_nom.wait_for(state="visible")
    assert champ_nom.input_value() == NOM_DE_L_ARTICLE_CREE

    page.locator('[data-testid="nouvel-article-prix"]').fill("3,50")
    page.locator('label[data-testid^="nouvel-article-categorie-"]').first.click()
    page.locator('[data-testid="nouvel-article-creer"]').click()

    page.locator('[data-testid="panel-feedback-success"]').wait_for(state="visible")
    page.locator(
        f'#products .article-deplacable[data-name="{NOM_DE_L_ARTICLE_CREE}"]'
    ).wait_for(state="visible")



# --------------------------------------------------------------------------
# Les autres caisses se rechargent par WebSocket (chantier 05)
# Other terminals reload through the WebSocket
# --------------------------------------------------------------------------
# Deux onglets du même navigateur (même session, même responsable) : A modifie,
# B est une autre caisse du lieu. B se recharge au moment libre : 5 s de silence
# plus 0 à 3 s au hasard, puis revérification toutes les 5 s (articles.js).
# / Two tabs of the same browser: A changes, B reloads when free.

COULEUR_CHOISIE = "#a1d9fe"
SECONDE_COULEUR = "#6bc4fe"
DELAI_MAXIMUM_DU_RECHARGEMENT_MS = 20000
ATTENTE_PLUS_LONGUE_QUE_LE_MINUTEUR_MS = 10000


def ouvrir_la_seconde_caisse(page_a):
    """B : un second onglet sur la même caisse, WebSocket connecté des deux côtés.
    / B: a second tab on the same POS, both WebSockets connected."""
    page_b = page_a.context.new_page()
    page_b.goto(page_a.url)
    page_b.emulate_media(reduced_motion="reduce")
    page_b.locator("#products").wait_for(state="visible")
    for onglet in (page_a, page_b):
        onglet.locator("#ws-indicator.ws-connected").wait_for(timeout=10000)
    return page_b


def couleur_de_snacks(onglet):
    return onglet.evaluate(
        "[...document.querySelectorAll('#categories .category-item')]"
        ".find(c => c.textContent.includes('Snacks'))"
        ".style.getPropertyValue('--couleur-categorie').trim()"
    )


def attendre_la_couleur_de_snacks(onglet, couleur):
    onglet.wait_for_function(
        "couleur => [...document.querySelectorAll('#categories .category-item')]"
        ".some(c => c.textContent.includes('Snacks')"
        " && c.style.getPropertyValue('--couleur-categorie').trim() === couleur)",
        arg=couleur,
        timeout=DELAI_MAXIMUM_DU_RECHARGEMENT_MS,
    )


def changer_la_couleur_de_snacks_depuis(
    page_a, couleur=COULEUR_CHOISIE, entrer_en_mode_edition_d_abord=True
):
    """A : mode édition, crayon de « Snacks », une pastille, Enregistrer.
    / A: edit mode, Snacks pencil, a swatch, save."""
    if entrer_en_mode_edition_d_abord:
        entrer_en_mode_edition(page_a)
    categorie_snacks = page_a.locator("#categories .category-item", has_text="Snacks")
    categorie_snacks.click()
    categorie_snacks.locator(".category-crayon").click()
    page_a.locator('[data-testid="categorie-panel"]').wait_for(state="visible")
    pastille = page_a.locator(f'label[for="panel-couleur-{couleur[1:]}"]')
    pastille.click()
    page_a.locator(f"#panel-couleur-{couleur[1:]}").wait_for(state="attached")
    page_a.wait_for_function(
        "id => document.getElementById(id).checked", arg=f"panel-couleur-{couleur[1:]}"
    )
    page_a.locator('[data-testid="categorie-panel-enregistrer"]').click()
    page_a.locator('[data-testid="panel-feedback-success"]').wait_for(state="visible")


def test_une_autre_caisse_au_panier_vide_se_recharge_seule(
    page, pos_page, ordre_du_lieu_restaure, snacks_restauree
):
    """
    B a un panier vide : la nouvelle couleur de « Snacks » y arrive seule, sans
    rechargement de la page entière (la sentinelle posée sur window survit). Un
    SECOND changement arrive aussi : chaque nouveau message relance l'attente.
    / B with an empty cart gets the new color, then a second one, no full reload.
    """
    pos_page(page, "Bar")
    page.emulate_media(reduced_motion="reduce")
    page_b = ouvrir_la_seconde_caisse(page)
    page_b.evaluate("window.sentinelle = 1")
    assert couleur_de_snacks(page_b) != COULEUR_CHOISIE

    changer_la_couleur_de_snacks_depuis(page)
    attendre_la_couleur_de_snacks(page_b, COULEUR_CHOISIE)

    page.locator('[data-testid="panel-close"]').click()
    changer_la_couleur_de_snacks_depuis(
        page, couleur=SECONDE_COULEUR, entrer_en_mode_edition_d_abord=False
    )
    # A d'abord : prouve que le second enregistrement a bien changé la couleur.
    # / A first: proves the second save really changed the color.
    attendre_la_couleur_de_snacks(page, SECONDE_COULEUR)
    attendre_la_couleur_de_snacks(page_b, SECONDE_COULEUR)
    assert page_b.evaluate("window.sentinelle") == 1


def test_une_autre_caisse_attend_que_son_panier_soit_vide(
    page, pos_page, ordre_du_lieu_restaure, snacks_restauree
):
    """
    B a un Coca dans le panier : pas de rechargement en pleine vente. Dès que B
    vide son panier (VIDER), la nouvelle couleur arrive.
    / B with a full cart waits; once emptied, the new color arrives.
    """
    pos_page(page, "Bar")
    page.emulate_media(reduced_motion="reduce")
    page_b = ouvrir_la_seconde_caisse(page)
    page_b.locator('#products .article-container[data-name="Coca"]').click()
    page_b.locator('#addition-form input[name^="repid-"]').first.wait_for(
        state="attached"
    )

    changer_la_couleur_de_snacks_depuis(page)
    page_b.wait_for_timeout(ATTENTE_PLUS_LONGUE_QUE_LE_MINUTEUR_MS)
    assert couleur_de_snacks(page_b) != COULEUR_CHOISIE

    # VIDER se confirme en deux temps (addition.js:additionArmerVider).
    # / EMPTY needs two taps.
    bouton_vider = page_b.locator('[data-testid="addition-vider"]')
    bouton_vider.click()
    bouton_vider.click()
    page_b.wait_for_function(
        "!document.querySelector('#addition-form input[name^=\"repid-\"]')"
    )
    attendre_la_couleur_de_snacks(page_b, COULEUR_CHOISIE)


def test_une_autre_caisse_en_mode_edition_attend_terminer(
    page, pos_page, ordre_du_lieu_restaure, snacks_restauree
):
    """
    B est en mode édition (un second gérant) : sa grille n'est pas remplacée en
    plein rangement. Elle se recharge quand B touche « Terminer ».
    / B in edit mode waits; it reloads once B taps "Terminer"."""
    pos_page(page, "Bar")
    page.emulate_media(reduced_motion="reduce")
    page_b = ouvrir_la_seconde_caisse(page)
    entrer_en_mode_edition(page_b)

    changer_la_couleur_de_snacks_depuis(page)
    page_b.wait_for_timeout(ATTENTE_PLUS_LONGUE_QUE_LE_MINUTEUR_MS)
    assert couleur_de_snacks(page_b) != COULEUR_CHOISIE

    page_b.locator('[data-testid="caisse-bouton-terminer"]').click()
    attendre_la_couleur_de_snacks(page_b, COULEUR_CHOISIE)


# --------------------------------------------------------------------------
# Écran restaurant : le même mode édition que le service direct
# Restaurant screen: the same edit mode as direct service
# --------------------------------------------------------------------------
# « Restaurant » (seed create_test_pos_data) n'est pas en service direct : la caisse
# s'ouvre sous la grille des tables. Le gabarit est le même que celui du service
# direct (views/common_user_interface.html) : il charge mode_edition.js.
# / "Restaurant" has no direct service: the POS opens under the table grid.

NOM_DU_POINT_DE_VENTE_RESTAURANT = "Restaurant"


def ouvrir_l_ecran_restaurant_sans_table(page, pos_page):
    """
    Ouvre la caisse « Restaurant », puis « Continuer sans table » : la grille des
    tables disparaît, l'écran de vente reste.
    / Opens the "Restaurant" POS, then "Continue without table".
    """
    pos_page(page, NOM_DU_POINT_DE_VENTE_RESTAURANT)
    grille_des_tables = page.locator('[data-testid="resto-tables-screen"]')
    grille_des_tables.wait_for(state="visible")
    page.locator('[data-testid="resto-table-skip"]').click()
    grille_des_tables.wait_for(state="detached")


def test_ecran_restaurant_la_tuile_ajouter_ouvre_l_ajout_sans_erreur_javascript(
    page, pos_page
):
    """
    Écran restaurant, mode gérant : « Modifier » montre le bandeau et la tuile « + ».
    La tuile « + » ouvre l'écran d'ajout d'un article (champ de recherche), sans
    erreur JavaScript. « Terminer » sort du mode édition et cache la tuile « + ».
    Rien n'est ajouté : la base ne change pas.
    / Restaurant screen: "+" opens the add-article screen with no JS error.
    """
    erreurs_javascript = []
    page.on("pageerror", lambda erreur: erreurs_javascript.append(str(erreur)))
    ouvrir_l_ecran_restaurant_sans_table(page, pos_page)
    page.emulate_media(reduced_motion="reduce")

    entrer_en_mode_edition(page)
    tuile_ajouter = page.locator('[data-testid="categorie-tuile-ajouter"]')
    tuile_ajouter.wait_for(state="visible")
    tuile_ajouter.click()

    page.locator('[data-testid="point-de-vente-ajout-recherche"]').wait_for(
        state="visible"
    )
    assert erreurs_javascript == []

    page.locator("#article-panel").evaluate("element => element.innerHTML = ''")
    page.locator('[data-testid="caisse-bouton-terminer"]').click()
    assert not page.evaluate("document.body.classList.contains('mode-edition')")
    assert not tuile_ajouter.is_visible()
    assert erreurs_javascript == []


def test_ecran_restaurant_glisser_une_tuile_change_l_ordre_durablement(
    page, pos_page, ordre_du_lieu_restaure
):
    """
    Écran restaurant : la 3e tuile glissée en 1re place. L'ordre tient après
    rechargement, et le clic qui suit le lâcher n'ouvre pas le panneau.
    / Restaurant screen: 3rd tile dragged first, the order survives a reload.
    """
    erreurs_javascript = []
    page.on("pageerror", lambda erreur: erreurs_javascript.append(str(erreur)))
    ouvrir_l_ecran_restaurant_sans_table(page, pos_page)
    entrer_en_mode_edition(page)
    noms_avant = noms_des_tuiles_visibles(page)
    tuiles = page.locator(SELECTEUR_DES_TUILES_VISIBLES)

    glisser_a_la_souris(
        page, centre(tuiles.nth(2)), centre(tuiles.nth(0)), clic_parasite_au_lacher=True
    )
    attendre_la_fin_du_rechargement(page)
    assert le_panneau_article_est_ferme(page)
    assert erreurs_javascript == []

    # Au rechargement, la grille des tables revient par-dessus : les tuiles
    # restent dans la page, on lit leur ordre sans cliquer.
    # / On reload the table grid comes back on top; tiles are read, not clicked.
    page.reload()
    page.locator("#products").wait_for(state="visible")
    noms_apres = noms_des_tuiles_visibles(page)
    assert noms_apres[0] == noms_avant[2]
    assert noms_apres[1] == noms_avant[0]
