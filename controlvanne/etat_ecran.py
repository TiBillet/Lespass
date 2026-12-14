"""
État de la tireuse pour l'écran : état du sélecteur, étalonnage, photo complète.
/ Tap state for the screen: selector state, calibration, full snapshot.

LOCALISATION : controlvanne/etat_ecran.py

L'écran de la tireuse est reconstruit par plusieurs chemins :
- le retrait d'une carte sans session (viewsets.py, event card_removed) ;
- la connexion ou reconnexion du WebSocket (consumers.py) ;
- tout save() de la tireuse (signals.py, post_save) ;
- les contrôles de la page /controlvanne/kiosk/ (controles_tireuse_views.py).

Tous lisent l'état ICI, en base. Un état gardé seulement dans un message serait
effacé par le premier de ces chemins. Exemple : le gérant retire toujours sa carte
avant de saisir le volume lu sur le verre doseur.
/ Every path reads the state HERE, from the database.

Ce module n'importe ni viewsets.py ni signals.py : les deux l'importent.
/ This module imports neither viewsets.py nor signals.py: both import it.
"""

from datetime import timedelta

from django.utils import timezone
from django.utils.translation import gettext

from controlvanne.models import RfidSession, TireuseBec

# Une demande d'étalonnage reste active 15 minutes. Passé ce délai, elle est lue
# comme absente : aucune tâche de nettoyage, le prochain clic l'écrase.
# / A calibration request stays active 15 minutes, then reads as absent.
DUREE_DE_VIE_D_UNE_DEMANDE_D_ETALONNAGE = timedelta(minutes=15)

# Doses proposées par les boutons d'étalonnage, en ml.
# / Doses offered by the calibration buttons, in ml.
DOSES_D_ETALONNAGE_ML = [250, 330, 500]


def demande_d_etalonnage_active(tireuse):
    """
    Vrai si une demande d'étalonnage est en cours sur cette tireuse.
    / True if a calibration request is active on this tap.

    Une demande n'existe que sur une tireuse en service : passer en rinçage ou en
    maintenance la vide (controles_tireuse_views.py). On re-vérifie l'état ici
    pour un changement fait ailleurs (liste de l'admin).
    / Only on a tap in service; the state is re-checked here.

    :param tireuse: TireuseBec
    :return: bool
    """
    if tireuse.etat != TireuseBec.EN_SERVICE:
        return False
    if not tireuse.etalonnage_demande_ml or not tireuse.etalonnage_demande_le:
        return False
    age_de_la_demande = timezone.now() - tireuse.etalonnage_demande_le
    return age_de_la_demande < DUREE_DE_VIE_D_UNE_DEMANDE_D_ETALONNAGE


def derniere_session_d_etalonnage(tireuse):
    """
    Dernière session ETALONNAGE commencée après la demande en cours.
    / Last ETALONNAGE session started after the current request.

    C'est elle que la saisie du volume lu corrige. Une tirée ratée (mousse,
    verre renversé) se refait en reposant la carte : la nouvelle session devient
    la dernière.
    / The one the entered volume corrects. A failed pour is redone by badging again.

    :param tireuse: TireuseBec (avec une demande active)
    :return: RfidSession ou None
    """
    # Une session fermée à 0 ml (carte posée puis retirée sans tirer) est
    # ignorée : elle n'efface pas une tirée déjà mesurée.
    # / A session closed at 0 ml is ignored: it never hides a measured pour.
    return (
        RfidSession.objects.filter(
            tireuse_bec=tireuse,
            mode=RfidSession.MODE_ETALONNAGE,
            started_at__gte=tireuse.etalonnage_demande_le,
        )
        .exclude(ended_at__isnull=False, volume_delta_ml__lte=0)
        .order_by("-started_at")
        .first()
    )


def etat_d_etalonnage(tireuse):
    """
    Où en est l'étalonnage de cette tireuse ?
    / Where is this tap's calibration?

    - None : pas de demande active (écran normal) ;
    - "attente" : demande faite, la carte gérant n'a pas encore servi ;
    - "service" : la carte gérant est posée, la dose coule ;
    - "saisie" : la dose est servie, il reste à saisir le volume lu.

    Une session terminée à 0 ml (carte posée puis retirée sans tirer) est ignorée
    (derniere_session_d_etalonnage) : l'état reste celui de la tirée d'avant.
    / A session ended at 0 ml is ignored: the state stays the previous pour's.

    :param tireuse: TireuseBec
    :return: tuple (etat ou None, derniere_session ou None)
    """
    if not demande_d_etalonnage_active(tireuse):
        return None, None

    derniere = derniere_session_d_etalonnage(tireuse)
    if derniere is None:
        return "attente", None

    session_encore_ouverte = derniere.ended_at is None
    if session_encore_ouverte:
        return "service", derniere

    deja_saisie = derniere.volume_reel_ml is not None
    if deja_saisie:
        # La demande est vidée à la saisie : ce cas ne dure pas.
        # / The request is cleared at entry time: this case does not last.
        return "attente", derniere

    return "saisie", derniere


def champs_de_l_etat_de_la_tireuse(tireuse):
    """
    Champs « état » ajoutés à chaque message de l'écran.
    / "State" fields added to every screen message.

    - etat_tireuse : EN_SERVICE / RINCAGE / MAINTENANCE (sélecteur de l'admin) ;
    - etalonnage, dose_ml, volume_mesure_ml : seulement si un étalonnage est en cours.

    ecran_tireuse.js garde etat_tireuse en mémoire. L'étape d'étalonnage
    n'apparaît que si le champ « etalonnage » est présent.
    / ecran_tireuse.js keeps etat_tireuse in memory.

    :param tireuse: TireuseBec
    :return: dict
    """
    champs = {"etat_tireuse": tireuse.etat}

    etat, derniere = etat_d_etalonnage(tireuse)
    if etat is not None:
        champs["etalonnage"] = etat
        champs["dose_ml"] = tireuse.etalonnage_demande_ml
        if derniere is not None:
            champs["volume_mesure_ml"] = float(derniere.volume_delta_ml or 0)

    return champs


def snapshot_de_la_tireuse(tireuse):
    """
    Photo complète de la tireuse pour l'écran : état, session ouverte, fût.
    / Full tap snapshot for the screen: state, open session, keg.

    Utilisée par le post_save de la tireuse (signals.py), la connexion du
    WebSocket (consumers.py) et les contrôles de /controlvanne/kiosk/.

    La session ouverte est TOUJOURS lue, quel que soit l'état de la tireuse :
    passer une tireuse en rinçage pendant une tirée ne doit pas effacer l'écran
    du client. Le changement d'état ne vaut qu'au badge suivant.
    / The open session is ALWAYS read, whatever the tap state.

    :param tireuse: TireuseBec
    :return: dict (format ws_payloads.WsPayload)
    """
    session_ouverte = (
        RfidSession.objects.filter(tireuse_bec=tireuse, ended_at__isnull=True)
        .order_by("-started_at")
        .first()
    )

    message_de_repos = ""
    if tireuse.etat == TireuseBec.MAINTENANCE:
        message_de_repos = gettext("En maintenance")
    elif tireuse.etat == TireuseBec.RINCAGE:
        message_de_repos = gettext("Rinçage")

    payload = {
        "tireuse_bec": tireuse.nom_tireuse,
        "tireuse_bec_uuid": str(tireuse.uuid),
        "liquid_label": tireuse.liquid_label,
        "present": bool(session_ouverte and session_ouverte.uid),
        "authorized": bool(session_ouverte.authorized) if session_ouverte else False,
        "vanne_ouverte": False,
        "volume_ml": float(session_ouverte.volume_end_ml if session_ouverte else 0.0),
        "debit_cl_min": 0.0,
        "reservoir_ml": float(tireuse.reservoir_ml),
        "reservoir_max_ml": tireuse.reservoir_max_ml,
        "prix_litre": str(tireuse.prix_litre),
        "message": session_ouverte.last_message
        if session_ouverte
        else message_de_repos,
        "uid": session_ouverte.uid if session_ouverte else None,
    }
    if session_ouverte is not None:
        payload["mode"] = session_ouverte.mode

    payload.update(champs_de_l_etat_de_la_tireuse(tireuse))
    return payload
