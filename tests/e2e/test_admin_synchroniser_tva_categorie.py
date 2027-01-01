"""
Test E2E : bouton « Synchroniser la TVA » de la fiche d'une catégorie de caisse.
/ E2E test: "Synchronize VAT" button of a POS category page.

LOCALISATION : tests/e2e/test_admin_synchroniser_tva_categorie.py

Ce que pytest ne peut pas vérifier (pas de navigateur) :
- le clic charge la confirmation dans la fiche (HTMX) ;
- « Confirmer » envoie le jeton CSRF du formulaire qui entoure le bouton. Hors de ce
  formulaire, le serveur refuse le POST (403).
/ What pytest cannot check: HTMX swap, and the CSRF token of the enclosing form.

Code testé : CategorieProductAdmin (Administration/admin/products.py),
Administration/templates/admin/categorie_product/synchroniser_tva_bouton.html

LANCEMENT / RUN :
    docker exec lespass_django poetry run pytest tests/e2e/test_admin_synchroniser_tva_categorie.py -v -s
"""

import uuid
from types import SimpleNamespace

import pytest

pytestmark = [pytest.mark.e2e, pytest.mark.admin]


@pytest.fixture
def categorie_a_vingt_pour_cent_et_article_sans_tva(django_shell):
    """
    Une catégorie à 20 % avec un article sans TVA. Supprimés après le test.
    Base dev partagée : nom unique.
    / A 20 % category with one item without VAT. Deleted after the test.
    """
    nom = f"E2E sync TVA {uuid.uuid4().hex[:8]}"
    identifiants = django_shell(
        "from BaseBillet.models import CategorieProduct, Product, Tva; "
        "tva, cree = Tva.objects.get_or_create(tva_rate='20.00'); "
        f"c = CategorieProduct.objects.create(name='{nom}', tva=tva); "
        f"p = Product.objects.create(name='{nom}', methode_caisse=Product.VENTE, "
        "categorie_pos=c); "
        "print(c.pk, p.pk)"
    ).splitlines()[-1]
    identifiant_de_la_categorie, identifiant_de_l_article = identifiants.split()

    yield SimpleNamespace(
        pk=identifiant_de_la_categorie,
        nom=nom,
        pk_de_l_article=identifiant_de_l_article,
    )

    django_shell(
        "from BaseBillet.models import CategorieProduct, Product; "
        f"Product.objects.filter(pk='{identifiant_de_l_article}').delete(); "
        f"CategorieProduct.objects.filter(pk='{identifiant_de_la_categorie}').delete()"
    )


def test_le_bouton_donne_la_tva_de_la_categorie_a_ses_articles(
    page,
    login_as_admin,
    django_shell,
    categorie_a_vingt_pour_cent_et_article_sans_tva,
):
    """
    Clic sur le bouton, puis « Confirmer » : le serveur accepte le POST, la page se
    recharge avec le message de succès, et l'article a la TVA de la catégorie.
    / Click, then "Confirm": POST accepted, page reloaded, item VAT updated.
    """
    categorie = categorie_a_vingt_pour_cent_et_article_sans_tva
    login_as_admin(page)
    page.goto(f"/admin/BaseBillet/categorieproduct/{categorie.pk}/change/")

    page.locator('[data-testid="categorie-synchroniser-tva"]').click()
    confirmation = page.locator(
        '[data-testid="categorie-synchroniser-tva-confirmation"]'
    )
    confirmation.wait_for(timeout=10000)
    assert categorie.nom in confirmation.inner_text()

    with page.expect_response("**/synchroniser-tva/") as attente_de_la_reponse:
        page.locator('[data-testid="categorie-synchroniser-tva-confirmer"]').click()
    assert attente_de_la_reponse.value.status == 200

    # Le message de succès n'existe qu'après le rechargement de la page.
    # / The success message only exists after the page reload.
    page.get_by_text("appliquée").first.wait_for(timeout=10000)

    taux_de_l_article = django_shell(
        "from BaseBillet.models import Product; "
        f"print(Product.objects.get(pk='{categorie.pk_de_l_article}').tva.tva_rate)"
    ).splitlines()[-1]
    assert taux_de_l_article == "20.00"
