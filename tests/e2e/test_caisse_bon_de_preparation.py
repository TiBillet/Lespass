"""
tests/e2e/test_caisse_bon_de_preparation.py — Le numéro de commande d'une vente directe, de
l'écran de paiement jusqu'à la réimpression de son bon.
/ A direct sale's order number, from the payment screen to reprinting its ticket.

LOCALISATION : tests/e2e/test_caisse_bon_de_preparation.py

CE QUI EST TESTÉ, dans la vraie caisse :
1. un article dont la catégorie a une imprimante est payé en espèces : l'écran de fin
   montre « Commande n° N » et le nom de l'imprimante ;
2. la liste des ventes montre « Commande N » sur la ligne de cette vente ;
3. le détail, déplié par JavaScript, a le bouton « Réimprimer le bon » : il affiche
   « Bon relancé ».
/ Pay in cash, read the order number, find it in the sales list, reprint the ticket.

Le contenu des bons est testé par tests/pytest/test_impression_vente_directe.py.
/ Ticket contents are tested by the pytest file.

DONNÉES :
Le test crée un article, sa catégorie et une imprimante Mock, branchée sur le point de
vente « Bar ». À la fin, l'imprimante et la catégorie sont supprimées. L'article vendu
ne peut pas l'être : sa vente reste dans la base de dev, comme celles des autres E2E. Il
quitte le Bar, il est archivé, et il garde un compte comptable.
/ At the end the printer and category are deleted; the sold item is archived, its sale stays.

LANCEMENT / RUN :
    make e2e ARGS="tests/e2e/test_caisse_bon_de_preparation.py"
"""

import json
import re
import uuid

import pytest
from playwright.sync_api import expect


# Familles de tests : `make e2e-visible <famille>` (liste : make help, ou pytest.ini).
# / Test families: `make e2e-visible <family>` (list: make help, or pytest.ini).
pytestmark = [pytest.mark.caisse]

NOM_DU_POINT_DE_VENTE = "Bar"


@pytest.fixture
def article_a_preparer(django_shell, ensure_pos_data):
    """Un article à 6 €, dont la catégorie a une imprimante Mock au Bar.
    / A 6 € item whose category has a Mock printer at the Bar."""
    suffixe = uuid.uuid4().hex[:6]
    nom_de_l_article = f"Croque bon E2E {suffixe}"
    nom_de_l_imprimante = f"CUISINE E2E {suffixe}"

    sortie = django_shell(
        "import json\n"
        "from decimal import Decimal\n"
        "from BaseBillet.models import CategorieProduct, Price, Product\n"
        "from laboutik.models import ImprimanteDeCategorie, PointDeVente, Printer\n"
        f"bar = PointDeVente.objects.get(name='{NOM_DU_POINT_DE_VENTE}')\n"
        f"categorie = CategorieProduct.objects.create(name='Plats E2E {suffixe}')\n"
        f"article = Product.objects.create(name='{nom_de_l_article}',"
        " methode_caisse=Product.VENTE, categorie_pos=categorie)\n"
        "Price.objects.create(product=article, name='Normal', prix=Decimal('6.00'))\n"
        f"imprimante = Printer.objects.create(name='{nom_de_l_imprimante}',"
        " printer_type=Printer.MOCK)\n"
        "ImprimanteDeCategorie.objects.create(printer=imprimante, categorie=categorie,"
        " point_de_vente=bar)\n"
        "bar.products.add(article)\n"
        "print(json.dumps({'article': str(article.pk), 'categorie': str(categorie.pk),"
        " 'imprimante': str(imprimante.pk), 'point_de_vente': str(bar.pk)}))"
    )
    donnees = json.loads(sortie.splitlines()[-1])
    donnees["nom_de_l_imprimante"] = nom_de_l_imprimante

    yield donnees

    # L'article vendu reçoit la catégorie de caisse de test, qui a un compte : sans
    # compte, sa vente bloquerait l'export comptable de la journée.
    # / The sold item keeps an accounting code: without one, its sale would block the export.
    django_shell(
        "import sys\n"
        "sys.path.insert(0, '/DjangoFiles/tests/pytest')\n"
        "from fabriques_vente import donner_un_compte_au_produit\n"
        "from BaseBillet.models import CategorieProduct, Product\n"
        "from laboutik.models import PointDeVente, Printer\n"
        f"article = Product.objects.get(pk='{donnees['article']}')\n"
        f"PointDeVente.objects.get(pk='{donnees['point_de_vente']}').products.remove(article)\n"
        f"Printer.objects.filter(pk='{donnees['imprimante']}').delete()\n"
        f"CategorieProduct.objects.filter(pk='{donnees['categorie']}').delete()\n"
        "article.refresh_from_db()\n"
        "article.archive = True\n"
        "article.save()\n"
        "donner_un_compte_au_produit(article)\n"
    )


def test_le_numero_de_commande_suit_la_vente_jusqu_a_la_reimpression(
    page, pos_page, article_a_preparer
):
    """Payer, lire le numéro, le retrouver dans la liste, réimprimer le bon.
    / Pay, read the number, find it in the list, reprint the ticket."""
    erreurs_javascript = []
    page.on("pageerror", lambda erreur: erreurs_javascript.append(str(erreur)))

    # --- Payer en espèces / Pay in cash ---
    page.set_viewport_size({"width": 1280, "height": 800})
    pos_page(page, NOM_DU_POINT_DE_VENTE)
    page.locator(f'[data-testid="article-{article_a_preparer["article"]}"]').click()
    bouton_valider = page.locator('[data-testid="addition-valider"]')
    expect(bouton_valider).to_be_enabled()
    bouton_valider.click()
    page.locator('[data-testid="paiement-btn-especes"]').click()
    page.locator('[data-testid="paiement-btn-valider"]').click()

    # --- L'écran de fin : le numéro et l'imprimante / End screen: number and printer ---
    bloc_de_la_commande = page.locator('[data-testid="paiement-succes-commande"]')
    expect(bloc_de_la_commande).to_contain_text(
        f"Envoyée : {article_a_preparer['nom_de_l_imprimante']}"
    )
    numero_trouve = re.search(r"Commande n° (\d+)", bloc_de_la_commande.inner_text())
    assert numero_trouve is not None, bloc_de_la_commande.inner_text()
    numero_de_commande = numero_trouve.group(1)
    bouton_ticket_de_caisse = page.locator('[data-testid="btn-imprimer-ticket"]')
    uuid_de_la_vente = json.loads(bouton_ticket_de_caisse.get_attribute("hx-vals"))[
        "uuid_vente"
    ]

    # --- La liste des ventes : le même numéro / Sales list: the same number ---
    page.goto(
        f"/laboutik/caisse/liste-ventes/?uuid_pv={article_a_preparer['point_de_vente']}"
    )
    page.wait_for_load_state("networkidle")
    ligne_de_la_vente = page.locator(f'tr[data-uuid-de-la-vente="{uuid_de_la_vente}"]')
    expect(ligne_de_la_vente.locator('[data-testid="vente-commande"]')).to_have_text(
        f"Commande {numero_de_commande}"
    )

    # --- Le détail : réimprimer le bon / Detail: reprint the ticket ---
    ligne_de_la_vente.click()
    detail = page.locator('[data-testid="ventes-detail-collapse"]')
    expect(detail.locator('[data-testid="vente-commande"]')).to_have_text(
        f"Commande {numero_de_commande}"
    )
    detail.locator('[data-testid="btn-reimprimer-bon"]').click()
    expect(
        detail.locator(
            '[data-testid="reimpression-feedback"] [data-testid="alerte-messages-texte"]'
        )
    ).to_have_text("Bon relancé")

    assert erreurs_javascript == [], f"Erreurs JavaScript : {erreurs_javascript}"
