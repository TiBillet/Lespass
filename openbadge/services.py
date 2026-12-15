"""
Donner un badge à une personne.
/ Give a badge to a person.

LOCALISATION : openbadge/services.py

Spec : TECH_DOC/SESSIONS/OPENBADGE/SPEC.md (§5.2)

Toutes les attributions passent par `attribuer_un_badge`, sauf deux, dans l'admin :
l'inline « Badges » de la fiche utilisateur (une ligne créée directement) et l'action
groupée « Ajouter ou retirer d'un groupe » (bulk_create).
L'envoi vers Brevo et Ghost part du post_save de AttributionDeBadge (openbadge/signals.py),
sauf pour l'action groupée, qui lance elle-même la tâche (bulk_create n'envoie pas de
post_save). Ce fichier ne lance jamais cet envoi lui-même.
/ Every award goes through `attribuer_un_badge`, except the admin inline. In both cases the
Brevo/Ghost push starts from the post_save signal, never from here.
"""

import logging

from django.db import transaction

from BaseBillet.models import Configuration, Membership, Reservation
from booking.models import Booking, InscriptionBenevole
from openbadge.models import AttributionDeBadge

logger = logging.getLogger(__name__)

# Les statuts où le billet est acquis : payé, ou gratuit avec un email vérifié.
# F (FREERES, email pas encore vérifié) n'y est pas : le badge part au passage à FA.
# / Statuses where the ticket is secured. F is excluded: the badge goes at FA.
STATUTS_DE_RESERVATION_ACQUISE = [
    Reservation.PAID,
    Reservation.PAID_ERROR,
    Reservation.PAID_NOMAIL,
    Reservation.VALID,
    Reservation.FREERES_USERACTIV,
]

# Les statuts où la ressource est acquise.
# FR (gratuit, email non vérifié) y est : pour une ressource, FR ne passe jamais à FU
# (la vérification d'email ne traite que les Reservation). Le moteur compte déjà FR
# comme une place occupée.
# AU (NO_ADMIN_VALID) n'y est pas : aucun code ne pose ce statut.
# / Statuses where the booking is secured. FR is included: it never becomes FU.
STATUTS_DE_BOOKING_ACQUIS = [
    Booking.PAID_BY_USER,
    Booking.FREERES_USERACTIV,
    Booking.FREERES,
]


def le_module_openbadge_est_actif():
    """
    Vrai si le lieu courant a allumé le module « Groupes et reconnaissance ».
    / True if the current venue switched the badges module on.
    """
    configuration_du_lieu = Configuration.get_solo()
    return configuration_du_lieu.module_openbadge


def attribuer_un_badge(user, badge, origine, detail_de_l_origine="", attribue_par=None):
    """
    Donne un badge à une personne. Si elle l'a déjà, rien ne change.
    / Gives a badge to a person. If they already have it, nothing changes.

    LOCALISATION : openbadge/services.py

    Ne fait rien si le module est éteint, ou si la personne est inconnue
    (une adhésion vendue en caisse peut ne pas avoir de compte).
    / Does nothing if the module is off, or if the person is unknown.

    :param user: le compte qui reçoit le badge (TibilletUser), ou None
    :param badge: le Badge à donner
    :param origine: une des constantes AttributionDeBadge.ADMIN, .ADHESION, .BILLET...
    :param detail_de_l_origine: un texte lisible, par exemple « Tâche Cuisine, 12/12/2026 »
    :param attribue_par: l'admin qui donne le badge, ou None
    :return: l'AttributionDeBadge, ou None si rien n'a été fait
    """
    if user is None:
        return None

    if not le_module_openbadge_est_actif():
        return None

    # get_or_create : la première origine est gardée. Un badge reçu deux fois
    # ne crée qu'une ligne, et donc un seul envoi vers Brevo et Ghost.
    # / The first origin is kept. A badge received twice makes one row, one push.
    attribution, attribution_vient_d_etre_creee = (
        AttributionDeBadge.objects.get_or_create(
            badge=badge,
            user=user,
            defaults={
                "origine": origine,
                "detail_de_l_origine": detail_de_l_origine[:255],
                "attribue_par": attribue_par,
            },
        )
    )

    if attribution_vient_d_etre_creee:
        logger.info(f"openbadge : badge « {badge.nom} » attribué (origine {origine})")

    return attribution


def attribuer_les_badges_de(objet_source, user, origine, detail_de_l_origine=""):
    """
    Donne à une personne tous les badges d'une source : un produit, un événement,
    une tâche, un planning ou une ressource.
    / Gives a person every badge of a source object.

    LOCALISATION : openbadge/services.py

    :param objet_source: un objet qui a le champ `badges_a_donner`
    :return: le nombre de badges NOUVELLEMENT donnés (ceux déjà détenus ne comptent pas)
    """
    if user is None:
        return 0

    if not le_module_openbadge_est_actif():
        return 0

    nombre_de_badges_nouvellement_donnes = 0
    for badge in objet_source.badges_a_donner.all():
        la_personne_avait_deja_le_badge = AttributionDeBadge.objects.filter(
            badge=badge, user=user
        ).exists()

        attribuer_un_badge(
            user=user,
            badge=badge,
            origine=origine,
            detail_de_l_origine=detail_de_l_origine,
        )

        if not la_personne_avait_deja_le_badge:
            nombre_de_badges_nouvellement_donnes += 1

    return nombre_de_badges_nouvellement_donnes


def personnes_deja_concernees_par_le_badge(badge):
    """
    Les personnes qui ont DÉJÀ fait une action qui donne ce badge, avec l'origine de
    chacune. Mêmes règles qu'en temps réel (openbadge/signals.py).
    / People who ALREADY did an action giving this badge, with each origin.

    LOCALISATION : openbadge/services.py

    Spec : TECH_DOC/SESSIONS/OPENBADGE/SPEC.md (§5.9)

    :return: une liste de (user, origine), avec des doublons possibles
    """
    personnes_et_origines = []

    # Adhésions : « a payé » = last_contribution rempli (critère du projet, voir
    # AuthBillet/serializers.py). Inclut les adhésions annulées après paiement.
    # / Memberships: "has paid" = last_contribution set.
    adhesions_payees = Membership.objects.filter(
        price__product__in=badge.produits.all(),
        last_contribution__isnull=False,
        user__isnull=False,
    ).select_related("user")
    for adhesion in adhesions_payees:
        personnes_et_origines.append((adhesion.user, AttributionDeBadge.ADHESION))

    # Billets : par produit des billets, ou par événement. Le badge va à l'acheteur.
    # / Tickets: by ticket product or by event. The badge goes to the buyer.
    reservations_par_produit = Reservation.objects.filter(
        tickets__pricesold__productsold__product__in=badge.produits.all(),
        status__in=STATUTS_DE_RESERVATION_ACQUISE,
    ).select_related("user_commande")
    for reservation in reservations_par_produit:
        personnes_et_origines.append(
            (reservation.user_commande, AttributionDeBadge.BILLET)
        )

    reservations_par_evenement = Reservation.objects.filter(
        event__in=badge.evenements.all(),
        status__in=STATUTS_DE_RESERVATION_ACQUISE,
    ).select_related("user_commande")
    for reservation in reservations_par_evenement:
        personnes_et_origines.append(
            (reservation.user_commande, AttributionDeBadge.BILLET)
        )

    # Bénévolat : par tâche ou par planning.
    # / Volunteering: by task or by planning.
    inscriptions_par_tache = InscriptionBenevole.objects.filter(
        besoin__tache__in=badge.taches_benevoles.all()
    ).select_related("user")
    for inscription in inscriptions_par_tache:
        personnes_et_origines.append((inscription.user, AttributionDeBadge.BENEVOLAT))

    inscriptions_par_planning = InscriptionBenevole.objects.filter(
        besoin__planning__in=badge.plannings_benevoles.all()
    ).select_related("user")
    for inscription in inscriptions_par_planning:
        personnes_et_origines.append((inscription.user, AttributionDeBadge.BENEVOLAT))

    # Ressources. / Resources.
    reservations_de_ressources = Booking.objects.filter(
        resource__in=badge.ressources.all(),
        status__in=STATUTS_DE_BOOKING_ACQUIS,
    ).select_related("user")
    for reservation_de_ressource in reservations_de_ressources:
        personnes_et_origines.append(
            (reservation_de_ressource.user, AttributionDeBadge.RESSOURCE)
        )

    return personnes_et_origines


def donner_le_badge_aux_personnes_deja_concernees(badge):
    """
    Le bouton « Donner aux personnes déjà concernées » de la fiche du badge.
    / The "Give to people already concerned" button of the badge page.

    LOCALISATION : openbadge/services.py

    FLUX :
    1. Note les détenteurs actuels du badge.
    2. Donne le badge à chaque personne déjà concernée (attribuer_un_badge). Les
       nouvelles attributions partent vers Brevo et Ghost par le post_save habituel.
    3. Relance l'envoi vers Brevo et Ghost des détenteurs notés en 1. Ces appels sont
       sans danger quand on les répète : c'est ce qui rattrape un envoi qui a échoué.

    Un second clic ne donne rien de plus (get_or_create), mais relance les envois.
    / A second click gives nothing more, but restarts the pushes.

    :return: (nombre de badges donnés, nombre d'envois relancés)
    """
    from openbadge.tasks import envoyer_le_badge_vers_brevo_et_ghost

    if not le_module_openbadge_est_actif():
        return 0, 0

    uuids_des_attributions_deja_presentes = list(
        AttributionDeBadge.objects.filter(badge=badge).values_list("uuid", flat=True)
    )

    nombre_de_badges_donnes = 0
    for personne, origine in personnes_deja_concernees_par_le_badge(badge):
        la_personne_avait_deja_le_badge = AttributionDeBadge.objects.filter(
            badge=badge, user=personne
        ).exists()
        if la_personne_avait_deja_le_badge:
            continue
        attribuer_un_badge(personne, badge, origine, detail_de_l_origine="Rattrapage")
        nombre_de_badges_donnes += 1

    # Les envois relancés partent après le commit, comme ceux du post_save.
    # / Restarted pushes go after commit, like the post_save ones.
    for uuid_de_l_attribution in uuids_des_attributions_deja_presentes:
        uuid_en_texte = str(uuid_de_l_attribution)
        transaction.on_commit(
            lambda uuid_a_envoyer=uuid_en_texte: (
                envoyer_le_badge_vers_brevo_et_ghost.delay(uuid_a_envoyer)
            )
        )

    return nombre_de_badges_donnes, len(uuids_des_attributions_deja_presentes)
