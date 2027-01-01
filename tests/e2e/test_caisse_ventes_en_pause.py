"""
tests/e2e/test_caisse_ventes_en_pause.py — Mettre une vente en pause et la reprendre, dans la vraie caisse.
/ Pausing a sale and resuming it, in the real POS.

LOCALISATION : tests/e2e/test_caisse_ventes_en_pause.py

CE QUI EST TESTE :
La reprise remet les articles dans le panier par du JavaScript
(static/js/addition.js:additionReprendreLaVente), que les tests pytest ne font pas
tourner. Ici, de bout en bout :
1. on remplit le panier (un produit a un tarif, un produit a deux tarifs via la popup) ;
2. « Mettre en pause » : message, le panier se vide ;
3. ecran Ventes : l'encadre « N ventes en attente », replie, se deplie ;
4. « Reprendre » : retour a la caisse, le panier contient les memes lignes, les bonnes
   quantites, le bon total et les badges des tuiles ;
5. recharger la page ne remet pas les articles une 2e fois ;
6. « Supprimer » (confirmation en deux temps) efface la vente en pause.
/ The resume fills the cart with JavaScript that pytest cannot run: tested end to end.

DONNEES :
Le test cree ses propres objets (idempotent) et les range sur le point de vente demo
« Bar » le temps du module (retires au teardown) : une « Limonade pause E2E » a un tarif et une « Planche pause E2E » a
deux tarifs (Petite, Grande). Il s'appuie sur la carte primaire seedee par
`create_test_pos_data`, et efface les ventes en pause de ce point de vente avant chaque test.

LANCEMENT / RUN :
    make e2e ARGS="tests/e2e/test_caisse_ventes_en_pause.py"
"""

import json

import pytest
from playwright.sync_api import expect


# Familles de tests : `make e2e-visible <famille>` (liste : make help, ou pytest.ini).
# / Test families: `make e2e-visible <family>` (list: make help, or pytest.ini).
pytestmark = [pytest.mark.caisse]

NOM_DU_POINT_DE_VENTE = "Bar"

# La carte primaire du caissier, seedee par `create_test_pos_data`.
# / The cashier's primary card, seeded by create_test_pos_data.
TAG_DE_LA_CARTE_PRIMAIRE = "A49E8E2A"


def _lire_json_marque(sortie, marqueur):
    """Extrait le JSON imprime par le shell Django derriere un marqueur.
    / Extracts the JSON printed by the Django shell behind a marker."""
    for ligne in sortie.splitlines():
        if ligne.startswith(marqueur):
            return json.loads(ligne[len(marqueur) :])
    pytest.fail(
        f"Le shell Django n'a rien imprime derriere '{marqueur}'. "
        f"Sortie : {sortie[-800:]}"
    )


@pytest.fixture(scope="module")
def caisse_pause(django_shell, ensure_pos_data):
    """Cree (ou retrouve) le point de vente et ses deux articles.
    / Creates (or finds) the POS and its two items."""
    sortie = django_shell(
        "import json\n"
        "from decimal import Decimal\n"
        "from BaseBillet.models import Price, Product\n"
        "from laboutik.models import ResponsableCaisse, PointDeVente\n"
        f"pv = PointDeVente.objects.get(name='{NOM_DU_POINT_DE_VENTE}')\n"
        # Limonade : un seul tarif -> tuile simple, ligne « produit »
        # / Lemonade: a single rate -> simple tile, "product" line
        "limonade, _c = Product.objects.get_or_create(name='Limonade pause E2E',"
        " defaults={'methode_caisse': Product.VENTE})\n"
        "verre, _c = Price.objects.get_or_create(product=limonade, name='Verre',"
        " defaults={'prix': Decimal('2.50')})\n"
        # Planche : deux tarifs -> popup des tarifs, ligne « produit--tarif »
        # / Board: two rates -> rate popup, "product--price" line
        "planche, _c = Product.objects.get_or_create(name='Planche pause E2E',"
        " defaults={'methode_caisse': Product.VENTE})\n"
        "petite, _c = Price.objects.get_or_create(product=planche, name='Petite',"
        " defaults={'prix': Decimal('8.00'), 'order': 1})\n"
        "grande, _c = Price.objects.get_or_create(product=planche, name='Grande',"
        " defaults={'prix': Decimal('12.00'), 'order': 2})\n"
        "pv.products.add(limonade, planche)\n"
        # Le responsable de caisse de la carte primaire seedee : on lui donne
        # l'acces a ce point de vente (sinon la caisse le refuse, 403).
        # / The seeded primary card's manager gets access to this POS.
        f"primaire = ResponsableCaisse.objects.filter(user__cartecashless__tag_id='{TAG_DE_LA_CARTE_PRIMAIRE}').first()\n"
        "if primaire is not None:\n"
        "    primaire.points_de_vente.add(pv)\n"
        "print('CAISSE_PAUSE_JSON=' + json.dumps({\n"
        "    'primaire': primaire is not None,\n"
        "    'pv': str(pv.uuid),\n"
        "    'limonade': str(limonade.uuid),\n"
        "    'planche': str(planche.uuid),\n"
        "    'grande': str(grande.uuid),\n"
        "}))"
    )
    donnees = _lire_json_marque(sortie, "CAISSE_PAUSE_JSON=")
    if not donnees["primaire"]:
        pytest.fail(
            f"Responsable de la carte {TAG_DE_LA_CARTE_PRIMAIRE} introuvable (seed)."
        )
    yield donnees

    # Teardown : les articles du test quittent le Bar (le menu reste propre).
    # / Teardown: the test items leave the Bar.
    django_shell(
        "from BaseBillet.models import Product\n"
        "from laboutik.models import PointDeVente\n"
        f"pv = PointDeVente.objects.get(name='{NOM_DU_POINT_DE_VENTE}')\n"
        f"pv.products.remove(*Product.objects.filter(uuid__in=['{donnees['limonade']}', '{donnees['planche']}']))\n"
    )


@pytest.fixture
def sans_vente_en_pause(django_shell, caisse_pause):
    """Efface les ventes en pause de ce point de vente, avant et apres le test.
    / Deletes this POS's paused sales, before and after the test."""
    code_d_effacement = (
        "from laboutik.services_ventes_en_pause import (\n"
        "    supprimer_la_vente_en_pause, ventes_en_pause_du_lieu,\n"
        ")\n"
        "ventes = ventes_en_pause_du_lieu().filter(\n"
        f"    point_de_vente__uuid='{caisse_pause['pv']}',\n"
        ")\n"
        "for uuid_de_la_vente in list(ventes.values_list('uuid', flat=True)):\n"
        "    supprimer_la_vente_en_pause(str(uuid_de_la_vente))\n"
    )
    django_shell(code_d_effacement)
    yield
    django_shell(code_d_effacement)


@pytest.fixture
def erreurs_de_la_page(page):
    """Note les erreurs JavaScript de la caisse ; le test echoue s'il y en a eu une.
    / Records JavaScript errors; the test fails if any occurred."""
    erreurs = []
    page.on("pageerror", lambda erreur: erreurs.append(str(erreur)))
    yield erreurs
    assert erreurs == [], f"Erreurs JavaScript : {erreurs}"


def _ouvrir_la_caisse(page, pos_page):
    page.set_viewport_size({"width": 1280, "height": 800})
    pos_page(page, NOM_DU_POINT_DE_VENTE)


def _remplir_le_panier(page, caisse_pause):
    """2 limonades (tuile simple) et 1 grande planche (popup des tarifs).
    / 2 lemonades and 1 large board."""
    tuile_de_la_limonade = page.locator(
        f'[data-testid="article-{caisse_pause["limonade"]}"]'
    )
    tuile_de_la_limonade.click()
    tuile_de_la_limonade.click()

    page.locator(f'[data-testid="article-{caisse_pause["planche"]}"]').click()
    expect(page.locator("#tarif-overlay")).to_be_visible()
    page.wait_for_function(
        """() => document.querySelector('.tarif-overlay-content')
            .getAnimations().every(animation => animation.playState === 'finished')"""
    )
    page.locator(f'[data-testid="tarif-btn-{caisse_pause["grande"]}"]').click()
    page.locator('[data-testid="tarif-btn-retour"]').click()
    expect(page.locator("#tarif-overlay")).to_be_hidden()


def _quantite_au_panier(page, identifiant_de_ligne):
    """Quantite d'une ligne dans #addition-form (0 si absente).
    / Quantity of a line in #addition-form (0 if missing)."""
    return page.evaluate(
        """identifiant => {
            const champ = document.querySelector(`#addition-form [name="repid-${identifiant}"]`)
            return champ ? Number(champ.value) : 0
        }""",
        identifiant_de_ligne,
    )


def _mettre_en_pause(page):
    """Touche « Mettre en pause », puis « Retour » sur le message de succes.
    / Taps Pause, then Back on the success message."""
    bouton_pause = page.locator('[data-testid="addition-mettre-en-pause"]')
    expect(bouton_pause).to_be_enabled()
    bouton_pause.click()
    expect(page.locator('[data-testid="alerte-messages-texte"]')).to_contain_text(
        "Vente mise en pause"
    )
    page.locator('[data-testid="alerte-messages-retour"]').click()


def _ouvrir_l_ecran_ventes(page, caisse_pause):
    page.goto(
        f"/laboutik/caisse/recap-en-cours/"
        f"?uuid_pv={caisse_pause['pv']}"
    )
    page.wait_for_load_state("networkidle")


def _deplier_la_vente_de_ce_point_de_vente(page):
    """Deplie l'encadre et renvoie la ligne de la vente en pause de CE point de vente.
    L'encadre liste toutes les ventes en pause du lieu : la base de dev peut en avoir
    d'autres, on ne compte donc pas, on cible la ligne par son point de vente.
    / Unfolds the box and returns this POS's paused-sale row (others may exist)."""
    titre_de_l_encadre = page.locator('[data-testid="ventes-en-pause-titre"]')
    expect(titre_de_l_encadre).to_contain_text("en attente")
    titre_de_l_encadre.click()
    ligne_de_la_vente = page.locator("li.pause-vente").filter(
        has_text=NOM_DU_POINT_DE_VENTE
    )
    expect(ligne_de_la_vente).to_have_count(1)
    return ligne_de_la_vente


# ------------------------------------------------------------------ #
#  Pause, puis reprise / Pause, then resume
# ------------------------------------------------------------------ #


def test_mettre_en_pause_vide_le_panier(
    page, pos_page, caisse_pause, sans_vente_en_pause, erreurs_de_la_page
):
    """Apres la pause, le panier de la caisse est vide et le bouton pause grise.
    / After pausing, the POS cart is empty and the pause button disabled."""
    _ouvrir_la_caisse(page, pos_page)
    _remplir_le_panier(page, caisse_pause)
    assert _quantite_au_panier(page, caisse_pause["limonade"]) == 2

    _mettre_en_pause(page)

    assert _quantite_au_panier(page, caisse_pause["limonade"]) == 0
    expect(page.locator('[data-testid="addition-empty-placeholder"]')).to_be_visible()
    expect(page.locator('[data-testid="addition-mettre-en-pause"]')).to_be_disabled()


def test_reprendre_remet_le_meme_panier(
    page, pos_page, caisse_pause, sans_vente_en_pause, erreurs_de_la_page
):
    """Ecran Ventes : l'encadre replie se deplie, « Reprendre » ramene a la caisse
    avec les memes lignes, quantites, total et badges des tuiles.
    / Resume brings back the same lines, quantities, total and tile badges."""
    _ouvrir_la_caisse(page, pos_page)
    _remplir_le_panier(page, caisse_pause)
    _mettre_en_pause(page)

    _ouvrir_l_ecran_ventes(page, caisse_pause)
    expect(page.locator(".pause-bt-reprendre").first).to_be_hidden()
    ligne_de_la_vente = _deplier_la_vente_de_ce_point_de_vente(page)
    expect(ligne_de_la_vente.locator(".pause-vente-total")).to_contain_text("17,00")

    ligne_de_la_vente.locator(".pause-bt-reprendre").click()
    page.wait_for_url("**/laboutik/caisse/point_de_vente/**reprendre=**")
    page.locator("#products").wait_for(state="visible", timeout=10_000)

    ligne_de_la_planche = f"{caisse_pause['planche']}--{caisse_pause['grande']}"
    page.wait_for_function(
        f"""() => document.querySelector('#addition-line-{caisse_pause["limonade"]}') !== null"""
    )
    assert _quantite_au_panier(page, caisse_pause["limonade"]) == 2
    assert _quantite_au_panier(page, ligne_de_la_planche) == 1
    expect(page.locator(f"#addition-line-{ligne_de_la_planche}")).to_be_visible()
    expect(page.locator('[data-testid="addition-total-affiche"]')).to_contain_text(
        "17.00"
    )
    expect(
        page.locator(f"#article-quantity-number-{caisse_pause['limonade']}")
    ).to_have_text("2")
    expect(page.locator('[data-testid="addition-mettre-en-pause"]')).to_be_enabled()


def test_le_commentaire_suit_la_vente_en_pause(
    page, pos_page, caisse_pause, sans_vente_en_pause, erreurs_de_la_page
):
    """« Sophie » : oubliée par le panier après la pause, lue dans l'écran Ventes, remise
    dans le panier à la reprise, puis au choix du paiement.
    / The comment leaves the cart on pause, and comes back on resume."""
    bouton_du_panier = page.locator('[data-testid="bouton-commentaire-panier"]')
    _ouvrir_la_caisse(page, pos_page)
    _remplir_le_panier(page, caisse_pause)
    bouton_du_panier.click()
    page.locator('[data-testid="commentaire-champ"]').fill("Sophie")
    page.locator('[data-testid="commentaire-valider"]').click()
    _mettre_en_pause(page)
    expect(bouton_du_panier).to_contain_text("aucun")

    _ouvrir_l_ecran_ventes(page, caisse_pause)
    ligne_de_la_vente = _deplier_la_vente_de_ce_point_de_vente(page)
    expect(ligne_de_la_vente).to_contain_text("Sophie")
    ligne_de_la_vente.locator(".pause-bt-reprendre").click()
    page.wait_for_url("**/laboutik/caisse/point_de_vente/**reprendre=**")

    expect(bouton_du_panier).to_contain_text("Sophie")
    page.locator('[data-testid="addition-valider"]').click()
    expect(
        page.locator('[data-testid="bouton-commentaire-paiement"]')
    ).to_contain_text("Sophie")


def test_recharger_la_caisse_ne_remet_pas_les_articles(
    page, pos_page, caisse_pause, sans_vente_en_pause, erreurs_de_la_page
):
    """Apres la reprise, recharger la page laisse le panier vide : la vente en
    pause a ete supprimee par la caisse.
    / After resuming, reloading leaves the cart empty."""
    _ouvrir_la_caisse(page, pos_page)
    _remplir_le_panier(page, caisse_pause)
    _mettre_en_pause(page)
    _ouvrir_l_ecran_ventes(page, caisse_pause)
    ligne_de_la_vente = _deplier_la_vente_de_ce_point_de_vente(page)
    ligne_de_la_vente.locator(".pause-bt-reprendre").click()
    page.wait_for_url("**/laboutik/caisse/point_de_vente/**reprendre=**")
    page.wait_for_function(
        f"""() => document.querySelector('#addition-line-{caisse_pause["limonade"]}') !== null"""
    )

    page.reload()
    page.locator("#products").wait_for(state="visible", timeout=10_000)

    assert _quantite_au_panier(page, caisse_pause["limonade"]) == 0
    expect(page.locator('[data-testid="addition-empty-placeholder"]')).to_be_visible()


# ------------------------------------------------------------------ #
#  Supprimer / Delete
# ------------------------------------------------------------------ #


def test_supprimer_une_vente_en_pause(
    page, pos_page, caisse_pause, sans_vente_en_pause, erreurs_de_la_page
):
    """« Supprimer » demande une confirmation, puis l'encadre disparait.
    / Delete asks for a confirmation, then the box disappears."""
    _ouvrir_la_caisse(page, pos_page)
    _remplir_le_panier(page, caisse_pause)
    _mettre_en_pause(page)
    _ouvrir_l_ecran_ventes(page, caisse_pause)
    ligne_de_la_vente = _deplier_la_vente_de_ce_point_de_vente(page)

    bouton_supprimer = ligne_de_la_vente.locator(".pause-bt-supprimer")
    bouton_supprimer.click()
    expect(bouton_supprimer).to_contain_text("Confirmer")
    bouton_supprimer.click()

    # L'encadre est re-rendu replie : la vente de ce point de vente n'y est plus
    # / The box is re-rendered folded: this POS's sale is gone
    expect(
        page.locator("li.pause-vente").filter(has_text=NOM_DU_POINT_DE_VENTE)
    ).to_have_count(0)
