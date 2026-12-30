import logging
from datetime import timedelta

import requests
from django.conf import settings
from django.db import connection, transaction
from django.utils.translation import gettext as _
from django.db.models import Q
from django.db.models.signals import pre_save, post_save, post_delete
from django.dispatch import receiver
from django.utils import timezone

from ApiBillet.serializers import get_or_create_price_sold, dec_to_int
from AuthBillet.models import TibilletUser
from BaseBillet.models import Reservation, LigneArticle, Ticket, Paiement_stripe, Product, Price, \
    PaymentMethod, Membership, SaleOrigin, Configuration, Event, PostalAddress, PROXYS_PRODUCT, \
    DUREE_D_UN_PAIEMENT_EN_COURS
from BaseBillet.tasks import ticket_celery_mailer, webhook_reservation, notifier_une_reservation, \
    trigger_product_update_tasks, send_sale_to_laboutik, send_refund_to_laboutik, webhook_membership, \
    refill_from_lespass_to_user_wallet_from_ticket_scanned
from BaseBillet.models_vente import Vente
from BaseBillet.services_vente import (
    ajouter_article,
    ajouter_reglement,
    annuler_vente,
    encaisser_vente,
    encaisser_vente_stripe,
    ouvrir_vente,
)
from BaseBillet.triggers import TRIGGER_LigneArticlePaid_ActionByCategorie
from booking.models import Booking
from fedow_connect.fedow_api import AssetFedow
from fedow_connect.models import FedowConfig
from TiBillet.identifiants_pour_les_logs import uuid_court
from laboutik.views import _taux_tva_de_la_ligne_de_caisse

logger = logging.getLogger(__name__)


########################################################################
######################## SIGNAL PRE & POST SAVE ########################
########################################################################


######################## SIGNAL PAIEMENT STRIPE ########################


def set_ligne_article_paid(old_instance: Paiement_stripe, new_instance: Paiement_stripe):
    # Type :
    logger.info(
        f"    START PAIEMENT_STRIPE set_ligne_article_paid {new_instance} -> {old_instance.status} to {new_instance.status}")

    logger.info(f"        On passe toutes les ligne_article non validées en PAID et save() :")
    lignes_article = new_instance.lignearticles.exclude(status=LigneArticle.VALID)
    for ligne_article in lignes_article:
        # Chaque passage en PAID activera le pre_save triggers.LigneArticlePaid_ActionByCategorie
        # # Si toutes les lignes sont validées, ça met le paiement stripe en valid via set_paiement_stripe_valid
        # ligne_article.payment_method = PaymentMethod.STRIPE_NOFED
        logger.info(f"            {ligne_article.pricesold} {ligne_article.status} to {LigneArticle.PAID} : save()")
        ligne_article.status = LigneArticle.PAID
        ligne_article.save()

    # On rassemble toutes les reservations à valider : la FK legacy (flow mono-event)
    # + les FK sur les LigneArticle (nouveau : flow panier multi-events).
    # Le set() dédoublonne automatiquement : flow mono-event = 1 seule reservation.
    # / Gather all reservations to validate: legacy FK (mono-event flow) + FKs on
    # LigneArticle (new: multi-event cart flow). set() dedupes: mono-event = 1 single reservation.
    reservations_a_valider = set()
    if new_instance.reservation:
        reservations_a_valider.add(new_instance.reservation)

    for ligne in new_instance.lignearticles.all():
        if ligne.reservation:
            reservations_a_valider.add(ligne.reservation)

    # Panier : une réservation qui ne contient que des « réservations gratuites » n'a aucune
    # ligne de vente. Elle attend pourtant le paiement de sa Commande (par exemple quand
    # l'adhésion payée dans le même panier ouvre ce tarif) : on la valide avec les autres.
    # / Cart: a free-bookings-only reservation has no sale line but waits for its Order's
    # payment: validate it with the others.
    from BaseBillet.models import Commande
    commande_de_ce_paiement = Commande.objects.filter(paiement_stripe=new_instance).first()
    if commande_de_ce_paiement:
        for reservation in commande_de_ce_paiement.reservations.all():
            reservations_a_valider.add(reservation)

    if reservations_a_valider:
        logger.info(
            f"        PAIEMENT_STRIPE set_ligne_article_paid : {len(reservations_a_valider)} reservation(s) à valider")
        for reservation in reservations_a_valider:
            logger.info(f"        On passe la reservation {str(reservation.uuid)[:8]} en PAID et save()")
            reservation.status = Reservation.PAID
            reservation.save()

    # Le point d'encaissement unique de la vente en ligne, EN DERNIER : après le
    # passage des lignes et des réservations en payé. Aucune exception ne sort d'ici :
    # le client est payé et ses billets partent ; la vente reste EN_ATTENTE et se rejoue
    # en rappelant `encaisser_vente_stripe(paiement)`. Sans ce `try`, le paiement
    # resterait PENDING et Stripe rejouerait tout.
    # / The single settlement point, LAST. No exception leaves here: the customer is
    # paid; the sale stays PENDING and is replayed by calling the function again.
    try:
        encaisser_vente_stripe(new_instance)
    except Exception as erreur:
        logger.error(
            f"Encaissement de la vente du paiement Stripe {new_instance.uuid} en "
            f"échec, vente laissée en attente : {erreur!r}"
        )

    logger.info(f"    END PAIEMENT_STRIPE set_ligne_article_paid")


def expire_paiement_stripe(old_instance, new_instance):
    # Une session expirée ne change rien à la vente : elle reste EN_ATTENTE, sans
    # numéro. Un paiement tardif (EXPIRE → PAID) l'encaisse telle quelle.
    # / An expired session changes nothing to the sale: it stays PENDING.
    logger.info(f"    SIGNAL PAIEMENT STRIPE expire_paiement_stripe {old_instance.status} to {new_instance.status}")


def annuler_la_vente_du_paiement_stripe(old_instance, new_instance):
    """
    Stripe dit « non » (`PENDING → CANCELED`) : la vente du paiement passe ANNULEE,
    sans numéro, si elle est encore EN_ATTENTE. Un paiement sans vente (antérieur au
    chantier) : rien.
    / Stripe says no (PENDING -> CANCELED): the payment's pending sale is cancelled.

    LOCALISATION : BaseBillet/signals.py (transition du pre_save de Paiement_stripe)
    """
    logger.info(
        f"    SIGNAL PAIEMENT STRIPE annuler_la_vente_du_paiement_stripe "
        f"{old_instance.status} to {new_instance.status}"
    )
    vente_du_paiement = new_instance.vente
    if vente_du_paiement is None:
        return
    if vente_du_paiement.statut == Vente.Statut.EN_ATTENTE:
        # Aucune exception ne sort d'ici : le paiement passe CANCELED quoi qu'il arrive.
        # Si l'annulation échoue (vente devenue REGLEE entre-temps, erreur de base), la
        # vente reste telle quelle et l'erreur est journalisée (Sentry). Sans ce `try`,
        # le paiement resterait PENDING et Stripe rejouerait l'annonce.
        # / No exception leaves here: the payment turns CANCELED anyway. A failed
        # cancellation leaves the sale as is and is logged (Sentry).
        try:
            annuler_vente(vente_du_paiement)
        except Exception as erreur:
            logger.error(
                f"Annulation de la vente du paiement Stripe {new_instance.uuid} en "
                f"échec, vente laissée telle quelle : {erreur!r}"
            )


def valide_stripe_paiement(old_instance, new_instance):
    logger.info(f"    SIGNAL PAIEMENT STRIPE valide_stripe_paiement {old_instance.status} to {new_instance.status}")


######################## SIGNAL LIGNE ARTICLE ########################

# post_save ici nécéssaire pour mettre a jour le status du paiement stripe en validé
# si toutes les lignes articles sont save en VALID.
# @receiver(post_save, sender=LigneArticle)

def set_paiement_stripe_valid(old_instance: LigneArticle, new_instance: LigneArticle):
    logger.info(
        f"    START SIGNAL LIGNE_ARTICLE set_paiement_stripe_valid {old_instance.status} to {new_instance.status}")
    if new_instance.status == LigneArticle.VALID:
        # Si paiement stripe :
        if new_instance.paiement_stripe:

            # On exclut l'instance en cours, car elle n'est pas encore validée en DB : on est sur du signal pre_save
            # on teste ici : Si toutes les autres lignes sont valides et que celle ci l'est aussi.
            lignes_meme_panier = new_instance.paiement_stripe.lignearticles.all().exclude(
                uuid=new_instance.uuid)
            lignes_meme_panier_valide = lignes_meme_panier.filter(status=LigneArticle.VALID).exclude(
                uuid=new_instance.uuid)

            # Si toutes les lignes du même panier sont validés
            logger.info(
                f"        On test si toute les autres lignes sont validées : {len(lignes_meme_panier) == len(lignes_meme_panier_valide)}")
            if len(lignes_meme_panier) == len(lignes_meme_panier_valide):
                # on passe le status du paiement stripe en VALID
                logger.info(
                    f"         OK ! Toute les lignes sont valides, on passe le paiement_stripe {new_instance.paiement_stripe} de {new_instance.paiement_stripe.status} à {Paiement_stripe.VALID}")
                new_instance.paiement_stripe.status = Paiement_stripe.VALID
                logger.info(f"        paiement_stripe traitement_en_cours = False")
                new_instance.paiement_stripe.traitement_en_cours = False
                new_instance.paiement_stripe.save()
            else:
                logger.info(
                    f"         PAS OK, il doit y avoir d'autres lignes à valider : {len(lignes_meme_panier)} != {len(lignes_meme_panier_valide)}")

    logger.info(
        f"    END SIGNAL LIGNE_ARTICLE set_paiement_stripe_valid {old_instance.status} to {new_instance.status}")


def ligne_article_paid(old_instance: LigneArticle, new_instance: LigneArticle):
    # MACHINE A ETAT pour les ventes, activé lorsque LigneArticle passe à PAID
    # Actions qui se lancent en fonction de la catégorie d'article ( adhésion, don, reservation, etc ... )
    logger.info(
        f"    LIGNE ARTICLE ligne_article_paid {new_instance} -> {old_instance.status} to {new_instance.status}")
    TRIGGER_LigneArticlePaid_ActionByCategorie(new_instance)

    # Si toutes les lignes sont validées, ça met le paiement stripe en valid.
    set_paiement_stripe_valid(old_instance, new_instance)

def ligne_article_refunded(old_instance: LigneArticle, new_instance: LigneArticle):
    """
    Remboursement Stripe (ligne REFUNDED) : envoyé à l'ancien LaBoutik (V1), comme la
    vente en ligne qu'il rembourse.
    / Stripe refund (REFUNDED line): sent to legacy LaBoutik (V1), like its online sale.

    L'envoi part APRÈS la validation de la transaction (`on_commit`) : le worker trouve
    alors la ligne écrite, et une transaction annulée n'envoie rien.
    / Sent AFTER the commit: the worker finds the written line; a rollback sends nothing.
    """
    if not new_instance.sended_to_laboutik:
        logger.info(
            f"    LIGNE ARTICLE ligne_article_refunded {new_instance} -> {old_instance.status} to {new_instance.status}")
        pk_de_la_ligne = new_instance.pk
        transaction.on_commit(lambda: send_refund_to_laboutik.delay(pk_de_la_ligne))


def ligne_article_credit_note(old_instance: LigneArticle, new_instance: LigneArticle):
    """
    Avoir comptable (ligne CREDIT_NOTE) : aucun avoir fait dans l'admin (origine ADMIN :
    bouton « Avoir », annulations admin, annulation d'adhésion) ne part à l'ancien
    LaBoutik (V1). Les ventes admin n'y partent pas : leurs avoirs non plus (décision du
    mainteneur, 2026-10-02).
    / Credit note: no admin-made credit note (ADMIN origin) is sent to legacy LaBoutik
    V1, as admin sales are not sent there either.

    Aujourd'hui, tous les producteurs de lignes CREDIT_NOTE sont d'origine ADMIN
    (`ecrire_la_vente_d_avoir_d_une_ligne`, BaseBillet/services_vente.py) : rien ne part.
    La branche d'envoi reste pour un futur producteur d'une autre origine. Elle part
    après la validation de la transaction (`on_commit`).
    / Today every CREDIT_NOTE producer is ADMIN: nothing is sent. The sending branch is
    kept for a future producer of another origin, after the commit.
    """
    avoir_fait_dans_l_admin = new_instance.sale_origin == SaleOrigin.ADMIN
    if avoir_fait_dans_l_admin:
        logger.info(
            f"    LIGNE ARTICLE ligne_article_credit_note {new_instance} : avoir admin, "
            f"pas d'envoi à LaBoutik V1")
        return

    if not new_instance.sended_to_laboutik:
        logger.info(
            f"    LIGNE ARTICLE ligne_article_credit_note {new_instance} -> {old_instance.status} to {new_instance.status}")
        # Même tâche que le remboursement (même structure : quantité négative).
        # / Same task as the refund (same shape: negative quantity).
        pk_de_la_ligne = new_instance.pk
        transaction.on_commit(lambda: send_refund_to_laboutik.delay(pk_de_la_ligne))

######################## SIGNAL RESERVATION ########################

# @receiver(post_save, sender=Reservation)
# def send_billet_to_mail(sender, instance: Reservation, **kwargs):
def reservation_paid(old_instance: Reservation, new_instance: Reservation):
    # Toutes les ligne_article on été passé, cela déclanche le reservation status PAID et le SAVE
    logger.info(f"    START SIGNAL RESERVATION reservation_paid {old_instance.status} to {new_instance.status}")

    logger.info(f"        Check webhook send")
    # L'API v2 et le panier créent la réservation dans une transaction. Le worker Celery a
    # sa propre connexion à la base : avant le COMMIT, il ne trouve pas la réservation
    # (DoesNotExist) et le webhook est perdu.
    # / The Celery worker cannot see the booking before COMMIT: the webhook would be lost.
    reservation_pk_a_notifier = new_instance.pk
    transaction.on_commit(lambda: webhook_reservation.delay(reservation_pk_a_notifier))

    logger.info(f"        On active les tickets")
    if new_instance.tickets:
        # On prend aussi ceux qui sont déja activé ( avec les Q() )
        # pour pouvoir les envoyer par mail en cas de nouvelle demandes
        for ticket in new_instance.tickets.filter(Q(status=Ticket.NOT_ACTIV) | Q(status=Ticket.NOT_SCANNED)):
            logger.info(f'         {ticket} : {ticket.status} to {ticket.NOT_SCANNED} && save()')
            ticket.status = Ticket.NOT_SCANNED
            ticket.save()

    # On vérifie que le mail n'a pas déja été envoyé
    if not new_instance.mail_send:
        # Envoie du mail. Le succes du mail envoyé mettra la Reservation.VALID
        if new_instance.user_commande.email:
            # Jamais l'e-mail dans les logs : l'UUID court de la personne suffit.
            # / Never the email in logs: the short UUID of the person is enough.
            logger.info(
                f"         Envoie du mail via celery à user {uuid_court(new_instance.user_commande.pk)}. "
                f"Celery passera la Reservation à VALID")
            ticket_celery_mailer.delay(new_instance.pk)  # met la Reservation à VALID si mail envoyé

    else:
        # Dans quel cas cela arrive ? TODO: checker ?
        logger.info(f"         mail déja envoyé : {new_instance.mail_send}")
        # Le mail a déja été envoyé
        set_paiement_valid(old_instance, new_instance)

    # Le mail immédiat à l'équipe, si la case est cochée dans « Envoi des rapports ».
    # Seulement à la PREMIÈRE confirmation : cette fonction repasse aussi de « payée » à
    # « payée » (retour Stripe après le webhook, renvoi des billets).
    # / The team's immediate mail, if ticked, on the FIRST confirmation only: this
    # function also runs from "paid" to "paid" (Stripe return, tickets sent again).
    from comptabilite.models import ConfigurationDesRapports
    premiere_confirmation = old_instance.status in [
        Reservation.CREATED,
        Reservation.UNPAID,
        Reservation.FREERES,
    ]
    if premiere_confirmation and ConfigurationDesRapports.get_solo().notifier_les_reservations:
        uuid_de_la_reservation = str(new_instance.pk)
        transaction.on_commit(lambda: notifier_une_reservation.delay(uuid_de_la_reservation))

    logger.info(f"    END SIGNAL RESERVATION reservation_paid")


def set_paiement_valid(old_instance: Reservation, new_instance: Reservation):
    logger.info(f"    START SIGNAL RESERVATION set_paiement_valid {old_instance.status} to {new_instance.status}")

    if new_instance.mail_send:
        logger.info(f"        Le mail a déja été envoyé, on valide les paiements payés")
        for paiement in new_instance.paiements.filter(status=Paiement_stripe.PAID):
            paiement.status = Paiement_stripe.VALID
            paiement.traitement_en_cours = False
            paiement.save()

    logger.info(f"    END SIGNAL RESERVATION set_paiement_valid")


def error_in_mail(old_instance: Reservation, new_instance: Reservation):
    logger.info(f"    SIGNAL RESERVATION error_in_mail")
    new_instance.paiements.all().update(traitement_en_cours=False)
    # TODO: Prévenir l'admin q'un billet a été acheté, mais pas envoyé


######################## SIGNAL TICKET ########################

def check_reward(old_instance: Ticket, new_instance: Ticket):
    try :
        price: Price = new_instance.pricesold.price
        if price.reward_on_ticket_scanned:
            refill_from_lespass_to_user_wallet_from_ticket_scanned.delay(new_instance.pk)
    except Exception as e :
        logger.error(f"check_reward : {e}")


######################## SIGNAL TIBILLETUSER ########################

def activator_free_reservation(old_instance: TibilletUser, new_instance: TibilletUser):
    logger.info(f"activator_free_reservation : user {uuid_court(new_instance.pk)}")
    if connection.tenant.schema_name != "public":
        free_reservation = Reservation.objects.filter(
            user_commande=new_instance,
            to_mail=True,
            status=Reservation.FREERES
        )
        error_message = None

        for resa in free_reservation:
            #TODO: Faire un test E2E
            event = resa.event
            # Confirmée pendant que sa place était retenue (même durée que la jauge,
            # Event.under_purchase) : la réservation est légitime. Au-delà, sa place n'est
            # plus retenue : on vérifie que l'événement n'est pas complet entre-temps.
            # / Confirmed while its seat was held (same duration as the event gauge).
            if resa.datetime > (timezone.localtime() - DUREE_D_UN_PAIEMENT_EN_COURS):
                resa.status = Reservation.FREERES_USERACTIV
                resa.save()

            else : # On vérifie que l'évènement ne soit pas complet ou proche de l'etre :
                under_purchase = event.under_purchase()
                valid_tickets_count = event.valid_tickets_count()
                total_ticket_qty = resa.tickets.count()
                if valid_tickets_count + total_ticket_qty + under_purchase > event.jauge_max:
                    logger.warning(f"    reservation {uuid_court(resa.pk)} : {valid_tickets_count} + {total_ticket_qty} + {under_purchase} > {event.jauge_max}")
                    remains = event.jauge_max - valid_tickets_count - under_purchase
                    # Message affiché à l'utilisateur par activate() (AuthBillet/views.py).
                    # / Message shown to the user by activate() (AuthBillet/views.py).
                    error_message = _("Votre confirmation a pris plus de %(minutes)s minutes. ") % {
                        "minutes": int(DUREE_D_UN_PAIEMENT_EN_COURS.total_seconds() // 60)
                    }
                    if remains > 0 :
                        error_message += _("The event is almost full, only %(remains)d seat(s) left. Please make a new reservation.") % {"remains": remains}
                    else :
                        error_message += _("The event is now full.")
                    resa.tickets.all().update(status=Ticket.NOT_ACTIV)
                    resa.status = Reservation.CANCELED
                    resa.save()

                else : # Il reste des place, on valide quand même
                    print(f"    {resa}")
                    resa.status = Reservation.FREERES_USERACTIV
                    resa.save()

        if error_message:
            # On pose le message sur l'utilisateur, on ne leve PAS d'exception :
            # ce signal tourne en pre_save, une exception annulerait la sauvegarde
            # et le compte ne serait jamais active.
            # activate() (AuthBillet/views.py) lit cet attribut apres user.save().
            # / Store the message on the user, do NOT raise: this is a pre_save signal,
            # an exception would cancel the save and the account would never be activated.
            new_instance.message_reservation_annulee = error_message

######################## MOTEUR SIGNAL ########################

def no_change(old_instance, new_instance):
    logger.info(f"models_signal no_change {old_instance.status} to {new_instance.status}")
    pass


def error_regression(old_instance, new_instance):
    logger.error(f"models_signal erreur_regression {old_instance.status} to {new_instance.status}")
    pass


def test_signal(old_instance, new_instance):
    logger.info(f"Test signal instance : {new_instance} - Status : {new_instance.status}")

# def test_signal_ipdb(old_instance, new_instance):
#     logger.info(f"Test signal instance : {new_instance} - Status : {new_instance.status}")
#     import ipdb; ipdb.set_trace()

# On déclare les transitions possibles entre différents etats des statuts.
# Exemple première ligne : Si status passe de PENDING vers PAID, alors on lance set_ligne_article_paid

PRE_SAVE_TRANSITIONS = {
    'PAIEMENT_STRIPE': {
        Paiement_stripe.PENDING: {
            Paiement_stripe.PAID: set_ligne_article_paid,
            Paiement_stripe.EXPIRE: expire_paiement_stripe,
            Paiement_stripe.CANCELED: annuler_la_vente_du_paiement_stripe,
        },
        Paiement_stripe.EXPIRE: {
            Paiement_stripe.PAID: set_ligne_article_paid,
        },
        Paiement_stripe.PAID: {
            Paiement_stripe.PAID: set_ligne_article_paid,
            Paiement_stripe.VALID: valide_stripe_paiement,
            Paiement_stripe.PARTIALLY_REFUNDED: no_change,
            Paiement_stripe.REFUNDED: no_change,
            '_else_': error_regression,
        },
        Paiement_stripe.VALID: {
            Paiement_stripe.PARTIALLY_REFUNDED: no_change,
            Paiement_stripe.REFUNDED: no_change,
            '_else_': error_regression,
        }
    },

    'LIGNEARTICLE': {
        LigneArticle.CREATED: {
            LigneArticle.PAID: ligne_article_paid,
            LigneArticle.REFUNDED: ligne_article_refunded, # dans le cas ou on ajoute une nouvelle ligne pour annoncer un remboursement de billet ( le remboursement n'est pas une étape de paid -> refund, mais une nouvelle ligne crée )
            LigneArticle.CREDIT_NOTE: ligne_article_credit_note,  # Avoir comptable / Credit note
        },
        LigneArticle.UNPAID: {
            LigneArticle.PAID: ligne_article_paid,
        },
        LigneArticle.PAID: {
            LigneArticle.PAID: ligne_article_paid,
            LigneArticle.VALID: set_paiement_stripe_valid,
            '_else_': error_regression,
        },
        LigneArticle.VALID: {
            LigneArticle.VALID: no_change,
            # après send_to_laboutik, on re-enregistre la ligne_article avec le status VALID
            '_else_': error_regression,
        }
    },

    'RESERVATION': {
        Reservation.CREATED: {
            Reservation.PAID: reservation_paid,
            Reservation.FREERES_USERACTIV: reservation_paid,
        },
        Reservation.FREERES: {
            Reservation.FREERES_USERACTIV: reservation_paid,
        },
        Reservation.FREERES_USERACTIV: {
            Reservation.FREERES_USERACTIV: reservation_paid,
        },
        Reservation.UNPAID: {
            Reservation.PAID: reservation_paid,
        },
        Reservation.PAID: {
            Reservation.PAID_ERROR: error_in_mail,
            Reservation.PAID: reservation_paid,
            Reservation.VALID: set_paiement_valid,  # Celery passe la reservation a Valid si mail sended = True
            Reservation.CANCELED: no_change,
            '_else_': error_regression,
        },
        Reservation.VALID: {
            Reservation.VALID: no_change,
            Reservation.CANCELED: no_change,
            '_else_': error_regression,
        }
    },

    'TIBILLETUSER': {
        False: {
            True: activator_free_reservation,
        }
    },

    'TICKET': {
        Ticket.NOT_SCANNED: {
            Ticket.SCANNED: check_reward,
        }
    },
    # 'BOOKING' : {
    #     Booking.WAITING_PAYMENT: {
    #         Booking.PAID_BY_USER: booking_paid
    #     }
    # }
}


# MACHINE A ETAT
# Pour tout les models qui possèdent un système de status choice
@receiver(pre_save)
def pre_save_signal_status(sender, instance, **kwargs):
    # if not create
    if not instance._state.adding:
        sender_str = sender.__name__.upper()
        dict_transition = PRE_SAVE_TRANSITIONS.get(sender_str)

        if dict_transition:
            old_instance = sender.objects.get(pk=instance.pk)
            new_instance = instance

            # Trick pour les status qui s'appellent différement que status
            CALLABLE_STATUS_MODEL = {'TIBILLETUSER': 'is_active'}
            if CALLABLE_STATUS_MODEL.get(sender_str):
                old_instance.status = getattr(old_instance, CALLABLE_STATUS_MODEL.get(sender_str))
                new_instance.status = getattr(new_instance, CALLABLE_STATUS_MODEL.get(sender_str))

            # Une seule ligne, sans \n : la supervision coupe un message a chaque retour a la ligne.
            # L'UUID court et pas str(instance) : pour une Reservation ou un TibilletUser,
            # str() renvoie l'e-mail.
            # / One line, no \n: the monitoring splits a message at each newline.
            #   Short UUID, not str(instance): for a Reservation or a user, str() is the email.
            logger.info(
                f"START MACHINE A ETAT pre_save_signal_status {sender_str} {uuid_court(new_instance.pk)} : "
                f"{old_instance.status} to {new_instance.status}")

            transitions = dict_transition.get(old_instance.status, None)
            if transitions:
                # Par ordre de préférence :
                trigger_function = transitions.get('_all_', (
                    transitions.get(new_instance.status, (
                        transitions.get('_else_', None)
                    ))))

                if trigger_function:
                    if not callable(trigger_function):
                        raise Exception(f'Fonction {trigger_function} is not callable. Disdonc !?')
                    trigger_function(old_instance, new_instance)


@receiver(pre_save, sender=Product)
def unpublish_if_archived(sender, instance, **kwargs):
    if instance.archive:
        instance.publish = False


@receiver(post_save, sender=Product) # Attention, les post_save depuis l'admin sont atomic
def send_membership_product_to_fedow(sender, instance: Product, created, **kwargs):
    logger.info(f"send_membership_product_to_fedow")
    # Seule une ADHESION a un asset Fedow. Cet asset ne sert qu'a une caisse
    # LaBoutik V1 : elle vend l'adhesion au comptoir sur cet asset, puis Fedow
    # previent Lespass (fedow_connect/views.py, Membership_fwh). Sans V1, on
    # n'envoie rien.
    # / Only a MEMBERSHIP has a Fedow asset, used by a LaBoutik V1 POS only:
    #   without V1, nothing is sent.
    if instance.categorie_article == Product.ADHESION:
        config = Configuration.get_solo()
        laboutik_v1_est_configure = bool(config.server_cashless and config.key_cashless)
        if not laboutik_v1_est_configure:
            return

        # vérifie l'existante du produit Adhésion dans Fedow et le créé si besoin
        # Un échec Fedow ne doit jamais bloquer la sauvegarde du produit
        try:
            fedow_config = FedowConfig.get_solo()
            fedow_asset = AssetFedow(fedow_config=fedow_config)
            if not instance.archive:
                # Si l'adhésion n'est pas archivé, on vérifie qu'elle existe bien :
                asset, created = fedow_asset.get_or_create_membership_asset(instance)
                logger.info(f"send_membership_product_to_fedow : created : {created} - asset {asset}")

            if instance.archive:
                # L'instance est archivé, on le notifie à Fedow :
                fedow_asset.archive_asset(instance.uuid)
        except Exception as exc:
            logger.error(f"send_membership_product_to_fedow ERREUR Fedow (non bloquant) : {exc}")


@receiver(post_save, sender=Product) # Attention, les post_save depuis l'admin sont atomic
def trigger_product_update(sender, instance: Product, created, **kwargs):
    # Previent LaBoutik V1 qu'une ADHESION a change (il refait alors un
    # get_accepted_assets() depuis Fedow). Les autres produits ne le concernent
    # pas : aucune tache.
    # La tache part a la validation de la transaction (on_commit) : le produit est
    # alors en base quand LaBoutik le reclame. Un save() annule (test, erreur dans
    # l'admin) n'envoie rien.
    # / Tells LaBoutik V1 a MEMBERSHIP changed; other products: no task. Sent on
    #   commit, so the product is saved when LaBoutik asks; a rolled-back save sends nothing.
    if instance.categorie_article != Product.ADHESION:
        return
    product_pk = instance.pk
    transaction.on_commit(lambda: trigger_product_update_tasks.delay(product_pk))


# Les signaux ne sont pas emis pour sender=Product quand le save passe par un
# proxy admin (TicketProduct, MembershipProduct...) : on connecte donc chaque
# proxy aux trois receivers Product ci-dessus. La liste PROXYS_PRODUCT vit
# dans BaseBillet/models.py (source unique) et le test de garde
# tests/pytest/test_signaux_proxys_product.py verifie ces connexions.
# / Signals are not emitted for sender=Product when the save goes through an
# admin proxy: each proxy is therefore connected to the three Product
# receivers above. PROXYS_PRODUCT lives in BaseBillet/models.py (single
# source) and the guard test checks these connections.
for _proxy_product in PROXYS_PRODUCT:
    pre_save.connect(unpublish_if_archived, sender=_proxy_product)
    post_save.connect(send_membership_product_to_fedow, sender=_proxy_product)
    post_save.connect(trigger_product_update, sender=_proxy_product)


@receiver(pre_save, sender=Membership)
def garder_l_ancienne_adhesion(sender, instance: Membership, **kwargs):
    """
    Garde l'adhésion encore en base : le receveur `post_save` la compare à la nouvelle.
    / Keeps the membership still in the database: the post_save receiver compares it.

    LOCALISATION : BaseBillet/signals.py
    """
    instance._ancienne_adhesion = Membership.objects.filter(pk=instance.pk).first()


@receiver(post_save, sender=Membership)
def create_lignearticle_if_membership_created_on_admin(sender, instance: Membership, created, **kwargs):
    membership: Membership = instance

    # L'échéance change à la confirmation et au renouvellement, sauf dans la même période
    # civile ou scolaire. On compare à la minute près : la fiche de l'admin enregistre
    # l'échéance sans ses secondes.
    # La personne arrive après l'échéance quand une adhésion prise en caisse avec une carte
    # anonyme est reliée à un compte.
    # À comparer AVANT la vente de l'admin : la vente pose l'échéance et enregistre
    # l'adhésion une seconde fois. Après elle, un second webhook partirait.
    # / To the minute: the admin page drops the seconds. The person comes later when an
    # anonymous card is linked to an account. Compare BEFORE the admin sale.
    ancienne = membership._ancienne_adhesion
    l_echeance_ou_la_personne_a_change = membership.deadline and (
        not ancienne
        or not ancienne.deadline
        or abs(membership.deadline - ancienne.deadline) >= timedelta(minutes=1)
        or (membership.user_id and not ancienne.user_id)
    )

    # Pour une nouvelle adhésion réalisée sur l'admin et non offerte, une vente est enregitrée.
    if created and membership.status == Membership.ADMIN:
        logger.info(f"create_lignearticle_if_membership_created_on_admin {uuid_court(instance.pk)} {created}")

        # La vente de l'admin : client = l'adhérent, opérateur vide. Elle est écrite
        # dans la transaction de l'admin (changeform_view est atomic).
        # / The admin sale: client = the member, no operator, in the admin's transaction.
        vente_de_l_admin = ouvrir_vente(
            origine=SaleOrigin.ADMIN,
            nature=Vente.Nature.VENTE,
            client=membership.user,
        )
        ligne_de_l_adhesion = ajouter_article(
            vente_de_l_admin,
            pricesold=get_or_create_price_sold(membership.price),
            quantite=1,
            prix_unitaire=dec_to_int(membership.contribution_value),
            taux_tva=_taux_tva_de_la_ligne_de_caisse(
                membership.price.product, membership.payment_method
            ),
            membership=membership,
            payment_method=membership.payment_method,
            status=LigneArticle.CREATED,
            sale_origin=SaleOrigin.ADMIN,
        )

        # On lance les post_save et triggers associés au adhésions en passant en PAID
        # Envoie a la boutik, webhook, etc ...
        ligne_de_l_adhesion.status = LigneArticle.PAID
        ligne_de_l_adhesion.save()

        # Un règlement au moyen de l'adhésion, puis l'encaissement EN DERNIER, après
        # le déclencheur. Une adhésion offerte vaut 0 (le formulaire refuse « Offert »
        # avec une contribution) : vente à 0, aucun règlement.
        # / One payment at the membership's method, then settle LAST, after the trigger.
        #   An offered membership is 0: sale at 0, no payment.
        total_de_l_adhesion = ligne_de_l_adhesion.total_catalogue
        if total_de_l_adhesion != 0:
            ajouter_reglement(
                vente_de_l_admin,
                moyen=membership.payment_method,
                montant=total_de_l_adhesion,
            )
        encaisser_vente(vente_de_l_admin)

    # On envoie un webhook si l'adhésion est confirmée, renouvelée ou reliée à une personne.
    # Jamais pour une adhésion expirée : une ancienne adhésion sans échéance est enregistrée
    # dès qu'on l'affiche (`Membership.get_deadline`, issue 256).
    # / Never for an expired membership: displaying an old one without a deadline saves it.
    if l_echeance_ou_la_personne_a_change and membership.is_valid():
        # on_commit est INDISPENSABLE : le worker Celery a sa propre connexion à la
        # base et ne voit pas l'adhésion avant le COMMIT (DoesNotExist). Les vues
        # changeform de l'admin sont atomic, et MembershipAddForm.save() est appelé
        # avant la validation des inlines : un formset invalide annule la transaction,
        # et on_commit jette alors le webhook au lieu de l'envoyer pour rien.
        # / on_commit is REQUIRED: the Celery worker has its own DB connection and
        #   would read the membership before COMMIT (DoesNotExist).
        membership_pk_a_notifier = membership.pk
        transaction.on_commit(
            lambda: webhook_membership.delay(membership_pk_a_notifier)
        )


# FROM V2 : to implement later with fedow/laboutik

# --- BROADCAST JAUGE BILLETTERIE VIA WEBSOCKET ---
# / Ticket gauge WebSocket broadcast
#
# def _safe_broadcast_jauge(event_pk):
#     """
#     Recharge l'event depuis la DB et broadcast la jauge a toutes les caisses.
#     Separe du signal pour eviter les problemes de closure avec l'ORM.
#     / Reloads the event from DB and broadcasts the gauge to all POS terminals.
#     Separated from the signal to avoid ORM closure issues.
#
#     LOCALISATION : BaseBillet/signals.py
#
#     Appele par transaction.on_commit() — s'execute APRES le commit.
#     L'objet Event en memoire peut etre stale, on recharge depuis la DB.
#     Le try/except evite de casser si le channel layer (Redis) est down.
#     """
#     from BaseBillet.models import Event
#
#     try:
#         from wsocket.broadcast import broadcast_jauge_event
#         event = Event.objects.get(pk=event_pk)
#         broadcast_jauge_event(event)
#     except Event.DoesNotExist:
#         pass
#     except Exception as e:
#         logger.warning(f"[WS] Erreur broadcast jauge event {event_pk}: {e}")
#
#
# @receiver(post_save, sender=Ticket)
# def broadcast_jauge_apres_ticket_save(sender, instance, **kwargs):
#     """
#     Apres chaque sauvegarde d'un Ticket, broadcaster la jauge de l'event.
#     Couvre toutes les sources : POS, vente en ligne, admin, remboursement.
#     / After each Ticket save, broadcast the event gauge.
#     Covers all sources: POS, online sale, admin, refund.
#
#     LOCALISATION : BaseBillet/signals.py
#
#     Utilise on_commit() pour ne broadcaster qu'apres le commit de la transaction.
#     Si la transaction rollback, le broadcast n'est jamais envoye.
#
#     FLUX :
#     1. Ticket.save() declenche post_save
#     2. On recupere l'event via ticket.reservation.event
#     3. on_commit() differe _safe_broadcast_jauge(event.pk)
#     4. Apres commit : recharge l'event, recalcule la jauge, broadcast
#     """
#     from django.db import transaction
#
#     ticket = instance
#     reservation = ticket.reservation
#     if not reservation or not reservation.event_id:
#         return
#
#     event_pk = reservation.event_id
#
#     # Differer le broadcast jusqu'au commit de la transaction
#     # Si la transaction rollback, le broadcast n'est jamais envoye
#     # / Defer broadcast until transaction commit
#     # If the transaction rolls back, the broadcast is never sent
#     transaction.on_commit(
#         lambda: _safe_broadcast_jauge(event_pk)
#     )


######################## SIGNAL COMMANDE ########################


@receiver(post_save, sender=Paiement_stripe)
def commande_mark_paid_when_paiement_valid(sender, instance: Paiement_stripe, **kwargs):
    """
    Dès qu'un Paiement_stripe passe à VALID, on marque la Commande liée
    comme PAID + paid_at=now. Utilisé par le flow panier multi-events.

    / As soon as a Paiement_stripe goes to VALID, mark the linked Commande
    as PAID + paid_at=now. Used by the multi-event cart flow.

    Rétrocompat : les Paiement_stripe sans Commande (flow legacy) ne
    déclenchent aucune action (commande_obj n'existe pas → AttributeError attrapée).
    / Backward compat: Paiement_stripe without Commande (legacy flow) trigger
    no action (commande_obj doesn't exist → AttributeError caught).
    """
    if instance.status != Paiement_stripe.VALID:
        return
    try:
        commande = instance.commande_obj  # OneToOne reverse
    except Exception:
        return
    if commande is None:
        return
    from BaseBillet.models import Commande
    if commande.status != Commande.PAID:
        commande.status = Commande.PAID
        commande.paid_at = timezone.now()
        commande.save(update_fields=["status", "paid_at"])
        logger.info(
            f"    SIGNAL COMMANDE : Commande {commande.uuid_8()} → PAID (paiement {instance.uuid_8()} VALID)"
        )

        
        
@receiver(post_delete, sender=PostalAddress)
def vider_cache_configuration_apres_suppression_adresse(sender, instance, **kwargs):
    """
    Vide le cache de la Configuration du lieu quand une adresse postale est supprimee.
    / Clears the venue Configuration cache when a postal address is deleted.

    LOCALISATION : BaseBillet/signals.py

    Configuration.postal_address est en SET_NULL. Django l'applique par un UPDATE SQL,
    sans passer par Configuration.save() : le cache django-solo (memcached, 300 s)
    garde l'ancien id. Le prochain get_solo().save() le reecrirait, et la base
    refuserait (cle etrangere vers une adresse qui n'existe plus).
    clear_cache() ne supprime qu'UNE cle : celle de la Configuration du schema courant
    (django_tenants.cache.make_key prefixe la cle par le schema). Les autres lieux
    ne sont pas touches.
    / SET_NULL runs as a SQL UPDATE, not save(): the solo cache keeps the old id.
    clear_cache() deletes a single key, scoped to the current schema.
    """
    Configuration.clear_cache()


@receiver(post_save, sender=Event)
@receiver(post_delete, sender=Event)
@receiver(post_save, sender=PostalAddress)
@receiver(post_delete, sender=PostalAddress)
def declencher_refresh_seo_cache(sender, instance, **kwargs):
    """
    Modif d'un event/adresse -> recalcul cible du cache SEO (cf. SESSIONS/SEO/CHANTIER-07).
    / Event/PostalAddress change -> targeted SEO cache recompute.

    LOCALISATION : BaseBillet/signals.py

    Deux taches Celery :
    - refresh_tenant_seo_cache(tenant) : recalcule les fragments du SEUL tenant courant
      (1 schema). Debounce PAR TENANT, countdown court (5s) aligne sur le TTL du verrou
      (pas de "fenetre morte" ou une modif ne replanifierait pas de fragment).
    - rebuild_seo_aggregates() : recompose les agregats (zero cross-schema), planifie via
      planifier_rebuild_agregats() en debounce "trailing" -> s'execute APRES la derniere
      modif, donc recombine toujours des fragments a jour. Jamais de recalcul des autres tenants.
    / Two Celery tasks: per-tenant fragment refresh (short countdown, no dead window) +
    aggregate rebuild scheduled via a TRAILING debounce (runs AFTER the last change,
    always recombining current fragments). Never recomputes other tenants' schemas.

    Ancien comportement (corrige, cf. CHANTIER-08) : le rebuild etait planifie en
    "front montant" (180s apres la PREMIERE modif d'une rafale), si bien qu'une modif
    tardive voyait son fragment recombine trop tot et restait invisible jusqu'au beat 4h.
    / Former behavior (fixed): the rebuild was scheduled on the LEADING edge, so a late
    change could be recombined too early and stay invisible until the 4h beat.
    """
    # Imports locaux : evite tout import circulaire avec seo.tasks.
    # / Local imports: avoid circular import with seo.tasks.
    from django.core.cache import cache
    from django.db import connection
    from seo.tasks import planifier_rebuild_agregats, refresh_tenant_seo_cache

    tenant = getattr(connection, "tenant", None)
    tenant_uuid = str(getattr(tenant, "uuid", "")) if tenant else ""
    if not tenant_uuid:
        return

    # Fragment du tenant : countdown court (5s) pour etre a jour bien avant le
    # rebuild d'agregats. TTL du verrou aligne sur le countdown : une modif qui
    # arrive juste apres l'execution du fragment replanifie bien un nouveau fragment.
    # / Tenant fragment: short countdown so it is current well before the aggregate
    # rebuild. Lock TTL aligned on the countdown: no dead window.
    if cache.add(f"seo_refresh_tenant_{tenant_uuid}", "1", 5):
        refresh_tenant_seo_cache.apply_async(args=[tenant_uuid], countdown=5)

    # Rebuild d'agregats : debounce "trailing". Chaque modif repousse l'echeance ;
    # le rebuild s'execute APRES la derniere modif (cf. seo/tasks.py).
    # / Aggregate rebuild: trailing debounce. Each change pushes the deadline.
    planifier_rebuild_agregats()
