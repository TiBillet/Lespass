"""
Structure des payloads WebSocket envoyés par _ws_push() vers le kiosk et le dashboard admin.

Tous les champs sont optionnels (total=False) car le payload varie selon le contexte.
Champs TOUJOURS présents : tireuse_bec, present, authorized, vanne_ouverte, message.
"""

from typing import TypedDict


class WsPayload(TypedDict, total=False):
    # --- Identité de la tireuse (toujours présents) ---
    tireuse_bec: str  # Nom lisible de la tireuse
    tireuse_bec_uuid: str  # UUID de la tireuse (absent sur les erreurs très précoces)
    present: bool  # Carte physiquement détectée
    authorized: bool  # Tirage autorisé
    vanne_ouverte: bool  # Vanne ouverte côté Pi
    message: str  # Message affiché sur le kiosk

    # --- Carte / session normale ---
    uid: str  # UID RFID de la carte
    prenom: str  # Prénom du titulaire de la carte, vide si carte anonyme
    liquid_label: str  # Nom de la boisson affichée
    balance: str  # Solde de la carte en euros, « 14.10 » (compatibilité)
    solde_affiche: str  # Solde prêt à afficher, « 14,10 € » (calculé par le serveur)
    solde_depart_affiche: str  # Solde à la pose de la carte, « 15,00 € » (case « Départ »)
    nombre_verres: int  # Verres de 25 cl que le solde permet (None si pas de prix)
    prix_servi_centimes: int  # Prix du volume servi (fin : montant réellement facturé)
    prix_servi_affiche: str  # Même prix, prêt à afficher, « 3,75 € »
    prix_litre: str  # Prix effectif au litre (Decimal sérialisé en str)
    currency: (
        str  # Symbole monétaire, toujours "€" (ex-champ monnaie, supprimé en Phase 1)
    )

    # --- Niveau du réservoir ---
    reservoir_ml: float  # Volume restant estimé (ml)
    reservoir_max_ml: float  # Volume de référence du fût plein (ml)

    # --- Volume versé en cours de tirage ---
    volume_ml: float  # Volume cumulé depuis le début de la session (ml)
    debit_cl_min: float  # Débit instantané (cL/min)

    # --- État de la tireuse et mode de la session ---
    etat_tireuse: str  # EN_SERVICE / RINCAGE / MAINTENANCE (sélecteur de /controlvanne/kiosk/)
    mode: str  # Mode de la session ouverte : CLIENT / OFFERT / RINCAGE / ETALONNAGE
    carte_a_retirer: bool  # True : le Pi a fermé la vanne carte posée (5 min sans débit)

    # --- Étalonnage en cours (controlvanne/etat_ecran.py) ---
    etalonnage: str  # "attente" / "service" / "saisie" ; absent si aucun étalonnage
    dose_ml: int  # Dose demandée (250, 330 ou 500 ml)
    volume_mesure_ml: float  # Volume mesuré par le Pi pour la dernière tirée

    # --- Contrôle de flux ---
    force_close: bool  # True si Django demande la fermeture immédiate (solde épuisé)

    # --- Rechargement de l'écran ---
    kiosk_reload: bool  # True : le fût a changé, le kiosk recharge sa page (signals.py)
