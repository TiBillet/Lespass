"""
Les badges donnés automatiquement : adhésion, billet, inscription bénévole, ressource.
/ Automatic badges: membership, ticket, volunteer sign-up, resource booking.

LOCALISATION : tests/pytest/test_openbadge_sources.py

Code testé / Tested code : BaseBillet/triggers.py (demander_les_taches_d_une_adhesion_payee,
donner_les_badges_d_une_adhesion_payee), openbadge/signals.py
Spec : TECH_DOC/SESSIONS/OPENBADGE/SPEC.md (§5.3)

Les badges partent après le commit (transaction.on_commit) : chaque test exécute ces
rappels avec `django_capture_on_commit_callbacks(execute=True)`. Celery est intercepté.
Chaque test est marqué `django_db` : transaction annulée à la fin.
/ Badges go on commit: tests run the callbacks explicitly. Celery is intercepted.

Lancer / Run : make test ARGS="tests/pytest/test_openbadge_sources.py"
"""

import datetime

import pytest
from django.utils import timezone
from django_tenants.utils import tenant_context

from fabriques_panier import (
    configuration_modifiee,
    creer_adhesion,
    creer_evenement_avec_tarif,
    creer_ressource_avec_tarif,
    creer_une_adhesion_active,
    creer_utilisateur,
    identifiant_unique,
    taches_celery_enregistrees,
)

pytestmark = pytest.mark.django_db


def creer_un_badge():
    from openbadge.models import Badge

    return Badge.objects.create(nom=f"TEST_badge {identifiant_unique()}")


def noms_des_badges_de(personne):
    from openbadge.models import AttributionDeBadge

    noms = set()
    for attribution in AttributionDeBadge.objects.filter(user=personne).select_related(
        "badge"
    ):
        noms.add(attribution.badge.nom)
    return noms


# ---------------------------------------------------------------------------
# Adhésion / Membership
# ---------------------------------------------------------------------------


def test_adhesion_payee_donne_les_badges_du_produit(
    tenant, django_capture_on_commit_callbacks
):
    from types import SimpleNamespace

    from BaseBillet.triggers import demander_les_taches_d_une_adhesion_payee
    from openbadge.models import AttributionDeBadge

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        with taches_celery_enregistrees():
            badge_adherent = creer_un_badge()
            adhesion = creer_adhesion()
            adhesion.produit.badges_a_donner.add(badge_adherent)
            personne = creer_utilisateur()
            adhesion_payee = creer_une_adhesion_active(personne, adhesion)

            # La ligne d'article n'est lue que pour son pk (tâche de récompense, interceptée).
            # / The sale line is only read for its pk (reward task, intercepted).
            with django_capture_on_commit_callbacks(execute=True):
                demander_les_taches_d_une_adhesion_payee(
                    adhesion_payee, SimpleNamespace(pk=0)
                )

        attribution = AttributionDeBadge.objects.get(
            user=personne, badge=badge_adherent
        )
        assert attribution.origine == AttributionDeBadge.ADHESION


def test_adhesion_sans_user_ne_plante_pas(tenant, django_capture_on_commit_callbacks):
    from types import SimpleNamespace

    from BaseBillet.models import Membership
    from BaseBillet.triggers import demander_les_taches_d_une_adhesion_payee
    from openbadge.models import AttributionDeBadge

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        with taches_celery_enregistrees():
            badge_adherent = creer_un_badge()
            adhesion = creer_adhesion()
            adhesion.produit.badges_a_donner.add(badge_adherent)
            adhesion_vendue_en_caisse = Membership.objects.create(
                price=adhesion.tarif, user=None, status=Membership.LABOUTIK
            )

            with django_capture_on_commit_callbacks(execute=True):
                demander_les_taches_d_une_adhesion_payee(
                    adhesion_vendue_en_caisse, SimpleNamespace(pk=0)
                )

        assert not AttributionDeBadge.objects.filter(badge=badge_adherent).exists()


# ---------------------------------------------------------------------------
# Billet / Ticket
# ---------------------------------------------------------------------------


def creer_une_reservation_puis_ses_billets(acheteur, billetterie, statut):
    """
    Comme la caisse et l'admin : la réservation est enregistrée AVANT ses billets.
    / Like the POS and the admin: the reservation is saved BEFORE its tickets.
    """
    from BaseBillet.models import PriceSold, ProductSold, Reservation, Ticket

    reservation = Reservation.objects.create(
        user_commande=acheteur, event=billetterie.evenement, status=statut
    )
    produit_vendu, _created = ProductSold.objects.get_or_create(
        product=billetterie.produit, event=billetterie.evenement
    )
    tarif_vendu = PriceSold.objects.create(
        productsold=produit_vendu, price=billetterie.tarif, prix=billetterie.tarif.prix
    )
    Ticket.objects.create(
        reservation=reservation, pricesold=tarif_vendu, status=Ticket.NOT_SCANNED
    )
    return reservation


def test_reservation_validee_donne_les_badges_de_l_evenement_et_des_produits(
    tenant, django_capture_on_commit_callbacks
):
    from BaseBillet.models import Reservation

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        with taches_celery_enregistrees():
            badge_de_l_evenement = creer_un_badge()
            badge_du_produit = creer_un_badge()
            billetterie = creer_evenement_avec_tarif()
            billetterie.evenement.badges_a_donner.add(badge_de_l_evenement)
            billetterie.produit.badges_a_donner.add(badge_du_produit)
            acheteur = creer_utilisateur()

            with django_capture_on_commit_callbacks(execute=True):
                creer_une_reservation_puis_ses_billets(
                    acheteur, billetterie, Reservation.VALID
                )

        assert noms_des_badges_de(acheteur) == {
            badge_de_l_evenement.nom,
            badge_du_produit.nom,
        }


def test_reservation_gratuite_non_verifiee_ne_donne_rien_puis_verifiee_donne(
    tenant, django_capture_on_commit_callbacks
):
    from BaseBillet.models import Reservation

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        with taches_celery_enregistrees():
            badge_stagiaire = creer_un_badge()
            billetterie = creer_evenement_avec_tarif(prix="0.00")
            billetterie.evenement.badges_a_donner.add(badge_stagiaire)
            acheteur = creer_utilisateur()

            with django_capture_on_commit_callbacks(execute=True):
                reservation = creer_une_reservation_puis_ses_billets(
                    acheteur, billetterie, Reservation.FREERES
                )
            assert noms_des_badges_de(acheteur) == set()

            # L'email est vérifié : la réservation passe en FA.
            # / The email is verified: the reservation moves to FA.
            with django_capture_on_commit_callbacks(execute=True):
                reservation.status = Reservation.FREERES_USERACTIV
                reservation.save()

        assert noms_des_badges_de(acheteur) == {badge_stagiaire.nom}


def test_reservation_avec_un_billet_sans_tarif_donne_le_badge_de_l_evenement_sans_planter(
    tenant, django_capture_on_commit_callbacks
):
    """
    Un événement « action » crée un billet SANS tarif (pricesold vide, voir
    BaseBillet/validators.py, TicketCreator.method_A). Le badge de l'événement est donné,
    et la réservation ne plante pas.
    / An ACTION event creates a ticket WITHOUT price: the event badge is given, no crash.
    """
    from BaseBillet.models import Reservation, Ticket

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        with taches_celery_enregistrees():
            badge_benevole_action = creer_un_badge()
            billetterie = creer_evenement_avec_tarif(prix="0.00")
            billetterie.evenement.badges_a_donner.add(badge_benevole_action)
            participant = creer_utilisateur()

            with django_capture_on_commit_callbacks(execute=True):
                reservation = Reservation.objects.create(
                    user_commande=participant,
                    event=billetterie.evenement,
                    status=Reservation.CREATED,
                )
                Ticket.objects.create(reservation=reservation, status=Ticket.NOT_ACTIV)
                reservation.status = Reservation.FREERES_USERACTIV
                reservation.save()

        assert noms_des_badges_de(participant) == {badge_benevole_action.nom}


# ---------------------------------------------------------------------------
# Inscription bénévole / Volunteer sign-up
# ---------------------------------------------------------------------------


def test_inscription_benevole_donne_les_badges_de_la_tache_et_du_planning(
    tenant, django_capture_on_commit_callbacks
):
    from booking.models import (
        BesoinBenevole,
        InscriptionBenevole,
        PlanningBenevole,
        TacheBenevole,
    )

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        with taches_celery_enregistrees():
            badge_cuisinier = creer_un_badge()
            badge_festival = creer_un_badge()
            identifiant = identifiant_unique()
            planning = PlanningBenevole.objects.create(
                name=f"TEST_badge planning {identifiant}",
                slug=f"test-badge-{identifiant}",
            )
            planning.badges_a_donner.add(badge_festival)
            tache = TacheBenevole.objects.create(
                name=f"TEST_badge cuisine {identifiant}"
            )
            tache.badges_a_donner.add(badge_cuisinier)
            besoin = BesoinBenevole.objects.create(
                planning=planning,
                tache=tache,
                date=timezone.now().date() + datetime.timedelta(days=5),
                heure_debut=datetime.time(18, 0),
                heure_fin=datetime.time(21, 0),
                nombre_souhaite=2,
            )
            benevole = creer_utilisateur()

            with django_capture_on_commit_callbacks(execute=True):
                InscriptionBenevole.objects.create(besoin=besoin, user=benevole)

        assert noms_des_badges_de(benevole) == {badge_cuisinier.nom, badge_festival.nom}


# ---------------------------------------------------------------------------
# Réservation de ressource / Resource booking
# ---------------------------------------------------------------------------


def reserver_la_ressource(personne, ressource_et_tarif, statut):
    from booking.models import Booking

    return Booking.objects.create(
        resource=ressource_et_tarif.ressource,
        user=personne,
        start_datetime=ressource_et_tarif.debut_du_creneau,
        slot_duration_minutes=60,
        slot_count=1,
        status=statut,
    )


@pytest.mark.parametrize("statut_acquis", ["PA", "FU", "FR"])
def test_ressource_acquise_donne_le_badge(
    tenant, django_capture_on_commit_callbacks, statut_acquis
):
    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        with taches_celery_enregistrees():
            badge_atelier = creer_un_badge()
            ressource_et_tarif = creer_ressource_avec_tarif()
            ressource_et_tarif.ressource.badges_a_donner.add(badge_atelier)
            personne = creer_utilisateur()

            with django_capture_on_commit_callbacks(execute=True):
                reserver_la_ressource(personne, ressource_et_tarif, statut_acquis)

        assert noms_des_badges_de(personne) == {badge_atelier.nom}


def test_ressource_en_attente_ne_donne_rien(tenant, django_capture_on_commit_callbacks):
    from booking.models import Booking

    with tenant_context(tenant), configuration_modifiee(module_openbadge=True):
        with taches_celery_enregistrees():
            badge_atelier = creer_un_badge()
            ressource_et_tarif = creer_ressource_avec_tarif()
            ressource_et_tarif.ressource.badges_a_donner.add(badge_atelier)
            personne = creer_utilisateur()

            with django_capture_on_commit_callbacks(execute=True):
                reserver_la_ressource(
                    personne, ressource_et_tarif, Booking.ADMIN_WAITING
                )

        assert noms_des_badges_de(personne) == set()


def test_module_eteint_aucune_source_ne_donne_de_badge(
    tenant, django_capture_on_commit_callbacks
):
    with tenant_context(tenant), configuration_modifiee(module_openbadge=False):
        with taches_celery_enregistrees():
            badge_atelier = creer_un_badge()
            ressource_et_tarif = creer_ressource_avec_tarif()
            ressource_et_tarif.ressource.badges_a_donner.add(badge_atelier)
            personne = creer_utilisateur()

            with django_capture_on_commit_callbacks(execute=True):
                reserver_la_ressource(personne, ressource_et_tarif, "PA")

        assert noms_des_badges_de(personne) == set()
