"""
Fabriques des tests de l'app booking.
/ Factories for the booking app tests.

LOCALISATION : booking/tests/fabriques.py

Une ressource doit avoir un produit de catégorie « ressource » : `Resource.product` est
obligatoire. Les tests du moteur n'étudient pas les prix : ils reçoivent un produit avec un
seul tarif publié à 0 €. Une réservation y est donc gratuite, sans Stripe.
/ A resource needs a "resource" product (`Resource.product` is required). Engine tests don't
study prices: they get a product with a single published 0 € price (free booking, no Stripe).

Appeler à l'intérieur d'un schema_context(TENANT_SCHEMA), comme les autres fixtures.
/ Call inside a schema_context(TENANT_SCHEMA), like the other fixtures.
"""
from decimal import Decimal


def creer_produit_de_ressource(nom):
    """
    Crée un produit « ressource » et son tarif publié à 0 €. Rend le produit.
    Le nom porte le préfixe du fichier de test : le nettoyage le retrouve par ce préfixe.
    / Creates a resource product with its published 0 € price. Returns the product.
    The name carries the test file prefix, so the cleanup finds it.
    """
    from BaseBillet.models import Price, Product

    produit = Product.objects.create(name=nom, categorie_article=Product.RESOURCE)
    Price.objects.create(
        product=produit,
        name="Tarif gratuit",
        prix=Decimal("0.00"),
        publish=True,
    )
    return produit


def creer_salle_sans_creneau_avec_tarif_horaire(nom, capacity=1):
    """
    Crée une salle SANS aucun créneau hebdomadaire, avec un tarif de 10 €/h.
    Rend le couple (salle, tarif).
    / Creates a room with NO weekly slot and a 10 €/h rate. Returns (room, rate).

    Sert aux tests de la réservation par un administrateur : l'admin doit pouvoir
    réserver ou bloquer même sans créneau au planning.
    Utilisée par booking/tests/test_booking_par_admin.py et
    tests/pytest/test_booking_admin_ajout_reservation.py.

    Appeler dans un tenant_context, à l'intérieur d'une transaction annulée à la fin :
    une vente encaissée ne se supprime pas (registre comptable).
    / Call inside a tenant_context and a rolled-back transaction: a settled sale
    cannot be deleted.
    """
    from BaseBillet.models import Price
    from booking.models import Calendar, Resource, WeeklyOpening

    calendrier_sans_fermeture = Calendar.objects.create(name=nom)
    semaine_type_sans_creneau = WeeklyOpening.objects.create(name=nom)
    produit_de_la_salle = creer_produit_de_ressource(nom)
    salle = Resource.objects.create(
        name=nom,
        calendar=calendrier_sans_fermeture,
        weekly_opening=semaine_type_sans_creneau,
        capacity=capacity,
        product=produit_de_la_salle,
    )
    tarif_horaire = Price.objects.create(
        product=produit_de_la_salle,
        name="Tarif horaire",
        prix=Decimal("10.00"),
        publish=True,
    )
    return salle, tarif_horaire
