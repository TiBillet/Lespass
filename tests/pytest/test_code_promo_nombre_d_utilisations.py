"""
Tests du compte d'utilisations d'un code promo.
/ Tests of a promo code's usage count.

LOCALISATION : tests/pytest/test_code_promo_nombre_d_utilisations.py

Code testé / Tested code : BaseBillet/models.py, PromotionalCode.nombre_d_utilisations(),
is_usable() et remaining_uses().

Le compte vient des lignes de vente qui portent le code. Les lignes sont posées
directement par `create(status=…)` : c'est un ÉTAT DE DÉPART, pas un test de paiement
(tests/PIEGES.md, 9.41).
/ The count comes from the sale lines carrying the code. Lines are created directly
as a starting state, not to test a payment.

Chaque test est marqué `django_db` : la transaction est annulée à la fin.
/ Every test runs in a rolled-back transaction.

Lancer / Run : make test ARGS="tests/pytest/test_code_promo_nombre_d_utilisations.py"
"""

from decimal import Decimal
from types import SimpleNamespace

import pytest
from django_tenants.utils import tenant_context

from fabriques_panier import (
    catalogue_stripe_simule,
    creer_evenement_avec_tarif,
    identifiant_unique,
    taches_celery_enregistrees,
)

pytestmark = pytest.mark.django_db


@pytest.fixture
def lieu(tenant):
    """
    Le lieu `lespass`, avec Stripe (catalogue) et Celery simulés pendant tout le test.
    / The `lespass` venue, with the Stripe catalogue and Celery faked for the whole test.
    """
    with tenant_context(tenant):
        with catalogue_stripe_simule():
            with taches_celery_enregistrees():
                yield SimpleNamespace(tenant=tenant)


def creer_billetterie_et_code_promo(usage_limit=None):
    """
    Un événement avec un tarif à 10 €, et un code promo -100 % lié à son produit.
    / An event with a 10 € price, and a -100 % promo code linked to its product.
    """
    from BaseBillet.models import PriceSold, ProductSold, PromotionalCode

    billetterie = creer_evenement_avec_tarif(prix="10.00")
    code_promo = PromotionalCode.objects.create(
        name=f"TEST_code_promo_{identifiant_unique()}",
        discount_rate=Decimal("100.00"),
        product=billetterie.produit,
        usage_limit=usage_limit,
    )
    produit_vendu, _produit_vendu_cree = ProductSold.objects.get_or_create(
        product=billetterie.produit, event=billetterie.evenement
    )
    tarif_vendu = PriceSold.objects.create(
        productsold=produit_vendu, price=billetterie.tarif, prix=Decimal("0.00")
    )
    return SimpleNamespace(code_promo=code_promo, tarif_vendu=tarif_vendu)


def creer_ligne_de_vente(tarif_vendu, quantite, statut, code_promo=None, avoir_de=None):
    """
    Une ligne de vente posée directement dans l'état voulu.
    / A sale line created directly in the wanted state.
    """
    from BaseBillet.models import LigneArticle

    return LigneArticle.objects.create(
        pricesold=tarif_vendu,
        qty=Decimal(quantite),
        amount=0,
        status=statut,
        promotional_code=code_promo,
        credit_note_for=avoir_de,
    )


def test_un_code_jamais_utilise_compte_zero(lieu):
    """Sans ligne de vente, le code n'a servi aucune fois.
    / Without any sale line, the code was never used."""
    vente = creer_billetterie_et_code_promo()

    assert vente.code_promo.nombre_d_utilisations() == 0


def test_le_compte_additionne_les_billets_des_lignes_payees(lieu):
    """Une ligne confirmée de 2 billets et une ligne payée de 1 billet : 3 utilisations.
    / A confirmed line of 2 tickets and a paid line of 1 ticket: 3 uses."""
    from BaseBillet.models import LigneArticle

    vente = creer_billetterie_et_code_promo()
    creer_ligne_de_vente(vente.tarif_vendu, "2", LigneArticle.VALID, vente.code_promo)
    creer_ligne_de_vente(vente.tarif_vendu, "1", LigneArticle.PAID, vente.code_promo)

    assert vente.code_promo.nombre_d_utilisations() == 3


@pytest.mark.parametrize("statut_non_paye", ["CREATED", "UNPAID", "CANCELED", "FAILED"])
def test_une_ligne_non_payee_ne_compte_pas(lieu, statut_non_paye):
    """Panier jamais payé, paiement en attente, annulé ou en échec : pas d'utilisation.
    / Unpaid, pending, cancelled or failed line: no use."""
    from BaseBillet.models import LigneArticle

    vente = creer_billetterie_et_code_promo()
    creer_ligne_de_vente(
        vente.tarif_vendu, "1", getattr(LigneArticle, statut_non_paye), vente.code_promo
    )

    assert vente.code_promo.nombre_d_utilisations() == 0


def test_une_ligne_sans_code_ne_compte_pas(lieu):
    """Un billet du même tarif vendu sans le code n'est pas une utilisation.
    / A ticket of the same price sold without the code is not a use."""
    from BaseBillet.models import LigneArticle

    vente = creer_billetterie_et_code_promo()
    creer_ligne_de_vente(vente.tarif_vendu, "4", LigneArticle.VALID, code_promo=None)

    assert vente.code_promo.nombre_d_utilisations() == 0


@pytest.mark.parametrize("statut_de_l_avoir", ["REFUNDED", "CREDIT_NOTE"])
def test_un_billet_rembourse_est_retire_du_compte(lieu, statut_de_l_avoir):
    """3 billets vendus avec le code, 1 rendu (remboursement Stripe ou avoir) :
    2 utilisations. La ligne d'avoir ne porte pas le code : il est lu sur la ligne
    d'origine.
    / 3 tickets sold with the code, 1 refunded or credited: 2 uses."""
    from BaseBillet.models import LigneArticle

    vente = creer_billetterie_et_code_promo()
    ligne_vendue = creer_ligne_de_vente(
        vente.tarif_vendu, "3", LigneArticle.VALID, vente.code_promo
    )
    creer_ligne_de_vente(
        vente.tarif_vendu,
        "-1",
        getattr(LigneArticle, statut_de_l_avoir),
        avoir_de=ligne_vendue,
    )

    assert vente.code_promo.nombre_d_utilisations() == 2


def test_un_code_dont_la_limite_est_atteinte_n_est_plus_utilisable(lieu):
    """Limite de 2, 2 billets vendus : le code est refusé, il ne reste aucune utilisation.
    / Limit of 2, 2 tickets sold: the code is refused, no use left."""
    from BaseBillet.models import LigneArticle

    vente = creer_billetterie_et_code_promo(usage_limit=2)
    creer_ligne_de_vente(vente.tarif_vendu, "2", LigneArticle.VALID, vente.code_promo)

    assert vente.code_promo.is_usable() is False
    assert vente.code_promo.remaining_uses() == 0


def test_un_code_sous_sa_limite_reste_utilisable(lieu):
    """Limite de 2, 1 billet vendu : le code reste utilisable, 1 utilisation restante.
    / Limit of 2, 1 ticket sold: the code stays usable, 1 use left."""
    from BaseBillet.models import LigneArticle

    vente = creer_billetterie_et_code_promo(usage_limit=2)
    creer_ligne_de_vente(vente.tarif_vendu, "1", LigneArticle.VALID, vente.code_promo)

    assert vente.code_promo.is_usable() is True
    assert vente.code_promo.remaining_uses() == 1
