"""
Moteur de réservation — logique §3.2 de la spécification.
/ Booking engine — spec §3.2 logic.

LOCALISATION : booking/booking_engine.py

Implémente les quatre ensembles de §3.2 :
  O — complémentaire des ClosedPeriods fusionnées dans la fenêtre
  W — WeeklyOpening déroulé sur O  (w ∈ W ⟺ ∃ o ∈ O, w ⊆ o)
  E — W annoté de la capacité restante par créneau (0 si un événement
      bloque la ressource sur ce créneau : Event.ressource_bloquee)
  B — réservation membre dans E' ; validation + création atomique

Aucun ensemble n'est persisté — calculé à la volée à chaque requête.

Fonctions pures (sans DB) : merge_intervals, compute_open_intervals,
  generate_theoretical_slots, compute_remaining_capacity,
  slot_overlaps_a_blocked_interval
Accès DB : get_opening_entries_for_resource, get_closed_periods_for_resource,
  get_existing_bookings_for_resource, get_event_intervals_blocking_resource
Orchestrateurs : compute_slots → E,  validate_new_booking → B

DÉPENDANCE MOTEUR DE BASE DE DONNÉES :
  validate_new_booking utilise l'isolation SERIALIZABLE de PostgreSQL (SSI —
  Serializable Snapshot Isolation) pour garantir l'absence de sur-réservation.
  Ce module ne fonctionnera pas correctement avec SQLite ou MySQL.
  / validate_new_booking relies on PostgreSQL SERIALIZABLE isolation (SSI)
  to guarantee no overbooking. This module will not work correctly with
  SQLite or MySQL.
"""
import dataclasses
import datetime
import logging
from dataclasses import dataclass, field
from decimal import Decimal

import stripe
from django.db import connection, transaction
from django.db.utils import OperationalError
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from ApiBillet.serializers import dec_to_int, get_or_create_price_sold
from booking.montants import (
    minimum_horaire_d_un_creneau,
    montant_de_la_reservation,
)
from BaseBillet.models import Configuration, Paiement_stripe, LigneArticle, SaleOrigin, PaymentMethod, PriceSold, PromotionalCode, PRIX_VENDU_MAXIMUM
from root_billet.models import RootConfiguration
from BaseBillet.models_vente import Vente
from BaseBillet.services_vente import (
    ajouter_article,
    ajouter_reglement,
    encaisser_vente,
    obtenir_ou_creer_produit_vendu,
    ouvrir_vente,
)
from laboutik.views import _taux_tva_de_la_ligne_de_caisse
from PaiementStripe.views import CreationPaiementStripe
from booking.models import Booking
from booking.serializers import BookingCreateSerializer

logger = logging.getLogger(__name__)

# ─── Conteneurs de données / Data containers ─────────────────────────────────

@dataclasses.dataclass(frozen=True)
class Interval:
    """
    Intervalle semi-ouvert [start, end), timezone-aware, immuable.
    / Half-open interval [start, end), timezone-aware, immutable.

    LOCALISATION : booking/booking_engine.py
    """
    start: datetime.datetime
    end:   datetime.datetime

    def overlaps(self, other: 'Interval') -> bool:
        """[a,b) et [c,d) se chevauchent ssi a < d et c < b."""
        return self.start < other.end and other.start < self.end

    def contains(self, other: 'Interval') -> bool:
        """Vrai si other est entièrement dans self."""
        return self.start <= other.start and other.end <= self.end

    def duration_minutes(self) -> int:
        return int((self.end - self.start).total_seconds() / 60)


@dataclasses.dataclass
class BookableInterval:
    """
    Interval enrichi de la capacité — élément de E.
    / Interval enriched with capacity — element of E.

    LOCALISATION : booking/booking_engine.py
    """
    interval:           Interval
    max_capacity:       int
    remaining_capacity: int

    @property
    def start(self) -> datetime.datetime:
        return self.interval.start

    @property
    def end(self) -> datetime.datetime:
        return self.interval.end

    def duration_minutes(self) -> int:
        return self.interval.duration_minutes()


# ─── O — Intervalles ouverts / Open intervals ────────────────────────────────

def merge_intervals(intervals):
    """
    Fusionne les intervalles qui se chevauchent ou se touchent (pure).
    / Merges overlapping or adjacent intervals (pure).

    LOCALISATION : booking/booking_engine.py

    :param intervals: list[Interval]
    :return: list[Interval] sans chevauchement, ordonné par start
    """
    if not intervals:
        return []

    sorted_intervals = sorted(intervals, key=lambda i: i.start)
    merged = [sorted_intervals[0]]

    for current in sorted_intervals[1:]:
        last = merged[-1]
        if current.start <= last.end:
            merged[-1] = Interval(start=last.start, end=max(last.end, current.end))
        else:
            merged.append(current)

    return merged


def compute_open_intervals(closed_periods, window: Interval):
    """
    Calcule O = complémentaire des ClosedPeriods fusionnées (pure).
    / Computes O = complement of merged ClosedPeriods (pure).

    LOCALISATION : booking/booking_engine.py

    Fenêtre : window = [window.start, window.end) — intervalle tz-aware.
    Le fuseau est dérivé de window.start.tzinfo.
    end_date=None étend la fermeture jusqu'à window.end (spec §3.2.1).

    Accepte tout itérable avec .start_date et .end_date (date | None) —
    pas besoin d'un modèle Django pour les tests unitaires.

    :param closed_periods: itérable avec .start_date, .end_date (date|None)
    :param window: Interval tz-aware — fenêtre [début, fin exclusive)
    :return: list[Interval] — O, sans chevauchement, ordonné par start
    """
    tz = window.start.tzinfo

    closed_intervals = []
    for period in closed_periods:
        cp_start_dt = timezone.make_aware(
            datetime.datetime.combine(period.start_date, datetime.time.min), tz
        )
        if period.end_date is None:
            cp_end_dt = window.end
        else:
            cp_end_dt = timezone.make_aware(
                datetime.datetime.combine(
                    period.end_date + datetime.timedelta(days=1), datetime.time.min
                ),
                tz,
            )
        clamped_start = max(cp_start_dt, window.start)
        clamped_end   = min(cp_end_dt, window.end)
        if clamped_start >= clamped_end:
            continue
        closed_intervals.append(Interval(start=clamped_start, end=clamped_end))

    open_intervals = []
    current_start  = window.start

    for closed in merge_intervals(closed_intervals):
        if closed.start > current_start:
            open_intervals.append(Interval(start=current_start, end=closed.start))
        current_start = closed.end

    if current_start < window.end:
        open_intervals.append(Interval(start=current_start, end=window.end))

    return open_intervals


# ─── W — Créneaux théoriques / Theoretical slots ─────────────────────────────

def generate_theoretical_slots(opening_entries, open_intervals, window: Interval):
    """
    Génère W — créneaux théoriques sur les jours ouverts (pure).
    / Generates W — theoretical slots over open days (pure).

    LOCALISATION : booking/booking_engine.py

    Règle W (spec §3.2.2) : w ∈ W ⟺ ∃ o ∈ O, w ⊆ o
    Un créneau qui déborde sur une fermeture est exclu entièrement.
    Un créneau dont le start est avant window.start est exclu (créneaux passés).

    Les starts sont calculés par timedelta (pas par recomposition
    heure/minute) pour supporter les durées > 1440 min.
    Le fuseau est dérivé de window.start.tzinfo.

    Accepte tout itérable avec .weekday, .start_time,
    .slot_duration_minutes, .slot_count — pas de DB.

    :param opening_entries: itérable avec .weekday, .start_time,
                            .slot_duration_minutes, .slot_count
    :param open_intervals:  list[Interval] — O
    :param window: Interval tz-aware — fenêtre [début, fin exclusive)
    :return: list[BookableInterval] — capacités à 0, remplies par compute_slots
    """
    tz = window.start.tzinfo
    bookable_intervals = []
    current_date = window.start.date()

    while timezone.make_aware(
        datetime.datetime.combine(current_date, datetime.time.min), tz
    ) < window.end:
        for entry in opening_entries:
            if entry.weekday != current_date.weekday():
                continue

            base_dt = timezone.make_aware(
                datetime.datetime.combine(current_date, entry.start_time), tz
            )

            for i in range(entry.slot_count):
                start_dt = base_dt + datetime.timedelta(
                    minutes=i * entry.slot_duration_minutes
                )
                end_dt = start_dt + datetime.timedelta(
                    minutes=entry.slot_duration_minutes
                )
                slot_interval = Interval(start=start_dt, end=end_dt)

                # Exclure les créneaux commençant avant la borne de départ.
                # Masque les créneaux passés quand window.start = timezone.now().
                # / Exclude slots starting before the window start.
                # Hides past-today slots when window.start = timezone.now().
                if start_dt < window.start:
                    continue

                # w ∈ W ⟺ ∃ o ∈ O, w ⊆ o  (spec §3.2.2)
                if not any(o.contains(slot_interval) for o in open_intervals):
                    continue

                bookable_intervals.append(BookableInterval(
                    interval=slot_interval,
                    max_capacity=0,
                    remaining_capacity=0,
                ))

        current_date += datetime.timedelta(days=1)

    return bookable_intervals


# ─── E — Capacité restante / Remaining capacity ───────────────────────────────

def compute_remaining_capacity(slot, capacity, existing_bookings):
    """
    Retourne capacity − |{réservations chevauchant slot}|, toujours ≥ 0 (pure).
    / Returns capacity − |{bookings overlapping slot}|, always ≥ 0 (pure).

    LOCALISATION : booking/booking_engine.py

    Chevauchement partiel = chevauchement complet (spec §3.2.3).
    Une réservation multi-créneaux (slot_count > 1) s'étend de
    start_datetime à start_datetime + slot_duration_minutes × slot_count.

    Accepte tout itérable avec .start_datetime, .slot_duration_minutes,
    .slot_count — pas de DB.
    """
    overlap_count = 0
    for booking in existing_bookings:
        booking_interval = Interval(
            start=booking.start_datetime,
            end=booking.start_datetime + datetime.timedelta(
                minutes=booking.slot_duration_minutes * booking.slot_count
            ),
        )
        if not slot.interval.overlaps(booking_interval):
            continue

        # Un blocage de l'administrateur prend toute la capacité, quelle qu'elle soit.
        # getattr est INDISPENSABLE : les tests du moteur passent des objets simples,
        # sans attribut status.
        # / An admin block takes the whole capacity. getattr: engine tests pass plain
        # objects without a status attribute.
        booking_est_un_blocage = getattr(booking, "status", None) == Booking.BLOCKED_BY_ADMIN
        if booking_est_un_blocage:
            return 0
        overlap_count += 1

    return max(0, capacity - overlap_count)


# ─── Accès base de données / Database access ─────────────────────────────────

def get_opening_entries_for_resource(resource):
    """
    Retourne resource.weekly_opening.opening_entries.all().
    LOCALISATION : booking/booking_engine.py
    """
    return resource.weekly_opening.opening_entries.all()


def get_closed_periods_for_resource(resource):
    """
    Retourne resource.calendar.closed_periods.all().
    LOCALISATION : booking/booking_engine.py
    """
    return resource.calendar.closed_periods.all()


def get_existing_bookings_for_resource(resource, window: Interval = None):
    """
    Retourne les réservations actives de la ressource qui chevauchent
    la fenêtre donnée. Si window est None, retourne toutes les
    réservations (fallback sûr, moins performant).
    / Returns active bookings for the resource that overlap the given
    window. If window is None, returns all bookings (safe fallback).

    LOCALISATION : booking/booking_engine.py

    Filtre SQL (finding §15) : start_datetime < window.end
    AND end_datetime > window.start.
    Ce filtre est exact car end_datetime est stocké en base et
    toujours synchronisé par Booking.save().
    / SQL filter (finding §15): start_datetime < window.end
    AND end_datetime > window.start.
    Exact because end_datetime is stored and kept in sync by
    Booking.save().

    L'annulation = suppression de ligne, pas de statut cancelled (finding §1).
    / Cancellation = row deletion, no cancelled status (finding §1).
    """
    from BaseBillet.models import DUREE_D_UN_PAIEMENT_EN_COURS
    from booking.models import Booking
    from django.db.models import Q

    # Occupent le créneau : les réservations payées, validées par l'admin ou gratuites, et
    # celles en attente de paiement depuis moins de DUREE_D_UN_PAIEMENT_EN_COURS (la place
    # est retenue pendant le paiement, puis libérée s'il est abandonné).
    # Les DEUX statuts gratuits comptent : une réservation dont la personne n'a pas encore
    # validé son adresse mail (FREERES) occupe sa place autant qu'une réservation activée.
    # / Occupying the slot: paid, admin-validated or free bookings, and bookings waiting for
    # payment for less than DUREE_D_UN_PAIEMENT_EN_COURS. BOTH free statuses count: a booking
    # whose owner has not verified their email yet holds its slot too.
    # Une demande en attente de l'admin (ADMIN_WAITING) retient aussi sa place, sans limite
    # de temps, jusqu'à sa validation ou son refus. Une demande validée (ADMIN_VALID) la
    # garde jusqu'au paiement ou à une annulation : pas d'échéance.
    # / A request waiting for the admin holds its slot until accepted or refused; an
    # accepted one (ADMIN_VALID) keeps it until paid or cancelled. No deadline.
    debut_des_paiements_en_cours = timezone.now() - DUREE_D_UN_PAIEMENT_EN_COURS
    requete_de_base = Booking.objects.filter(resource=resource).filter(
        Q(status__in=[
            Booking.PAID_BY_USER,
            Booking.ADMIN_WAITING,
            Booking.ADMIN_VALID,
            Booking.FREERES,
            Booking.FREERES_USERACTIV,
            Booking.BLOCKED_BY_ADMIN,
        ])
        | Q(status=Booking.WAITING_PAYMENT, booked_at__gt=debut_des_paiements_en_cours)
    )

    if window is None:
        return requete_de_base

    return requete_de_base.filter(
        start_datetime__lt=window.end,
        end_datetime__gt=window.start,
    )


def get_event_intervals_blocking_resource(resource, window: Interval):
    """
    Retourne les intervalles des événements qui bloquent la ressource
    (Event.ressource_bloquee) et chevauchent la fenêtre.
    / Returns the intervals of events blocking the resource that overlap the window.

    LOCALISATION : booking/booking_engine.py

    Un événement archivé ne bloque plus rien. Un événement non publié bloque
    déjà : la salle est prise même si l'événement n'est pas encore annoncé.
    Un événement sans date de fin est ignoré : l'admin l'interdit quand une
    ressource est bloquée (EventForm.clean).
    / Archived events block nothing; unpublished ones already block.
    """
    from BaseBillet.models import Event

    evenements_qui_bloquent = Event.objects.filter(
        ressource_bloquee=resource,
        archived=False,
        end_datetime__isnull=False,
        datetime__lt=window.end,
        end_datetime__gt=window.start,
    ).only("datetime", "end_datetime")

    intervalles_bloques = []
    for evenement in evenements_qui_bloquent:
        intervalles_bloques.append(
            Interval(start=evenement.datetime, end=evenement.end_datetime)
        )
    return intervalles_bloques


def slot_overlaps_a_blocked_interval(slot, blocked_intervals):
    """
    Vrai si le créneau chevauche au moins un intervalle bloqué (pure).
    / True if the slot overlaps at least one blocked interval (pure).

    LOCALISATION : booking/booking_engine.py
    """
    for intervalle_bloque in blocked_intervals:
        if slot.interval.overlaps(intervalle_bloque):
            return True
    return False


# ─── Orchestrateurs / Orchestrators ──────────────────────────────────────────

def compute_slots(resource, window: Interval = None, reference_now=None):
    """
    Calcule E pour la ressource sur la fenêtre donnée.
    / Computes E for the resource over the given window.

    LOCALISATION : booking/booking_engine.py

    window=None → [maintenant, minuit du jour (today + booking_horizon_days + 1)).
    reference_now injecte un datetime fixe dans les tests (finding §13).

    :param window: Interval tz-aware — fenêtre [début, fin exclusive)
                   (défaut : [now, fin de l'horizon))
    :param reference_now: datetime.datetime tz-aware — injecté dans les tests
    :return: list[BookableInterval]
    """
    tz  = timezone.get_current_timezone()
    now = reference_now or timezone.now()

    # Convertit 'now' dans le fuseau courant du tenant pour que window.start.tzinfo
    # corresponde au fuseau utilisé dans le reste de la requête. Sans cette conversion,
    # window.start aurait tzinfo=UTC (de timezone.now()) alors que d'autres datetimes
    # construits via timezone.get_current_timezone() (ex : fixtures, vues) utiliseraient
    # le fuseau tenant — décalage dans les comparaisons d'intervalles.
    # / Convert 'now' to the current tenant timezone so window.start.tzinfo matches
    # the timezone used elsewhere in the same request. Without this, window.start
    # would have UTC tzinfo while datetimes built via get_current_timezone() would
    # use the tenant timezone — mismatch in interval comparisons.
    now_local = now.astimezone(tz)

    if window is None:
        horizon_end_date = now_local.date() + datetime.timedelta(days=resource.booking_horizon_days)
        window = Interval(
            start=now_local,
            end=timezone.make_aware(
                datetime.datetime.combine(
                    horizon_end_date + datetime.timedelta(days=1), datetime.time.min
                ),
                tz,
            ),
        )

    horizon_cap = timezone.make_aware(
        datetime.datetime.combine(
            now_local.date() + datetime.timedelta(days=resource.booking_horizon_days + 1),
            datetime.time.min,
        ),
        tz,
    )
    effective_window = Interval(
        start=window.start,
        end=min(window.end, horizon_cap),
    )

    if effective_window.end <= effective_window.start:
        return []

    opening_entries   = get_opening_entries_for_resource(resource)
    closed_periods    = get_closed_periods_for_resource(resource)
    existing_bookings = get_existing_bookings_for_resource(resource, window=effective_window)
    blocked_intervals = get_event_intervals_blocking_resource(resource, window=effective_window)

    open_intervals = compute_open_intervals(
        closed_periods=closed_periods,
        window=effective_window,
    )
    bookable_intervals = generate_theoretical_slots(
        opening_entries=opening_entries,
        open_intervals=open_intervals,
        window=effective_window,
    )

    result = []
    for bookable in bookable_intervals:
        bookable.max_capacity = resource.capacity
        bookable.remaining_capacity = compute_remaining_capacity(
            slot=bookable,
            capacity=resource.capacity,
            existing_bookings=existing_bookings,
        )
        # Un événement occupe la ressource sur ce créneau : il est complet.
        # validate_new_booking passe aussi par ici, la réservation est donc refusée.
        # / An event occupies the resource: the slot is full, booking is refused too.
        if slot_overlaps_a_blocked_interval(bookable, blocked_intervals):
            bookable.remaining_capacity = 0
        result.append(bookable)

    return result



def validate_new_booking(resource,
                         start_datetime,
                         slot_duration_minutes,
                         slot_count,
                         member,
                         price,
                         sale_origin: str = SaleOrigin.LESPASS,
                         external_payment_method: str = None,
                         commande= None,
                         reference_now=None,
                         promo_code: PromotionalCode = None,
                         create_checkout: bool = True,
                         first_name: str = None,
                         last_name: str = None,
                         custom_amount: Decimal = None,
                         vente=None,
                         custom_form: dict = None,
                         ):
    """
    Valide B ⊆ E' et crée la réservation dans une transaction SERIALIZABLE.
    / Validates B ⊆ E' and creates the booking in a SERIALIZABLE transaction.

    LOCALISATION : booking/booking_engine.py

    ── Garde temporelle (sans DB) ───────────────────────────────────────────────

    Un créneau déjà commencé (start_datetime <= now) est refusé immédiatement,
    sans ouvrir de transaction.
    / A slot that has already started is rejected immediately, without opening
    a transaction.

    ── Isolation SERIALIZABLE et rôle de end_datetime ───────────────────────────

    La race condition est la suivante : deux utilisateurs voient simultanément
    remaining_capacity = 1, valident tous les deux, et créent deux réservations
    — laissant la ressource en sur-réservation.

    La solution est l'isolation SERIALIZABLE de PostgreSQL (SSI — Serializable
    Snapshot Isolation). PostgreSQL enregistre un verrou de prédicat (SIReadLock)
    sur chaque requête de lecture. Si une transaction concurrente insère une
    ligne qui aurait modifié le résultat d'une lecture déjà effectuée, PostgreSQL
    détecte le conflit et annule l'une des deux transactions avec SQLSTATE 40001
    (serialization_failure). L'appelant doit intercepter cette erreur et la
    traiter comme "créneau non disponible".

    Contrairement à SELECT FOR UPDATE, SSI gère les créneaux sans réservation
    existante (problème du "phantom row") : le verrou de prédicat couvre la
    requête elle-même, même si elle retourne zéro lignes.

    Le champ Booking.end_datetime joue un rôle fonctionnel ici, pas seulement
    de performance (finding §15) : le filtre DB
    "start_datetime < window.end AND end_datetime > window.start"
    définit le prédicat exact que SSI verrouille. Deux réservations pour des
    créneaux qui ne se chevauchent pas sur la même ressource génèrent des
    prédicats disjoints — elles ne se bloquent pas mutuellement. Sans
    end_datetime en base, le prédicat couvrirait toutes les réservations de la
    ressource, sérialisant des transactions indépendantes à tort.

    / The race condition: two users see remaining_capacity = 1, both validate,
    both create a booking — overbooking the resource.

    The solution is PostgreSQL SERIALIZABLE isolation (SSI). PostgreSQL records
    a predicate lock (SIReadLock) on each read. If a concurrent transaction
    inserts a row that would have changed a prior read's result, PostgreSQL
    detects the conflict and aborts one transaction with SQLSTATE 40001
    (serialization_failure). The caller must catch this error and treat it as
    "slot no longer available".

    Unlike SELECT FOR UPDATE, SSI handles empty slots (no existing bookings):
    the predicate lock covers the query itself, even if it returns zero rows.

    Booking.end_datetime has a functional role here, not just performance (§15):
    the DB filter "start_datetime < window.end AND end_datetime > window.start"
    defines the exact predicate SSI locks. Two bookings for non-overlapping slots
    on the same resource generate disjoint predicates — they do not block each
    other. Without end_datetime in the DB, the predicate would cover all bookings
    for the resource, serialising independent transactions unnecessarily.

    ── Dépendance PostgreSQL ────────────────────────────────────────────────────

    SSI tel qu'implémenté ici est spécifique à PostgreSQL. SQLite ne supporte
    pas SERIALIZABLE. MySQL implémente SERIALIZABLE par des verrous bloquants,
    pas par SSI — le comportement serait différent.
    / SSI as implemented here is PostgreSQL-specific. SQLite does not support
    SERIALIZABLE. MySQL implements SERIALIZABLE via blocking locks, not SSI.

    ── Paramètres / Parameters ──────────────────────────────────────────────────

    reference_now : datetime fixe injecté pour les tests (finding §13).
                    / Fixed datetime injected for tests (finding §13).

    vente : la vente (BaseBillet/models_vente.py) qui reçoit la ligne du créneau.
            None et create_checkout=True : le booking ouvre SA vente, avant la ligne
            (un paiement Stripe = une vente, R5). Si le créneau est gratuit, elle reste
            EN_ATTENTE. Une vente passée par l'appelant reçoit la ligne : le panier
            (CommandeService, create_checkout=False) passe toujours la vente de sa
            commande. None et create_checkout=False : ligne sans vente ; aucun chemin
            de production ne l'utilise, il reste pour les appels sans vente (tests) et
            sera retiré en fiche H.
            / The sale that receives the slot line: opened here when None and
            create_checkout=True; passed by the caller (the cart always passes its
            order's sale). None with create_checkout=False: no production path; kept
            for calls without a sale (tests), removed in sheet H.

    custom_form : les réponses au formulaire dynamique du produit, DÉJÀ construites par
                  build_custom_form_from_request (BaseBillet/validators.py). Cette
                  fonction ne les valide pas : l'appelant le fait avant (booking/views.py
                  _book_post, ou PanierMVT.add_resource pour le panier).
                  Un dictionnaire vide est enregistré en None.
                  / Answers already built by the caller; stored as-is, {} saved as None.

    ── Tarif à validation manuelle (price.manual_validation) ────────────────────

    Le booking naît en ADMIN_WAITING : c'est une DEMANDE. La vente et la ligne sont
    créées comme pour une réservation (la ligne garde le montant à payer plus tard),
    mais il n'y a ni session Stripe ni encaissement. Un administrateur valide ou
    refuse ensuite la demande. Le créneau reste occupé pendant l'attente
    (get_existing_bookings_for_resource).
    Le panier refuse ces tarifs (PanierSession.add_resource) : une demande ne passe
    jamais par une commande.
    / Manual validation price: the booking is created ADMIN_WAITING (a request), with
    its sale and line but no Stripe session and no settlement. The cart refuses these
    prices.

    :return: (True, Booking, checkout_url) si créé ; checkout_url vaut None pour une
             réservation gratuite ou une demande / if created
             (False, str, None)            message d'erreur / error message
    """
    from booking.models import Booking

    # Une demande à valider ne passe jamais par le panier : PanierSession.add_resource
    # refuse ces tarifs. Arriver ici avec une commande est un bug de l'appelant.
    # / A request never goes through the cart: reaching here with an order is a bug.
    est_une_demande_a_valider = price.manual_validation
    if est_une_demande_a_valider and commande is not None:
        raise ValueError(
            f"Le tarif {price.uuid} est à validation manuelle : il ne peut pas être "
            f"réservé dans une commande du panier."
        )

    # Refuse tout créneau dont le début est passé — sans ouvrir de transaction.
    # / Reject any past slot — without opening a transaction.
    now = reference_now or timezone.now()
    if start_datetime <= now:
        return False, str(_('Cannot book a slot that has already started.')), None

    # Le tarif doit appartenir à la ressource réservée. Sans ce contrôle, on pourrait
    # réserver une salle au tarif (par exemple gratuit) d'une autre salle.
    # / The price must belong to the booked resource.
    if price.product_id != resource.product_id:
        return False, str(_("Ce tarif n'appartient pas à cette ressource.")), None

    # Un tarif dépublié ou un produit archivé n'est plus en vente.
    # / An unpublished price or an archived product is no longer for sale.
    if not price.publish or price.archived:
        return False, str(_("This rate is not available.")), None
    if price.product.archive:
        return False, str(_("This product is archived.")), None

    # Tarif réservé aux adhérents : il faut une adhésion active, ou une adhésion achetée
    # dans la même commande (panier : l'adhésion et le créneau sont payés ensemble).
    # / Members-only price: an active membership, or one bought in the same order, is required.
    if price.adhesions_obligatoires.exists():
        from BaseBillet.models import Membership
        adhesions_qui_ouvrent_ce_tarif = Membership.objects.filter(
            user=member,
            price__product__in=price.adhesions_obligatoires.all(),
        )
        adhesion_active = adhesions_qui_ouvrent_ce_tarif.filter(deadline__gte=now).exists()
        adhesion_dans_la_meme_commande = (
            commande is not None
            and adhesions_qui_ouvrent_ce_tarif.filter(commande=commande).exists()
        )
        if not adhesion_active and not adhesion_dans_la_meme_commande:
            return False, str(_("Ce tarif est réservé aux adhérents.")), None

    # Montant du créneau : tarif horaire (ou montant libre saisi) × durée réservée.
    # Il est calculé avant la transaction : un refus ne crée rien en base.
    # / Slot amount: hourly price (or typed free amount) × booked duration. Computed before
    # the transaction, so a refusal writes nothing.
    if price.prix is None:
        return False, str(_("Price amount is missing for resource booking.")), None

    price_to_compute = price.prix
    if price.free_price:
        # Montant libre : mêmes contrôles que l'ajout au panier
        # (PanierSession.add_resource) — absent, illisible, sous le minimum du tarif, trop
        # élevé. On RENVOIE un refus au lieu de lever une exception : la vue réaffiche alors
        # le formulaire avec la raison (booking/views.py, _book_post).
        # On ne teste pas « if not custom_amount » : le panier transmet un Decimal, et
        # Decimal("0") est faux en Python, alors qu'un montant de 0 € est valable quand le
        # minimum du tarif vaut 0 €.
        # / Free amount: same checks as adding to the cart — missing, unreadable, below the
        # price minimum, too high. RETURN a refusal instead of raising, so the view re-renders
        # the form with the reason. Never test `if not custom_amount`: Decimal("0") is falsy.
        if custom_amount is None or custom_amount == "":
            return False, str(_("An amount is required for the free price.")), None
        try:
            price_to_compute = Decimal(str(custom_amount))
        except Exception:
            return False, str(_("Invalid amount.")), None
        if price_to_compute < minimum_horaire_d_un_creneau(price.prix, slot_duration_minutes):
            return False, str(_("The amount must be greater than or equal to the minimum.")), None
        if price_to_compute > PRIX_VENDU_MAXIMUM:
            return False, str(_("The amount is too high.")), None

    # N fois le montant arrondi d'un créneau : le réservant paie ce qu'il a lu
    # (booking/montants.py, le seul calcul, partagé avec le panier).
    # / N times the rounded amount of one slot (booking/montants.py, shared with the cart).
    amount = montant_de_la_reservation(price_to_compute, slot_duration_minutes, slot_count)

    # Sans panier, ce créneau est payé seul : Stripe refuse un paiement entre 0,01 € et
    # 0,49 €. Au panier (create_checkout=False), la Commande contrôle son total.
    # / Direct flow: this slot is paid alone and Stripe refuses 0.01-0.49 €. In the cart,
    # the Commande checks its total.
    if create_checkout and Decimal("0") < amount < Decimal("0.50"):
        return False, str(_("The amount must be 0 (free) or at least €0.50.")), None

    last_slot_end_dt = start_datetime + datetime.timedelta(
        minutes=slot_duration_minutes * slot_count
    )
    booking_window = Interval(start=start_datetime, end=last_slot_end_dt)

    # Mémorise si on est déjà dans une transaction avant d'entrer dans le bloc.
    # En production : already_in_transaction est False → on peut fixer
    # l'isolation SERIALIZABLE avant toute lecture.
    # En tests : le framework de test enveloppe chaque test dans une transaction
    # pour le rollback → already_in_transaction est True → on ne peut pas changer
    # l'isolation en cours de transaction (PostgreSQL rejette la commande).
    # Dans ce cas on saute le SET et on garde l'isolation par défaut du test.
    # La garantie SSI ne s'applique qu'en production — les tests couvrent
    # la logique métier, pas le comportement de l'isolation DB.
    # / In production: already_in_transaction is False → can set SERIALIZABLE.
    # In tests: test framework wraps each test in a transaction for rollback
    # → already_in_transaction is True → cannot change isolation mid-transaction.
    # Skip SET, keep test's default isolation. SSI guarantee applies in
    # production only.
    already_in_transaction = connection.in_atomic_block

    try:
        with transaction.atomic():
            # Active l'isolation SERIALIZABLE pour cette transaction.
            # Doit être exécuté avant toute lecture dans la transaction.
            # Ignoré dans les tests (voir commentaire ci-dessus).
            # / Enable SERIALIZABLE isolation for this transaction.
            # Must run before any read inside the transaction.
            # Skipped in tests (see comment above).
            if not already_in_transaction:
                connection.cursor().execute(
                    'SET TRANSACTION ISOLATION LEVEL SERIALIZABLE'
                )

            # Calcule E sur la fenêtre de la réservation demandée.
            # compute_slots lit WeeklyOpening, ClosedPeriods et Bookings —
            # toutes ces lectures sont verrouillées par prédicat sous SSI.
            # / Compute E over the requested booking window.
            # compute_slots reads WeeklyOpening, ClosedPeriods and Bookings —
            # all these reads are predicate-locked under SSI.
            available_slots = compute_slots(
                resource, booking_window, reference_now=reference_now,
            )
            slot_by_key = {
                (slot.start, slot.duration_minutes()): slot
                for slot in available_slots
            }

            # Vérifie que chaque créneau de B existe dans E' (capacité > 0).
            # / Verify that each slot of B exists in E' (capacity > 0).
            for i in range(slot_count):
                slot_start = start_datetime + datetime.timedelta(
                    minutes=i * slot_duration_minutes
                )
                key = (slot_start, slot_duration_minutes)

                if key not in slot_by_key:
                    return False, str(_(
                        'Slot starting at %(start)s is not available.'
                    ) % {'start': slot_start}), None

                if slot_by_key[key].remaining_capacity <= 0:
                    return False, str(_(
                        'Slot starting at %(start)s is fully booked.'
                    ) % {'start': slot_start}), None

            # Une demande attend l'administrateur ; sinon, le paiement.
            # / A request waits for the admin; otherwise, for the payment.
            statut_du_nouveau_booking = Booking.WAITING_PAYMENT
            if est_une_demande_a_valider:
                statut_du_nouveau_booking = Booking.ADMIN_WAITING

            new_booking = Booking.objects.create(
                resource=resource,
                user=member,
                start_datetime=start_datetime,
                slot_duration_minutes=slot_duration_minutes,
                slot_count=slot_count,
                status=statut_du_nouveau_booking,
                commande=commande,
                first_name=first_name,
                last_name=last_name,
                custom_form=custom_form or None,
            )


            price_sold = get_or_create_price_sold(price=price, promo_code=promo_code, custom_amount=amount)

            moyen_de_la_ligne = external_payment_method or PaymentMethod.UNKNOWN

            # La vente naît AVANT la ligne, dans la même transaction : un refus de
            # créneau (erreur de sérialisation) annule les deux.
            # / The sale is opened BEFORE the line, in the same transaction.
            if vente is None and create_checkout:
                vente = ouvrir_vente(
                    origine=sale_origin,
                    nature=Vente.Nature.VENTE,
                    client=member,
                )

            if vente is None:
                # Ligne sans vente. Aucun chemin de production n'arrive ici : le booking
                # direct ouvre sa vente juste au-dessus, le panier passe la sienne. Reste
                # pour les appels sans vente (tests) ; retiré en fiche H.
                # / Line without a sale: no production path reaches it (direct booking
                # opens its own, the cart passes its own). Kept for tests; removed in H.
                ligne_article = LigneArticle.objects.create(
                    booking=new_booking,
                    pricesold=price_sold,
                    qty=1,
                    amount=dec_to_int(price_sold.prix),
                    status=LigneArticle.CREATED,
                    payment_method=moyen_de_la_ligne,
                    sale_origin=sale_origin,
                    promotional_code=promo_code,
                )
            else:
                # La même ligne, écrite par le service de vente dans la vente : montants
                # entiers et TVA (celle du produit, sinon celle du lieu).
                # / The same line, written by the sale service into the sale.
                ligne_article = ajouter_article(
                    vente,
                    pricesold=price_sold,
                    quantite=1,
                    prix_unitaire=dec_to_int(price_sold.prix),
                    taux_tva=_taux_tva_de_la_ligne_de_caisse(
                        price.product, moyen_de_la_ligne
                    ),
                    booking=new_booking,
                    status=LigneArticle.CREATED,
                    payment_method=moyen_de_la_ligne,
                    sale_origin=sale_origin,
                    promotional_code=promo_code,
                )


    except OperationalError as e:
        # SQLSTATE 40001 : échec de sérialisation — PostgreSQL a détecté que
        # deux transactions concurrentes ont lu et modifié les mêmes données.
        # L'une des deux est annulée. On la traite comme "créneau non disponible".
        # / SQLSTATE 40001: serialization failure — PostgreSQL detected that two
        # concurrent transactions read and modified the same data. One is aborted.
        # Treat as "slot no longer available".
        cause = getattr(e, '__cause__', None)
        pgcode = getattr(cause, 'pgcode', None) or getattr(cause, 'sqlstate', None)
        if pgcode == '40001':
            return False, str(_(
                "Un créneau a été réservé entre temps. Vérifiez les disponibilités ci-dessous."
            )), None
        raise

    checkout_url = None

    # Une demande s'arrête ici : ni Stripe ni encaissement avant la décision de l'admin.
    # / A request stops here: no Stripe, no settlement before the admin decides.
    if create_checkout and not est_une_demande_a_valider:
        if new_booking.to_pay() > 0:
            new_booking.status = Booking.WAITING_PAYMENT

            for ligne_article in new_booking.lignearticles.all():
                ligne_article.status = LigneArticle.UNPAID
                ligne_article.save()

            checkout_url = get_checkout_stripe(new_booking, vente=vente)
        else:
            confirmer_booking_gratuit(new_booking, ligne_article, vente, member)

    return True, new_booking, checkout_url


def confirmer_booking_gratuit(booking, ligne_article, vente, member):
    """
    Confirme une réservation gratuite : statut gratuit, ligne « offert », vente encaissée à 0.
    / Confirms a free booking: free status, FREE line, sale settled at 0.

    LOCALISATION : booking/booking_engine.py

    Appelée par :
    - validate_new_booking, pour une réservation gratuite directe ;
    - la validation par l'admin d'une demande gratuite.
    C'est le même geste comptable aux deux endroits : il vit ici, une seule fois.
    / Called by the direct free booking and by the admin validating a free request.

    Pas de Stripe. La ligne de vente passe directement à « validée » en « offert », comme
    au panier (CommandeService._finaliser_gratuit). Elle ne passe pas par « payée » :
    trigger_C mettrait le booking gratuit en « payé par l'utilisateur ».
    / The line goes straight to VALID as FREE; not through PAID (trigger_C would set
    the booking PAID_BY_USER).

    :param booking: le Booking à confirmer
    :param ligne_article: la LigneArticle du créneau
    :param vente: la vente du booking, encaissée à 0
    :param member: la personne qui réserve (son statut is_active choisit le statut gratuit)
    """
    from booking.models import Booking
    from booking.tasks import send_booking_confirmed_user

    # Statut gratuit, selon que la personne a validé son adresse mail ou non — même
    # règle qu'au panier (CommandeService._finaliser_gratuit).
    # / Free status, depending on email verification — same rule as in the cart.
    booking.status = Booking.FREERES_USERACTIV if member.is_active else Booking.FREERES
    ligne_article.payment_method = PaymentMethod.FREE
    ligne_article.status = LigneArticle.VALID
    booking.save()
    ligne_article.save()

    # La vente gratuite est encaissée à 0 après sa ligne : REGLEE, numérotée, aucun
    # règlement (c'est une opération enregistrée).
    # / The free sale is settled at 0 after its line: settled, numbered, no payment.
    encaisser_vente(vente)

    # Mail « réservation confirmée », après le commit : la tâche Celery relit le booking.
    # / "Booking confirmed" mail, after commit: the Celery task re-reads the booking.
    pk_du_booking = str(booking.pk)
    transaction.on_commit(lambda: send_booking_confirmed_user.delay(pk_du_booking))

def get_checkout_stripe(booking, vente=None):
    """
    Crée le paiement Stripe du booking et sa session de paiement.
    / Creates the booking's Stripe payment and its checkout session.

    :param vente: la vente d'origine du paiement, posée dans son INSERT (ou None)
    """
    booking: Booking = booking
    tenant = connection.tenant
    # Création du checkout stripe
    metadata = {
        'booking': f'{booking.pk}',
        'tenant': f'{tenant.uuid}',
    }

    # Création de l'objet paiement stripe en base de donnée
    new_paiement_stripe = CreationPaiementStripe(
        user=booking.user,
        liste_ligne_article=booking.lignearticles.all(),
        metadata=metadata,
        booking=booking,
        source=Paiement_stripe.FRONT_BILLETTERIE,
        success_url="stripe_return/",
        cancel_url="stripe_return/",
        absolute_domain=f"https://{tenant.get_primary_domain()}/event/",
        accept_sepa=False,
        vente=vente,
    )

    if not new_paiement_stripe.is_valid():
        raise serializers.ValidationError(_('checkout stripe not valid'))

    paiement_stripe: Paiement_stripe = new_paiement_stripe.paiement_stripe_db
    paiement_stripe.lignearticles.all().update(status=LigneArticle.UNPAID)

    booking.paiement = paiement_stripe
    # Une demande validée par l'admin (ADMIN_VALID) GARDE son statut. INDISPENSABLE :
    # WAITING_PAYMENT ne retient le créneau que 30 minutes (DUREE_D_UN_PAIEMENT_EN_COURS).
    # Une personne qui ouvre Stripe puis abandonne perdrait sa place validée.
    # trigger_C passe le booking en PAID_BY_USER quand le paiement arrive.
    # / An admin-validated request KEEPS its status: WAITING_PAYMENT only holds the
    # slot for 30 minutes. trigger_C sets PAID_BY_USER on payment.
    if booking.status != Booking.ADMIN_VALID:
        booking.status = Booking.WAITING_PAYMENT
    booking.save()

    logger.debug(f"get_checkout_stripe OK : {new_paiement_stripe.checkout_session.stripe_id}")
    return new_paiement_stripe.checkout_session.url


def expirer_la_session_stripe_ouverte(booking):
    """
    Ferme chez Stripe les sessions de paiement encore ouvertes du booking.
    / Closes the booking's still-open Stripe checkout sessions.

    LOCALISATION : booking/booking_engine.py

    Appelée quand une demande non payée est annulée (Booking.cancel_and_refund_booking)
    ou refusée par l'admin. Sans elle, un onglet Stripe resté ouvert permettrait de
    payer une réservation annulée.
    / Called when an unpaid request is cancelled or refused: an open Stripe tab
    could otherwise pay a cancelled booking.

    Un paiement dont la session est bien fermée passe en EXPIRE. Si Stripe refuse de
    la fermer (session déjà payée ou déjà expirée), le paiement garde son statut :
    s'il arrive quand même, trigger_C ne réactive pas la réservation annulée.
    / A closed session's payment becomes EXPIRE. If Stripe refuses (already paid or
    expired), the payment keeps its status; trigger_C never revives a cancelled booking.

    :param booking: le Booking dont on ferme les sessions
    """
    paiements_en_cours = booking.paiements.filter(
        status__in=[Paiement_stripe.PENDING, Paiement_stripe.OPEN],
        checkout_session_id_stripe__isnull=False,
    )
    if not paiements_en_cours.exists():
        return

    stripe.api_key = RootConfiguration.get_solo().get_stripe_api()
    config = Configuration.get_solo()

    for paiement in paiements_en_cours:
        try:
            stripe.checkout.Session.expire(
                paiement.checkout_session_id_stripe,
                stripe_account=config.get_stripe_connect_account(),
            )
        except stripe.error.InvalidRequestError as erreur_stripe:
            logger.warning(
                f"expirer_la_session_stripe_ouverte : session {paiement.checkout_session_id_stripe} "
                f"du booking {booking.pk} non fermée par Stripe : {erreur_stripe}"
            )
            continue

        paiement.status = Paiement_stripe.EXPIRE
        paiement.save(update_fields=["status"])


# ─── Affichage des créneaux / Slot display layer ─────────────────────────────

@dataclass
class DisplaySlot:
    """
    Représentation d'un créneau pour l'affichage.
    Construite par annotate_slots_for_display() depuis des BookableInterval.
    / View-layer representation of a bookable slot.
    Built by annotate_slots_for_display() from BookableInterval objects.

    LOCALISATION : booking/booking_engine.py
    """
    start:                 datetime.datetime
    end:                   datetime.datetime
    remaining_capacity:    int
    slot_duration_minutes: int
    is_new_week:           bool = False
    in_cart:               bool = False
    # Qui occupe le créneau (booking/views.py : _ajouter_les_infos_aux_creneaux).
    # None pour un créneau que la personne ne voit pas occupé par quelqu'un.
    # / Who occupies the slot. None when the viewer sees no named occupant.
    infos_creneau:         dict = None


@dataclass
class DisplaySlotGroup:
    """
    Séquence contiguë de DisplaySlot de même durée
    (x.end == next.start et x.slot_duration_minutes == next.slot_duration_minutes).
    Un créneau isolé a un groupe à un seul élément.
    / A contiguous run of DisplaySlot objects sharing the same duration
    (x.end == next.start and x.slot_duration_minutes == next.slot_duration_minutes).
    / A solo slot has slots=[itself].

    LOCALISATION : booking/booking_engine.py
    """
    slots: list = field(default_factory=list)  # list[DisplaySlot]

    @property
    def start(self) -> datetime.datetime:
        return self.slots[0].start

    @property
    def end(self) -> datetime.datetime:
        return self.slots[-1].end


def annotate_slots_for_display(raw_slots):
    """
    Convertit une liste de BookableInterval en objets d'affichage.
    / Converts a list of BookableInterval objects into display-layer objects.

    LOCALISATION : booking/booking_engine.py

    Retourne list[DisplaySlotGroup]. Chaque groupe contient une séquence
    contiguë de DisplaySlot de même durée.
    / Returns list[DisplaySlotGroup]. Each group holds a contiguous run of
    DisplaySlot objects sharing the same duration.

    Passe 1 : crée un DisplaySlot par créneau avec is_new_week calculé.
    Passe 2 : groupe les DisplaySlot contigus en DisplaySlotGroup.
    / Pass 1: create DisplaySlot per slot with is_new_week computed globally.
    / Pass 2: group consecutive DisplaySlot objects into DisplaySlotGroup runs.

    :param raw_slots: list[BookableInterval]
    :return: list[DisplaySlotGroup]
    """
    # Passe 1 : crée les DisplaySlot avec le marqueur de semaine.
    # / Pass 1: create DisplaySlot objects with the week marker.
    display_slots = []
    for i, slot in enumerate(raw_slots):
        is_new_week = (
                i > 0
                and slot.start.isocalendar()[:2] != raw_slots[i - 1].start.isocalendar()[:2]
        )
        display_slots.append(DisplaySlot(
            start=slot.start,
            end=slot.end,
            remaining_capacity=slot.remaining_capacity,
            slot_duration_minutes=slot.duration_minutes(),
            is_new_week=is_new_week,
        ))

    # Passe 2 : regroupe les créneaux contigus en DisplaySlotGroup.
    # / Pass 2: group contiguous slots into DisplaySlotGroup runs.
    if not display_slots:
        return []

    groups = []
    current_run = [display_slots[0]]
    for ds in display_slots[1:]:
        same_duration = ds.slot_duration_minutes == current_run[-1].slot_duration_minutes
        contiguous    = ds.start == current_run[-1].end
        if contiguous and same_duration:
            current_run.append(ds)
        else:
            groups.append(DisplaySlotGroup(slots=current_run))
            current_run = [ds]
    groups.append(DisplaySlotGroup(slots=current_run))
    return groups


def validate_resource_booking_form(resource, post_data, price=None):
    """
    Valide les données d'un formulaire de réservation de ressource.
    / Validates a resource booking form.

    LOCALISATION : booking/booking_engine.py

    Cette fonction centralise la logique de validation utilisée par :
    - booking/views.py:BookingViewSet._book_post (réservation directe)
    - BaseBillet/views.py:PanierMVT.add_resource (ajout au panier)

    Elle calcule les créneaux disponibles, valide l'heure de fin,
    et retourne le nombre de slots à réserver.

    FLUX :
    1. Parse start_datetime depuis post_data
    2. Calcule la fenêtre de recherche (group_end ou horizon)
    3. Calcule les créneaux avec compute_slots
    4. Trouve le créneau demandé et les créneaux consécutifs
    5. Parse et valide end_time
    6. Calcule slot_count
    7. Valide slot_count avec BookingCreateSerializer

    :param resource: instance de Resource
    :param post_data: QueryDict ou dict avec les champs du formulaire
    :param price: instance de Price (optionnel)
    :return: tuple (error_message, result_dict) — error_message est None si OK
    """
    tz = timezone.get_current_timezone()

    # Parse le datetime de début depuis le formulaire.
    # / Parse start datetime from the form.
    start_datetime_raw = post_data.get('start_datetime', '')
    start_datetime_naive = parse_datetime(start_datetime_raw)
    if start_datetime_naive is None:
        return _("Invalid start datetime format."), {'resource': resource}

    start_datetime = timezone.make_aware(start_datetime_naive, tz)

    # Calcule la borne de fin de la fenêtre de recherche.
    # / Compute the window end boundary.
    group_end_raw = post_data.get('group_end', '')
    group_end_naive = parse_datetime(group_end_raw)
    if group_end_naive is not None:
        window_end = timezone.make_aware(group_end_naive, tz)
    else:
        window_end = timezone.make_aware(
            datetime.datetime.combine(
                start_datetime.astimezone(tz).date()
                + datetime.timedelta(days=resource.booking_horizon_days + 1),
                datetime.time.min,
            ),
            tz,
        )

    # Calcule les créneaux disponibles.
    # / Compute available slots.
    window = Interval(start=start_datetime, end=window_end)
    slot_groups = annotate_slots_for_display(compute_slots(resource, window))

    # Trouve le créneau demandé et les créneaux consécutifs disponibles.
    # / Find the requested slot and its consecutive available slots.
    requested_slot = None
    max_slot_count = 0
    consecutive_slots = []
    slot_duration_minutes = None

    for group in slot_groups:
        for i, slot in enumerate(group.slots):
            if slot.start == start_datetime:
                requested_slot = slot
                slot_duration_minutes = slot.slot_duration_minutes
                for s in group.slots[i:]:
                    if s.remaining_capacity <= 0:
                        break
                    max_slot_count += 1
                consecutive_slots = group.slots[i:i + max_slot_count]
                break
        if slot_duration_minutes:
            break

    if slot_duration_minutes is None or requested_slot is None:
        return _("Selected slot is not available."), {
            'resource': resource,
            'start_datetime': start_datetime,
        }

    # Parse et valide l'heure de fin depuis le formulaire.
    # / Parse and validate the end time from the form.
    end_time_raw = post_data.get('end_time', '')
    end_time_naive = parse_datetime(end_time_raw)
    if end_time_naive is None:
        return _("Invalid end time format."), {
            'resource': resource,
            'start_datetime': start_datetime,
            'requested_slot': requested_slot,
            'consecutive_slots': consecutive_slots,
            'max_slot_count': max_slot_count,
            'slot_duration_minutes': slot_duration_minutes,
            'window_end': window_end,
        }

    end_datetime = timezone.make_aware(end_time_naive, tz)

    if end_datetime <= start_datetime:
        return _("End time must be after start time."), {
            'resource': resource,
            'start_datetime': start_datetime,
            'requested_slot': requested_slot,
            'consecutive_slots': consecutive_slots,
            'max_slot_count': max_slot_count,
            'slot_duration_minutes': slot_duration_minutes,
            'window_end': window_end,
        }

    if end_datetime not in [slot.end for slot in consecutive_slots]:
        return _("End time must match an available slot end."), {
            'resource': resource,
            'start_datetime': start_datetime,
            'requested_slot': requested_slot,
            'consecutive_slots': consecutive_slots,
            'max_slot_count': max_slot_count,
            'slot_duration_minutes': slot_duration_minutes,
            'window_end': window_end,
        }

    duration_minutes = int((end_datetime - start_datetime).total_seconds() // 60)
    if duration_minutes % slot_duration_minutes != 0:
        return _("Selected duration is not a multiple of the slot duration."), {
            'resource': resource,
            'start_datetime': start_datetime,
            'requested_slot': requested_slot,
            'consecutive_slots': consecutive_slots,
            'max_slot_count': max_slot_count,
            'slot_duration_minutes': slot_duration_minutes,
            'window_end': window_end,
        }

    slot_count = duration_minutes // slot_duration_minutes

    # Valide slot_count via le serializer.
    # / Validate slot_count through the serializer.
    data = post_data.copy()
    data['slot_count'] = slot_count
    serializer_body = BookingCreateSerializer(data=data)
    if not serializer_body.is_valid():
        return _("Invalid slot count."), {
            'resource': resource,
            'start_datetime': start_datetime,
            'requested_slot': requested_slot,
            'consecutive_slots': consecutive_slots,
            'max_slot_count': max_slot_count,
            'slot_duration_minutes': slot_duration_minutes,
            'window_end': window_end,
            'error': serializer_body.errors,
        }

    slot_count = serializer_body.validated_data['slot_count']

    return None, {
        'resource': resource,
        'start_datetime': start_datetime,
        'end_datetime': end_datetime,
        'slot_duration_minutes': slot_duration_minutes,
        'slot_count': slot_count,
        'requested_slot': requested_slot,
        'consecutive_slots': consecutive_slots,
        'max_slot_count': max_slot_count,
        'window_end': window_end,
    }



# ─── Réservation faite par un administrateur / Booking made by an admin ──────

def verifier_que_l_admin_peut_poser_sur(resource, start_datetime, end_datetime, bloquer):
    """
    Dit si l'administrateur peut poser une réservation (ou un blocage) sur cette période.
    Rend None si c'est possible, sinon le message du refus.
    / Tells whether an admin can place a booking (or a block) over this period.
    Returns None if possible, else the refusal message.

    LOCALISATION : booking/booking_engine.py

    L'administrateur n'est PAS soumis au planning hebdomadaire ni aux périodes de
    fermeture : il peut poser sur un créneau inhabituel, ou sur une ressource fermée.
    Il reste soumis à l'occupation réelle : on ne sur-réserve pas sans le dire.
    - Réservation : refusée si un événement occupe la ressource (Event.ressource_bloquee),
      si un blocage existe, ou si la ressource est déjà pleine sur la période.
    - Blocage : refusé s'il reste une réservation sur la période (à annuler d'abord).
      Un blocage pendant un événement est accepté : la salle est déjà indisponible.
    / The admin ignores the weekly schedule and closures, not real occupancy (events,
    blocks, capacity).
    """
    if end_datetime <= start_datetime:
        return str(_("La fin doit être après le début."))

    fenetre = Interval(start=start_datetime, end=end_datetime)
    reservations_sur_la_periode = get_existing_bookings_for_resource(resource, fenetre)
    nombre_de_reservations = reservations_sur_la_periode.count()

    if bloquer and nombre_de_reservations > 0:
        return str(_(
            "Il y a déjà %(nombre)s réservation(s) sur cette période. "
            "Annulez-les d'abord, puis bloquez la ressource."
        ) % {"nombre": nombre_de_reservations})

    if bloquer:
        return None

    # Un événement qui occupe la salle la rend indisponible, comme côté public.
    # / An event occupying the room makes it unavailable, as on the public side.
    evenements_qui_occupent_la_ressource = get_event_intervals_blocking_resource(resource, fenetre)
    if evenements_qui_occupent_la_ressource:
        return str(_("Un événement occupe la ressource sur cette période."))

    # Une réservation chevauchante qui est un blocage rend la ressource pleine, quelle
    # que soit sa capacité.
    # / An overlapping block makes the resource full whatever its capacity.
    un_blocage_existe = reservations_sur_la_periode.filter(
        status=Booking.BLOCKED_BY_ADMIN
    ).exists()
    if un_blocage_existe:
        return str(_("La ressource est déjà complète ou bloquée sur cette période."))

    # La ressource est pleine si, à un instant de la période, il y a déjà autant de
    # réservations EN MÊME TEMPS que de places. Compter toutes les réservations de la
    # période ne suffit pas : 9h-10h et 10h-11h n'occupent qu'une place à la fois.
    # L'occupation ne peut monter qu'au début de la période ou au début d'une
    # réservation : on ne regarde que ces instants.
    # / Full if, at some instant, as many bookings run AT THE SAME TIME as there are
    # places. Occupancy only rises at the period start or at a booking start.
    instants_a_verifier = [start_datetime]
    for reservation in reservations_sur_la_periode:
        if reservation.start_datetime > start_datetime:
            instants_a_verifier.append(reservation.start_datetime)

    occupation_maximale = 0
    for instant in instants_a_verifier:
        occupation_a_cet_instant = 0
        for reservation in reservations_sur_la_periode:
            if reservation.start_datetime <= instant < reservation.end_datetime:
                occupation_a_cet_instant += 1
        occupation_maximale = max(occupation_maximale, occupation_a_cet_instant)

    if occupation_maximale >= resource.capacity:
        return str(_("La ressource est déjà complète ou bloquée sur cette période."))

    return None


def creer_booking_par_admin(
        resource,
        start_datetime,
        end_datetime,
        administrateur,
        bloquer=False,
        motif="",
        member=None,
        price=None,
        payment_method=None,
        montant_total=None,
):
    """
    Crée une réservation posée par un administrateur : soit pour une personne présente
    sur place (payée sur place, jamais par Stripe), soit un blocage de la ressource.
    / Creates a booking placed by an admin: either for a person on site (paid on site,
    never through Stripe), or a block of the resource.

    LOCALISATION : booking/booking_engine.py
    APPELÉ PAR : Administration/admin/resources.py (BookingAddForm.save)

    Le booking garde la période exacte demandée : slot_count = 1, et
    slot_duration_minutes = durée totale. Aucun créneau du planning n'est exigé.

    BLOCAGE : l'utilisateur du booking est l'administrateur, le statut est
    BLOCKED_BY_ADMIN, il n'y a ni vente ni ligne. Le motif est rangé dans custom_form.
    / BLOCK: user is the admin, status BLOCKED_BY_ADMIN, no sale and no line.

    RÉSERVATION : même écriture comptable que la billetterie de l'admin : une vente
    d'origine ADMIN, une ligne, un règlement au moyen choisi (sauf « offert » ou total
    de 0), encaissée aussitôt. Aucun mail n'est envoyé.
    / BOOKING: same accounting as the admin ticket form. No mail is sent.

    :param montant_total: total payé pour la période. None : tarif horaire × durée.
    :return: le Booking créé
    :raises ValueError: si la période n'est pas libre (le formulaire l'a déjà vérifié)
    """
    from booking.tasks import send_booking_confirmed_user

    refus = verifier_que_l_admin_peut_poser_sur(resource, start_datetime, end_datetime, bloquer)
    if refus is not None:
        raise ValueError(refus)

    duree_en_minutes = int((end_datetime - start_datetime).total_seconds() // 60)

    with transaction.atomic():
        if bloquer:
            reponses = {str(_("Motif")): motif} if motif else None
            return Booking.objects.create(
                resource=resource,
                user=administrateur,
                start_datetime=start_datetime,
                slot_duration_minutes=duree_en_minutes,
                slot_count=1,
                status=Booking.BLOCKED_BY_ADMIN,
                custom_form=reponses,
            )

        # Montant du créneau : le montant saisi, sinon tarif horaire × durée.
        # / Amount: the typed one, else hourly price × duration.
        if montant_total is None:
            montant = montant_de_la_reservation(price.prix, duree_en_minutes, 1)
        else:
            montant = Decimal(str(montant_total))

        booking = Booking.objects.create(
            resource=resource,
            user=member,
            start_datetime=start_datetime,
            slot_duration_minutes=duree_en_minutes,
            slot_count=1,
            status=Booking.WAITING_PAYMENT,
        )

        # Pas de get_or_create_price_sold : il demande un prix à Stripe. Ici on paie sur
        # place, Stripe n'est jamais appelé (même chemin que la billetterie de l'admin).
        # / Not get_or_create_price_sold: it asks Stripe for a price. Paid on site.
        produit_vendu = obtenir_ou_creer_produit_vendu(produit=price.product, evenement=None)
        # PriceSold : photo du tarif au montant payé. Le modèle n'interdit pas les
        # doublons (la billetterie en ligne en crée) : get_or_create lèverait alors
        # MultipleObjectsReturned. On prend le premier, sinon on le crée.
        # / PriceSold duplicates are allowed: get_or_create would raise
        # MultipleObjectsReturned. Take the first one, else create it.
        prix_vendu = PriceSold.objects.filter(
            productsold=produit_vendu, price=price, prix=montant,
        ).first()
        if prix_vendu is None:
            prix_vendu = PriceSold.objects.create(
                productsold=produit_vendu, price=price, prix=montant,
            )

        vente = ouvrir_vente(
            origine=SaleOrigin.ADMIN,
            nature=Vente.Nature.VENTE,
            client=member,
        )
        est_offert = payment_method == PaymentMethod.FREE
        ligne = ajouter_article(
            vente,
            pricesold=prix_vendu,
            quantite=1,
            prix_unitaire=dec_to_int(montant),
            taux_tva=_taux_tva_de_la_ligne_de_caisse(price.product, payment_method),
            offert_en_totalite=est_offert,
            payment_method=payment_method,
            status=LigneArticle.VALID,
            sale_origin=SaleOrigin.ADMIN,
            booking=booking,
        )
        if not est_offert and ligne.total_catalogue != 0:
            ajouter_reglement(vente, moyen=payment_method, montant=ligne.total_catalogue)
        encaisser_vente(vente)

        # Statut final : payé sur place, ou gratuit (offert, ou total de 0).
        # / Final status: paid on site, or free.
        # Gratuit : toujours FREERES_USERACTIV. Le compte peut être inactif (créé sans
        # mail), mais aucun mail de validation ne part : FREERES (« vérification en
        # attente ») resterait affiché pour toujours. L'admin a vu la personne.
        # / Free: always FREERES_USERACTIV. No validation mail is sent on this path, so
        # FREERES would stay forever. The admin has seen the person.
        booking.refresh_from_db()
        if est_offert or ligne.total_catalogue == 0:
            booking.status = Booking.FREERES_USERACTIV
        else:
            booking.status = Booking.PAID_BY_USER
        booking.save()

        # Mail « réservation confirmée », même si l'admin a la personne en face de lui :
        # ce n'est pas toujours le cas (réservation prise par téléphone, par mail…).
        # / "Booking confirmed" mail: the person is not always in front of the admin.
        pk_du_booking = str(booking.pk)
        transaction.on_commit(lambda: send_booking_confirmed_user.delay(pk_du_booking))
        return booking
