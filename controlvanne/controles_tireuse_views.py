"""
Contrôles d'une tireuse sur la page /controlvanne/kiosk/ : état et étalonnage.
/ Tap controls on the /controlvanne/kiosk/ page: state and calibration.

LOCALISATION : controlvanne/controles_tireuse_views.py

Chaque vignette de la page /controlvanne/kiosk/ porte un panneau
(templates/controlvanne/partial/panneau_gerant.html), rendu pour l'admin du lieu :

1. Le sélecteur d'état : En service / Rinçage / Maintenance.
   L'état décide de ce que fait une carte posée (viewsets.py, authorize).
2. L'étalonnage du débitmètre, en une tirée :
   - l'admin clique 25, 33 ou 50 cl → la demande est écrite sur la tireuse ;
   - le gérant pose sa carte → le Pi sert la dose et coupe ;
   - le gérant lit le verre doseur, règle « − volume + » et valide ;
   - le facteur est corrigé : nouveau = facteur × volume mesuré par le Pi / volume lu.

ROUTES (controlvanne/urls.py), toutes réservées à l'admin du lieu :
- GET  kiosk/<uuid>/panneau/                → panneau
- POST kiosk/<uuid>/etat/                   → changer_etat
- POST kiosk/<uuid>/etalonnage/demander/    → demander_etalonnage
- POST kiosk/<uuid>/etalonnage/annuler/     → annuler_etalonnage
- POST kiosk/<uuid>/etalonnage/saisir/      → saisir_etalonnage
Chaque route répond le panneau re-rendu (HTMX, hx-swap="outerHTML").
Une erreur de saisie répond 422 avec le panneau et le message.

COMMUNICATION :
- Toutes les écritures sur TireuseBec passent par .update(), puis
  _pousser_l_etat_aux_ecrans() envoie la photo de la tireuse aux écrans.
  Un save() relancerait post_save (signals.py), qui pousse aussi : deux envois.
- Quand le Pi avance (carte posée, dose servie), ecran_tireuse.js émet
  l'événement « tireuse-panneau » sur la vignette : le panneau se recharge
  (GET panneau).
/ All writes use .update() then an explicit push. The screen JS asks the panel
to reload when the Pi moves on.
"""

from decimal import Decimal, InvalidOperation

from django.contrib.auth.views import redirect_to_login
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers, viewsets

from ApiBillet.permissions import TenantAdminPermissionWithRequest
from controlvanne.etat_ecran import (
    DOSES_D_ETALONNAGE_ML,
    etat_d_etalonnage,
    snapshot_de_la_tireuse,
)
from controlvanne.groupes_ws import pousser_aux_kiosks, uuid_du_lieu_courant
from controlvanne.models import RfidSession, TireuseBec

# ── Validation ────────────────────────────────────────────────────────


class EtatSerializer(serializers.Serializer):
    """
    Valide l'état choisi dans le sélecteur.
    / Validates the state picked in the selector.
    """

    etat = serializers.ChoiceField(choices=TireuseBec.ETATS)


class DoseSerializer(serializers.Serializer):
    """
    Valide la dose d'étalonnage demandée, en ml (25, 33 ou 50 cl).
    / Validates the requested calibration dose, in ml.
    """

    dose_ml = serializers.ChoiceField(choices=DOSES_D_ETALONNAGE_ML)


class VolumeLuSerializer(serializers.Serializer):
    """
    Valide le volume lu sur le verre doseur, en centilitres.
    La virgule est acceptée (« 24,5 »).
    / Validates the volume read on the measuring glass, in cl. Comma accepted.
    """

    volume_lu_cl = serializers.CharField()

    def validate_volume_lu_cl(self, valeur):
        texte_du_volume = str(valeur).strip().replace(",", ".")
        try:
            volume_lu_cl = Decimal(texte_du_volume)
        except InvalidOperation:
            raise serializers.ValidationError(
                _("Saisissez un nombre, par exemple 24,5.")
            )
        if volume_lu_cl < 1 or volume_lu_cl > 200:
            raise serializers.ValidationError(
                _("Le volume doit être entre 1 et 200 cl.")
            )
        return volume_lu_cl


# ── Outils ────────────────────────────────────────────────────────────


def _refuser_si_pas_admin_du_lieu(request):
    """
    Contrôle d'accès : admin du lieu uniquement.
    / Access check: venue admin only.

    - Pas connecté → page de connexion de l'admin.
    - Connecté mais pas admin de CE lieu → 403.
    - Admin du lieu → None (la vue continue).
    Écrit en fonction appelée en tête de chaque vue, et pas en décorateur,
    pour que le contrôle se lise directement dans la vue (règle FALC).
    / Not logged in → admin login. Not admin of THIS venue → 403.

    :return: une réponse de refus, ou None si l'accès est permis
    """
    utilisateur_connecte = request.user and request.user.is_authenticated
    if not utilisateur_connecte:
        return redirect_to_login(
            request.get_full_path(), login_url=reverse("staff_admin:login")
        )
    if not TenantAdminPermissionWithRequest(request):
        return HttpResponseForbidden(_("Réservé aux administrateurs de ce lieu."))
    return None


def _pousser_l_etat_aux_ecrans(tireuse):
    """
    Envoie la photo à jour de la tireuse à ses écrans (Pi et page /kiosk/).
    / Sends the up-to-date tap snapshot to its screens.

    :param tireuse: TireuseBec (relue en base par l'appelant)
    """
    pousser_aux_kiosks(
        tireuse.uuid, snapshot_de_la_tireuse(tireuse), uuid_du_lieu_courant()
    )


def contexte_du_panneau(tireuse, resultat=None, erreur=None):
    """
    Contexte du gabarit partial/panneau_gerant.html pour une tireuse.
    / Context of the panel template for one tap.

    Appelée par KioskViewSet.list (viewsets.py) pour chaque vignette, et par
    chaque route de ce fichier pour re-rendre le panneau.
    / Called by KioskViewSet.list and by every route of this file.

    :param tireuse: TireuseBec
    :param resultat: dict ou None — correction qui vient d'être appliquée
                     (facteur_avant, facteur_apres, ecart_pourcent, signe)
    :param erreur: str ou None — message d'erreur de la dernière action
    :return: dict
    """
    etat, derniere = etat_d_etalonnage(tireuse)

    volume_mesure_cl = None
    if derniere is not None and derniere.volume_delta_ml:
        volume_mesure_cl = (Decimal(derniere.volume_delta_ml) / 10).quantize(
            Decimal("0.1")
        )

    boutons_d_etat = []
    for valeur_de_l_etat, libelle_de_l_etat in TireuseBec.ETATS:
        boutons_d_etat.append(
            {
                "valeur": valeur_de_l_etat,
                "libelle": libelle_de_l_etat,
                "actif": tireuse.etat == valeur_de_l_etat,
            }
        )

    boutons_de_dose = []
    for dose_ml in DOSES_D_ETALONNAGE_ML:
        boutons_de_dose.append({"dose_ml": dose_ml, "dose_cl": dose_ml // 10})

    return {
        "bec": tireuse,
        "boutons_d_etat": boutons_d_etat,
        "boutons_de_dose": boutons_de_dose,
        "etalonnage": etat,
        "dose_cl": (tireuse.etalonnage_demande_ml or 0) // 10,
        "volume_mesure_cl": volume_mesure_cl,
        "facteur": tireuse.flow_calibration_factor,
        "resultat": resultat,
        "erreur": erreur,
    }


def _rendre_le_panneau(request, tireuse, resultat=None, erreur=None, statut=200):
    """
    Relit la tireuse en base et rend son panneau.
    / Reloads the tap and renders its panel.
    """
    tireuse.refresh_from_db()
    contexte = {
        "panneau": contexte_du_panneau(tireuse, resultat=resultat, erreur=erreur),
    }
    return render(
        request, "controlvanne/partial/panneau_gerant.html", contexte, status=statut
    )


# ── Vues ──────────────────────────────────────────────────────────────


class ControlesTireuseViewSet(viewsets.ViewSet):
    """
    Panneau de contrôle d'une tireuse : état et étalonnage.
    / Tap control panel: state and calibration.

    LOCALISATION : controlvanne/controles_tireuse_views.py

    Pas de permission DRF : chaque méthode appelle _refuser_si_pas_admin_du_lieu.
    / No DRF permission: each method calls _refuser_si_pas_admin_du_lieu.
    """

    permission_classes = []

    def panneau(self, request, pk=None):
        """
        GET /controlvanne/kiosk/<uuid>/panneau/
        Re-rend le panneau (appelé quand le Pi avance, voir ecran_tireuse.js).
        / Re-renders the panel (called when the Pi moves on).
        """
        refus = _refuser_si_pas_admin_du_lieu(request)
        if refus:
            return refus
        tireuse = get_object_or_404(TireuseBec, uuid=pk)
        return _rendre_le_panneau(request, tireuse)

    def changer_etat(self, request, pk=None):
        """
        POST /controlvanne/kiosk/<uuid>/etat/   (etat=EN_SERVICE|RINCAGE|MAINTENANCE)
        Change l'état de la tireuse. Hors service, la demande d'étalonnage est vidée.
        Le changement vaut au badge suivant : une tirée en cours finit avec le mode
        de sa session.
        / Changes the tap state. Out of service, the calibration request is cleared.
        """
        refus = _refuser_si_pas_admin_du_lieu(request)
        if refus:
            return refus
        tireuse = get_object_or_404(TireuseBec, uuid=pk)

        validation = EtatSerializer(data=request.data)
        if not validation.is_valid():
            return _rendre_le_panneau(
                request, tireuse, erreur=_("État inconnu."), statut=422
            )
        nouvel_etat = validation.validated_data["etat"]

        champs_a_ecrire = {"etat": nouvel_etat}
        if nouvel_etat != TireuseBec.EN_SERVICE:
            champs_a_ecrire["etalonnage_demande_ml"] = None
            champs_a_ecrire["etalonnage_demande_le"] = None
        TireuseBec.objects.filter(pk=tireuse.pk).update(**champs_a_ecrire)

        tireuse.refresh_from_db()
        _pousser_l_etat_aux_ecrans(tireuse)
        return _rendre_le_panneau(request, tireuse)

    def demander_etalonnage(self, request, pk=None):
        """
        POST /controlvanne/kiosk/<uuid>/etalonnage/demander/   (dose_ml=250|330|500)
        Écrit la demande d'étalonnage. La prochaine carte gérant posée sert la dose.
        / Writes the calibration request. The next manager card pours the dose.
        """
        refus = _refuser_si_pas_admin_du_lieu(request)
        if refus:
            return refus
        tireuse = get_object_or_404(TireuseBec, uuid=pk)

        if tireuse.etat != TireuseBec.EN_SERVICE:
            return _rendre_le_panneau(
                request,
                tireuse,
                erreur=_("Mettez la tireuse en service pour l'étalonner."),
                statut=422,
            )

        validation = DoseSerializer(data=request.data)
        if not validation.is_valid():
            return _rendre_le_panneau(
                request, tireuse, erreur=_("Dose inconnue."), statut=422
            )

        TireuseBec.objects.filter(pk=tireuse.pk).update(
            etalonnage_demande_ml=validation.validated_data["dose_ml"],
            etalonnage_demande_le=timezone.now(),
        )

        tireuse.refresh_from_db()
        _pousser_l_etat_aux_ecrans(tireuse)
        return _rendre_le_panneau(request, tireuse)

    def annuler_etalonnage(self, request, pk=None):
        """
        POST /controlvanne/kiosk/<uuid>/etalonnage/annuler/
        Vide la demande d'étalonnage. L'écran redevient normal.
        / Clears the calibration request.
        """
        refus = _refuser_si_pas_admin_du_lieu(request)
        if refus:
            return refus
        tireuse = get_object_or_404(TireuseBec, uuid=pk)

        TireuseBec.objects.filter(pk=tireuse.pk).update(
            etalonnage_demande_ml=None,
            etalonnage_demande_le=None,
        )

        tireuse.refresh_from_db()
        _pousser_l_etat_aux_ecrans(tireuse)
        return _rendre_le_panneau(request, tireuse)

    def saisir_etalonnage(self, request, pk=None):
        """
        POST /controlvanne/kiosk/<uuid>/etalonnage/saisir/   (volume_lu_cl=24,5)
        Corrige le facteur du débitmètre avec le volume lu sur le verre doseur.
        / Corrects the flow meter factor with the volume read on the glass.

        nouveau_facteur = facteur × volume mesuré par le Pi / volume lu.
        On compare au volume MESURÉ par le Pi (reçu au pour_end), jamais à la dose
        demandée : le Pi coupe un peu après la dose.

        Exige une tirée terminée, avec du volume, pas encore saisie. Sinon 422.
        La session est marquée par un UPDATE conditionnel (volume_reel_ml vide) :
        une double validation ne corrige le facteur qu'une fois.
        / Needs a finished pour with volume, not yet entered. Conditional UPDATE:
        a double submit corrects the factor only once.
        """
        refus = _refuser_si_pas_admin_du_lieu(request)
        if refus:
            return refus
        tireuse = get_object_or_404(TireuseBec, uuid=pk)

        validation = VolumeLuSerializer(data=request.data)
        if not validation.is_valid():
            message_d_erreur = validation.errors["volume_lu_cl"][0]
            return _rendre_le_panneau(
                request, tireuse, erreur=message_d_erreur, statut=422
            )
        volume_lu_ml = validation.validated_data["volume_lu_cl"] * 10

        etat, derniere = etat_d_etalonnage(tireuse)
        if etat == "service":
            return _rendre_le_panneau(
                request, tireuse, erreur=_("Le service n'est pas terminé."), statut=422
            )
        if etat != "saisie":
            return _rendre_le_panneau(
                request, tireuse, erreur=_("Aucune tirée mesurée."), statut=422
            )

        nombre_de_sessions_marquees = RfidSession.objects.filter(
            pk=derniere.pk, volume_reel_ml__isnull=True
        ).update(volume_reel_ml=volume_lu_ml)
        if nombre_de_sessions_marquees == 0:
            return _rendre_le_panneau(
                request, tireuse, erreur=_("Aucune tirée mesurée."), statut=422
            )

        volume_mesure_par_le_pi_ml = Decimal(derniere.volume_delta_ml)
        facteur_avant = tireuse.flow_calibration_factor
        facteur_apres = round(
            float(
                Decimal(str(facteur_avant)) * volume_mesure_par_le_pi_ml / volume_lu_ml
            ),
            4,
        )
        ecart_pourcent = round((facteur_apres - facteur_avant) / facteur_avant * 100, 1)

        TireuseBec.objects.filter(pk=tireuse.pk).update(
            flow_calibration_factor=facteur_apres,
            etalonnage_demande_ml=None,
            etalonnage_demande_le=None,
        )

        tireuse.refresh_from_db()
        _pousser_l_etat_aux_ecrans(tireuse)
        resultat = {
            "facteur_avant": facteur_avant,
            "facteur_apres": facteur_apres,
            "ecart_pourcent": ecart_pourcent,
            # Un écart négatif porte déjà son signe / A negative gap has its sign
            "signe": "+" if ecart_pourcent > 0 else "",
        }
        return _rendre_le_panneau(request, tireuse, resultat=resultat)
