"""
Tests du champ « Type de caisse » dans l'admin des points de vente.
/ Tests of the "POS type" field in the point of sale admin.

LOCALISATION : tests/pytest/test_admin_point_de_vente_type.py

Le champ est une liste de boutons radio. Chaque choix porte sa description.
Seuls Direct, Billetterie et Restaurant sont proposes. Les points de vente Cashless
n'apparaissent plus dans l'admin : le bouton « check carte » les remplace.
/ The field is a radio list. Each choice carries its description.
Only Direct, Ticketing and Restaurant are offered. Cashless POS are hidden from the admin.

Sauf mention contraire, un test n'ecrit pas en base : les points de vente « existants » sont des
instances non enregistrees, marquees comme deja en base.
/ Unless stated, a test does not write to the DB: "existing" POS are unsaved instances flagged as saved.
"""

import importlib

import pytest
from django.apps import apps
from django.db import transaction
from django.urls import reverse
from django_tenants.utils import tenant_context

from Administration.admin.laboutik import PointDeVenteForm
from laboutik.models import PointDeVente


def _valeurs_des_choix_du_type(formulaire):
    """Les valeurs proposees par le champ « Type de caisse ».
    / Values offered by the "POS type" field."""
    valeurs = []
    for valeur, _libelle in formulaire.fields["comportement"].choices:
        valeurs.append(valeur)
    return valeurs


def _point_de_vente_deja_en_base(comportement):
    """Un point de vente qui se presente comme deja enregistre, sans toucher la base.
    / A POS that looks already saved, without touching the DB."""
    point_de_vente = PointDeVente(name="PV de test du type", comportement=comportement)
    point_de_vente._state.adding = False
    return point_de_vente


def test_creation_propose_direct_billetterie_et_restaurant(tenant):
    """A la creation, ni Cashless, ni Adhesions, ni Tireuse ne sont proposes.
    / On creation, neither Cashless, Memberships nor Tap are offered."""
    with tenant_context(tenant):
        formulaire = PointDeVenteForm()

        valeurs_proposees = _valeurs_des_choix_du_type(formulaire)

    assert valeurs_proposees == [
        PointDeVente.DIRECT,
        PointDeVente.BILLETTERIE,
        PointDeVente.RESTAURANT,
    ]


def test_point_de_vente_existant_garde_son_type_non_propose(tenant):
    """Un PV deja en « Adhesions » garde ce choix : l'enregistrer ne change pas son type.
    / A POS already in "Memberships" keeps it: saving does not change its type."""
    with tenant_context(tenant):
        point_de_vente_adhesion = _point_de_vente_deja_en_base(PointDeVente.ADHESION)
        formulaire = PointDeVenteForm(instance=point_de_vente_adhesion)

        valeurs_proposees = _valeurs_des_choix_du_type(formulaire)

    assert PointDeVente.ADHESION in valeurs_proposees
    assert PointDeVente.TIREUSE not in valeurs_proposees


def test_chaque_choix_affiche_sa_description_reliee_au_bouton(tenant):
    """La description est sous le choix, et reliee au bouton par aria-describedby.
    / The description sits under the choice, linked to the radio by aria-describedby."""
    with tenant_context(tenant):
        formulaire = PointDeVenteForm()
        html_du_champ = str(formulaire["comportement"])

    assert 'type="radio"' in html_du_champ
    assert 'aria-describedby="id_comportement_1-description"' in html_du_champ
    assert 'id="id_comportement_1-description"' in html_du_champ
    assert "Les tarifs des événements à venir" in html_du_champ


def test_page_d_ajout_affiche_les_boutons_radio(admin_client, tenant):
    """La page d'ajout de l'admin s'affiche avec les trois boutons radio.
    / The admin add page renders with the three radio buttons."""
    with tenant_context(tenant):
        adresse_de_la_page_d_ajout = reverse("staff_admin:laboutik_pointdevente_add")

    reponse = admin_client.get(adresse_de_la_page_d_ajout)

    assert reponse.status_code == 200
    contenu = reponse.content.decode()
    assert 'data-testid="radio-choix-D"' in contenu
    assert 'data-testid="radio-choix-C"' not in contenu
    assert 'data-testid="radio-choix-T"' in contenu
    assert 'data-testid="radio-choix-V"' in contenu
    assert 'data-testid="radio-choix-I"' not in contenu


def test_un_point_de_vente_cashless_n_apparait_plus_dans_l_admin(admin_client, tenant):
    """Un ancien point de vente Cashless n'est ni dans la liste des points de vente,
    ni dans le choix des points de vente d'un responsable de caisse.
    / An old Cashless POS is neither in the POS list nor in a manager's POS choice.

    Ce test ecrit en base (un point de vente cache), puis le supprime.
    / This test writes to the DB (a hidden POS), then deletes it.
    """
    nom_du_point_de_vente_cashless = "[test_admin_type] PV Cashless"
    nom_du_point_de_vente_direct = "[test_admin_type] PV Direct"
    with tenant_context(tenant):
        point_de_vente_cashless = PointDeVente.objects.create(
            name=nom_du_point_de_vente_cashless,
            comportement=PointDeVente.CASHLESS,
            hidden=True,
        )
        point_de_vente_direct = PointDeVente.objects.create(
            name=nom_du_point_de_vente_direct,
            comportement=PointDeVente.DIRECT,
            hidden=True,
        )
        adresse_de_la_liste = reverse("staff_admin:laboutik_pointdevente_changelist")
        adresse_d_ajout_d_un_responsable = reverse(
            "staff_admin:laboutik_responsablecaisse_add"
        )
    try:
        contenu_de_la_liste = admin_client.get(
            adresse_de_la_liste, {"q": "[test_admin_type]"}
        ).content.decode()
        contenu_de_l_ajout = admin_client.get(
            adresse_d_ajout_d_un_responsable
        ).content.decode()
    finally:
        with tenant_context(tenant):
            point_de_vente_cashless.delete()
            point_de_vente_direct.delete()

    # Le point de vente Direct sert de temoin : la recherche et le formulaire
    # affichent bien les points de vente.
    # / The Direct POS is the control: search and form do show POS.
    assert nom_du_point_de_vente_direct in contenu_de_la_liste
    assert nom_du_point_de_vente_cashless not in contenu_de_la_liste
    assert nom_du_point_de_vente_direct in contenu_de_l_ajout
    assert nom_du_point_de_vente_cashless not in contenu_de_l_ajout


def test_la_liste_produits_ne_propose_aucune_recharge(tenant):
    """La liste « Produits » d'un point de vente ne propose aucun produit de recharge :
    une recharge passe par le check carte ou par l'écran « client identifié ».
    / The POS "Products" list offers no top-up product."""
    from BaseBillet.models import Product

    with tenant_context(tenant):
        produits_de_recharge = Product.objects.filter(
            methode_caisse__in=[
                Product.RECHARGE_EUROS,
                Product.RECHARGE_CADEAU,
                Product.RECHARGE_TEMPS,
            ]
        )
        # Précondition : les données de démo contiennent des recharges. Sans elles,
        # ce test ne prouverait rien.
        # / Precondition: demo data holds top-ups, otherwise this proves nothing.
        assert produits_de_recharge.exists()

        formulaire = PointDeVenteForm()
        produits_proposes = formulaire.fields["products"].queryset

        assert not produits_proposes.filter(pk__in=produits_de_recharge).exists()
        assert produits_proposes.exists()


@pytest.mark.django_db
def test_la_liste_produits_ne_propose_aucun_article_pour_tireuse(tenant):
    """Un article pour tireuse connectée se vend à la tireuse : il n'est pas proposé
    dans un point de vente. Un article de caisse, lui, est proposé (témoin).
    / A connected-tap item is not offered in a POS; a POS item is (control)."""
    from BaseBillet.models import Product

    with tenant_context(tenant):
        article_de_tireuse = Product.objects.create(
            name="[test_admin_type] Blonde", categorie_article=Product.FUT
        )
        article_de_caisse = Product.objects.create(
            name="[test_admin_type] Chips", methode_caisse=Product.VENTE
        )

        produits_proposes = PointDeVenteForm().fields["products"].queryset

        assert not produits_proposes.filter(pk=article_de_tireuse.pk).exists()
        assert produits_proposes.filter(pk=article_de_caisse.pk).exists()


def test_choisir_restaurant_dans_l_admin_enregistre_le_type(admin_client, tenant):
    """Le gestionnaire choisit « Restaurant » dans l'admin : le type est enregistré.
    Les cases « Service direct » et « Accepte les commandes » ne sont pas affichées.
    / Picking "Restaurant" in the admin saves the type; both old checkboxes are gone.

    Ce test ecrit en base (un point de vente cache), puis le supprime.
    / This test writes to the DB (a hidden POS), then deletes it.
    """
    with tenant_context(tenant):
        point_de_vente = PointDeVente.objects.create(
            name="[test_admin_type] PV tables",
            comportement=PointDeVente.DIRECT,
            hidden=True,
        )
        adresse_de_la_fiche = reverse(
            "staff_admin:laboutik_pointdevente_change", args=[point_de_vente.pk]
        )
    try:
        contenu_de_la_fiche = admin_client.get(adresse_de_la_fiche).content.decode()
        reponse = admin_client.post(
            adresse_de_la_fiche,
            {
                "name": "[test_admin_type] PV tables",
                "icon": "",
                "comportement": PointDeVente.RESTAURANT,
                "poid_liste": "0",
                "hidden": "on",
                "code_journal": "",
            },
        )
        with tenant_context(tenant):
            point_de_vente.refresh_from_db()
    finally:
        with tenant_context(tenant):
            point_de_vente.delete()

    assert 'name="service_direct"' not in contenu_de_la_fiche
    assert 'name="accepte_commandes"' not in contenu_de_la_fiche
    assert reponse.status_code == 302
    assert point_de_vente.comportement == PointDeVente.RESTAURANT


@pytest.mark.parametrize(
    "type_avant, service_direct, accepte_commandes, type_attendu",
    [
        # Mode commande : devient Restaurant. / Order mode: becomes Restaurant.
        ("D", False, True, "V"),
        ("D", True, True, "V"),
        ("D", False, False, "V"),
        ("A", True, True, "V"),
        ("V", False, True, "V"),
        # Pas de mode commande : Direct, ou type garde. / No order mode.
        ("D", True, False, "D"),
        ("V", True, False, "D"),
        ("A", True, False, "A"),
        # Types jamais changes. / Types never changed.
        ("T", True, True, "T"),
        ("C", True, True, "C"),
        ("I", True, True, "I"),
    ],
)
def test_la_migration_donne_le_type_restaurant(
    tenant, type_avant, service_direct, accepte_commandes, type_attendu
):
    """La migration 0012 lit les deux anciennes cases et choisit le type.
    Tout est annulé à la fin : la migration agit sur tous les points de vente du lieu.
    / Migration 0012 turns both old checkboxes into the type. Everything is rolled back."""
    migration_0012 = importlib.import_module("laboutik.migrations.0012_type_restaurant")
    with tenant_context(tenant):
        with transaction.atomic():
            point_de_vente = PointDeVente.objects.create(
                name="[test_admin_type] PV migration",
                comportement=type_avant,
                service_direct=service_direct,
                accepte_commandes=accepte_commandes,
                hidden=True,
            )
            migration_0012.donner_le_type_restaurant(apps, None)
            point_de_vente.refresh_from_db()
            type_apres = point_de_vente.comportement
            transaction.set_rollback(True)

    assert type_apres == type_attendu
