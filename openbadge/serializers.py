"""
La validation d'une demande de badge (« Je veux ce badge »).
/ Validation of a badge request ("I want this badge").

LOCALISATION : openbadge/serializers.py

Utilisé par MyAccount.demander_openbadge (BaseBillet/views.py).
Spec : TECH_DOC/SESSIONS/OPENBADGE/SPEC.md (§5.5)
"""

from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from openbadge.models import AttributionDeBadge, DemandeDeBadge


class DemandeDeBadgeSerializer(serializers.Serializer):
    """
    Vérifie qu'une personne peut demander un badge. Aucun champ n'est posté : le badge
    vient de l'adresse, la personne de la session. Les deux arrivent par le contexte.
    / Checks that a person may request a badge. Badge and user come from the context.

    Règles :
    - le badge peut être réclamé (case « Peut être réclamé par tous les utilisateurs ») ;
    - la personne n'a pas déjà ce badge ;
    - aucune demande de cette personne pour ce badge n'est en attente.
    """

    def validate(self, donnees):
        badge = self.context["badge"]
        personne = self.context["user"]

        if not badge.peut_etre_reclame:
            raise serializers.ValidationError(_("Ce groupe n'est pas ouvert aux demandes de reconnaissance."))

        la_personne_a_deja_le_badge = AttributionDeBadge.objects.filter(
            badge=badge, user=personne
        ).exists()
        if la_personne_a_deja_le_badge:
            raise serializers.ValidationError(_("Tu fais déjà partie de ce groupe."))

        une_demande_est_deja_en_attente = DemandeDeBadge.objects.filter(
            badge=badge, user=personne, statut=DemandeDeBadge.EN_ATTENTE
        ).exists()
        if une_demande_est_deja_en_attente:
            raise serializers.ValidationError(_("Ta demande est déjà envoyée."))

        return donnees
