"""
Ce qui est déjà prévu sur le créneau d'un événement : événements et ressources réservées.
/ What is already planned in an event's time slot: events and booked resources.

LOCALISATION : Administration/verification_creneau.py

Utilisé par EventAdmin (Administration/admin_tenant.py), à deux moments :
1. Pendant la saisie des dates : verifier_le_creneau() lit la fenêtre avec
   lire_la_fenetre(), puis cherche les occupations. Le résultat s'affiche sous les dates.
2. À l'enregistrement : _avertir_si_le_creneau_est_deja_occupe() cherche les occupations
   sur les dates de l'événement et affiche des avertissements.
/ Used by EventAdmin while the dates are typed, and again when the event is saved.

Ces fonctions sont hors de la classe EventAdmin : Unfold enveloppe les méthodes
d'un ModelAdmin et peut changer leurs arguments.
/ Kept outside EventAdmin: Unfold wraps ModelAdmin methods.
"""

import dataclasses
import datetime
import zoneinfo

from django import forms
from django.db.models import Q
from django.db.models.functions import Coalesce
from django.utils import timezone
from django.utils.formats import date_format

from BaseBillet.models import Configuration, Event
from booking.booking_engine import Interval, get_existing_bookings_for_resource
from booking.models import Resource

# La précision de la fenêtre dépend de ce qui est déjà saisi dans la fiche.
# / The window's precision depends on which fields are already filled.
PRECISION_JOUR = "jour"  # date de début seule
PRECISION_A_PARTIR_DE = "a_partir_de"  # + heure de début
PRECISION_PERIODE = "periode"  # date de fin, mais une heure manque
PRECISION_CRENEAU = "creneau"  # les quatre champs


@dataclasses.dataclass(frozen=True)
class FenetreAVerifier:
    """
    L'intervalle de temps à regarder, et sa précision.
    / The time range to look at, and its precision.

    LOCALISATION : Administration/verification_creneau.py
    """

    debut: datetime.datetime
    fin: datetime.datetime
    precision: str
    fin_avant_le_debut: bool = False


@dataclasses.dataclass
class OccupationDeRessource:
    """
    Une ressource déjà prise : par des réservations, par des événements, ou les deux.
    / A resource already taken: by bookings, by events, or both.

    LOCALISATION : Administration/verification_creneau.py
    """

    ressource: Resource
    reservations: list
    evenements: list


@dataclasses.dataclass
class Occupations:
    """
    Tout ce qui est prévu sur la fenêtre. Un événement cité pour une ressource n'est
    pas répété dans `autres_evenements`.
    / Everything planned in the window, without repeating events.

    LOCALISATION : Administration/verification_creneau.py
    """

    ressources: list
    autres_evenements: list


def lire_une_valeur_saisie(champ_de_formulaire, texte_saisi):
    """
    Lit une date ou une heure saisie. Rend None si elle est vide ou illisible.
    / Reads a typed date or time. Returns None when empty or unreadable.

    LOCALISATION : Administration/verification_creneau.py

    INDISPENSABLE : le champ de formulaire Django, pas celui de DRF. Le champ Django lit
    le format de la langue active (« 12/03/2027 » en français), comme la fiche de l'admin.
    / Django's form field reads the active language's format, DRF's does not.
    """
    try:
        return champ_de_formulaire.clean(texte_saisi)
    except forms.ValidationError:
        return None


def lire_la_fenetre(
    date_debut: str,
    heure_debut: str,
    date_fin: str,
    heure_fin: str,
    fuseau: zoneinfo.ZoneInfo,
):
    """
    Transforme les quatre champs de la fiche en une fenêtre à regarder.
    / Turns the form's four fields into a window to look at.

    LOCALISATION : Administration/verification_creneau.py

    La fenêtre se resserre à chaque information saisie :
    - date de début             -> toute la journée ;
    - + heure de début          -> de cette heure à la fin de la journée ;
    - + date de fin             -> jusqu'à la fin de ce jour ;
    - + heure de fin            -> le créneau exact.
    Une heure de fin sans date de fin est ignorée.
    / The window narrows as fields are filled.

    :param fuseau: le fuseau du lieu (Configuration.get_tzinfo)
    :return: FenetreAVerifier, ou None sans date de début lisible
    """
    jour_du_debut = lire_une_valeur_saisie(forms.DateField(required=False), date_debut)
    if jour_du_debut is None:
        return None

    heure_du_debut = lire_une_valeur_saisie(
        forms.TimeField(required=False), heure_debut
    )
    jour_de_la_fin = lire_une_valeur_saisie(forms.DateField(required=False), date_fin)
    heure_de_la_fin = lire_une_valeur_saisie(forms.TimeField(required=False), heure_fin)

    # Comparer à None : l'heure 00:00 est une vraie saisie.
    # / Compare to None: 00:00 is a real value.
    l_heure_de_debut_est_saisie = heure_du_debut is not None
    la_date_de_fin_est_saisie = jour_de_la_fin is not None
    l_heure_de_fin_est_saisie = heure_de_la_fin is not None

    if l_heure_de_debut_est_saisie:
        debut = datetime.datetime.combine(jour_du_debut, heure_du_debut, tzinfo=fuseau)
    else:
        debut = datetime.datetime.combine(
            jour_du_debut, datetime.time.min, tzinfo=fuseau
        )

    if la_date_de_fin_est_saisie and l_heure_de_fin_est_saisie:
        fin = datetime.datetime.combine(jour_de_la_fin, heure_de_la_fin, tzinfo=fuseau)
    else:
        # La fin d'une journée est minuit du LENDEMAIN. Ne pas écrire « début + 24 h » :
        # le jour du changement d'heure dure 23 h ou 25 h.
        # / A day ends at the next midnight, not 24 h later (daylight saving time).
        dernier_jour = jour_de_la_fin if la_date_de_fin_est_saisie else jour_du_debut
        lendemain = dernier_jour + datetime.timedelta(days=1)
        fin = datetime.datetime.combine(lendemain, datetime.time.min, tzinfo=fuseau)

    if la_date_de_fin_est_saisie:
        les_quatre_champs_sont_saisis = (
            l_heure_de_debut_est_saisie and l_heure_de_fin_est_saisie
        )
        precision = (
            PRECISION_CRENEAU if les_quatre_champs_sont_saisis else PRECISION_PERIODE
        )
    elif l_heure_de_debut_est_saisie:
        precision = PRECISION_A_PARTIR_DE
    else:
        precision = PRECISION_JOUR

    return FenetreAVerifier(
        debut=debut,
        fin=fin,
        precision=precision,
        fin_avant_le_debut=fin < debut,
    )


def ressources_a_verifier(ressource_bloquee):
    """
    La ressource bloquée par l'événement, puis les « Ressources à surveiller » de la
    configuration, sans doublon. Module réservation éteint : la liste est ignorée.
    / The event's blocked resource, then the watched ones, without duplicates.

    LOCALISATION : Administration/verification_creneau.py
    """
    ressources = []
    if ressource_bloquee is not None:
        ressources.append(ressource_bloquee)

    configuration = Configuration.get_solo()
    if configuration.module_booking:
        for ressource_surveillee in configuration.ressources_a_surveiller.order_by(
            "name"
        ):
            if ressource_surveillee not in ressources:
                ressources.append(ressource_surveillee)
    return ressources


def chercher_les_occupations(debut, fin, ressources, evenement_pk=None, parent_pk=None):
    """
    Cherche ce qui est déjà prévu entre `debut` et `fin`.
    / Finds what is already planned between `debut` and `fin`.

    LOCALISATION : Administration/verification_creneau.py

    - Pour chaque ressource : ses réservations, lues avec le filtre du moteur
      (get_existing_bookings_for_resource), et les événements qui la bloquent, avec le
      filtre de get_event_intervals_blocking_resource(). L'admin voit donc les mêmes
      occupants que ceux qui bloquent vraiment la ressource.
    - Les autres événements non archivés. La famille de l'événement (parent, enfants,
      frères et sœurs) est ignorée : une action bénévole a lieu pendant son événement
      parent. Les actions bénévoles des autres événements sont ignorées aussi.

    Un événement sans date de fin compte comme un instant : il est dans la fenêtre s'il
    commence pendant celle-ci, ou à la même heure.
    / An event without an end date is an instant.

    :param evenement_pk: l'événement de la fiche, à ne pas signaler lui-même
    :param parent_pk: le parent de cet événement
    :return: Occupations
    """
    ressources_occupees = []
    evenements_deja_cites = []
    for ressource in ressources:
        reservations = list(
            get_existing_bookings_for_resource(
                ressource, window=Interval(start=debut, end=fin)
            )
            .select_related("user")
            .order_by("start_datetime")
        )
        evenements_qui_bloquent = list(
            Event.objects.filter(
                ressource_bloquee=ressource,
                archived=False,
                end_datetime__isnull=False,
                datetime__lt=fin,
                end_datetime__gt=debut,
            )
            .exclude(pk=evenement_pk)
            .order_by("datetime")
        )
        if reservations or evenements_qui_bloquent:
            ressources_occupees.append(
                OccupationDeRessource(
                    ressource=ressource,
                    reservations=reservations,
                    evenements=evenements_qui_bloquent,
                )
            )
        evenements_deja_cites.extend(evenements_qui_bloquent)

    evenements_sur_la_fenetre = (
        Event.objects.annotate(fin_ou_debut=Coalesce("end_datetime", "datetime"))
        .filter(archived=False)
        .filter(Q(datetime__lt=fin, fin_ou_debut__gt=debut) | Q(datetime=debut))
        .exclude(categorie=Event.ACTION)
        .order_by("datetime")
    )
    # INDISPENSABLE : ces deux tests. `.exclude(parent_id=None)` retirerait tous les
    # événements sans parent, donc presque tous.
    # / Required: `.exclude(parent_id=None)` would drop every event without a parent.
    if evenement_pk is not None:
        evenements_sur_la_fenetre = evenements_sur_la_fenetre.exclude(
            pk=evenement_pk
        ).exclude(parent_id=evenement_pk)
    if parent_pk is not None:
        evenements_sur_la_fenetre = evenements_sur_la_fenetre.exclude(
            pk=parent_pk
        ).exclude(parent_id=parent_pk)

    autres_evenements = []
    for evenement in evenements_sur_la_fenetre:
        if evenement not in evenements_deja_cites:
            autres_evenements.append(evenement)

    return Occupations(
        ressources=ressources_occupees, autres_evenements=autres_evenements
    )


def nom_de_la_personne(reservation):
    """
    Le nom saisi à la réservation d'abord, sinon celui du compte, sinon l'e-mail.
    / The name typed when booking first, else the account's, else the email.

    LOCALISATION : Administration/verification_creneau.py
    """
    prenom = reservation.first_name or reservation.user.first_name or ""
    nom = reservation.last_name or reservation.user.last_name or ""
    prenom_et_nom = f"{prenom} {nom}".strip()
    return prenom_et_nom or reservation.user.email


def horaire_lisible(debut, fin=None):
    """
    Un horaire à l'heure du lieu. Exemple : « Sam 5 mars 2035 10:00 → 12:00 ».
    Si la fin tombe un autre jour, la date de fin est écrite en entier.
    / A readable time range, in the venue's time zone.

    LOCALISATION : Administration/verification_creneau.py
    """
    # Les dates en base sont en UTC : localtime les passe au fuseau du lieu.
    # / Dates are stored in UTC: localtime converts them to the venue's time zone.
    debut_local = timezone.localtime(debut)
    jour_de_la_semaine_abrege = date_format(debut_local, "D").capitalize()
    horaire = (
        f"{jour_de_la_semaine_abrege} {date_format(debut_local, 'DATETIME_FORMAT')}"
    )
    if fin is None:
        return horaire

    fin_locale = timezone.localtime(fin)
    fin_le_meme_jour = fin_locale.date() == debut_local.date()
    if fin_le_meme_jour:
        return f"{horaire} → {date_format(fin_locale, 'TIME_FORMAT')}"
    return f"{horaire} → {date_format(fin_locale, 'DATETIME_FORMAT')}"
