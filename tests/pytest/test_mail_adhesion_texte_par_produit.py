"""
Tests du texte ajouté au mail d'adhésion : celui du produit, ou celui du lieu.
/ Tests of the extra text in the membership mail: the product's, or the venue's.

LOCALISATION : tests/pytest/test_mail_adhesion_texte_par_produit.py

RÈGLE MÉTIER TESTÉE
Le lieu peut écrire un texte pour le mail d'adhésion, dans sa configuration
(`Configuration.additional_text_in_membership_mail`). Un produit d'adhésion peut avoir
son propre texte (`Product.additional_text_in_membership_mail`).
- Si le produit a un texte, c'est lui qui part. Il REMPLACE le texte du lieu.
- Si le produit n'a pas de texte, c'est le texte du lieu qui part.
Les deux textes ne partent jamais ensemble.
/ A product's own text REPLACES the venue text. Without it, the venue text is sent.

CODE PARCOURU / CODE EXERCISED
- BaseBillet/tasks.py — context_for_membership_email() : la clé `main_text_2` du
  contexte du mail porte ce texte.

SIMULATIONS
Chaque test est marqué `django_db` : la transaction est annulée à la fin (tests/PIEGES.md
13.1). Le texte du lieu est posé EN MÉMOIRE par `configuration_modifiee()`, jamais
enregistré (tests/PIEGES.md 13.22). Le texte du produit est écrit par `update()` : un
`save()` déclencherait les signaux de Product (appel à Fedow).
/ Rolled-back transaction per test. Venue text set in memory only. Product text written
with update() to skip the Product signals.

Lancer / Run : make test ARGS="tests/pytest/test_mail_adhesion_texte_par_produit.py"
"""

import pytest
from django_tenants.utils import tenant_context

from BaseBillet.models import Product
from BaseBillet.tasks import context_for_membership_email
from fabriques_panier import (
    configuration_modifiee,
    creer_adhesion,
    creer_une_adhesion_active,
    creer_utilisateur,
)

pytestmark = pytest.mark.django_db

TEXTE_DU_LIEU = "<p>Texte du lieu : nos statuts sont en ligne.</p>"
TEXTE_DU_PRODUIT = "<p>Texte du produit : rendez-vous à l'assemblée générale.</p>"


@pytest.fixture(autouse=True)
def _langue_par_defaut_apres_chaque_test():
    """context_for_membership_email() active la langue du lieu sans la remettre
    (tests/PIEGES.md, 10.5).
    / context_for_membership_email() activates the venue language without resetting it."""
    from django.utils import translation

    yield
    translation.deactivate()


@pytest.fixture
def lieu(tenant):
    """
    Le lieu `lespass`, avec un texte de mail d'adhésion dans sa configuration.
    / The `lespass` venue, with a membership mail text in its configuration.

    `tenant_context` (et non `schema_context`) : la fonction testée lit le domaine du
    lieu (`connection.tenant.get_primary_domain()`).
    / tenant_context, not schema_context: the tested function reads the venue domain.
    """
    with tenant_context(tenant):
        with configuration_modifiee(additional_text_in_membership_mail=TEXTE_DU_LIEU):
            yield tenant


def creer_une_adhesion_avec_ce_texte_de_produit(texte_du_produit):
    """
    Crée une adhésion payée, sur un produit qui porte ce texte de mail.
    / Creates a paid membership, on a product carrying this mail text.
    """
    adhesion = creer_adhesion(prix="20.00")
    Product.objects.filter(pk=adhesion.produit.pk).update(
        additional_text_in_membership_mail=texte_du_produit,
    )
    adherente = creer_utilisateur(prenom="Ada", nom="Lovelace")
    return creer_une_adhesion_active(adherente, adhesion)


def test_le_texte_du_produit_remplace_celui_du_lieu(lieu):
    """
    Le produit a son propre texte : le mail porte ce texte, et pas celui du lieu.
    / The product has its own text: the mail carries it, not the venue text.
    """
    adhesion_payee = creer_une_adhesion_avec_ce_texte_de_produit(TEXTE_DU_PRODUIT)

    contexte_du_mail = context_for_membership_email(adhesion_payee)

    assert "rendez-vous à l'assemblée générale" in contexte_du_mail["main_text_2"]
    assert "nos statuts sont en ligne" not in contexte_du_mail["main_text_2"]


def test_sans_texte_de_produit_le_texte_du_lieu_part(lieu):
    """
    Le produit n'a pas de texte : le mail porte le texte du lieu.
    On écrit une chaîne vide, comme l'admin quand le champ est vidé.
    / No product text (empty string, as the admin saves it): the venue text is sent.
    """
    adhesion_payee = creer_une_adhesion_avec_ce_texte_de_produit("")

    contexte_du_mail = context_for_membership_email(adhesion_payee)

    assert "nos statuts sont en ligne" in contexte_du_mail["main_text_2"]
