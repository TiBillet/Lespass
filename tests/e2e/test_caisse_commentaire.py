"""
tests/e2e/test_caisse_commentaire.py — Écrire le commentaire d'une vente, dans la vraie caisse.
/ Typing a sale's comment, in the real register.

LOCALISATION : tests/e2e/test_caisse_commentaire.py

CE QUI EST TESTÉ :
La fenêtre de saisie et l'oubli du commentaire sont en JavaScript
(static/js/commentaire.js, static/js/addition.js:additionReset), que pytest ne fait pas
tourner. Ce que le serveur écrit est testé dans tests/pytest/test_commentaire_de_vente.py.
/ The window and the reset are JavaScript; the server side is tested with pytest.

DONNÉES :
Un article à 6 € et un tarif d'adhésion, créés pour le module et rangés sur le point de
vente de démo « Bar ». Retirés à la fin ; les ventes payées restent en base.
/ A €6 item and a membership, created for the module and removed afterwards.

LANCEMENT / RUN :
    make e2e ARGS="tests/e2e/test_caisse_commentaire.py"
"""

import json
import uuid
from urllib.parse import parse_qs

import pytest
from playwright.sync_api import expect

pytestmark = [pytest.mark.caisse]

NOM_DU_POINT_DE_VENTE = "Bar"
TEXTE_DIFFICILE = "L'oncle \"Bob\" <3"


@pytest.fixture(scope="module")
def articles_du_bar(django_shell, ensure_pos_data):
    """Un article et une adhésion, vendus au Bar. / An item and a membership."""
    suffixe = uuid.uuid4().hex[:8]
    sortie = django_shell(
        "import json\n"
        "from decimal import Decimal\n"
        "from BaseBillet.models import Price, Product\n"
        "from laboutik.models import PointDeVente\n"
        f"bar = PointDeVente.objects.get(name='{NOM_DU_POINT_DE_VENTE}')\n"
        f"article = Product.objects.create(name='Crêpe commentaire {suffixe}',"
        " methode_caisse=Product.VENTE)\n"
        "Price.objects.create(product=article, name='Normal', prix=Decimal('6.00'))\n"
        f"adhesion = Product.objects.create(name='Adhésion commentaire {suffixe}',"
        " categorie_article=Product.ADHESION)\n"
        "tarif = Price.objects.create(product=adhesion, name='Annuelle', prix=Decimal('10.00'))\n"
        "bar.products.add(article, adhesion)\n"
        "print(json.dumps({'article': str(article.pk), 'adhesion': str(adhesion.pk),"
        " 'tarif_adhesion': str(tarif.pk), 'point_de_vente': str(bar.pk)}))"
    )
    donnees = json.loads(sortie.splitlines()[-1])

    yield donnees

    # L'article vendu reçoit une catégorie qui a un compte : sans compte, ses ventes
    # bloqueraient l'export comptable de la journée.
    # / The sold item gets an accounting code: without one, its sales block the export.
    django_shell(
        "import sys\n"
        "sys.path.insert(0, '/DjangoFiles/tests/pytest')\n"
        "from fabriques_vente import donner_un_compte_au_produit\n"
        "from BaseBillet.models import Product\n"
        "from laboutik.models import PointDeVente\n"
        f"article = Product.objects.get(pk='{donnees['article']}')\n"
        f"adhesion = Product.objects.get(pk='{donnees['adhesion']}')\n"
        f"bar = PointDeVente.objects.get(pk='{donnees['point_de_vente']}')\n"
        "bar.products.remove(article, adhesion)\n"
        "for produit in (article, adhesion):\n"
        "    produit.archive = True\n"
        "    produit.save()\n"
        "donner_un_compte_au_produit(article)\n"
    )


@pytest.fixture
def caisse(page, pos_page, articles_du_bar):
    """La caisse ouverte avec un article au panier. Échoue sur une erreur JavaScript.
    / The register with one item in the cart. Fails on a JavaScript error."""
    erreurs = []
    page.on("pageerror", lambda erreur: erreurs.append(str(erreur)))
    page.set_viewport_size({"width": 1280, "height": 800})
    pos_page(page, NOM_DU_POINT_DE_VENTE)
    _ajouter_au_panier(page, articles_du_bar["article"])
    yield page
    assert erreurs == [], f"Erreurs JavaScript : {erreurs}"


def _ajouter_au_panier(page, uuid_de_l_article):
    page.locator(f'[data-testid="article-{uuid_de_l_article}"]').click()
    expect(page.locator('[data-testid="addition-valider"]')).to_be_enabled()


def _bouton_du_panier(page):
    return page.locator('[data-testid="bouton-commentaire-panier"]')


def _bouton_du_paiement(page):
    return page.locator('[data-testid="bouton-commentaire-paiement"]')


def _champ(page):
    return page.locator('[data-testid="commentaire-champ"]')


def _ecrire(page, bouton, texte):
    """Ouvre la fenêtre, tape le texte, valide. / Opens the window, types, validates."""
    bouton.click()
    expect(_champ(page)).to_be_focused()
    _champ(page).fill(texte)
    page.locator('[data-testid="commentaire-valider"]').click()
    expect(_champ(page)).to_be_hidden()


def _choisir_les_especes(page):
    page.locator('[data-testid="addition-valider"]').click()
    page.locator('[data-testid="paiement-btn-especes"]').click()


def _commentaire_de_l_ecran_de_fin(page):
    return page.locator('[data-testid="paiement-succes-commentaire"]')


def test_saisir_changer_payer_puis_le_client_suivant_n_herite_de_rien(
    caisse, articles_du_bar
):
    _ecrire(caisse, _bouton_du_panier(caisse), "Sophie")
    expect(_bouton_du_panier(caisse)).to_contain_text("Sophie")

    caisse.locator('[data-testid="addition-valider"]').click()
    expect(_bouton_du_paiement(caisse)).to_contain_text("Sophie")
    _ecrire(caisse, _bouton_du_paiement(caisse), "Sophie, bipper 7")
    expect(_bouton_du_paiement(caisse)).to_contain_text("Sophie, bipper 7")
    expect(_bouton_du_panier(caisse)).to_contain_text("Sophie, bipper 7")

    caisse.locator('[data-testid="paiement-btn-especes"]').click()
    caisse.locator('[data-testid="paiement-btn-valider"]').click()
    expect(_commentaire_de_l_ecran_de_fin(caisse)).to_contain_text("Sophie, bipper 7")
    caisse.locator('[data-testid="paiement-nouvelle-vente"]').click()

    expect(_bouton_du_panier(caisse)).to_contain_text("aucun")
    _ajouter_au_panier(caisse, articles_du_bar["article"])
    _choisir_les_especes(caisse)
    caisse.locator('[data-testid="paiement-btn-valider"]').click()
    expect(_commentaire_de_l_ecran_de_fin(caisse)).to_contain_text("aucun")


def test_vider_le_panier_vide_le_commentaire(caisse):
    _ecrire(caisse, _bouton_du_panier(caisse), "bipper 7")
    bouton_vider = caisse.locator('[data-testid="addition-vider"]')

    bouton_vider.click()
    expect(bouton_vider).to_contain_text("Confirmer")
    bouton_vider.click()

    expect(_bouton_du_panier(caisse)).to_contain_text("aucun")
    expect(caisse.locator("#addition-commentaire")).to_have_value("")


def test_entree_valide_le_commentaire_sans_payer(caisse):
    envois = []
    caisse.on(
        "request",
        lambda requete: envois.append(requete.url) if requete.method == "POST" else None,
    )
    _bouton_du_panier(caisse).click()
    _champ(caisse).fill("bipper 7")

    _champ(caisse).press("Enter")

    expect(_champ(caisse)).to_be_hidden()
    expect(_bouton_du_panier(caisse)).to_contain_text("bipper 7")
    # Laisse à une requête le temps de partir. / Gives a request time to leave.
    caisse.wait_for_timeout(500)
    assert envois == []
    expect(caisse.locator('[data-testid="paiement-moyens"]')).to_have_count(0)


def test_echap_ferme_sans_rien_changer_et_effacer_vide(caisse):
    _ecrire(caisse, _bouton_du_panier(caisse), "Sophie")

    _bouton_du_panier(caisse).click()
    _champ(caisse).fill("autre chose")
    _champ(caisse).press("Escape")
    expect(_champ(caisse)).to_be_hidden()
    expect(_bouton_du_panier(caisse)).to_contain_text("Sophie")

    _bouton_du_panier(caisse).click()
    expect(_champ(caisse)).to_have_value("Sophie")
    caisse.locator('[data-testid="commentaire-effacer"]').click()
    expect(_champ(caisse)).to_be_hidden()
    expect(_bouton_du_panier(caisse)).to_contain_text("aucun")


def test_les_caracteres_speciaux_restent_intacts(caisse):
    _ecrire(caisse, _bouton_du_panier(caisse), TEXTE_DIFFICILE)
    expect(_bouton_du_panier(caisse)).to_contain_text(TEXTE_DIFFICILE)

    caisse.locator('[data-testid="addition-valider"]').click()
    expect(_bouton_du_paiement(caisse)).to_contain_text(TEXTE_DIFFICILE)
    _bouton_du_paiement(caisse).click()
    expect(_champ(caisse)).to_have_value(TEXTE_DIFFICILE)
    caisse.locator('[data-testid="commentaire-valider"]').click()

    caisse.locator('[data-testid="paiement-btn-especes"]').click()
    caisse.locator('[data-testid="paiement-btn-valider"]').click()
    expect(_commentaire_de_l_ecran_de_fin(caisse)).to_contain_text(TEXTE_DIFFICILE)


def test_un_paiement_bloque_puis_abandonne_garde_le_commentaire(caisse):
    """1 € donné pour 6 € : « Valider » est grisé. Le caissier ferme tout, rien n'est perdu.
    / €1 given for €6: the button is greyed. The cashier closes all, nothing is lost."""
    _ecrire(caisse, _bouton_du_panier(caisse), "bipper 7")
    _choisir_les_especes(caisse)
    confirmation = caisse.locator('[data-testid="paiement-confirmation"]')
    confirmation.locator('.numpad-touch[data-key="1"]').click()
    expect(caisse.locator('[data-testid="paiement-btn-valider"]')).to_be_disabled()
    caisse.locator('[data-testid="paiement-btn-annuler"]').click()
    caisse.locator('[data-testid="paiement-btn-fermer"]').click()

    expect(_bouton_du_panier(caisse)).to_contain_text("bipper 7")
    caisse.locator('[data-testid="addition-valider"]').click()
    expect(_bouton_du_paiement(caisse)).to_contain_text("bipper 7")


def test_identifier_le_client_garde_le_commentaire(caisse, articles_du_bar):
    _ajouter_au_panier(caisse, articles_du_bar["adhesion"])
    _ecrire(caisse, _bouton_du_panier(caisse), "bipper 7")
    caisse.locator('[data-testid="addition-valider"]').click()
    expect(_bouton_du_paiement(caisse)).to_contain_text("bipper 7")

    caisse.locator('[data-testid="client-choose-email"]').click()
    caisse.locator('[data-testid="client-input-email"]').fill("sophie@example.org")
    caisse.locator('[data-testid="client-input-prenom"]').fill("Sophie")
    caisse.locator('[data-testid="client-input-nom"]').fill("Martin")
    caisse.locator('[data-testid="client-btn-valider"]').click()

    expect(caisse.locator('[data-testid="client-recapitulatif"]')).to_be_visible()
    expect(_bouton_du_paiement(caisse)).to_contain_text("bipper 7")


def test_la_premiere_part_au_comptoir_porte_le_commentaire(caisse):
    """La page de partage poste le commentaire du panier, et le panier l'oublie ensuite.
    / The sharing page posts the cart's comment, then the cart forgets it."""
    _ecrire(caisse, _bouton_du_panier(caisse), "bipper 7")
    caisse.locator('[data-testid="addition-valider"]').click()
    caisse.locator('[data-testid="paiement-btn-partager"]').click()

    with caisse.expect_request("**/laboutik/partage/payer_une_part/") as requete:
        caisse.locator('[data-testid="partage-facon-montant"]').click()
        caisse.locator(
            '[data-testid="partage-addition"] .numpad-touch[data-key="1"]'
        ).click()
        caisse.locator('[data-testid="partage-payer-espece"]').click()

    champs_postes = parse_qs(requete.value.post_data)
    assert champs_postes["commentaire"] == ["bipper 7"]
    expect(caisse.locator('[data-testid="partage-message-succes"]')).to_be_visible()
    expect(_bouton_du_panier(caisse)).to_contain_text("aucun")

    # L'addition ouverte est soldée : la caisse de démo ne garde pas de table à moitié payée.
    # / The open bill is settled, so the demo register keeps no half-paid sale.
    caisse.locator('[data-testid="partage-facon-reste"]').click()
    caisse.locator('[data-testid="partage-payer-espece"]').click()
    expect(_commentaire_de_l_ecran_de_fin(caisse)).to_contain_text("bipper 7")
