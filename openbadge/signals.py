"""
Les signaux de l'app openbadge : donner les badges après une action, et lancer
l'envoi vers Brevo et Ghost.
/ openbadge signals: award badges after an action, and start the Brevo/Ghost push.

LOCALISATION : openbadge/signals.py

Branché par openbadge/apps.py (ready).
Spec : TECH_DOC/SESSIONS/OPENBADGE/SPEC.md (§5.2, §5.3)

Pourquoi des signaux, alors que le projet préfère les appels explicites : pour les
billets et les ressources, il n'existe aucune fonction unique de confirmation (une
dizaine de chemins pour les billets, quatre pour les ressources). Un post_save par
modèle est le seul point qui les couvre tous. Les adhésions, elles, ont un point
unique : BaseBillet/triggers.py, demander_les_taches_d_une_adhesion_payee.
/ No single confirmation function exists for tickets and resources: one post_save per
model is the only point covering every path. Memberships use an explicit call.

Toutes les attributions partent en transaction.on_commit :
- la vente ou l'inscription est enregistrée d'abord. Une erreur de badge ne peut pas
  annuler cet enregistrement en base. Elle n'est pas étouffée pour autant : elle remonte
  (Sentry), comme toute erreur du projet ;
- en caisse et dans l'admin, la réservation est enregistrée AVANT ses billets. Lus tout
  de suite, les billets seraient absents, et les badges de leurs produits perdus.
/ Every award runs on commit: the sale is saved first, and the tickets exist by then.
"""

from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils.formats import date_format
from django.utils.timezone import localtime

from BaseBillet.models import Reservation
from booking.models import Booking, InscriptionBenevole
from openbadge.models import AttributionDeBadge
from openbadge.services import (
    STATUTS_DE_BOOKING_ACQUIS,
    STATUTS_DE_RESERVATION_ACQUISE,
    attribuer_les_badges_de,
    le_module_openbadge_est_actif,
)


@receiver(post_save, sender=AttributionDeBadge)
def lancer_l_envoi_vers_brevo_et_ghost(sender, instance, created, **kwargs):
    """
    Une personne vient de recevoir un badge : on la pousse vers Brevo et Ghost, après le commit.
    / A person just received a badge: push them to Brevo and Ghost, after commit.

    LOCALISATION : openbadge/signals.py

    C'est l'endroit qui lance cet envoi pour toute attribution enregistrée une par une
    (service, inline de la fiche utilisateur, rattrapage). Seule exception : l'action
    groupée « Ajouter ou retirer d'un groupe » (Administration/admin/openbadge.py) crée
    les lignes par bulk_create, qui n'envoie pas de post_save : elle lance elle-même la
    même tâche.
    / Starts the push for every award saved one by one. Exception: the admin bulk action
    uses bulk_create (no post_save) and starts the same task itself.
    """
    if not created:
        return

    # Import ici : openbadge/tasks.py importe BaseBillet/tasks.py, lourd et chargé tard.
    # / Imported here: the tasks module pulls in BaseBillet/tasks.py.
    from openbadge.tasks import envoyer_le_badge_vers_brevo_et_ghost

    uuid_de_l_attribution = str(instance.uuid)
    transaction.on_commit(
        lambda: envoyer_le_badge_vers_brevo_et_ghost.delay(uuid_de_l_attribution)
    )


@receiver(post_save, sender=Reservation)
def donner_les_badges_d_une_reservation_acquise(sender, instance, **kwargs):
    """
    Un billet est acquis : l'acheteur reçoit les badges de l'événement et ceux des
    produits de ses billets.
    / A ticket is secured: the buyer gets the event's badges and the ticket products' badges.

    LOCALISATION : openbadge/signals.py

    FLUX (chemins couverts) :
    - paiement Stripe : BaseBillet/signals.py, set_ligne_article_paid → status PAID
    - billet gratuit : BaseBillet/validators.py, puis FA à la vérification de l'email
    - panier : BaseBillet/services_commande.py
    - admin : Administration/admin_tenant.py, ReservationAddAdmin (créée directement en VALID)
    - caisse : laboutik/views.py, _creer_billets_depuis_panier (créée directement en VALID)
    - API v2 : api_v2/serializers.py, ReservationCreateSerializer (confirmed → VALID)
    - ticket_celery_mailer (BaseBillet/tasks.py) qui passe la réservation en VALID

    Les billets sont lus en on_commit : voir l'en-tête du fichier.
    Le badge est donné à l'acheteur seulement : les autres noms des billets n'ont pas de compte.
    / Tickets are read on commit. The badge goes to the buyer only.
    """
    if instance.status not in STATUTS_DE_RESERVATION_ACQUISE:
        return
    if not le_module_openbadge_est_actif():
        return

    pk_de_la_reservation = instance.pk

    def donner_les_badges_apres_le_commit():
        reservation = Reservation.objects.select_related("event", "user_commande").get(
            pk=pk_de_la_reservation
        )
        acheteur = reservation.user_commande
        evenement = reservation.event
        detail_de_l_origine = f"Billet : {evenement.name}"

        attribuer_les_badges_de(
            evenement, acheteur, AttributionDeBadge.BILLET, detail_de_l_origine
        )

        # Les produits des billets, chacun une seule fois.
        # / The tickets' products, each once.
        produits_deja_traites = set()
        billets_de_la_reservation = reservation.tickets.select_related(
            "pricesold__productsold__product"
        )
        for billet in billets_de_la_reservation:
            # Un billet d'événement « action » n'a pas de tarif (pricesold vide,
            # TicketCreator.method_A) : il n'a donc pas de produit dont lire les badges.
            # / An ACTION event ticket has no price, hence no product.
            if billet.pricesold is None:
                continue
            produit_du_billet = billet.pricesold.productsold.product
            if produit_du_billet.pk in produits_deja_traites:
                continue
            produits_deja_traites.add(produit_du_billet.pk)
            attribuer_les_badges_de(
                produit_du_billet,
                acheteur,
                AttributionDeBadge.BILLET,
                detail_de_l_origine,
            )

    transaction.on_commit(donner_les_badges_apres_le_commit)


@receiver(post_save, sender=InscriptionBenevole)
def donner_les_badges_d_une_inscription_benevole(sender, instance, created, **kwargs):
    """
    Une personne s'inscrit sur un besoin : elle reçoit les badges de la tâche et ceux
    du planning.
    / A person signs up for a need: they get the task's and the planning's badges.

    LOCALISATION : openbadge/signals.py

    FLUX (chemins couverts) :
    - la personne elle-même : booking/views_benevolat.py, inscrire
    - l'équipe du lieu : booking/views_benevolat.py, inscrire_une_personne
    - API v2 : api_v2/views_benevolat.py, VolunteerSignupViewSet.create
    - les commandes de démo

    Le badge part tout de suite, sans attendre la vérification de l'email : la personne
    est connue de l'équipe du lieu (spec §5.3).
    / The badge goes right away.
    """
    if not created:
        return
    if not le_module_openbadge_est_actif():
        return

    pk_de_l_inscription = instance.pk

    def donner_les_badges_apres_le_commit():
        # Se retirer = supprimer la ligne. Si la personne s'est retirée avant le commit,
        # il n'y a plus d'inscription, donc aucun badge à donner.
        # / Withdrawing deletes the row: no sign-up left, no badge to give.
        inscription = (
            InscriptionBenevole.objects.select_related(
                "user", "besoin__tache", "besoin__planning"
            )
            .filter(pk=pk_de_l_inscription)
            .first()
        )
        if inscription is None:
            return
        besoin = inscription.besoin
        date_du_besoin = date_format(besoin.date, format="SHORT_DATE_FORMAT")
        detail_de_l_origine = f"{besoin.tache.name}, {date_du_besoin}"

        attribuer_les_badges_de(
            besoin.tache,
            inscription.user,
            AttributionDeBadge.BENEVOLAT,
            detail_de_l_origine,
        )
        attribuer_les_badges_de(
            besoin.planning,
            inscription.user,
            AttributionDeBadge.BENEVOLAT,
            detail_de_l_origine,
        )

    transaction.on_commit(donner_les_badges_apres_le_commit)


@receiver(post_save, sender=Booking)
def donner_les_badges_d_une_reservation_de_ressource(sender, instance, **kwargs):
    """
    Une réservation de ressource est acquise : la personne reçoit les badges de la ressource.
    / A resource booking is secured: the person gets the resource's badges.

    LOCALISATION : openbadge/signals.py

    FLUX (chemins couverts) :
    - gratuit : booking/booking_engine.py, confirmer_booking_gratuit (FU ou FR)
    - Stripe : BaseBillet/triggers.py, trigger_C (PA)
    - admin : booking/booking_engine.py, creer_booking_par_admin (FU ou PA)
    - panier : BaseBillet/services_commande.py
    """
    if instance.status not in STATUTS_DE_BOOKING_ACQUIS:
        return
    if instance.user_id is None:
        return
    if not le_module_openbadge_est_actif():
        return

    pk_du_booking = instance.pk

    def donner_les_badges_apres_le_commit():
        reservation_de_ressource = Booking.objects.select_related(
            "resource", "user"
        ).get(pk=pk_du_booking)
        date_du_creneau = date_format(
            localtime(reservation_de_ressource.start_datetime),
            format="SHORT_DATE_FORMAT",
        )
        detail_de_l_origine = (
            f"{reservation_de_ressource.resource.name}, {date_du_creneau}"
        )

        attribuer_les_badges_de(
            reservation_de_ressource.resource,
            reservation_de_ressource.user,
            AttributionDeBadge.RESSOURCE,
            detail_de_l_origine,
        )

    transaction.on_commit(donner_les_badges_apres_le_commit)
