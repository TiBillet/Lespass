"""
Code promo, prix payé et moyen de paiement dans l'admin et l'export des billets ;
« tout sélectionner » puis « Exporter » sans dépasser la limite de champs de Django.
/ Promo code, price paid and payment method in the ticket admin and export; "select all"
then "Export" without hitting Django's field limit.

LOCALISATION : tests/pytest/test_export_billets_code_promo.py

Code testé / Tested code :
- BaseBillet/models.py : Ticket.ligne_de_vente(), code_promo(), moyen_de_paiement() ;
  Reservation.noms_des_codes_promo()
- Administration/importers/ticket_exporter.py : colonnes price_paid, promotional_code,
  payment_method
- Administration/admin/mixins.py : ExportToutSelectionnerParLesFiltresMixin
- Administration/admin_tenant.py : _articles_des_ventes_pour_l_export

Issue GitHub #493. Les ventes sont posées directement par `create(status=…)` : c'est un
ÉTAT DE DÉPART, pas un test de paiement (tests/PIEGES.md, 9.41).
/ Sales are created directly as a starting state, not to test a payment.

Chaque test est marqué `django_db` : la transaction est annulée à la fin.
/ Every test runs in a rolled-back transaction.

Lancer / Run : make test ARGS="tests/pytest/test_export_billets_code_promo.py"
"""

import csv
import io
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.test import RequestFactory
from django_tenants.utils import tenant_context

from fabriques_panier import (
    catalogue_stripe_simule,
    creer_evenement_avec_tarif,
    creer_utilisateur,
    identifiant_unique,
    taches_celery_enregistrees,
)

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _langue_par_defaut_apres_chaque_test():
    """Les signaux activent la langue du lieu sans la remettre (tests/PIEGES.md, 10.5).
    / Signals activate the venue language without resetting it."""
    from django.utils import translation

    yield
    translation.deactivate()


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


def creer_une_reservation_en_ligne_avec_un_code_promo():
    """
    Une réservation en ligne de deux billets du même événement :
    - un billet offert par un code promo -100 % (tarif vendu à 0 €) ;
    - un billet plein tarif (10 €), sans code.
    Chaque billet a sa ligne de vente, comme le parcours en ligne (TicketCreator) :
    même réservation, même tarif vendu que le billet. Le billet lui-même ne porte pas
    de moyen de paiement.
    / An online booking with one ticket offered by a -100 % code and one full-price
    ticket, each with its sale line.
    """
    from BaseBillet.models import (
        LigneArticle,
        PaymentMethod,
        PriceSold,
        ProductSold,
        PromotionalCode,
        Reservation,
        Ticket,
    )

    billetterie = creer_evenement_avec_tarif(prix="10.00")
    code_promo = PromotionalCode.objects.create(
        name=f"TEST_export_code_{identifiant_unique()}",
        discount_rate=Decimal("100.00"),
        product=billetterie.produit,
    )
    produit_vendu, _produit_vendu_cree = ProductSold.objects.get_or_create(
        product=billetterie.produit, event=billetterie.evenement
    )
    tarif_vendu_avec_remise = PriceSold.objects.create(
        productsold=produit_vendu, price=billetterie.tarif, prix=Decimal("0.00")
    )
    tarif_vendu_plein = PriceSold.objects.create(
        productsold=produit_vendu, price=billetterie.tarif, prix=Decimal("10.00")
    )
    reservation = Reservation.objects.create(
        user_commande=creer_utilisateur(),
        event=billetterie.evenement,
        status=Reservation.VALID,
    )

    LigneArticle.objects.create(
        pricesold=tarif_vendu_avec_remise,
        reservation=reservation,
        qty=Decimal("1"),
        amount=0,
        status=LigneArticle.VALID,
        payment_method=PaymentMethod.FREE,
        promotional_code=code_promo,
    )
    LigneArticle.objects.create(
        pricesold=tarif_vendu_plein,
        reservation=reservation,
        qty=Decimal("1"),
        amount=1000,
        status=LigneArticle.VALID,
        payment_method=PaymentMethod.STRIPE_NOFED,
    )
    billet_offert = Ticket.objects.create(
        reservation=reservation,
        pricesold=tarif_vendu_avec_remise,
        status=Ticket.NOT_SCANNED,
    )
    billet_plein_tarif = Ticket.objects.create(
        reservation=reservation,
        pricesold=tarif_vendu_plein,
        status=Ticket.NOT_SCANNED,
    )
    return SimpleNamespace(
        code_promo=code_promo,
        reservation=reservation,
        billet_offert=billet_offert,
        billet_plein_tarif=billet_plein_tarif,
    )


def admin_du_modele(modele):
    """L'admin d'un modèle, tel qu'enregistré sur le site d'admin du lieu.
    / A model's admin, as registered on the venue admin site."""
    from Administration.admin.site import staff_admin_site

    return staff_admin_site._registry[modele]


# --------------------------------------------------------------------------
# Modèle : le code promo d'un billet et d'une réservation
# / Model: the promo code of a ticket and of a booking
# --------------------------------------------------------------------------


def test_le_billet_offert_par_un_code_porte_ce_code(lieu):
    """Le billet vendu avec le code retrouve le code sur sa ligne de vente.
    / The ticket sold with the code finds it on its sale line."""
    vente = creer_une_reservation_en_ligne_avec_un_code_promo()

    assert vente.billet_offert.code_promo() == vente.code_promo


def test_le_billet_plein_tarif_de_la_meme_reservation_n_a_pas_de_code(lieu):
    """Même réservation, autre tarif vendu : pas de code promo.
    / Same booking, other sold price: no promo code."""
    vente = creer_une_reservation_en_ligne_avec_un_code_promo()

    assert vente.billet_plein_tarif.code_promo() is None


def test_le_moyen_de_paiement_d_un_billet_en_ligne_vient_de_sa_ligne(lieu):
    """Le billet en ligne ne porte pas de moyen : on lit celui de sa ligne de vente.
    / An online ticket has no method: the sale line's is read."""
    from BaseBillet.models import PaymentMethod

    vente = creer_une_reservation_en_ligne_avec_un_code_promo()

    assert vente.billet_plein_tarif.payment_method is None
    assert vente.billet_plein_tarif.moyen_de_paiement() == str(
        PaymentMethod.STRIPE_NOFED.label
    )


def test_le_moyen_de_paiement_d_un_billet_de_caisse_est_celui_du_billet(lieu):
    """Un billet de caisse porte lui-même son moyen : il est lu sur le billet.
    / A POS ticket carries its own method: it is read on the ticket."""
    from BaseBillet.models import PaymentMethod, Ticket

    vente = creer_une_reservation_en_ligne_avec_un_code_promo()
    billet_de_caisse = Ticket.objects.create(
        reservation=vente.reservation,
        pricesold=vente.billet_plein_tarif.pricesold,
        status=Ticket.NOT_SCANNED,
        payment_method=PaymentMethod.CASH,
    )

    assert billet_de_caisse.moyen_de_paiement() == str(PaymentMethod.CASH.label)


def test_la_ligne_de_vente_d_un_billet_n_est_jamais_une_ligne_d_avoir(lieu):
    """
    Un billet remboursé a deux lignes sur son tarif vendu : la vente et l'avoir.
    La ligne de vente du billet est celle de la vente, avec son code promo.
    Les lignes n'ont pas d'ordre : la ligne d'avoir est placée en premier en base
    (la ligne d'origine est rattachée à la réservation après elle).
    / A refunded ticket has two lines on its sold price: the sale is returned.
    """
    from BaseBillet.models import LigneArticle

    vente = creer_une_reservation_en_ligne_avec_un_code_promo()
    ligne_vendue = LigneArticle.objects.get(
        reservation=vente.reservation, promotional_code__isnull=False
    )
    LigneArticle.objects.filter(pk=ligne_vendue.pk).update(reservation=None)
    LigneArticle.objects.create(
        pricesold=ligne_vendue.pricesold,
        reservation=vente.reservation,
        qty=Decimal("-1"),
        amount=0,
        status=LigneArticle.REFUNDED,
        credit_note_for=ligne_vendue,
    )
    LigneArticle.objects.filter(pk=ligne_vendue.pk).update(
        reservation=vente.reservation
    )

    assert vente.billet_offert.ligne_de_vente() == ligne_vendue
    assert vente.billet_offert.code_promo() == vente.code_promo


def test_la_reservation_affiche_le_nom_de_son_code_promo(lieu):
    """La réservation liste le code lu sur ses lignes, une seule fois.
    / The booking lists the code read on its lines, once."""
    vente = creer_une_reservation_en_ligne_avec_un_code_promo()

    assert vente.reservation.noms_des_codes_promo() == vente.code_promo.name


# --------------------------------------------------------------------------
# Export des billets : prix payé, code promo, moyen de paiement
# / Ticket export: price paid, promo code, payment method
# --------------------------------------------------------------------------


def exporter_les_billets_en_csv(admin_user, billets):
    """
    Exporte les billets donnés comme le bouton « Exporter » de l'admin, avec le
    queryset de l'admin (et donc son préchargement des lignes de vente).
    / Exports the given tickets like the admin button, with the admin queryset.

    :return: les lignes du CSV, une par billet, rangées par numéro de billet
    """
    from import_export.formats.base_formats import CSV

    from BaseBillet.models import Ticket

    admin_des_billets = admin_du_modele(Ticket)
    requete = RequestFactory().get("/")
    requete.user = admin_user

    identifiants_des_billets = []
    for billet in billets:
        identifiants_des_billets.append(billet.pk)
    billets_de_l_admin = admin_des_billets.get_queryset(requete).filter(
        pk__in=identifiants_des_billets
    )

    reponse = admin_des_billets._do_file_export(CSV(), requete, billets_de_l_admin)
    texte = reponse.content.decode("utf-8-sig")

    lignes_par_numero = {}
    for ligne in csv.DictReader(io.StringIO(texte)):
        lignes_par_numero[ligne["numero_uuid"]] = ligne
    return lignes_par_numero


def test_l_export_donne_le_prix_paye_et_le_code_du_billet_offert(lieu, admin_user):
    """Billet offert par le code : prix payé 0, nom du code, moyen « offert ».
    / Ticket offered by the code: price paid 0, code name, "free" method."""
    from BaseBillet.models import PaymentMethod

    vente = creer_une_reservation_en_ligne_avec_un_code_promo()

    lignes = exporter_les_billets_en_csv(
        admin_user, [vente.billet_offert, vente.billet_plein_tarif]
    )
    ligne_du_billet_offert = lignes[vente.billet_offert.numero_uuid()]

    assert Decimal(ligne_du_billet_offert["price_paid"]) == Decimal("0")
    assert ligne_du_billet_offert["promotional_code"] == vente.code_promo.name
    assert ligne_du_billet_offert["payment_method"] == str(PaymentMethod.FREE.label)


def test_l_export_donne_le_prix_paye_du_billet_plein_tarif_sans_code(lieu, admin_user):
    """Billet plein tarif : prix payé 10, pas de code, moyen de sa ligne.
    / Full-price ticket: price paid 10, no code, its line's method."""
    from BaseBillet.models import PaymentMethod

    vente = creer_une_reservation_en_ligne_avec_un_code_promo()

    lignes = exporter_les_billets_en_csv(
        admin_user, [vente.billet_offert, vente.billet_plein_tarif]
    )
    ligne_du_billet_plein_tarif = lignes[vente.billet_plein_tarif.numero_uuid()]

    assert Decimal(ligne_du_billet_plein_tarif["price_paid"]) == Decimal("10")
    assert ligne_du_billet_plein_tarif["promotional_code"] == ""
    assert ligne_du_billet_plein_tarif["payment_method"] == str(
        PaymentMethod.STRIPE_NOFED.label
    )


# --------------------------------------------------------------------------
# « Tout sélectionner » puis « Exporter » : par les filtres, pas par identifiants
# / "Select all" then "Export": by filters, not by ids
# --------------------------------------------------------------------------


def test_tout_selectionner_puis_exporter_redirige_vers_l_export_par_filtres(
    lieu, admin_user
):
    """
    Tout sélectionné : redirection vers la page d'export, avec les filtres de la liste.
    Aucun identifiant n'est écrit dans le formulaire : pas d'erreur 400 au-delà de
    1 000 objets.
    / All selected: redirect to the export page, with the list filters.
    """
    from BaseBillet.models_vente import Vente

    admin_des_ventes = admin_du_modele(Vente)
    requete = RequestFactory().post(
        "/admin/BaseBillet/vente/?nature__exact=VENTE&p=3",
        {"select_across": "1", "action": "export_admin_action"},
    )
    requete.user = admin_user

    reponse = admin_des_ventes.export_admin_action(requete, Vente.objects.all())

    assert reponse.status_code == 302
    assert reponse["Location"] == (
        "/admin/BaseBillet/vente/export/?nature__exact=VENTE&p=3"
    )


def test_une_selection_cochee_a_la_main_garde_l_export_par_identifiants(
    lieu, admin_user
):
    """
    Sélection cochée à la main : le formulaire d'export habituel de django-import-export,
    qui porte l'identifiant de la vente cochée dans un champ caché `export_items`.
    / Hand-ticked selection: the usual export form, with the ticked sale's id.
    """
    from BaseBillet.models_vente import Vente
    from BaseBillet.services_vente import ouvrir_vente

    vente_cochee = ouvrir_vente(origine="LP", nature=Vente.Nature.VENTE)
    admin_des_ventes = admin_du_modele(Vente)
    requete = RequestFactory().post(
        "/admin/BaseBillet/vente/",
        {"select_across": "0", "action": "export_admin_action"},
    )
    requete.user = admin_user

    reponse = admin_des_ventes.export_admin_action(
        requete, Vente.objects.filter(pk=vente_cochee.pk)
    )
    contenu = reponse.content.decode()

    assert reponse.status_code == 200
    assert 'name="export_items"' in contenu
    assert f'value="{vente_cochee.pk}"' in contenu


def test_les_trois_admins_avec_l_action_d_export_utilisent_le_mixin():
    """
    Ventes, billets et réservations de ressources ont l'action « Exporter » : le mixin
    doit passer AVANT ExportActionMixin, sinon sa méthode n'est jamais appelée.
    / The three admins with the export action use the mixin, before ExportActionMixin.
    """
    from import_export.admin import ExportActionMixin

    from Administration.admin.mixins import ExportToutSelectionnerParLesFiltresMixin
    from BaseBillet.models import Ticket
    from BaseBillet.models_vente import Vente
    from booking.models import Booking

    for modele in [Vente, Ticket, Booking]:
        ordre_d_heritage = type(admin_du_modele(modele)).__mro__

        assert ExportToutSelectionnerParLesFiltresMixin in ordre_d_heritage, modele
        position_du_mixin = ordre_d_heritage.index(
            ExportToutSelectionnerParLesFiltresMixin
        )
        position_d_import_export = ordre_d_heritage.index(ExportActionMixin)
        assert position_du_mixin < position_d_import_export, modele


def test_l_export_des_ventes_lit_la_ligne_d_origine_d_un_avoir_sans_requete(
    lieu, django_assert_num_queries
):
    """
    La colonne « Réf. avoir » lit la ligne d'origine (credit_note_for) : elle est
    préchargée, la lire ne fait aucune requête (pas une par avoir).
    / The credit note column reads the original line: prefetched, no query.
    """
    from Administration.admin_tenant import _articles_des_ventes_pour_l_export
    from BaseBillet.models import LigneArticle
    from BaseBillet.models_vente import Vente
    from BaseBillet.services_vente import ouvrir_vente

    vente = creer_une_reservation_en_ligne_avec_un_code_promo()
    ligne_vendue = vente.reservation.lignearticles.get(promotional_code__isnull=False)
    vente_d_avoir = ouvrir_vente(origine="LP", nature=Vente.Nature.AVOIR)
    LigneArticle.objects.create(
        vente=vente_d_avoir,
        pricesold=ligne_vendue.pricesold,
        qty=Decimal("-1"),
        amount=0,
        status=LigneArticle.REFUNDED,
        credit_note_for=ligne_vendue,
    )
    articles = list(
        _articles_des_ventes_pour_l_export(Vente.objects.filter(pk=vente_d_avoir.pk))
    )

    with django_assert_num_queries(0):
        for article in articles:
            article.credit_note_for.uuid


def test_le_code_promo_d_un_billet_de_l_admin_ne_coute_aucune_requete(
    lieu, admin_user, django_assert_num_queries
):
    """
    L'admin des billets précharge les lignes de vente et leur code : lire le code promo
    et le moyen de paiement d'un billet ne fait aucune requête (pas une par billet).
    / The ticket admin prefetches sale lines and codes: no query per ticket.
    """
    from BaseBillet.models import Ticket

    vente = creer_une_reservation_en_ligne_avec_un_code_promo()
    requete = RequestFactory().get("/")
    requete.user = admin_user
    billets_de_l_admin = list(
        admin_du_modele(Ticket)
        .get_queryset(requete)
        .filter(pk__in=[vente.billet_offert.pk, vente.billet_plein_tarif.pk])
    )

    with django_assert_num_queries(0):
        for billet in billets_de_l_admin:
            billet.code_promo()
            billet.moyen_de_paiement()
